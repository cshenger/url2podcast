"""播客生成计算图的节点实现。

所有外部失败都会转换为状态更新，确保任务最终进入
``save_result_node`` 或 ``end_failed``。
"""

import asyncio
import json
import re
import uuid
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from mcp_client.mcp_client_wrapper import search_web
from utils.config import Settings, load_settings
from utils.db_utils import create_task, update_task
from utils.ffmpeg_utils import concat_audio_segments, probe_audio_duration
from utils.image_gen_utils import generate_cover_image
from utils.llm_utils import chat_completion
from utils.text_split import split_text
from utils.titles import derive_title
from utils.tts_utils import synthesize_segments
from utils.web_extract import extract_article_media

from .state import PodcastState

_MAX_DIALOGUE_UTTERANCES = 48
_MAX_SEARCH_ROUNDS = 2
_MAX_SEARCH_QUERIES = 3


def _settings_or_load(settings: Settings | None) -> Settings:
    return settings if settings is not None else load_settings()


def _safe_error(exc: Exception, settings: Settings | None = None) -> str:
    """保留有用的错误文本，同时避免泄露配置的凭据。"""
    message = str(exc).strip() or exc.__class__.__name__
    if settings is not None:
        for field in ("llm_api_key", "tavily_api_key", "image_gen_api_key"):
            secret = getattr(settings, field, None)
            if secret:
                message = message.replace(str(secret), "[REDACTED]")
    return message


def _parse_json_candidates(text: str) -> Iterable[Any]:
    """即使 JSON 对象/数组被包裹在说明文字或代码块中，也将其解析出来。"""
    decoder = json.JSONDecoder()
    for match in re.finditer(r"[\[{]", text):
        try:
            value, _ = decoder.raw_decode(text[match.start():])
        except (json.JSONDecodeError, ValueError):
            continue
        yield value


def _validate_dialogue(value: Any) -> list[dict[str, str]]:
    if not isinstance(value, list) or not value:
        raise ValueError("dialogue must be a non-empty JSON array")
    if len(value) > _MAX_DIALOGUE_UTTERANCES:
        raise ValueError(f"dialogue exceeds {_MAX_DIALOGUE_UTTERANCES} utterances")

    dialogue: list[dict[str, str]] = []
    expected_role = "host"
    for index, item in enumerate(value):
        if not isinstance(item, dict) or set(item) != {"role", "content"}:
            raise ValueError(f"dialogue item {index} must contain only role and content")
        role = item.get("role")
        content = item.get("content")
        if role not in ("host", "guest"):
            raise ValueError(f"dialogue item {index} has an invalid role")
        if role != expected_role:
            raise ValueError("dialogue roles must alternate, starting with host")
        if not isinstance(content, str) or not content.strip():
            raise ValueError(f"dialogue item {index} has empty content")
        dialogue.append({"role": role, "content": content.strip()})
        expected_role = "guest" if role == "host" else "host"

    if len(dialogue) < 2 or dialogue[-1]["role"] != "guest":
        raise ValueError("dialogue must include both host and guest")
    return dialogue


def _extract_dialogue(text: str, allow_search: bool) -> tuple[list[dict[str, str]], list[str]]:
    candidates = list(_parse_json_candidates(text))
    for value in candidates:
        if isinstance(value, dict) and "dialogue" in value:
            return _validate_dialogue(value["dialogue"]), []

    # 优先检查包含搜索请求的封装结构，避免将 search_queries 误解析为
    # 对话内容。显式但无效的对话封装仍会在上方严格校验处失败。
    if allow_search:
        for value in candidates:
            if not isinstance(value, dict) or "search_queries" not in value:
                continue
            queries = value["search_queries"]
            if not isinstance(queries, list) or not queries:
                raise ValueError("search_queries must be a non-empty array")
            if len(queries) > _MAX_SEARCH_QUERIES:
                raise ValueError(f"at most {_MAX_SEARCH_QUERIES} search queries are allowed")
            if any(not isinstance(query, str) or not query.strip() for query in queries):
                raise ValueError("search queries must be non-empty strings")
            return [], [query.strip()[:300] for query in queries]

    for value in candidates:
        if isinstance(value, list):
            return _validate_dialogue(value), []

    raise ValueError("LLM response does not contain a valid dialogue JSON structure")


def _search_document(records: list[dict[str, Any]], limit: int = 12000) -> str:
    if not records:
        return "[]"
    text = json.dumps(records, ensure_ascii=False, default=str)
    return text[:limit]


