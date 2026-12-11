from fastapi.testclient import TestClient

import main
from utils.config import Settings
from utils.db_utils import create_task, get_task


def test_health_validation_and_missing_task(tmp_path, monkeypatch):
    settings = Settings(
        llm_base_url="https://llm.example/v1",
        llm_api_key="test-key",
        llm_model_name="model",
        ffmpeg_bin_path="unused",
        db_path=str(tmp_path / "business.sqlite"),
        checkpoint_db_path=str(tmp_path / "checkpoint.sqlite"),
        output_dir=str(tmp_path / "output"),
    )
    monkeypatch.setattr(main, "load_settings", lambda: settings)
    monkeypatch.setattr(main, "probe_ffmpeg", lambda path: "ffmpeg test")
    with TestClient(main.create_app()) as client:
        assert client.get("/health").json() == {"status": "ok"}
        assert client.post("/tasks", json={"url": "not-a-url"}).status_code == 422
        assert client.get("/tasks/missing").status_code == 404
        assert client.get("/media/audio/missing").status_code == 404
        assert client.get("/media/cover/..").status_code == 404


def test_submit_and_retrieve_completed_task(tmp_path, monkeypatch):
    settings = Settings(
        llm_base_url="https://llm.example/v1",
        llm_api_key="test-key",
        llm_model_name="model",
        ffmpeg_bin_path="unused",
        db_path=str(tmp_path / "business.sqlite"),
        checkpoint_db_path=str(tmp_path / "checkpoint.sqlite"),
        output_dir=str(tmp_path / "output"),
    )
    monkeypatch.setattr(main, "load_settings", lambda: settings)
    monkeypatch.setattr(main, "probe_ffmpeg", lambda path: "ffmpeg test")

    async def fake_run(url, extend=False, **kwargs):
        return {
            "task_id": kwargs["task_id"],
            "created_at": kwargs["created_at"],
            "url": url,
            "enable_extend_discussion": extend,
            "status": "success",
            "dialogue_script": [{"role": "host", "content": "测试"}],
            "_pending_search_queries": [],
            "search_rounds": 0,
        }

    monkeypatch.setattr(main, "run_podcast", fake_run)
    with TestClient(main.create_app()) as client:
        submitted = client.post(
            "/tasks", json={"url": "https://example.com/article", "enable_extend_discussion": True}
        )
        assert submitted.status_code == 202
        task_id = submitted.json()["task_id"]
        result = client.get(f"/tasks/{task_id}")
        assert result.status_code == 200
        assert result.json()["status"] == "success"
        assert result.json()["dialogue_script"][0]["content"] == "测试"
        assert result.json()["enable_extend_discussion"] is True


def test_submit_rejects_identical_voices_and_persists_choices(tmp_path, monkeypatch):
    settings = Settings(
        llm_base_url="https://llm.example/v1",
        llm_api_key="test-key",
        llm_model_name="model",
        ffmpeg_bin_path="unused",
        db_path=str(tmp_path / "business.sqlite"),
        checkpoint_db_path=str(tmp_path / "checkpoint.sqlite"),
        output_dir=str(tmp_path / "output"),
    )
    monkeypatch.setattr(main, "load_settings", lambda: settings)
    monkeypatch.setattr(main, "probe_ffmpeg", lambda path: "ffmpeg test")

    async def fake_run(url, extend=False, **kwargs):
        return {
            "task_id": kwargs["task_id"],
            "created_at": kwargs["created_at"],
            "url": url,
            "enable_extend_discussion": extend,
            "status": "success",
        }

    monkeypatch.setattr(main, "run_podcast", fake_run)
    with TestClient(main.create_app()) as client:
        clash = client.post(
            "/tasks",
            json={
                "url": "https://example.com/article",
                "voice_host": "zh-CN-XiaoxiaoNeural",
                "voice_guest": "zh-CN-XiaoxiaoNeural",
            },
        )
        assert clash.status_code == 400

        invalid = client.post(
            "/tasks",
            json={
                "url": "https://example.com/article",
                "voice_host": "bad voice name!",
                "voice_guest": "zh-CN-YunyangNeural",
            },
        )
        assert invalid.status_code == 400

        submitted = client.post(
            "/tasks",
            json={
                "url": "https://example.com/article",
                "voice_host": "zh-CN-XiaoxiaoNeural",
                "voice_guest": "zh-CN-YunyangNeural",
            },
        )
        assert submitted.status_code == 202
        task_id = submitted.json()["task_id"]
        result = client.get(f"/tasks/{task_id}")
        assert result.json()["voice_host"] == "zh-CN-XiaoxiaoNeural"
        assert result.json()["voice_guest"] == "zh-CN-YunyangNeural"


