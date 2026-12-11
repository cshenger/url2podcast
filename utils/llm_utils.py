"""兼容 OpenAI 接口的聊天补全精简异步客户端。"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

import httpx

from .config import Settings


MAX_RESPONSE_BYTES = 12 * 1024 * 1024


async def _request_chat(
    endpoint: str,
    api_key: str,
    model: str,
    messages: Sequence[dict[str, Any]],
    temperature: float,
    timeout_seconds: float,
) -> str:
    """调用单个 OpenAI 兼容聊天接口。"""
    if not api_key:
        raise ValueError("LLM API key is required")
    if not model:
        raise ValueError("LLM model name is required")

    payload = {
        "model": model,
        "messages": list(messages),
        "temperature": temperature,
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds, connect=15.0)
        ) as client:
            async with client.stream(
                "POST", endpoint, json=payload, headers=headers
            ) as response:
                if response.status_code >= 400:
                    raise RuntimeError(f"LLM API returned HTTP {response.status_code}")
                body = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=65536):
                    body.extend(chunk)
                    if len(body) > MAX_RESPONSE_BYTES:
                        raise RuntimeError("LLM response exceeds the size limit")
    except httpx.TimeoutException as exc:
        raise RuntimeError("LLM request timed out") from exc
    except httpx.HTTPError as exc:
        raise RuntimeError(f"LLM request failed: {type(exc).__name__}") from exc

    try:
        data: Any = json.loads(body)
        content = data["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise RuntimeError("LLM API returned an invalid chat-completion response") from exc
    if isinstance(content, list):
        content = "".join(
            part.get("text", "") for part in content if isinstance(part, dict)
        )
    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("LLM API returned empty assistant content")
    return content.strip()


async def chat_completion(
    settings: Settings,
    messages: Sequence[dict[str, Any]],
    temperature: float = 0.7,
    prefer_fallback: bool = False,
) -> str:
    """从聊天补全接口返回助手文本，并在主模型失败时自动切换备用模型。

    主模型超时、限流、服务异常或返回结构异常时，会尝试已配置的备用模型。
    ``prefer_fallback=True`` 用于内容校验失败后的重试，优先让备用模型重新生成。
    """
    primary_ready = all(
        (
            settings.llm_base_url,
            settings.llm_api_key,
            settings.llm_model_name,
        )
    )
    fallback_ready = all(
        (
            settings.llm_fallback_base_url,
            settings.llm_fallback_api_key,
            settings.llm_fallback_model_name,
        )
    )
    providers: list[tuple[str, str, str, str, float]] = []
    if primary_ready:
        providers.append(
            (
                "主模型",
                settings.llm_chat_url,
                settings.llm_api_key,
                settings.llm_model_name,
                settings.llm_timeout_seconds,
            )
        )
    if fallback_ready:
        providers.append(
            (
                "备用模型",
                settings.llm_fallback_chat_url,
                settings.llm_fallback_api_key,
                settings.llm_fallback_model_name,
                settings.llm_fallback_timeout_seconds,
            )
        )
    if prefer_fallback:
        providers.sort(key=lambda item: item[0] != "备用模型")
    if not providers:
        raise ValueError("At least one LLM provider must be configured")

    errors: list[str] = []
    for name, endpoint, api_key, model, timeout_seconds in providers:
        try:
            return await _request_chat(
                endpoint,
                api_key,
                model,
                messages,
                temperature,
                timeout_seconds,
            )
        except Exception as exc:
            errors.append(f"{name}: {exc}")
    raise RuntimeError("LLM providers failed: " + "; ".join(errors))
