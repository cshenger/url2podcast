"""从文章正文推导播客标题。

正文提取结果的第一行通常是文章标题，因此不需要额外调用 LLM，
也不会因为模型改写而丢失原标题。
"""

from __future__ import annotations

import re
from urllib.parse import unquote, urlsplit

MAX_TITLE_CHARS = 60


def _clean(value: str) -> str:
    value = re.sub(r"\s+", " ", value).strip()
    value = re.sub(r"^#+\s*", "", value)
    value = re.sub(r"^!\[[^\]]*\]\([^)]*\)\s*", "", value)
    return value.strip(" \t-—·|")


def _truncate(value: str) -> str:
    if len(value) <= MAX_TITLE_CHARS:
        return value
    return value[: MAX_TITLE_CHARS - 1].rstrip() + "…"


def _from_url(url: str) -> str:
    try:
        parts = urlsplit(url or "")
    except ValueError:
        return "未命名播客"
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        return "未命名播客"
    host = parts.netloc or parts.hostname or ""
    segments = [unquote(segment) for segment in parts.path.split("/") if segment]
    if segments:
        tail = _clean(segments[-1])
        if tail:
            return _truncate(f"{host} · {tail}")
    return host or "未命名播客"


def derive_file_title(filename: str) -> str:
    """用上传文件名作为标题，去掉路径与扩展名。"""
    name = re.split(r"[\\/]", (filename or "").strip())[-1]
    stem = re.sub(r"\.[^.]+$", "", name)
    cleaned = _clean(stem)
    return _truncate(cleaned) if cleaned else "本地文稿"


def derive_title(url: str, raw_article: str = "") -> str:
    """优先取正文首行作为标题，取不到时用域名和路径兜底。"""
    if isinstance(raw_article, str):
        for line in raw_article.splitlines():
            candidate = _clean(line)
            if len(candidate) >= 4:
                return _truncate(candidate)
    return _from_url(url)
