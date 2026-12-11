"""SQLite 任务存储与保留期清理工具。"""

from __future__ import annotations

import json
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from collections.abc import Iterator
from typing import Any

from utils.titles import derive_title


_TASK_COLUMNS = (
    "task_id", "url", "title", "enable_extend_discussion", "voice_host", "voice_guest",
    "raw_article", "search_records",
    "dialogue_script", "audio_segments", "cover_prompt", "cover_image_path", "final_audio_path",
    "status", "error_msg", "image_gen_error", "tts_error", "dialogue_error", "fetch_error",
    "search_error", "created_at", "updated_at",
)
_JSON_COLUMNS = {"search_records", "dialogue_script", "audio_segments"}

# 对外暴露可写字段，入口层据此过滤工作流内部状态字段。
TASK_COLUMNS = _TASK_COLUMNS


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_time(value: str | datetime) -> str:
    """以 UTC ISO 字符串存储时间，旧的无时区字符串按 UTC 处理。"""
    if isinstance(value, datetime):
        parsed = value
    else:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat()


def _parse_time(value: Any) -> datetime | None:
    """兼容混合格式的旧数据库，稳健地解析已持久化的时间戳。"""
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _connect(db_path: str | Path) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(path), timeout=30, check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 30000")
    return connection


@contextmanager
def _connection(db_path: str | Path) -> Iterator[sqlite3.Connection]:
    """对每次操作提交或回滚，并关闭其线程本地连接。"""
    connection = _connect(db_path)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def init_db(db_path: str | Path) -> None:
    """在业务表与索引尚不存在时创建它们。"""
    with _connection(db_path) as connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS podcast_tasks (
                task_id TEXT PRIMARY KEY,
                url TEXT NOT NULL DEFAULT '',
                title TEXT NOT NULL DEFAULT '',
                enable_extend_discussion BOOLEAN NOT NULL DEFAULT 0,
                voice_host TEXT,
                voice_guest TEXT,
                raw_article TEXT,
                search_records TEXT,
                dialogue_script TEXT,
                audio_segments TEXT,
                cover_prompt TEXT,
                cover_image_path TEXT,
                final_audio_path TEXT,
                status TEXT NOT NULL DEFAULT 'pending',
                error_msg TEXT,
                image_gen_error TEXT,
                tts_error TEXT,
                dialogue_error TEXT,
                fetch_error TEXT,
                search_error TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        # 升级在工作流专用列出现之前创建的数据库。
        existing = {row[1] for row in connection.execute("PRAGMA table_info(podcast_tasks)")}
        for name, definition in {
            "title": "TEXT NOT NULL DEFAULT ''",
            "audio_segments": "TEXT",
            "dialogue_error": "TEXT",
            "fetch_error": "TEXT",
            "search_error": "TEXT",
            "voice_host": "TEXT",
            "voice_guest": "TEXT",
            "updated_at": "TEXT",
        }.items():
            if name not in existing:
                connection.execute(f"ALTER TABLE podcast_tasks ADD COLUMN {name} {definition}")
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_podcast_tasks_created_at ON podcast_tasks(created_at)"
        )


def _serialize_field(name: str, value: Any) -> Any:
    if name in _JSON_COLUMNS and value is not None and not isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    return value


