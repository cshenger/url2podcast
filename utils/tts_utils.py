"""并发 Edge TTS 合成，返回有序且支持部分成功的结果。"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Any

import edge_tts


def _safe_task_id(task_id: str) -> str:
    """确保生成的文件名不会跳出 segments 目录。"""
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", task_id).strip(".")
    if not safe:
        raise ValueError("task_id must contain filename-safe characters")
    return safe


def _dialogue_text(item: dict[str, Any]) -> str:
    """读取对话脚本中常见的文本键，避免遗漏内容。"""
    for key in ("text", "content", "dialogue"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    raise ValueError("Dialogue segment has no non-empty text/content/dialogue field")


async def synthesize_segments(
    dialogue_script: list[dict[str, Any]],
    task_id: str,
    output_dir: str | Path,
    voice_host: str,
    voice_guest: str,
    max_concurrency: int = 3,
) -> tuple[list[str], list[str]]:
    """并发合成对话台词，并按输入顺序返回文件路径。

    返回的警告列表中，每个失败的原始索引对应一条消息。成功生成的文件会被保留，
    失败留下的空文件会被删除。若所有台词均失败，则在全部尝试结束后抛出 ``RuntimeError``。
    """
    if voice_host == voice_guest:
        raise ValueError("Host and guest voices must be different")
    if max_concurrency < 1:
        raise ValueError("max_concurrency must be at least 1")
    if not dialogue_script:
        raise ValueError("dialogue_script must not be empty")

    directory = Path(output_dir) / "segments"
    directory.mkdir(parents=True, exist_ok=True)
    safe_id = _safe_task_id(task_id)
    semaphore = asyncio.Semaphore(max_concurrency)

    async def synthesize(index: int, item: dict[str, Any]) -> tuple[int, str | None, str | None]:
        path = directory / f"{safe_id}_{index:04d}.mp3"
        try:
            text = _dialogue_text(item)
            speaker = str(item.get("speaker", item.get("role", ""))).strip().lower()
            if speaker in {"host", "主持人"}:
                voice = voice_host
            elif speaker in {"guest", "嘉宾"}:
                voice = voice_guest
            else:
                raise ValueError("Dialogue speaker must identify host or guest")
            async with semaphore:
                await edge_tts.Communicate(text, voice).save(str(path))
            if not path.exists() or path.stat().st_size == 0:
                raise RuntimeError("Edge TTS produced an empty audio file")
            return index, str(path.resolve()), None
        except Exception as exc:  # 单条失败不应取消其他台词的合成。
            try:
                if path.exists() and path.stat().st_size == 0:
                    path.unlink()
            except OSError:
                pass
            return index, None, f"Segment {index}: {exc}"

    results = await asyncio.gather(*(synthesize(index, item) for index, item in enumerate(dialogue_script)))
    paths = [path for _, path, _ in sorted(results) if path is not None]
    warnings = [warning for _, _, warning in sorted(results) if warning is not None]
    if not paths:
        details = "; ".join(warnings)
        raise RuntimeError(f"All TTS segments failed: {details}")
    return paths, warnings
