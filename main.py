"""URL 转播客 Agent 的命令行入口与 HTTP API。"""

from __future__ import annotations

import argparse
import asyncio
import logging
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Path as ApiPath, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, HttpUrl

from graph.workflow import run_podcast
from utils.config import Settings, load_settings
from utils.db_utils import (
    TASK_COLUMNS,
    backfill_titles,
    cleanup_expired,
    delete_task_record,
    get_task,
    init_db,
    list_tasks,
)
from utils.file_extract import (
    FileExtractionError,
    MAX_UPLOAD_BYTES,
    extract_uploaded_file,
)
from utils.titles import derive_title
from utils.ffmpeg_utils import probe_ffmpeg

logger = logging.getLogger("url2podcast")


_VOICE_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,99}$")


class CreateTaskRequest(BaseModel):
    url: HttpUrl
    enable_extend_discussion: bool = False
    voice_host: str = ""
    voice_guest: str = ""


class CreateTaskResponse(BaseModel):
    task_id: str
    status: str
    title: str = ""


def _require_llm_key(settings: Settings) -> None:
    if not settings.llm_api_key:
        raise HTTPException(status_code=503, detail="服务端尚未配置 LLM_API_KEY")


def _resolve_voices(voice_host: str, voice_guest: str, settings: Settings) -> tuple[str, str]:
    for name, voice in (("voice_host", voice_host), ("voice_guest", voice_guest)):
        if voice and not _VOICE_PATTERN.fullmatch(voice):
            raise HTTPException(status_code=400, detail=f"{name} 音色名称不合法")
    host = voice_host or settings.voice_host
    guest = voice_guest or settings.voice_guest
    if host == guest:
        raise HTTPException(status_code=400, detail="主持人与嘉宾不能使用同一个音色")
    return host, guest


def task_result(row: dict[str, Any] | None) -> dict[str, Any]:
    if row is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return {
        "task_id": row["task_id"],
        "status": row["status"],
        "url": row["url"],
        "title": row.get("title") or derive_title(row["url"], row.get("raw_article") or ""),
        "enable_extend_discussion": bool(row["enable_extend_discussion"]),
        "voice_host": row.get("voice_host") or "",
        "voice_guest": row.get("voice_guest") or "",
        "dialogue_script": row.get("dialogue_script") or [],
        "cover_prompt": row.get("cover_prompt") or "",
        "cover_image_path": row.get("cover_image_path") or "",
        "final_audio_path": row.get("final_audio_path") or "",
        "search_records": row.get("search_records") or [],
        "error_msg": row.get("error_msg") or "",
        "image_gen_error": row.get("image_gen_error") or "",
        "tts_error": row.get("tts_error") or "",
        "created_at": row["created_at"],
    }