def test_list_tasks_returns_history_summaries(tmp_path, monkeypatch):
    settings = Settings(
        llm_base_url="https://llm.example/v1",
        llm_api_key="test-key",
        llm_model_name="model",
        ffmpeg_bin_path="unused",
        db_path=str(tmp_path / "business.sqlite"),
        checkpoint_db_path=str(tmp_path / "checkpoint.sqlite"),
        output_dir=str(tmp_path / "output"),
    )
    monkeypatch.setattr(main, "load_settings", lambda: settings)
    monkeypatch.setattr(main, "probe_ffmpeg", lambda path: "ffmpeg test")

    async def fake_run(url, extend=False, **kwargs):
        return {
            "task_id": kwargs["task_id"],
            "created_at": kwargs["created_at"],
            "url": url,
            "enable_extend_discussion": extend,
            "status": "success",
        }

    monkeypatch.setattr(main, "run_podcast", fake_run)
    with TestClient(main.create_app()) as client:
        first = client.post("/tasks", json={"url": "https://example.com/one"}).json()
        second = client.post("/tasks", json={"url": "https://example.com/two"}).json()

        listing = client.get("/tasks")
        assert listing.status_code == 200
        items = listing.json()
        assert {first["task_id"], second["task_id"]} <= {i["task_id"] for i in items}
        assert set(items[0]) == {"task_id", "status", "url", "title", "created_at"}
        assert items[0]["status"] == "success"

        limited = client.get("/tasks?limit=1")
        assert limited.status_code == 200
        assert len(limited.json()) == 1
        assert client.get("/tasks?limit=0").status_code == 422


def test_delete_task_removes_business_record_and_media(tmp_path, monkeypatch):
    settings = Settings(
        llm_base_url="https://llm.example/v1",
        llm_api_key="test-key",
        llm_model_name="model",
        ffmpeg_bin_path="unused",
        db_path=str(tmp_path / "business.sqlite"),
        checkpoint_db_path=str(tmp_path / "checkpoint.sqlite"),
        output_dir=str(tmp_path / "output"),
    )
    monkeypatch.setattr(main, "load_settings", lambda: settings)
    monkeypatch.setattr(main, "probe_ffmpeg", lambda path: "ffmpeg test")
    audio_dir = tmp_path / "output" / "audio"
    audio_dir.mkdir(parents=True)
    (audio_dir / "to-delete.mp3").write_bytes(b"audio")

    with TestClient(main.create_app()) as client:
        create_task("to-delete", "https://example.com/post", False, "2026-01-01T00:00:00+00:00", settings.db_path)
        assert client.get("/tasks/to-delete").status_code == 200
        deleted = client.delete("/tasks/to-delete")
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] is True
        assert client.get("/tasks/to-delete").status_code == 404
        assert client.delete("/tasks/to-delete").status_code == 404
        assert not (audio_dir / "to-delete.mp3").exists()


def test_upload_task_extracts_text_and_skips_web_fetch(tmp_path, monkeypatch):
    settings = Settings(
        llm_base_url="https://llm.example/v1",
        llm_api_key="test-key",
        llm_model_name="model",
        ffmpeg_bin_path="unused",
        db_path=str(tmp_path / "business.sqlite"),
        checkpoint_db_path=str(tmp_path / "checkpoint.sqlite"),
        output_dir=str(tmp_path / "output"),
    )
    monkeypatch.setattr(main, "load_settings", lambda: settings)
    monkeypatch.setattr(main, "probe_ffmpeg", lambda path: "ffmpeg test")

    seen: dict[str, object] = {}

    async def fake_run(url, extend=False, **kwargs):
        seen.update(url=url, extend=extend, **kwargs)
        return {
            "task_id": kwargs["task_id"],
            "created_at": kwargs["created_at"],
            "url": url,
            "enable_extend_discussion": extend,
            "raw_article": kwargs.get("raw_article"),
            "title": kwargs.get("title", ""),
            "status": "success",
        }

    monkeypatch.setattr(main, "run_podcast", fake_run)
    with TestClient(main.create_app()) as client:
        submitted = client.post(
            "/tasks/upload",
            files={
                "file": (
                    "会议纪要.md",
                    "# 会议纪要\n\n讨论了发布计划。".encode("utf-8"),
                    "text/markdown",
                )
            },
            data={"enable_extend_discussion": "true"},
        )
        assert submitted.status_code == 202
        assert submitted.json()["title"] == "会议纪要"
        task_id = submitted.json()["task_id"]

        result = client.get(f"/tasks/{task_id}")
        assert result.status_code == 200
        assert result.json()["status"] == "success"
        assert result.json()["title"] == "会议纪要"
        assert result.json()["url"] == ""

        stored = get_task(task_id, settings.db_path)
        assert stored["raw_article"].startswith("# 会议纪要")
        assert seen["raw_article"] == stored["raw_article"]
        assert seen["url"] == ""
        assert seen["title"] == "会议纪要"
        assert seen["extend"] is True


def test_upload_task_rejects_bad_files(tmp_path, monkeypatch):
    settings = Settings(
        llm_base_url="https://llm.example/v1",
        llm_api_key="test-key",
        llm_model_name="model",
        ffmpeg_bin_path="unused",
        db_path=str(tmp_path / "business.sqlite"),
        checkpoint_db_path=str(tmp_path / "checkpoint.sqlite"),
        output_dir=str(tmp_path / "output"),
    )
    monkeypatch.setattr(main, "load_settings", lambda: settings)
    monkeypatch.setattr(main, "probe_ffmpeg", lambda path: "ffmpeg test")
    monkeypatch.setattr(main, "MAX_UPLOAD_BYTES", 8)

    with TestClient(main.create_app()) as client:
        assert client.post("/tasks/upload", data={}).status_code == 422
        unsupported = client.post(
            "/tasks/upload", files={"file": ("notes.docx", b"content")}
        )
        assert unsupported.status_code == 400
        assert "仅支持" in unsupported.json()["detail"]

        empty = client.post("/tasks/upload", files={"file": ("notes.txt", b"")})
        assert empty.status_code == 400

        oversized = client.post(
            "/tasks/upload", files={"file": ("notes.txt", b"123456789")}
        )
        assert oversized.status_code == 413
