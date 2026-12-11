import json
from pathlib import Path

import pytest

from graph import nodes
from graph.workflow import get_task_history, run_podcast
from utils.config import Settings
from utils.db_utils import create_task, get_task, init_db


@pytest.fixture
def settings(tmp_path):
    return Settings(
        llm_base_url="https://llm.example/v1",
        llm_api_key="test-llm-key",
        llm_model_name="test-model",
        image_gen_base_url="https://image.example/v1",
        image_gen_api_key="test-image-key",
        image_gen_model_name="test-image",
        ffmpeg_bin_path="unused-in-mocked-test",
        db_path=str(tmp_path / "business.sqlite"),
        checkpoint_db_path=str(tmp_path / "checkpoint.sqlite"),
        output_dir=str(tmp_path / "output"),
    )


@pytest.mark.asyncio
async def test_workflow_success_survives_cover_failure(monkeypatch, settings):
    init_db(settings.db_path)
    create_task("fixed-task", "https://example.com/article", False, "2026-12-10T00:00:00+00:00", settings.db_path)

    async def fake_extract(url):
        return "文章正文" * 300, []

    responses = iter(
        [
            "```json\n" + json.dumps({"dialogue": [{"role": "host", "content": "欢迎"}, {"role": "guest", "content": "开始"}]}) + "\n```",
            "简约科技封面，无文字",
        ]
    )

    async def fake_chat(active_settings, messages, temperature=0.7):
        return next(responses)

    async def fake_tts(dialogue, task_id, output_dir, voice_host, voice_guest):
        folder = Path(output_dir) / "segments"
        folder.mkdir(parents=True, exist_ok=True)
        paths = []
        for index in range(len(dialogue)):
            path = folder / f"{task_id}_{index:04d}.mp3"
            path.write_bytes(b"fake-audio")
            paths.append(str(path))
        return paths, []

    def fake_concat(segments, task_id, output_dir, ffmpeg_bin_path, silence_seconds=0.3):
        path = Path(output_dir) / "audio" / f"{task_id}.mp3"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"merged")
        return str(path)

    def fake_probe(path, bin_path):
        return 2.0

    async def failed_cover(*args):
        raise RuntimeError("image provider unavailable")

    monkeypatch.setattr(nodes, "extract_article_media", fake_extract)
    monkeypatch.setattr(nodes, "chat_completion", fake_chat)
    monkeypatch.setattr(nodes, "synthesize_segments", fake_tts)
    monkeypatch.setattr(nodes, "concat_audio_segments", fake_concat)
    monkeypatch.setattr(nodes, "probe_audio_duration", fake_probe)
    monkeypatch.setattr(nodes, "generate_cover_image", failed_cover)

    result = await run_podcast(
        "https://example.com/article",
        settings=settings,
        task_id="fixed-task",
        created_at="2026-12-10T00:00:00+00:00",
    )
    assert result["status"] == "success", result.get("error_msg")
    assert result["task_id"] == "fixed-task"
    assert result.get("cover_image_path") is None
    assert "image provider unavailable" in result["image_gen_error"]
    assert len(result["dialogue_script"]) == 2
    assert result["dialogue_script"][0]["start"] == 0
    assert result["dialogue_script"][1]["start"] == 2.3
    stored = get_task("fixed-task", settings.db_path)
    assert stored["status"] == "success"
    assert stored["dialogue_script"] == result["dialogue_script"]
    assert get_task_history("fixed-task", settings) is not None