def _article_context(raw_article: str, search_records: list[dict[str, Any]]) -> str:
    """选择与上下文相关且长度受限的文本块，而不是盲目截断。"""
    chunks = split_text(raw_article, max_chars=1800)
    if not chunks:
        raise ValueError("article contains no usable text")
    keywords: list[str] = []
    for record in search_records[:_MAX_SEARCH_QUERIES]:
        query = record.get("query", "") if isinstance(record, dict) else ""
        if isinstance(query, str):
            keywords.extend(re.findall(r"[\w\u4e00-\u9fff]{2,}", query.lower()))
    keywords = list(dict.fromkeys(keywords))[:30]

    selected = list(range(min(3, len(chunks))))
    if keywords:
        ranked = sorted(
            range(len(chunks)),
            key=lambda idx: sum(chunks[idx].lower().count(word) for word in keywords),
            reverse=True,
        )
        for idx in ranked:
            if idx not in selected:
                selected.append(idx)
            if len(selected) >= 16:
                break
    selected.sort()
    return "\n\n---\n\n".join(chunks[idx] for idx in selected[:16])


def _dialogue_messages(
    raw_article: str,
    search_records: list[dict[str, Any]],
    allow_search: bool,
    images: list[str] | None = None,
) -> list[dict[str, Any]]:
    schema = '{"role": "host", "content": "..."}, {"role": "guest", "content": "..."}'
    system = (
        "你是一名中文播客编剧。请根据提供的文章和补充资料，撰写准确、自然、有信息量的"
        "双人播客对话。无论原文使用什么语言，所有 content 必须使用简体中文；仅产品名、"
        "公司名、人名和必要技术名词可以保留英文。主持人先说，主持人与嘉宾严格交替，"
        "每条消息必须包含 role 和 content 两个字段。"
        f"最多输出 {_MAX_DIALOGUE_UTTERANCES} 条，最后一条必须是嘉宾。"
        "只输出 JSON，不要输出 Markdown 代码块或额外说明。"
    )
    if allow_search:
        system += (
            '如需补充资料，请只返回 {"search_queries": ["查询词"]}，最多 3 个具体查询；'
            '不需要搜索时返回 {"dialogue": [...]} 作为最终稿。'
        )
    else:
        system += '返回 {"dialogue": [...]}；也接受纯 JSON 对话数组。'
    system += "对话条目格式：" + schema
    if images:
        system += "文章附有配图，请结合图片中的界面、图表和数据，对话内容不得与图片信息矛盾。"

    user_text = (
        "文章节选：\n"
        f"{_article_context(raw_article, search_records)}\n\n"
        "补充网络资料（可能为空）：\n"
        f"{_search_document(search_records)}"
    )
    user_content: Any = user_text
    if images:
        user_content = [{"type": "text", "text": user_text}] + [
            {"type": "image_url", "image_url": {"url": item}} for item in images
        ]
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user_content},
    ]


def _is_chinese_dialogue(dialogue: list[dict[str, str]]) -> bool:
    """要求每条台词都包含足够的中文字符，避免模型输出整段英文。"""
    if not dialogue:
        return False
    return all(
        len(re.findall(r"[\u4e00-\u9fff]", item["content"])) >= 2
        for item in dialogue
    )


def _chinese_retry_messages(
    messages: list[dict[str, Any]], dialogue: list[dict[str, str]]
) -> list[dict[str, Any]]:
    """构造要求模型把非中文台词改写为简体中文的修正消息。"""
    return [
        *messages,
        {
            "role": "assistant",
            "content": json.dumps({"dialogue": dialogue}, ensure_ascii=False),
        },
        {
            "role": "user",
            "content": (
                "上一版对话稿不是简体中文。请保持相同 JSON 结构、角色交替和原意，"
                "把所有 content 改写为自然、口语化的简体中文；仅专有名词可保留英文。"
                "只输出完整 JSON，不要解释。"
            ),
        },
    ]


def _persist_fields(state: dict[str, Any]) -> dict[str, Any]:
    fields = (
        "raw_article", "title", "fetch_error", "search_records", "search_error",
        "voice_host", "voice_guest",
        "dialogue_script", "dialogue_error", "audio_segments", "final_audio_path",
        "tts_error", "cover_prompt", "cover_image_path", "image_gen_error", "status",
        "error_msg", "created_at",
    )
    return {key: state[key] for key in fields if key in state}


