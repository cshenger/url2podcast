"""兼容 OpenAI 接口的图片生成与经过校验的 PNG 封面存储。"""

from __future__ import annotations

import base64
import binascii
import io
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import httpx
from PIL import Image, ImageOps, UnidentifiedImageError


MAX_JSON_BYTES = 15 * 1024 * 1024
MAX_IMAGE_BYTES = 25 * 1024 * 1024
MAX_COVER_EDGE = 512


def _images_endpoint(base_url: str) -> str:
    raw = base_url.strip().rstrip("/")
    parts = urlsplit(raw)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise ValueError("Image generation base URL must use http or https")
    path = parts.path.rstrip("/")
    if not path.endswith("/images/generations"):
        path = f"{path}/images/generations"
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def _decode_image(data: bytes) -> Image.Image:
    """解码并重新编码为 PNG，拒绝损坏或解压炸弹图片。"""
    try:
        with Image.open(io.BytesIO(data)) as source:
            source.verify()
        with Image.open(io.BytesIO(data)) as source:
            source.load()
            image = source.convert("RGB")
            image.load()
            return image
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise RuntimeError("Image API returned an invalid or unsafe image") from exc


async def _read_limited(response: httpx.Response, limit: int) -> bytes:
    body = bytearray()
    async for chunk in response.aiter_bytes(chunk_size=65536):
        body.extend(chunk)
        if len(body) > limit:
            raise RuntimeError("Image response exceeds the size limit")
    return bytes(body)


async def generate_cover_image(
    prompt: str,
    task_id: str,
    output_dir: str | Path,
    base_url: str,
    api_key: str,
    model_name: str,
    size: str = "1024x1024",
    api_style: str = "openai",
) -> str:
    """生成、校验并以原子方式保存 ``cover/{task_id}.png``。

    支持 OpenAI 兼容格式与 SiliconFlow 图片接口，兼容 URL 与 base64 两种
    图片响应。大于 512px 的图片会中心裁切并缩放为 512×512 后保存。
    网络/API 失败及无效图片数据会抛出 ``RuntimeError``。
    """
    if not api_key:
        raise ValueError("Image generation API key is required")
    if not model_name:
        raise ValueError("Image generation model name is required")
    if api_style not in {"openai", "siliconflow"}:
        raise ValueError("api_style must be openai or siliconflow")
    safe_id = re.sub(r"[^A-Za-z0-9_.-]", "_", task_id).strip(".")
    if not safe_id:
        raise ValueError("task_id must contain filename-safe characters")
    endpoint = _images_endpoint(base_url)
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    if api_style == "siliconflow":
        payload = {
            "model": model_name,
            "prompt": prompt,
            "image_size": size,
            "num_inference_steps": 20,
        }
    else:
        payload = {
            "model": model_name,
            "prompt": prompt,
            "n": 1,
            "size": size,
            "response_format": "b64_json",
        }
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=15.0)) as client:
            async with client.stream(
                "POST", endpoint, json=payload, headers=headers
            ) as response:
                if response.status_code >= 400:
                    raise RuntimeError(f"Image API returned HTTP {response.status_code}")
                body = await _read_limited(response, MAX_JSON_BYTES)
    except httpx.TimeoutException as exc:
        raise RuntimeError("Image API request timed out") from exc
    except httpx.HTTPError as exc:
        raise RuntimeError(f"Image API request failed: {type(exc).__name__}") from exc

    try:
        import json

        data = json.loads(body)
        if api_style == "siliconflow":
            image_data = data["images"][0]
            image_url = image_data.get("url")
            encoded = image_data.get("b64_json")
        else:
            image_data = data["data"][0]
            image_url = image_data.get("url")
            encoded = image_data.get("b64_json")
    except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
        raise RuntimeError("Image API returned an invalid response") from exc

    try:
        if image_url:
            async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=15.0)) as client:
                async with client.stream("GET", image_url) as response:
                    response.raise_for_status()
                    raw = await _read_limited(response, MAX_IMAGE_BYTES)
        elif encoded:
            raw = base64.b64decode(encoded, validate=True)
            if len(raw) > MAX_IMAGE_BYTES:
                raise RuntimeError("Image response exceeds the size limit")
        else:
            raise RuntimeError("Image API response contains neither url nor b64_json")
    except (httpx.HTTPError, binascii.Error, ValueError) as exc:
        raise RuntimeError("Failed to download generated image") from exc

    image = _decode_image(raw)
    if max(image.size) > MAX_COVER_EDGE:
        image = ImageOps.fit(
            image, (MAX_COVER_EDGE, MAX_COVER_EDGE), method=Image.Resampling.LANCZOS
        )
    directory = Path(output_dir) / "cover"
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"{safe_id}.png"
    temporary: str | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=directory, suffix=".png", delete=False) as handle:
            temporary = handle.name
        image.save(temporary, format="PNG")
        os.replace(temporary, target)
        temporary = None
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass
    return str(target.resolve())