def _decode_task(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    task = dict(row)
    for name in _JSON_COLUMNS:
        value = task.get(name)
        if isinstance(value, str):
            try:
                task[name] = json.loads(value)
            except json.JSONDecodeError:
                task[name] = []
    return task


def create_task(
    task_id: str,
    url: str,
    enable_extend_discussion: bool,
    created_at: str | datetime,
    db_path: str | Path,
    voice_host: str = "",
    voice_guest: str = "",
    title: str = "",
) -> None:
    """插入一个待处理任务，所有时间均以 UTC ISO 格式存储。"""
    now = _normalize_time(created_at)
    with _connection(db_path) as connection:
        connection.execute(
            """
            INSERT INTO podcast_tasks
                (task_id, url, title, enable_extend_discussion, voice_host, voice_guest,
                 status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?)
            """,
            (
                task_id,
                url,
                title or derive_title(url),
                int(enable_extend_discussion),
                voice_host,
                voice_guest,
                now,
                _utc_now(),
            ),
        )


def update_task(task_id: str, db_path: str | Path, **fields: Any) -> bool:
    """更新允许的任务字段，并返回任务是否存在。"""
    if not fields:
        return get_task(task_id, db_path) is not None
    allowed = set(_TASK_COLUMNS) - {"task_id"}
    invalid = set(fields) - allowed
    if invalid:
        raise ValueError(f"Unsupported task fields: {', '.join(sorted(invalid))}")
    assignments: list[str] = []
    values: list[Any] = []
    for name, value in fields.items():
        assignments.append(f"{name} = ?")
        values.append(_normalize_time(value) if name == "created_at" else _serialize_field(name, value))
    assignments.append("updated_at = ?")
    values.append(_utc_now())
    values.append(task_id)
    with _connection(db_path) as connection:
        cursor = connection.execute(
            f"UPDATE podcast_tasks SET {', '.join(assignments)} WHERE task_id = ?",
            values,
        )
        return cursor.rowcount > 0


def get_task(task_id: str, db_path: str | Path) -> dict[str, Any] | None:
    """获取任务并解码其 JSON 列；不存在时返回 ``None``。"""
    with _connection(db_path) as connection:
        row = connection.execute("SELECT * FROM podcast_tasks WHERE task_id = ?", (task_id,)).fetchone()
        return _decode_task(row)


def list_tasks(db_path: str | Path, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
    """按时间从新到旧列出任务，并提供稳定的分页。"""
    with _connection(db_path) as connection:
        rows = connection.execute(
            "SELECT * FROM podcast_tasks ORDER BY created_at DESC, task_id DESC LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
        return [task for row in rows if (task := _decode_task(row)) is not None]


def backfill_titles(db_path: str | Path) -> int:
    """给历史任务补标题：优先取正文首行，取不到再用网址推导。

    由服务启动时调用一次；已有标题的任务不会被覆盖。
    """
    with _connection(db_path) as connection:
        rows = connection.execute(
            "SELECT task_id, url, raw_article FROM podcast_tasks "
            "WHERE title IS NULL OR TRIM(title) = ''"
        ).fetchall()
        updates = [
            (
                derive_title(row["url"] or "", row["raw_article"] or ""),
                _utc_now(),
                row["task_id"],
            )
            for row in rows
        ]
        if updates:
            connection.executemany(
                "UPDATE podcast_tasks SET title = ?, updated_at = ? WHERE task_id = ?",
                updates,
            )
    return len(updates)


def _clean_output_files(output_dir: str | Path, cutoff: datetime) -> int:
    """删除三个输出子目录下直接存放的过期普通文件。

    目录符号链接与文件符号链接均不会被跟随或删除。
    """
    count = 0
    root = Path(output_dir).resolve()
    for name in ("audio", "segments", "cover"):
        directory = root / name
        if directory.is_symlink() or not directory.is_dir():
            continue
        try:
            entries = list(os.scandir(directory))
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
                    continue
                if entry.stat(follow_symlinks=False).st_mtime >= cutoff.timestamp():
                    continue
                os.remove(entry.path)
                count += 1
            except OSError:
                continue
    return count


def _clean_task_outputs(output_dir: str | Path, task_ids: list[str]) -> int:
    """删除属于过期任务的文件，即使其修改时间较新。"""
    count = 0
    root = Path(output_dir).resolve()
    for name in ("audio", "segments", "cover"):
        directory = root / name
        if directory.is_symlink() or not directory.is_dir():
            continue
        for task_id in task_ids:
            safe_id = re.sub(r"[^A-Za-z0-9_.-]", "_", task_id).strip(".")
            if not safe_id:
                continue
            candidates = [directory / f"{safe_id}.mp3", directory / f"{safe_id}.png"]
            if name == "segments":
                candidates = [path for path in directory.iterdir() if path.name.startswith(f"{safe_id}_")]
            for path in candidates:
                try:
                    if path.is_symlink() or not path.is_file():
                        continue
                    path.unlink()
                    count += 1
                except OSError:
                    continue
    return count


_TASK_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _delete_checkpoints(task_ids: list[str], checkpoint_db_path: str | Path) -> int:
    """删除这些任务在 LangGraph 检查点库里的记录。"""
    if not task_ids:
        return 0
    path = Path(checkpoint_db_path)
    if not path.exists():
        return 0
    count = 0
    with _connection(path) as connection:
        tables = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        # writes 表引用了 checkpoints，需先删除；共享的 blob 表有意保留，
        # 因为相同的检查点 ID 可能被多个任务共用。
        for table in ("writes", "checkpoints"):
            if table not in tables:
                continue
            try:
                result = connection.executemany(
                    f"DELETE FROM {table} WHERE thread_id = ?",
                    [(task_id,) for task_id in task_ids],
                )
                if result.rowcount > 0:
                    count += result.rowcount
            except sqlite3.OperationalError:
                continue
    return count


def delete_task_record(
    task_id: str,
    db_path: str | Path,
    checkpoint_db_path: str | Path = "",
    output_dir: str | Path = "",
) -> dict[str, int] | None:
    """手动删除一期播客；任务不存在时返回 None。

    同时清理它的音频、封面、分段音频与检查点，避免留下孤立文件。
    """
    if not _TASK_ID_PATTERN.fullmatch(task_id):
        return None
    with _connection(db_path) as connection:
        cursor = connection.execute("DELETE FROM podcast_tasks WHERE task_id = ?", (task_id,))
        if cursor.rowcount == 0:
            return None
    return {
        "tasks": 1,
        "checkpoints": _delete_checkpoints([task_id], checkpoint_db_path) if checkpoint_db_path else 0,
        "output_files": _clean_task_outputs(output_dir, [task_id]) if output_dir else 0,
    }


def cleanup_expired(
    retention_days: int = 7,
    db_path: str | Path = "./data/podcast_store.sqlite",
    checkpoint_db_path: str | Path = "./data/checkpoint.sqlite",
    output_dir: str | Path = "./output",
) -> dict[str, int]:
    """删除过期任务、对应的 LangGraph 检查点以及旧的输出文件。

    在 ``business_records``、``checkpoints`` 和 ``output_files`` 中返回各项数量。
    """
    if retention_days < 0:
        raise ValueError("retention_days must be non-negative")
    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    expired_ids: list[str] = []
    business_count = 0
    with _connection(db_path) as connection:
        rows = connection.execute("SELECT task_id, created_at FROM podcast_tasks").fetchall()
        expired_ids = [
            row["task_id"] for row in rows
            if (created := _parse_time(row["created_at"])) is not None and created < cutoff
        ]
        connection.executemany("DELETE FROM podcast_tasks WHERE task_id = ?", [(task_id,) for task_id in expired_ids])
        business_count = len(expired_ids)

    checkpoint_count = _delete_checkpoints(expired_ids, checkpoint_db_path)

    task_files = _clean_task_outputs(output_dir, expired_ids)
    old_files = _clean_output_files(output_dir, cutoff)
    return {
        "business_records": business_count,
        "tasks": business_count,
        "checkpoints": checkpoint_count,
        "output_files": task_files + old_files,
    }