async def init_task(state: PodcastState, settings: Settings | None = None) -> PodcastState:
    active_settings = _settings_or_load(settings)
    task_id = state.get("task_id") or str(uuid.uuid4())
    created_at = state.get("created_at") or datetime.now(timezone.utc).isoformat()
    url = state.get("url", "")
    result: PodcastState = {
        "task_id": task_id,
        "created_at": created_at,
        "url": url,
        "enable_extend_discussion": bool(state.get("enable_extend_discussion", False)),
        "status": "pending",
        "search_records": [],
        "search_rounds": 0,
    }
    # 预先创建的任务由 API 层负责，不能重复插入。
    if state.get("task_id") or state.get("created_at"):
        return result
    try:
        create_task(task_id, url, result["enable_extend_discussion"], created_at, active_settings.db_path)
    except Exception as exc:
        result.update(status="failed", error_msg=f"Task initialization failed: {_safe_error(exc, active_settings)}")
    return result


async def fetch_article(state: PodcastState, settings: Settings | None = None) -> PodcastState:
    active_settings = _settings_or_load(settings)
    result: PodcastState = {}

    # 上传文件已在入口层提取正文，无需再访问网页。
    provided = state.get("raw_article")
    if isinstance(provided, str) and provided.strip():
        result["raw_article"] = provided.strip()
        result["title"] = state.get("title") or derive_title("", provided.strip())
        result["article_images"] = []
        return result

    url = state.get("url", "")
    try:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("url must be a valid HTTP or HTTPS address")
        article, images = await extract_article_media(url)
        if not isinstance(article, str) or not article.strip():
            raise ValueError("article extraction returned empty content")
        result["raw_article"] = article.strip()
        result["title"] = derive_title(url, article.strip())
        result["article_images"] = [item for item in images if isinstance(item, str)]
    except Exception as exc:
        result.update(fetch_error=f"Article extraction failed: {_safe_error(exc, active_settings)}")
    return result


async def generate_dialogue_node(
    state: PodcastState, settings: Settings | None = None
) -> PodcastState:
    active_settings = _settings_or_load(settings)
    result: PodcastState = {"_pending_search_queries": []}
    try:
        raw_article = state.get("raw_article")
        if not raw_article:
            raise ValueError("article content is missing")
        records = state.get("search_records") or []
        allow_search = (
            bool(state.get("enable_extend_discussion"))
            and int(state.get("search_rounds", 0)) < _MAX_SEARCH_ROUNDS
        )
        messages = _dialogue_messages(
            raw_article, records, allow_search, state.get("article_images") or []
        )
        response = await chat_completion(
            active_settings,
            messages,
            temperature=0.7,
        )
        if not isinstance(response, str) or not response.strip():
            raise ValueError("LLM returned an empty response")
        dialogue, queries = _extract_dialogue(response, allow_search)
        if dialogue and not _is_chinese_dialogue(dialogue):
            # 首次输出不符合中文要求时，优先让备用模型按同一结构重写一次。
            retry_response = await chat_completion(
                active_settings,
                _chinese_retry_messages(messages, dialogue),
                temperature=0.3,
                prefer_fallback=True,
            )
            dialogue, queries = _extract_dialogue(retry_response, False)
            if not _is_chinese_dialogue(dialogue):
                raise ValueError(
                    "LLM dialogue is not in Simplified Chinese after one retry"
                )
        if queries:
            result.update(
                _pending_search_queries=queries,
                search_rounds=int(state.get("search_rounds", 0)) + 1,
            )
        else:
            result["dialogue_script"] = dialogue
    except Exception as exc:
        result.update(
            dialogue_error=f"Dialogue generation failed: {_safe_error(exc, active_settings)}",
            _pending_search_queries=[],
        )
    return result


async def web_search_node(state: PodcastState, settings: Settings | None = None) -> PodcastState:
    active_settings = _settings_or_load(settings)
    queries = state.get("_pending_search_queries") or []
    records = list(state.get("search_records") or [])
    errors: list[str] = []
    try:
        if not queries:
            raise ValueError("no pending search queries")
        for query in queries:
            try:
                found = await search_web(
                    query,
                    max_results=5,
                    search_depth="basic",
                    connection_type=active_settings.mcp_connection_type,
                    server_endpoint=active_settings.mcp_server_endpoint,
                )
                if not isinstance(found, list):
                    raise ValueError("MCP search returned a non-list result")
                records.append({"query": query, "results": found})
            except Exception as exc:
                # 检索只是补充信息：无论结果如何，都继续生成。
                errors.append(f"{query}: {_safe_error(exc, active_settings)}")
    except Exception as exc:
        errors.append(_safe_error(exc, active_settings))

    result: PodcastState = {
        "search_records": records,
        "_pending_search_queries": [],
        "search_error": "; ".join(errors) if errors else state.get("search_error"),
    }
    return result