@pytest.mark.asyncio
async def test_workflow_extension_executes_bounded_search(monkeypatch, settings):
    init_db(settings.db_path)
    responses = iter(
        [
            json.dumps({"search_queries": ["示例 最新进展"]}),
            json.dumps({"dialogue": [{"role": "host", "content": "你好"}, {"role": "guest", "content": "再见"}]}),
            "封面提示词",
        ]
    )
    calls = []
    seen_responses = []

    async def fake_chat(active_settings, messages, temperature=0.7):
        response = next(responses)
        seen_responses.append(response)
        return response

    async def fake_search(*args, **kwargs):
        calls.append(args[0])
        return [{"title": "资料", "url": "https://example.com", "content": "内容"}]

    async def fake_extract(url):
        return "正文", []

    async def fake_tts(*args):
        return ["fake.mp3"], []

    def fake_concat(*args):
        return "fake-final.mp3"

    async def fake_cover(*args):
        return "fake-cover.png"

    monkeypatch.setattr(nodes, "extract_article_media", fake_extract)
    monkeypatch.setattr(nodes, "chat_completion", fake_chat)
    monkeypatch.setattr(nodes, "search_web", fake_search)
    monkeypatch.setattr(nodes, "synthesize_segments", fake_tts)
    monkeypatch.setattr(nodes, "concat_audio_segments", fake_concat)
    monkeypatch.setattr(nodes, "generate_cover_image", fake_cover)

    result = await run_podcast("https://example.com", True, settings)
    assert result["status"] == "success", (result.get("error_msg"), seen_responses)
    assert calls == ["示例 最新进展"]
    assert result["search_records"][0]["results"][0]["title"] == "资料"


@pytest.mark.asyncio
async def test_non_chinese_dialogue_is_rewritten_with_fallback(monkeypatch, settings):
    calls = []

    async def fake_chat(active_settings, messages, temperature=0.7, prefer_fallback=False):
        calls.append(prefer_fallback)
        if len(calls) == 1:
            return json.dumps(
                {
                    "dialogue": [
                        {"role": "host", "content": "Hello and welcome."},
                        {"role": "guest", "content": "Thanks for having me."},
                    ]
                }
            )
        return json.dumps(
            {
                "dialogue": [
                    {"role": "host", "content": "大家好，欢迎收听本期节目。"},
                    {"role": "guest", "content": "谢谢邀请，很高兴参与讨论。"},
                ]
            }
        )

    monkeypatch.setattr(nodes, "chat_completion", fake_chat)
    result = await nodes.generate_dialogue_node(
        {
            "task_id": "chinese-retry",
            "raw_article": "这是一篇关于人工智能组织调整的文章正文。",
            "enable_extend_discussion": False,
            "search_records": [],
        },
        settings,
    )
    assert calls == [False, True]
    assert result["dialogue_script"][0]["content"] == "大家好，欢迎收听本期节目。"
    assert "dialogue_error" not in result


@pytest.mark.asyncio
async def test_cover_generation_falls_back_to_second_provider(monkeypatch, settings):
    from dataclasses import replace

    configured = replace(
        settings,
        image_gen_base_url="https://siliconflow.example/v1",
        image_gen_api_key="primary-key",
        image_gen_model_name="primary-image",
        image_gen_api_style="siliconflow",
        image_gen_fallback_base_url="https://agnes.example/v1",
        image_gen_fallback_api_key="fallback-key",
        image_gen_fallback_model_name="fallback-image",
    )
    attempts = []

    async def fake_cover(*args):
        attempts.append(args[3])
        if len(attempts) == 1:
            raise RuntimeError("primary unavailable")
        return "fallback.png"

    monkeypatch.setattr(nodes, "generate_cover_image", fake_cover)
    result = await nodes.generate_cover_image_node(
        {"task_id": "cover-retry", "cover_prompt": "极简封面"},
        configured,
    )
    assert attempts == ["https://siliconflow.example/v1", "https://agnes.example/v1"]
    assert result["cover_image_path"] == "fallback.png"
    assert "image_gen_error" not in result


def test_dialogue_messages_include_article_images():
    messages = nodes._dialogue_messages(
        "文章正文", [], False, ["data:image/jpeg;base64,AAAA"]
    )
    user_content = messages[1]["content"]
    assert isinstance(user_content, list)
    assert user_content[0]["type"] == "text"
    assert user_content[-1] == {
        "type": "image_url",
        "image_url": {"url": "data:image/jpeg;base64,AAAA"},
    }
    assert "图片" in messages[0]["content"]


def test_dialogue_parser_distinguishes_search_request_from_dialogue():
    from graph.nodes import _extract_dialogue

    dialogue, queries = _extract_dialogue(json.dumps({"search_queries": ["示例 最新进展"]}), True)
    assert dialogue == []
    assert queries == ["示例 最新进展"]


