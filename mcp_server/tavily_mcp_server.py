"""以本地 FastMCP stdio 服务形式提供的 Tavily 网络搜索。

可通过 ``python -m mcp_server.tavily_mcp_server`` 启动。API 密钥从
TAVILY_API_KEY 读取（包括项目的 .env 文件），且不会被记录到日志。
"""

from __future__ import annotations

import inspect
import json
import os
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv
from fastmcp import FastMCP

TAVILY_SEARCH_URL = "https://api.tavily.com/search"
REQUEST_TIMEOUT_SECONDS = 30.0
MAX_RESPONSE_BYTES = 1024 * 1024
MAX_QUERY_LENGTH = 2000
MAX_CONTENT_LENGTH = 1000

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env", override=False)

mcp = FastMCP("tavily-web-search")


def _validate_search_args(query: str, max_results: int, search_depth: str) -> None:
    if not isinstance(query, str) or not query.strip():
        raise ValueError("query must be a non-empty string")
    if len(query) > MAX_QUERY_LENGTH:
        raise ValueError(f"query must not exceed {MAX_QUERY_LENGTH} characters")
    if isinstance(max_results, bool) or not isinstance(max_results, int):
        raise ValueError("max_results must be an integer")
    if not 1 <= max_results <= 20:
        raise ValueError("max_results must be between 1 and 20")
    if search_depth not in {"basic", "advanced"}:
        raise ValueError("search_depth must be 'basic' or 'advanced'")


@mcp.tool
async def web_search(
    query: str, max_results: int = 5, search_depth: str = "basic"
) -> list[dict[str, str]]:
    """使用 Tavily 搜索网络，并返回长度受限的标题/URL/内容记录。"""
    _validate_search_args(query, max_results, search_depth)
    api_key = os.getenv("TAVILY_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("TAVILY_API_KEY is not configured")

    payload = {
        "query": query.strip(),
        "max_results": max_results,
        "search_depth": search_depth,
    }
    timeout = httpx.Timeout(REQUEST_TIMEOUT_SECONDS, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        async with client.stream(
            "POST",
            TAVILY_SEARCH_URL,
            json=payload,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
        ) as response:
            response.raise_for_status()
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body.extend(chunk)
                if len(body) > MAX_RESPONSE_BYTES:
                    raise RuntimeError(
                        f"Tavily response exceeded {MAX_RESPONSE_BYTES} bytes"
                    )

    try:
        data: Any = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise RuntimeError("Tavily returned an invalid JSON response") from exc
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        raise RuntimeError("Tavily response did not contain a results list")

    results: list[dict[str, str]] = []
    for item in data["results"][:max_results]:
        if not isinstance(item, dict):
            continue
        results.append(
            {
                "title": str(item.get("title") or "")[:300],
                "url": str(item.get("url") or "")[:2048],
                "content": str(item.get("content") or "")[:MAX_CONTENT_LENGTH],
            }
        )
    return results


def main() -> None:
    """通过 stdio 运行 FastMCP 服务。"""
    # FastMCP 3 默认会向标准输出打印横幅，这会破坏 stdio
    # JSON-RPC 数据流。FastMCP 2 不接受该参数。
    run_kwargs = {"transport": "stdio"}
    if "show_banner" in inspect.signature(mcp.run).parameters:
        run_kwargs["show_banner"] = False
    mcp.run(**run_kwargs)


if __name__ == "__main__":
    main()
