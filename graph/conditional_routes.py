"""播客计算图的条件边。"""

from .state import PodcastState


def route_after_fetch(state: PodcastState) -> str:
    if state.get("status") == "failed" or state.get("fetch_error") or not state.get("raw_article"):
        return "end_failed"
    # 启用扩展讨论时，generate_dialogue_node 会请求 MCP 检索；
    # tools_condition 随后将这些请求送入有界搜索循环。
    return "generate_dialogue_node"


def tools_condition(state: PodcastState) -> str:
    if state.get("dialogue_error") or state.get("status") == "failed":
        return "end_failed"
    if state.get("_pending_search_queries"):
        return "web_search_node"
    if not state.get("dialogue_script"):
        return "end_failed"
    return "generate_cover_prompt_node"


def route_after_cover_prompt(state: PodcastState) -> str:
    return "tts_synthesis_node"


def route_after_tts(state: PodcastState) -> str:
    if state.get("audio_segments"):
        return "ffmpeg_concat_node"
    return "end_failed"


def route_after_ffmpeg(state: PodcastState) -> str:
    if state.get("final_audio_path") and not state.get("error_msg"):
        return "generate_cover_image_node"
    return "end_failed"


def route_after_cover_image(state: PodcastState) -> str:
    return "save_result_node"
