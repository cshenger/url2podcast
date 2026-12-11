"""工作流构建与公开的异步执行入口。"""

import uuid
from datetime import datetime, timezone
from functools import partial
from typing import Any

from langgraph.graph import END, StateGraph
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from utils.config import Settings, load_settings
from utils.db_utils import update_task

from .conditional_routes import (
    route_after_cover_image,
    route_after_cover_prompt,
    route_after_ffmpeg,
    route_after_fetch,
    route_after_tts,
    tools_condition,
)
from .nodes import (
    end_failed,
    _safe_error,
    fetch_article,
    ffmpeg_concat_node,
    generate_cover_image_node,
    generate_cover_prompt_node,
    generate_dialogue_node,
    init_task,
    save_result_node,
    tts_synthesis_node,
    web_search_node,
)
from .state import PodcastState


def _route_after_init(state: PodcastState) -> str:
    if state.get("status") == "failed":
        return "end_failed"
    return "fetch_article"


def _build_graph(settings: Settings, checkpointer: Any = None):
    builder = StateGraph(PodcastState)
    node_bindings = {
        "init_task": init_task,
        "fetch_article": fetch_article,
        "generate_dialogue_node": generate_dialogue_node,
        "web_search_node": web_search_node,
        "generate_cover_prompt_node": generate_cover_prompt_node,
        "tts_synthesis_node": tts_synthesis_node,
        "ffmpeg_concat_node": ffmpeg_concat_node,
        "generate_cover_image_node": generate_cover_image_node,
        "save_result_node": save_result_node,
        "end_failed": end_failed,
    }
    for name, node in node_bindings.items():
        builder.add_node(name, partial(node, settings=settings))

    builder.set_entry_point("init_task")
    builder.add_conditional_edges(
        "init_task", _route_after_init,
        {"fetch_article": "fetch_article", "end_failed": "end_failed"},
    )
    builder.add_conditional_edges(
        "fetch_article", route_after_fetch,
        {"generate_dialogue_node": "generate_dialogue_node", "end_failed": "end_failed"},
    )
    builder.add_conditional_edges(
        "generate_dialogue_node", tools_condition,
        {
            "web_search_node": "web_search_node",
            "generate_cover_prompt_node": "generate_cover_prompt_node",
            "end_failed": "end_failed",
        },
    )
    builder.add_edge("web_search_node", "generate_dialogue_node")
    builder.add_conditional_edges(
        "generate_cover_prompt_node", route_after_cover_prompt,
        {"tts_synthesis_node": "tts_synthesis_node"},
    )
    builder.add_conditional_edges(
        "tts_synthesis_node", route_after_tts,
        {"ffmpeg_concat_node": "ffmpeg_concat_node", "end_failed": "end_failed"},
    )
    builder.add_conditional_edges(
        "ffmpeg_concat_node", route_after_ffmpeg,
        {"generate_cover_image_node": "generate_cover_image_node", "end_failed": "end_failed"},
    )
    builder.add_conditional_edges(
        "generate_cover_image_node", route_after_cover_image,
        {"save_result_node": "save_result_node"},
    )
    builder.add_edge("save_result_node", END)
    builder.add_edge("end_failed", END)
    return builder.compile(checkpointer=checkpointer)


def build_workflow(settings: Settings | None = None, checkpointer: Any = None):
    """构建可调用的计算图。

    未提供检查点保存器时，计算图仅保存在内存中。``run_podcast``
    负责管理 SQLite 保存器的生命周期；需要检查点的调用方可传入已打开的
    ``SqliteSaver``，并自行负责其上下文。
    """
    return _build_graph(settings if settings is not None else load_settings(), checkpointer)


async def run_podcast(
    url: str,
    enable_extend_discussion: bool = False,
    settings: Settings | None = None,
    task_id: str | None = None,
    created_at: str | None = None,
    voice_host: str | None = None,
    voice_guest: str | None = None,
    raw_article: str | None = None,
    title: str | None = None,
) -> dict[str, Any]:
    """执行完整的播客任务，并返回最终的完整状态。

    ``voice_host``/``voice_guest`` 未提供时回退到配置默认值；两者相同会被拒绝。
    提供 ``raw_article`` 时跳过网页抓取，用于上传的文稿。
    """
    resolved_task_id = task_id or str(uuid.uuid4())
    resolved_created_at = created_at or datetime.now(timezone.utc).isoformat()
    active_settings = settings if settings is not None else load_settings()
    resolved_voice_host = (voice_host or active_settings.voice_host or "").strip()
    resolved_voice_guest = (voice_guest or active_settings.voice_guest or "").strip()
    if not resolved_voice_host or not resolved_voice_guest:
        raise ValueError("VOICE_HOST and VOICE_GUEST must both be configured")
    if resolved_voice_host == resolved_voice_guest:
        raise ValueError("Host and guest voices must be different")
    initial_state: dict[str, Any] = {
        "url": url,
        "enable_extend_discussion": bool(enable_extend_discussion),
        "voice_host": resolved_voice_host,
        "voice_guest": resolved_voice_guest,
        "task_id": resolved_task_id,
        "created_at": resolved_created_at,
    }
    if raw_article is not None:
        initial_state["raw_article"] = raw_article
    if title:
        initial_state["title"] = title

    try:
        async with AsyncSqliteSaver.from_conn_string(active_settings.checkpoint_db_path) as checkpointer:
            graph = _build_graph(active_settings, checkpointer)
            result = await graph.ainvoke(
                initial_state,
                config={
                    "configurable": {"thread_id": resolved_task_id},
                    "recursion_limit": 30,
                },
            )
    except Exception as exc:
        # 基础设施/检查点保存器错误可能发生在节点边界之外。
        result = {
            **initial_state,
            "status": "failed",
            "error_msg": f"Workflow failed: {_safe_error(exc, active_settings)}",
        }
        try:
            update_task(
                resolved_task_id, active_settings.db_path,
                status="failed", error_msg=result["error_msg"], created_at=resolved_created_at,
            )
        except Exception:
            pass

    # 即使异常的节点失败遗漏了元数据，也要予以保留。
    result.setdefault("task_id", resolved_task_id)
    result.setdefault("created_at", resolved_created_at)
    result.setdefault("url", url)
    result.setdefault("enable_extend_discussion", bool(enable_extend_discussion))
    return dict(result)


def get_task_history(task_id: str, settings: Settings | None = None):
    """返回任务最新的检查点元组；不存在时返回 None。"""
    active_settings = settings if settings is not None else load_settings()
    with SqliteSaver.from_conn_string(active_settings.checkpoint_db_path) as checkpointer:
        return checkpointer.get_tuple({"configurable": {"thread_id": task_id}})
