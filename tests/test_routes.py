from graph.conditional_routes import (
    route_after_cover_image,
    route_after_cover_prompt,
    route_after_ffmpeg,
    route_after_fetch,
    route_after_tts,
    tools_condition,
)


def test_fetch_route_honors_failure_and_content():
    assert route_after_fetch({"fetch_error": "failed"}) == "end_failed"
    assert route_after_fetch({"raw_article": ""}) == "end_failed"
    assert route_after_fetch({"raw_article": "article"}) == "generate_dialogue_node"


def test_tools_condition_bounds_the_search_loop():
    assert tools_condition({"dialogue_script": [{"role": "host"}]}) == "generate_cover_prompt_node"
    assert tools_condition({"dialogue_error": "bad json"}) == "end_failed"
    assert tools_condition({"_pending_search_queries": ["query"]}) == "web_search_node"


def test_cover_prompt_and_tts_routes():
    assert route_after_cover_prompt({"image_gen_error": "failed"}) == "tts_synthesis_node"
    assert route_after_tts({"audio_segments": ["one.mp3"]}) == "ffmpeg_concat_node"
    assert route_after_tts({"audio_segments": []}) == "end_failed"


def test_ffmpeg_and_cover_routes():
    assert route_after_ffmpeg({"final_audio_path": "out.mp3"}) == "generate_cover_image_node"
    assert route_after_ffmpeg({"final_audio_path": "out.mp3", "error_msg": "bad"}) == "end_failed"
    assert route_after_cover_image({"image_gen_error": "failed"}) == "save_result_node"
