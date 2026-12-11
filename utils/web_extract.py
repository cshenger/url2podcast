"""带网络响应大小限制的异步文章提取（正文文本 + 正文图片）。"""

from __future__ import annotations

import asyncio
import base64
import io
import ipaddress
import re
import socket
from urllib.parse import urlsplit

import httpx
import trafilatura
from PIL import Image, UnidentifiedImageError


MAX_RESPONSE_BYTES = 8 * 1024 * 1024
MAX_IMAGE_BYTES = 4 * 1024 * 1024
MAX_IMAGE_EDGE = 1024
MAX_ARTICLE_IMAGES = 6
_IMAGE_LINE = re.compile(r"^\s*!\[[^\]]*\]\((https?://[^\s)]+)\)\s*$")


async def _validate_public_host(hostname: str) -> None:
    """拒绝本地名称以及解析到非公网地址的主机。"""
    host = hostname.rstrip(".").lower()
    if not host or host == "localhost" or host.endswith((".localhost", ".local")):
        raise ValueError("Article URL host is not allowed")
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        if not literal.is_global:
            raise ValueError("Article URL must resolve to a public IP address")
        return
    if "." not in host:
        raise ValueError("Single-label article hosts are not allowed")
    try:
        resolved = await asyncio.to_thread(socket.getaddrinfo, host, None, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise RuntimeError(f"Unable to resolve article host: {host}") from exc
    addresses = {entry[4][0] for entry in resolved if entry[4]}
    if not addresses:
        raise RuntimeError(f"Unable to resolve article host: {host}")
    for address in addresses:
        try:
            public = ipaddress.ip_address(address).is_global
        except ValueError as exc:
            raise ValueError("Article host resolved to an invalid IP address") from exc
        if not public:
            raise ValueError("Article URL must resolve only to public IP addresses")


async def _fetch_html(url: str, timeout: float) -> str:
    """下载页面 HTML，跟随重定向并校验每个目标的公网主机。"""
    parts = urlsplit(url.strip())
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise ValueError("Article URL must use http or https")
    if not parts.hostname:
        raise ValueError("Article URL must include a hostname")
    await _validate_public_host(parts.hostname)
    headers = {"User-Agent": "Mozilla/5.0 (compatible; Url2Podcast/1.0)"}

    async def validate_response_host(response: httpx.Response) -> None:
        await _validate_public_host(response.url.host or "")

    try:
        async with httpx.AsyncClient(
            follow_redirects=True, timeout=timeout, headers=headers,
            event_hooks={"response": [validate_response_host]},
        ) as client:
            async with client.stream("GET", url) as response:
                response.raise_for_status()
                chunks: list[bytes] = []
                size = 0
                async for chunk in response.aiter_bytes(chunk_size=65536):
                    size += len(chunk)
                    if size > MAX_RESPONSE_BYTES:
                        raise RuntimeError("Article response exceeds the 8 MiB limit")
                    chunks.append(chunk)
    except (httpx.HTTPError, ValueError) as exc:
        raise RuntimeError(f"Failed to fetch article: {exc}") from exc
    return b"".join(chunks).decode(response.encoding or "utf-8", errors="replace")


async def _fetch_image_data_uri(url: str) -> str | None:
    """下载单张正文图片，压缩为长边不超过 1024px 的 JPEG data URI。"""
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return None
    async def validate_response_host(response: httpx.Response) -> None:
        await _validate_public_host(response.url.host or "")

    try:
        await _validate_public_host(parsed.hostname)
        async with httpx.AsyncClient(
            follow_redirects=True,
            timeout=20,
            headers={"User-Agent": "Mozilla/5.0 (compatible; Url2Podcast/1.0)"},
            event_hooks={"response": [validate_response_host]},
        ) as client:
            response = await client.get(url)
            response.raise_for_status()
            if len(response.content) > MAX_IMAGE_BYTES:
                return None
            with Image.open(io.BytesIO(response.content)) as source:
                if source.width < 120 or source.height < 120:
                    return None
                image = source.convert("RGB")
                image.thumbnail((MAX_IMAGE_EDGE, MAX_IMAGE_EDGE), Image.Resampling.LANCZOS)
                buffer = io.BytesIO()
                image.save(buffer, format="JPEG", quality=78, optimize=True)
        return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()
    except (httpx.HTTPError, ValueError, OSError, UnidentifiedImageError, RuntimeError):
        # 图片抓取失败不应让整篇文章的任务失败。
        return None


async def extract_article_media(
    url: str, timeout: float = 30, max_images: int = MAX_ARTICLE_IMAGES
) -> tuple[str, list[str]]:
    """返回正文纯文本与正文图片的 JPEG data URI 列表。

    图片来源限定为 trafilatura 在正文中识别出的图片链接；失败或非图片格式
    会被跳过。调用方应将 ``data URI`` 直接放入多模态消息的 ``image_url``。
    """
    html = await _fetch_html(url, timeout)
    extracted = trafilatura.extract(
        html,
        include_comments=False,
        include_tables=False,
        favor_precision=True,
        include_images=True,
    )
    if not extracted:
        raise RuntimeError("No readable article text found on the page")

    image_urls: list[str] = []
    lines: list[str] = []
    for line in extracted.splitlines():
        line = line.strip()
        if not line:
            continue
        match = _IMAGE_LINE.fullmatch(line)
        if match:
            image_url = match.group(1)
            if image_url not in image_urls:
                image_urls.append(image_url)
            continue
        lines.append(line)
    text = "\n".join(lines)
    if not text:
        raise RuntimeError("Extracted article text is empty")

    candidates = image_urls[:max_images]
    fetched = await asyncio.gather(*(_fetch_image_data_uri(item) for item in candidates))
    return text, [item for item in fetched if item]


async def extract_article(url: str, timeout: float = 30) -> str:
    """兼容旧调用：只返回正文纯文本。"""
    text, _ = await extract_article_media(url, timeout)
    return text