def test_dialogue_parser_rejects_bad_role_order():
    from graph.nodes import _extract_dialogue

    with pytest.raises(ValueError, match="alternate"):
        _extract_dialogue(json.dumps({"dialogue": [{"role": "host", "content": "一"}, {"role": "host", "content": "二"}]}), False)


@pytest.mark.asyncio
async def test_run_podcast_rejects_identical_voices(settings):
    with pytest.raises(ValueError, match="different"):
        await run_podcast(
            "https://example.com/article",
            settings=settings,
            task_id="voice-clash",
            created_at="2026-12-10T00:00:00+00:00",
            voice_host="zh-CN-XiaoxiaoNeural",
            voice_guest="zh-CN-XiaoxiaoNeural",
        )


def test_timeline_dialogue_adds_start_field(monkeypatch):
    durations = {"fixed-task_0000.mp3": 4.2, "fixed-task_0001.mp3": 3.0}

    def fake_probe(path, bin_path):
        return durations[Path(path).name]

    monkeypatch.setattr(nodes, "probe_audio_duration", fake_probe)
    dialogue = [
        {"role": "host", "content": "第一句"},
        {"role": "guest", "content": "第二句"},
        {"role": "host", "content": "第三句"},
    ]
    segments = [
        str(Path("segments") / "fixed-task_0000.mp3"),
        str(Path("segments") / "fixed-task_0001.mp3"),
    ]
    updated = nodes._timeline_dialogue(dialogue, segments, "ffmpeg", 0.3)
    assert updated[0]["start"] == 0
    assert updated[1]["start"] == pytest.approx(4.5)
    assert "start" not in updated[2]


@pytest.mark.asyncio
async def test_fetch_article_uses_uploaded_text(monkeypatch, settings):
    async def fail_fetch(url):
        raise AssertionError("uploaded articles must not trigger a web fetch")

    monkeypatch.setattr(nodes, "extract_article_media", fail_fetch)
    result = await nodes.fetch_article(
        {"raw_article": "上传的正文", "title": "我的文件"}, settings
    )
    assert result["raw_article"] == "上传的正文"
    assert result["title"] == "我的文件"
    assert result["article_images"] == []
    assert "fetch_error" not in result


@pytest.mark.asyncio
async def test_uploaded_article_runs_full_workflow(monkeypatch, settings):
    init_db(settings.db_path)
    create_task(
        "uploaded-task", "", False, "2026-12-11T00:00:00+00:00", settings.db_path,
        title="上传文稿",
    )

    async def fail_fetch(url):
        raise AssertionError("uploaded articles must not trigger a web fetch")

    async def fake_chat(active_settings, messages, temperature=0.7):
        return json.dumps({
            "dialogue": [
                {"role": "host", "content": "欢迎收听。"},
                {"role": "guest", "content": "正文很有意思。"},
            ]
        })

    async def fake_tts(*args):
        return ["fake.mp3"], []

    def fake_concat(*args):
        return "fake-final.mp3"

    def fake_probe(path, bin_path):
        return 2.0

    async def fake_cover(*args):
        return "fake-cover.png"

    monkeypatch.setattr(nodes, "extract_article_media", fail_fetch)
    monkeypatch.setattr(nodes, "chat_completion", fake_chat)
    monkeypatch.setattr(nodes, "synthesize_segments", fake_tts)
    monkeypatch.setattr(nodes, "concat_audio_segments", fake_concat)
    monkeypatch.setattr(nodes, "probe_audio_duration", fake_probe)
    monkeypatch.setattr(nodes, "generate_cover_image", fake_cover)

    result = await run_podcast(
        "",
        settings=settings,
        task_id="uploaded-task",
        created_at="2026-12-11T00:00:00+00:00",
        raw_article="这是一份上传的文稿正文。",
        title="上传文稿",
    )
    assert result["status"] == "success", result.get("error_msg")
    assert result["title"] == "上传文稿"
    stored = get_task("uploaded-task", settings.db_path)
    assert stored["raw_article"] == "这是一份上传的文稿正文。"
    assert stored["title"] == "上传文稿"