async def generate_cover_prompt_node(
    state: PodcastState, settings: Settings | None = None
) -> PodcastState:
    active_settings = _settings_or_load(settings)
    result: PodcastState = {}
    try:
        article = state.get("raw_article")
        dialogue = state.get("dialogue_script")
        if not article or not dialogue:
            raise ValueError("article or dialogue is missing")
        transcript = "\n".join(
            f"{item.get('role', '')}: {item.get('content', '')}" for item in dialogue
        )
        response = await chat_completion(
            active_settings,
            [
                {
                    "role": "system",
                    "content": (
                        "根据这篇文章和双人播客对话主题，生成一条适合播客封面的文生图提示词。"
                        "要求：构图干净、适合方形封面，不要文字。"
                        "画面风格必须贴合文章的实际主题与基调（例如生活类文章可用温暖治愈的插画风，"
                        "历史文化类可用水墨或古典风，情感故事类可用柔和叙事风，科技财经类文章可以使用商务/科技风）。"
                        "提示词控制在80字以内，只输出提示词本身。"
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"Article:\n{article[:6000]}\n\nDialogue:\n{transcript[:8000]}\n\n"
                        f"Research:\n{_search_document(state.get('search_records') or [], 4000)}"
                    ),
                },
            ],
            temperature=0.7,
        )
        prompt = response.strip() if isinstance(response, str) else ""
        prompt = re.sub(r"^```(?:text)?\s*|\s*```$", "", prompt, flags=re.IGNORECASE).strip()
        prompt = prompt.strip('"\'“”‘’').strip()
        if not prompt:
            raise ValueError("LLM returned an empty cover prompt")
        if len(prompt) > 80:
            prompt = prompt[:80].rstrip()
        result["cover_prompt"] = prompt
    except Exception as exc:
        result["image_gen_error"] = f"Cover prompt generation failed: {_safe_error(exc, active_settings)}"
    return result


async def tts_synthesis_node(state: PodcastState, settings: Settings | None = None) -> PodcastState:
    active_settings = _settings_or_load(settings)
    result: PodcastState = {"audio_segments": []}
    try:
        voice_host = (state.get("voice_host") or active_settings.voice_host or "").strip()
        voice_guest = (state.get("voice_guest") or active_settings.voice_guest or "").strip()
        if not voice_host or not voice_guest:
            raise ValueError("VOICE_HOST and VOICE_GUEST must both be configured")
        if voice_host == voice_guest:
            raise ValueError("VOICE_HOST and VOICE_GUEST must be different")
        dialogue = state.get("dialogue_script")
        if not dialogue:
            raise ValueError("dialogue script is missing")
        segments, warnings = await synthesize_segments(
            dialogue,
            state["task_id"],
            active_settings.output_dir,
            voice_host,
            voice_guest,
        )
        result["audio_segments"] = list(segments or [])
        if warnings:
            result["tts_error"] = "; ".join(str(warning) for warning in warnings)
        if not result["audio_segments"]:
            detail = result.get("tts_error") or "all audio segments failed"
            result["tts_error"] = f"TTS produced no audio: {detail}"
    except Exception as exc:
        result.update(
            audio_segments=[],
            tts_error=f"TTS failed: {_safe_error(exc, active_settings)}",
        )
    return result


def _segment_index(segment: str) -> int | None:
    """从分段文件名 ``{task_id}_{index}.mp3`` 中还原台词序号。"""
    try:
        return int(Path(segment).stem.rsplit("_", 1)[-1])
    except (ValueError, IndexError):
        return None


def _timeline_dialogue(
    dialogue: list[dict[str, Any]],
    segments: list[str],
    ffmpeg_bin_path: str,
    silence_seconds: float,
) -> list[dict[str, Any]]:
    """用 ffprobe 计算每句台词在成片中的起始秒数，写入 ``start`` 字段。

    探测失败或序号缺失的台词不写入 ``start``，前端按上一句继续展示。
    """
    starts: dict[int, float] = {}
    elapsed = 0.0
    for position, segment in enumerate(segments):
        index = _segment_index(segment)
        if index is None:
            continue
        try:
            duration = probe_audio_duration(segment, ffmpeg_bin_path)
        except Exception:
            continue
        starts[index] = elapsed
        elapsed += duration
        if position < len(segments) - 1:
            elapsed += max(silence_seconds, 0.0)
    if not starts:
        return dialogue
    updated = [dict(item) for item in dialogue]
    for index, item in enumerate(updated):
        if index in starts:
            item["start"] = round(starts[index], 2)
    return updated


