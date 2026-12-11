"""基于官方 SDK 的轻量客户端，用于内置 Tavily MCP 搜索工具。"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.sse import sse_client

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env", override=False)

TOOL_NAME = "web_search"
SESSION_TIMEOUT_SECONDS = 45.0
MAX_QUERY_LENGTH = 2000


class MCPClientError(RuntimeError):
    """当 MCP 搜索无法连接或无法完成时抛出。"""


def _validate_search_args(
    query: str, max_results: int, search_depth: str, connection_type: str
) -> None:
    if not isinstance(query, str) or not query.strip():
        raise MCPClientError("query must be a non-empty string")
    if len(query) > MAX_QUERY_LENGTH:
        raise MCPClientError(f"query must not exceed {MAX_QUERY_LENGTH} characters")
    if isinstance(max_results, bool) or not isinstance(max_results, int):
        raise MCPClientError("max_results must be an integer")
    if not 1 <= max_results <= 20:
        raise MCPClientError("max_results must be between 1 and 20")
    if search_depth not in {"basic", "advanced"}:
        raise MCPClientError("search_depth must be 'basic' or 'advanced'")
    if connection_type not in {"stdio", "sse"}:
        raise MCPClientError("connection_type must be 'stdio' or 'sse'")


def _error_details(exc: BaseException) -> str:
    """展开 SDK 的任务组错误，使底层原因可见。"""
    if isinstance(exc, BaseExceptionGroup):
        return "; ".join(_error_details(item) for item in exc.exceptions)
    text = str(exc).strip()
    return text or type(exc).__name__


def _parse_search_result(result: Any) -> list[dict[str, Any]]:
    """读取 FastMCP 的结构化结果，并在必要时回退解析 JSON 文本结果。"""
    if getattr(result, "isError", False):
        details = " ".join(
            getattr(item, "text", "") for item in getattr(result, "content", [])
        ).strip()
        raise MCPClientError(f"MCP web_search failed: {details or 'unknown tool error'}")

    structured = getattr(result, "structuredContent", None)
    if structured is not None:
        payload: Any = structured
    else:
        texts = [
            getattr(item, "text", "")
            for item in getattr(result, "content", [])
            if getattr(item, "type", "text") == "text"
        ]
        if not texts:
            raise MCPClientError("MCP web_search returned no result content")
        try:
            payload = json.loads(texts[0])
        except json.JSONDecodeError as exc:
            raise MCPClientError("MCP web_search returned invalid JSON content") from exc

    if isinstance(payload, dict):
        payload = payload.get("results")
    if not isinstance(payload, list) or not all(
        isinstance(item, dict) for item in payload
    ):
        raise MCPClientError("MCP web_search did not return a list of result objects")
    return payload


async def _call_web_search(
    session: ClientSession,
    query: str,
    max_results: int,
    search_depth: str,
) -> list[dict[str, Any]]:
    result = await session.call_tool(
        TOOL_NAME,
        arguments={
            "query": query.strip(),
            "max_results": max_results,
            "search_depth": search_depth,
        },
    )
    return _parse_search_result(result)


class MCPClientWrapper:
    """按每次搜索调用连接本地 stdio 服务或远程 SSE 服务。"""

    def __init__(
        self,
        connection_type: str | None = None,
        server_endpoint: str | None = None,
    ) -> None:
        self.connection_type = connection_type
        self.server_endpoint = server_endpoint

    async def search_web(
        self,
        query: str,
        max_results: int = 5,
        search_depth: str = "basic",
        connection_type: str | None = None,
        server_endpoint: str | None = None,
    ) -> list[dict[str, Any]]:
        """通过 MCP ``web_search`` 工具返回 Tavily 结果字典。

        默认值来自 MCP_CONNECTION_TYPE / MCP_SERVER_ENDPOINT。stdio 模式
        会使用当前 Python 解释器启动本项目的服务；SSE 模式需要显式指定端点。
        连接错误和工具错误会抛出带有可操作信息的 MCPClientError。
        """
        selected_type = (
            connection_type
            or self.connection_type
            or os.getenv("MCP_CONNECTION_TYPE", "stdio")
        ).strip().lower()
        endpoint = (
            server_endpoint
            if server_endpoint is not None
            else self.server_endpoint
            if self.server_endpoint is not None
            else os.getenv("MCP_SERVER_ENDPOINT", "")
        ).strip()
        _validate_search_args(query, max_results, search_depth, selected_type)
        if selected_type == "sse" and not endpoint:
            raise MCPClientError("server_endpoint is required for an SSE connection")

        try:
            async with asyncio.timeout(SESSION_TIMEOUT_SECONDS):
                if selected_type == "stdio":
                    parameters = StdioServerParameters(
                        command=sys.executable,
                        args=["-m", "mcp_server.tavily_mcp_server"],
                        cwd=str(PROJECT_ROOT),
                        env=os.environ.copy(),
                    )
                    async with stdio_client(parameters) as (reader, writer):
                        async with ClientSession(reader, writer) as session:
                            await session.initialize()
                            return await _call_web_search(
                                session, query, max_results, search_depth
                            )

                async with sse_client(endpoint) as (reader, writer):
                    async with ClientSession(reader, writer) as session:
                        await session.initialize()
                        return await _call_web_search(
                            session, query, max_results, search_depth
                        )
        except MCPClientError:
            raise
        except TimeoutError as exc:
            raise MCPClientError(
                f"MCP search timed out after {SESSION_TIMEOUT_SECONDS} seconds"
            ) from exc
        except Exception as exc:
            raise MCPClientError(
                f"MCP {selected_type} search failed: {_error_details(exc)}"
            ) from exc


async def search_web(
    query: str,
    max_results: int = 5,
    search_depth: str = "basic",
    connection_type: str | None = None,
    server_endpoint: str | None = None,
) -> list[dict[str, Any]]:
    """封装 :meth:`MCPClientWrapper.search_web` 的便捷函数。"""
    client = MCPClientWrapper(connection_type, server_endpoint)
    return await client.search_web(query, max_results, search_depth)
