import sqlite3
from datetime import datetime, timedelta, timezone

from utils.db_utils import (
    backfill_titles,
    cleanup_expired,
    create_task,
    delete_task_record,
    get_task,
    init_db,
    update_task,
)
from utils.titles import derive_title


def test_task_round_trip_and_json_fields(tmp_path):
    db = tmp_path / "podcast.sqlite"
    init_db(db)
    create_task("task-1", "https://example.com", True, "2026-01-01T00:00:00+00:00", db)
    update_task(
        "task-1",
        db,
        status="success",
        dialogue_script=[{"role": "host", "content": "你好"}],
        search_records=[{"title": "示例"}],
    )
    row = get_task("task-1", db)
    assert row["status"] == "success"
    assert row["dialogue_script"] == [{"role": "host", "content": "你好"}]
    assert row["search_records"] == [{"title": "示例"}]
    assert row["enable_extend_discussion"] == 1
    assert get_task("missing", db) is None


def test_cleanup_removes_expired_records_files_and_checkpoints(tmp_path):
    db = tmp_path / "podcast.sqlite"
    checkpoint_db = tmp_path / "checkpoint.sqlite"
    output = tmp_path / "output"
    init_db(db)
    old = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
    fresh = datetime.now(timezone.utc).isoformat()
    create_task("old", "https://example.com/old", False, old, db)
    create_task("fresh", "https://example.com/new", False, fresh, db)
    for kind, suffix in (("audio", ".mp3"), ("cover", ".png"), ("segments", ".mp3")):
        folder = output / kind
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"old{suffix}").write_bytes(b"old")
        (folder / f"fresh{suffix}").write_bytes(b"new")
    (output / "keep.txt").write_text("not a media file")
    with sqlite3.connect(checkpoint_db) as conn:
        conn.execute("CREATE TABLE checkpoints (thread_id TEXT, checkpoint_ns TEXT)")
        conn.execute("INSERT INTO checkpoints VALUES ('old', '')")
        conn.execute("INSERT INTO checkpoints VALUES ('fresh', '')")

    counts = cleanup_expired(
        retention_days=7,
        db_path=db,
        checkpoint_db_path=checkpoint_db,
        output_dir=output,
    )
    assert get_task("old", db) is None
    assert get_task("fresh", db) is not None
    assert not (output / "audio" / "old.mp3").exists()
    assert (output / "audio" / "fresh.mp3").exists()
    assert (output / "keep.txt").exists()
    assert counts["tasks"] == 1
    with sqlite3.connect(checkpoint_db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM checkpoints").fetchone()[0] == 1


def test_title_derivation_prefers_article_headline():
    article = "一个很长的文章标题\n正文第一行\n正文第二行"
    assert derive_title("https://example.com/post", article) == "一个很长的文章标题"
    assert derive_title("https://example.com/post", "") == "example.com · post"
    assert derive_title("not a url", " ") == "未命名播客"


def test_backfill_titles_fills_only_missing_titles(tmp_path):
    db = tmp_path / "podcast.sqlite"
    init_db(db)
    create_task("old", "https://example.com/old", False, "2026-01-01T00:00:00+00:00", db)
    update_task("old", db, raw_article="旧文章的标题\n正文", status="success")
    create_task("missing", "https://example.com/missing", False, "2026-01-02T00:00:00+00:00", db)
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE podcast_tasks SET title = ''")

    assert backfill_titles(db) == 2
    assert get_task("old", db)["title"] == "旧文章的标题"
    assert get_task("missing", db)["title"] == "example.com · missing"
    assert backfill_titles(db) == 0


def test_delete_task_record_removes_row_files_and_checkpoints(tmp_path):
    db = tmp_path / "podcast.sqlite"
    checkpoint_db = tmp_path / "checkpoint.sqlite"
    output = tmp_path / "output"
    init_db(db)
    create_task("gone", "https://example.com/gone", False, "2026-01-01T00:00:00+00:00", db)
    for kind, name in (("audio", "gone.mp3"), ("cover", "gone.png"), ("segments", "gone_0.mp3")):
        folder = output / kind
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(b"x")
    with sqlite3.connect(checkpoint_db) as conn:
        conn.execute("CREATE TABLE checkpoints (thread_id TEXT)")
        conn.execute("CREATE TABLE writes (thread_id TEXT)")
        conn.executemany("INSERT INTO checkpoints VALUES (?)", [("gone",), ("keep",)])
        conn.executemany("INSERT INTO writes VALUES (?)", [("gone",), ("keep",)])

    counts = delete_task_record("gone", db, checkpoint_db, output)
    assert counts == {"tasks": 1, "checkpoints": 2, "output_files": 3}
    assert get_task("gone", db) is None
    assert not (output / "audio" / "gone.mp3").exists()
    assert not (output / "segments" / "gone_0.mp3").exists()
    with sqlite3.connect(checkpoint_db) as conn:
        assert conn.execute("SELECT thread_id FROM checkpoints").fetchall() == [("keep",)]

    assert delete_task_record("gone", db, checkpoint_db, output) is None
    assert delete_task_record("../unsafe", db, checkpoint_db, output) is None