async def ffmpeg_concat_node(state: PodcastState, settings: Settings | None = None) -> PodcastState:
    active_settings = _settings_or_load(settings)
    try:
        segments = state.get("audio_segments") or []
        if not segments:
            raise ValueError("no audio segments to concatenate")
        final_path = await asyncio.to_thread(
            concat_audio_segments,
            segments,
            state["task_id"],
            active_settings.output_dir,
            active_settings.ffmpeg_bin_path,
            active_settings.segment_silence_seconds,
        )
        dialogue = _timeline_dialogue(
            list(state.get("dialogue_script") or []),
            segments,
            active_settings.ffmpeg_bin_path,
            active_settings.segment_silence_seconds,
        )
        return {"final_audio_path": final_path, "dialogue_script": dialogue}
    except Exception as exc:
        return {"error_msg": f"Audio concatenation failed: {_safe_error(exc, active_settings)}"}


async def generate_cover_image_node(
    state: PodcastState, settings: Settings | None = None
) -> PodcastState:
    active_settings = _settings_or_load(settings)
    result: PodcastState = {"cover_image_path": None}
    existing = state.get("image_gen_error")
    try:
        prompt = state.get("cover_prompt")
        if not prompt:
            raise ValueError("cover prompt is unavailable")
        providers = (
            (
                "首选",
                active_settings.image_gen_base_url,
                active_settings.image_gen_api_key,
                active_settings.image_gen_model_name,
                active_settings.image_gen_api_style,
            ),
            (
                "备用",
                active_settings.image_gen_fallback_base_url,
                active_settings.image_gen_fallback_api_key,
                active_settings.image_gen_fallback_model_name,
                active_settings.image_gen_fallback_api_style,
            ),
        )
        errors: list[str] = []
        path: str | None = None
        for name, base_url, api_key, model_name, api_style in providers:
            if not all((base_url, api_key, model_name)):
                continue
            try:
                path = await generate_cover_image(
                    prompt,
                    state["task_id"],
                    active_settings.output_dir,
                    base_url,
                    api_key,
                    model_name,
                    active_settings.image_size,
                    api_style,
                )
                break
            except Exception as exc:
                errors.append(f"{name}：{_safe_error(exc, active_settings)}")
        if path is None:
            raise RuntimeError("; ".join(errors) or "没有配置可用的图片模型")
        result["cover_image_path"] = path
    except Exception as exc:
        message = f"封面生成失败：{_safe_error(exc, active_settings)}"
        result["image_gen_error"] = f"{existing}; {message}" if existing else message
    return result


async def save_result_node(state: PodcastState, settings: Settings | None = None) -> PodcastState:
    active_settings = _settings_or_load(settings)
    result: PodcastState = {"status": "success", "error_msg": None}
    try:
        if not state.get("final_audio_path"):
            raise ValueError("final audio path is missing")
        if not state.get("dialogue_script"):
            raise ValueError("dialogue script is missing")
        update_task(
            state["task_id"], active_settings.db_path,
            **_persist_fields({**state, **result}),
        )
    except Exception as exc:
        result.update(
            status="failed",
            error_msg=f"Saving result failed: {_safe_error(exc, active_settings)}",
        )
        try:
            update_task(state["task_id"], active_settings.db_path, status="failed", error_msg=result["error_msg"])
        except Exception:
            # 即使数据库不可用，调用方仍会收到失败结果。
            pass
    return result


async def end_failed(state: PodcastState, settings: Settings | None = None) -> PodcastState:
    active_settings = _settings_or_load(settings)
    error = state.get("error_msg") or state.get("dialogue_error") or state.get("fetch_error") or "Podcast task failed"
    result: PodcastState = {"status": "failed", "error_msg": error}
    try:
        update_task(
            state["task_id"], active_settings.db_path,
            **_persist_fields({**state, **result}),
        )
    except Exception:
        # 数据库失败时，仍需在检查点/API 响应中保留最终状态。
        pass
    return result
