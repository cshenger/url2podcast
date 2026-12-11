"""URL 转播客流程的 LangGraph 状态。"""

from typing import Any, TypedDict


class PodcastState(TypedDict, total=False):
    # 用户输入
    url: str
    enable_extend_discussion: bool
    voice_host: str
    voice_guest: str

    # 文章提取
    raw_article: str | None
    title: str | None
    article_images: list[str]
    fetch_error: str | None

    # 可选的 MCP 检索
    search_records: list[dict[str, Any]]
    search_error: str | None
    search_rounds: int
    _pending_search_queries: list[str]

    # 对话生成
    dialogue_script: list[dict[str, str]] | None
    dialogue_error: str | None

    # 音频生成
    audio_segments: list[str] | None
    final_audio_path: str | None
    tts_error: str | None

    # 封面生成
    cover_prompt: str | None
    cover_image_path: str | None
    image_gen_error: str | None

    # 任务元数据 / 结果
    task_id: str
    created_at: str
    status: str
    error_msg: str | None
