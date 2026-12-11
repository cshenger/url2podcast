"""用户上传文稿的正文提取（PDF / Markdown / 纯文本）。"""

from __future__ import annotations

import asyncio
import io
import re
from pathlib import PurePosixPath
from urllib.parse import unquote

from pypdf import PdfReader

from utils.titles import derive_file_title

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_EXTRACTED_CHARS = 200_000
MAX_PDF_PAGES = 300
SUPPORTED_EXTENSIONS = {".pdf", ".md", ".markdown", ".txt"}


class FileExtractionError(ValueError):
    """上传文件无法读取为可用正文。"""


def safe_filename(filename: str) -> str:
    """只保留文件名，去掉路径与 NUL 字符。"""
    name = re.split(r"[\\/]", (filename or "").strip())[-1]
    name = unquote(name).strip().replace("\x00", "")
    if not name or name in {".", ".."}:
        raise FileExtractionError("文件名不合法")
    return name[:200]


def supported_extension(filename: str) -> str:
    suffix = PurePosixPath(safe_filename(filename)).suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise FileExtractionError("仅支持 PDF、Markdown（.md）和纯文本（.txt）文件")
    return suffix


def _decode_text(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _normalize(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def _limit(text: str) -> str:
    if len(text) <= MAX_EXTRACTED_CHARS:
        return text
    return text[:MAX_EXTRACTED_CHARS].rstrip() + "\n\n（正文过长，已截断）"


def _extract_pdf(data: bytes) -> str:
    try:
        reader = PdfReader(io.BytesIO(data))
    except Exception as exc:
        raise FileExtractionError(f"PDF 文件无法打开：{exc}") from exc

    if reader.is_encrypted:
        try:
            if not reader.decrypt(""):
                raise FileExtractionError("PDF 已加密，请先解除密码保护")
        except FileExtractionError:
            raise
        except Exception as exc:
            raise FileExtractionError(f"PDF 解密失败：{exc}") from exc

    pages = list(reader.pages)[:MAX_PDF_PAGES]
    chunks: list[str] = []
    for index, page in enumerate(pages, start=1):
        try:
            text = page.extract_text() or ""
        except Exception as exc:
            raise FileExtractionError(f"PDF 第 {index} 页提取失败：{exc}") from exc
        if text.strip():
            chunks.append(text.strip())
    if len(reader.pages) > MAX_PDF_PAGES:
        chunks.append(f"（PDF 超过 {MAX_PDF_PAGES} 页，仅提取前 {MAX_PDF_PAGES} 页）")

    result = "\n\n".join(chunks).strip()
    if not result:
        raise FileExtractionError("PDF 中没有可提取的文字，扫描件请先做 OCR")
    return result


async def extract_uploaded_file(filename: str, content: bytes) -> tuple[str, str]:
    """返回上传文件的正文与展示标题。"""
    suffix = supported_extension(filename)
    if not content:
        raise FileExtractionError("上传文件为空")
    if len(content) > MAX_UPLOAD_BYTES:
        raise FileExtractionError(
            f"文件超过 {MAX_UPLOAD_BYTES // 1024 // 1024} MB 限制"
        )

    if suffix == ".pdf":
        text = await asyncio.to_thread(_extract_pdf, content)
    else:
        text = _normalize(_decode_text(content))

    if not text:
        raise FileExtractionError("文件中没有可提取的正文")
    return _limit(text), derive_file_title(filename)