def task_summary(row: dict[str, Any]) -> dict[str, Any]:
    """历史列表只需要简要字段，避免返回整段文稿。"""
    return {
        "task_id": row["task_id"],
        "status": row["status"],
        "url": row["url"],
        "title": row.get("title") or derive_title(row["url"], row.get("raw_article") or ""),
        "created_at": row["created_at"],
    }


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        settings = load_settings()
        init_db(settings.db_path)
        # 旧数据库没有标题列，启动时给历史任务补上，避免列表只显示网址。
        backfill_titles(settings.db_path)
        version = probe_ffmpeg(settings.ffmpeg_bin_path)
        cleanup_expired(
            retention_days=settings.retention_days,
            db_path=settings.db_path,
            checkpoint_db_path=settings.checkpoint_db_path,
            output_dir=settings.output_dir,
        )
        app.state.settings = settings
        logger.info("FFmpeg 已就绪：%s", version)
        yield

    app = FastAPI(title="URL 转播客 Agent", version="1.2.0", lifespan=lifespan)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/tasks", response_model=CreateTaskResponse, status_code=202)
    def submit_task(
        body: CreateTaskRequest, background_tasks: BackgroundTasks
    ) -> CreateTaskResponse:
        from utils.db_utils import create_task
        from utils.workflow_ids import new_task_metadata

        settings = app.state.settings
        url = str(body.url)
        _require_llm_key(settings)
        voice_host, voice_guest = _resolve_voices(body.voice_host, body.voice_guest, settings)
        task_id, created_at = new_task_metadata()
        create_task(
            task_id,
            url,
            body.enable_extend_discussion,
            created_at,
            settings.db_path,
            voice_host,
            voice_guest,
        )
        background_tasks.add_task(
            _run_task,
            task_id,
            url,
            body.enable_extend_discussion,
            voice_host,
            voice_guest,
            settings.db_path,
            created_at,
        )
        return CreateTaskResponse(task_id=task_id, status="pending")

    @app.post("/tasks/upload", response_model=CreateTaskResponse, status_code=202)
    async def upload_task(
        background_tasks: BackgroundTasks,
        file: Annotated[UploadFile, File(...)],
        enable_extend_discussion: Annotated[bool, Form()] = False,
        voice_host: Annotated[str, Form()] = "",
        voice_guest: Annotated[str, Form()] = "",
    ) -> CreateTaskResponse:
        from utils.db_utils import create_task
        from utils.workflow_ids import new_task_metadata

        settings = app.state.settings
        _require_llm_key(settings)
        resolved_host, resolved_guest = _resolve_voices(voice_host, voice_guest, settings)

        try:
            content = await file.read(MAX_UPLOAD_BYTES + 1)
        finally:
            await file.close()
        if len(content) > MAX_UPLOAD_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"文件超过 {MAX_UPLOAD_BYTES // 1024 // 1024} MB 限制",
            )
        try:
            article, title = await extract_uploaded_file(file.filename or "", content)
        except FileExtractionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        task_id, created_at = new_task_metadata()
        create_task(
            task_id,
            "",
            bool(enable_extend_discussion),
            created_at,
            settings.db_path,
            resolved_host,
            resolved_guest,
            title=title,
        )
        background_tasks.add_task(
            _run_task,
            task_id,
            "",
            bool(enable_extend_discussion),
            resolved_host,
            resolved_guest,
            settings.db_path,
            created_at,
            raw_article=article,
            title=title,
        )
        return CreateTaskResponse(task_id=task_id, status="pending", title=title)

    @app.get("/tasks")
    def list_task_history(
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
    ) -> list[dict[str, Any]]:
        settings = app.state.settings
        rows = list_tasks(settings.db_path, limit=limit)
        return [task_summary(row) for row in rows]

    @app.get("/tasks/{task_id}")
    def get_task_result(task_id: Annotated[str, ApiPath(min_length=1, max_length=64)]):
        settings = app.state.settings
        return task_result(get_task(task_id, settings.db_path))

    @app.delete("/tasks/{task_id}")
    def remove_task(task_id: Annotated[str, ApiPath(min_length=1, max_length=64)]):
        settings = app.state.settings
        counts = delete_task_record(
            task_id,
            settings.db_path,
            settings.checkpoint_db_path,
            settings.output_dir,
        )
        if counts is None:
            raise HTTPException(status_code=404, detail="任务不存在")
        return {"task_id": task_id, "deleted": True, **counts}

    def media_file(kind: str, task_id: str):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", task_id):
            raise HTTPException(status_code=404, detail="文件不存在")
        suffix = {"audio": ".mp3", "cover": ".png"}[kind]
        path = Path(app.state.settings.output_dir) / kind / f"{task_id}{suffix}"
        if not path.is_file():
            raise HTTPException(status_code=404, detail="文件不存在或尚未生成")
        media_type = "audio/mpeg" if kind == "audio" else "image/png"
        return FileResponse(path, media_type=media_type, filename=path.name)

    @app.get("/media/audio/{task_id}")
    def get_audio(task_id: str):
        return media_file("audio", task_id)

    @app.get("/media/cover/{task_id}")
    def get_cover(task_id: str):
        return media_file("cover", task_id)

    return app


async def _run_task(
    task_id: str,
    url: str,
    enable_extend_discussion: bool,
    voice_host: str,
    voice_guest: str,
    db_path: Path,
    created_at: str,
    raw_article: str = "",
    title: str = "",
) -> None:
    from utils.db_utils import update_task

    try:
        result = await run_podcast(
            url,
            enable_extend_discussion,
            task_id=task_id,
            created_at=created_at,
            voice_host=voice_host,
            voice_guest=voice_guest,
            raw_article=raw_article or None,
            title=title or None,
        )
        fields = {
            key: value
            for key, value in result.items()
            if key in TASK_COLUMNS and key not in {"task_id", "updated_at"}
        }
        update_task(task_id, db_path, **fields)
    except Exception:
        logger.exception("任务执行失败：%s", task_id)
        update_task(
            task_id,
            db_path,
            status="failed",
            error_msg="任务执行失败，请检查服务端日志",
        )


app = create_app()


def cli() -> None:
    parser = argparse.ArgumentParser(description="URL 转双人播客 Agent")
    subparsers = parser.add_subparsers(dest="command")
    serve = subparsers.add_parser("serve", help="启动 HTTP API（默认）")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    run = subparsers.add_parser("run", help="立即生成一条播客")
    run.add_argument("url")
    run.add_argument("--extend", action="store_true", help="允许联网搜索扩展资料")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if args.command == "run":
        settings = load_settings()
        init_db(settings.db_path)
        probe_ffmpeg(settings.ffmpeg_bin_path)
        cleanup_expired(
            settings.retention_days,
            settings.db_path,
            settings.checkpoint_db_path,
            settings.output_dir,
        )
        try:
            result = asyncio.run(run_podcast(args.url, args.extend))
        except Exception as exc:
            raise SystemExit(f"播客生成失败：{exc}") from exc
        import json

        print(json.dumps(task_result(result), ensure_ascii=False, indent=2))
        return

    import uvicorn

    uvicorn.run("main:app", host=args.host, port=args.port, reload=False)


if __name__ == "__main__":
    cli()
