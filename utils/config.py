"""基于环境变量的应用配置。"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _absolute_path(value: str | os.PathLike[str]) -> str:
    """相对于项目根目录（而非当前目录）解析路径。"""
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return str(path.resolve())


@dataclass(frozen=True, slots=True)
class Settings:
    """播客生成流程的运行时配置。"""

    llm_base_url: str
    llm_api_key: str
    llm_model_name: str
    llm_fallback_base_url: str = ""
    llm_fallback_api_key: str = ""
    llm_fallback_model_name: str = ""
    llm_timeout_seconds: float = 75.0
    llm_fallback_timeout_seconds: float = 90.0
    mcp_connection_type: str = "stdio"
    mcp_server_endpoint: str = ""
    tavily_api_key: str = ""
    image_gen_base_url: str = ""
    image_gen_api_key: str = ""
    image_gen_model_name: str = ""
    image_gen_api_style: str = "openai"
    image_gen_fallback_base_url: str = ""
    image_gen_fallback_api_key: str = ""
    image_gen_fallback_model_name: str = ""
    image_gen_fallback_api_style: str = "openai"
    voice_host: str = "zh-CN-XiaoxiaoNeural"
    voice_guest: str = "zh-CN-YunyangNeural"
    ffmpeg_bin_path: str = "ffmpeg"
    db_path: str = ""
    checkpoint_db_path: str = ""
    output_dir: str = ""
    retention_days: int = 7
    segment_silence_seconds: float = 0.3
    image_size: str = "1024x1024"

    def __post_init__(self) -> None:
        """将文件系统相关设置规范化为绝对路径。"""
        for name in ("db_path", "checkpoint_db_path", "output_dir"):
            value = getattr(self, name) or {
                "db_path": "./data/podcast_store.sqlite",
                "checkpoint_db_path": "./data/checkpoint.sqlite",
                "output_dir": "./output",
            }[name]
            object.__setattr__(self, name, _absolute_path(value))
        if self.retention_days < 0:
            raise ValueError("retention_days must be non-negative")
        if self.segment_silence_seconds < 0:
            raise ValueError("segment_silence_seconds must be non-negative")
        if self.llm_timeout_seconds <= 0 or self.llm_fallback_timeout_seconds <= 0:
            raise ValueError("LLM timeouts must be positive")
        supported_styles = {"openai", "siliconflow"}
        if self.image_gen_api_style not in supported_styles:
            raise ValueError("IMAGE_GEN_API_STYLE must be openai or siliconflow")
        if self.image_gen_fallback_api_style not in supported_styles:
            raise ValueError(
                "IMAGE_GEN_FALLBACK_API_STYLE must be openai or siliconflow"
            )

    @staticmethod
    def _chat_url(raw: str) -> str:
        if not raw.strip():
            raise ValueError("LLM base URL is required")
        parts = urlsplit(raw.strip())
        if parts.scheme not in {"http", "https"} or not parts.netloc:
            raise ValueError("LLM base URL must be an http(s) URL")
        path = parts.path.rstrip("/")
        if path.endswith("/chat/completions"):
            path = path[: -len("/chat/completions")]
        if not path:
            path = "/v1"
        return urlunsplit((parts.scheme, parts.netloc, f"{path}/chat/completions", "", ""))

    @property
    def llm_chat_url(self) -> str:
        """返回完整的 chat-completions URL，可接受基础 URL 或完整 URL。"""
        return self._chat_url(self.llm_base_url)

    @property
    def llm_fallback_chat_url(self) -> str:
        """返回备用聊天接口的完整 URL。"""
        return self._chat_url(self.llm_fallback_base_url)


def load_settings() -> Settings:
    """加载项目根目录下的 ``.env``，返回经过校验且路径为绝对路径的配置。"""
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    return Settings(
        llm_base_url=os.getenv("LLM_BASE_URL", ""),
        llm_api_key=os.getenv("LLM_API_KEY", ""),
        llm_model_name=os.getenv("LLM_MODEL_NAME", ""),
        llm_fallback_base_url=os.getenv("LLM_FALLBACK_BASE_URL", ""),
        llm_fallback_api_key=os.getenv("LLM_FALLBACK_API_KEY", ""),
        llm_fallback_model_name=os.getenv("LLM_FALLBACK_MODEL_NAME", ""),
        llm_timeout_seconds=float(os.getenv("LLM_TIMEOUT_SECONDS", "75")),
        llm_fallback_timeout_seconds=float(
            os.getenv("LLM_FALLBACK_TIMEOUT_SECONDS", "90")
        ),
        mcp_connection_type=os.getenv("MCP_CONNECTION_TYPE", "stdio"),
        mcp_server_endpoint=os.getenv("MCP_SERVER_ENDPOINT", ""),
        tavily_api_key=os.getenv("TAVILY_API_KEY", ""),
        image_gen_base_url=os.getenv("IMAGE_GEN_BASE_URL", ""),
        image_gen_api_key=os.getenv("IMAGE_GEN_API_KEY", ""),
        image_gen_model_name=os.getenv("IMAGE_GEN_MODEL_NAME", ""),
        image_gen_api_style=os.getenv("IMAGE_GEN_API_STYLE", "openai"),
        image_gen_fallback_base_url=os.getenv("IMAGE_GEN_FALLBACK_BASE_URL", ""),
        image_gen_fallback_api_key=os.getenv("IMAGE_GEN_FALLBACK_API_KEY", ""),
        image_gen_fallback_model_name=os.getenv(
            "IMAGE_GEN_FALLBACK_MODEL_NAME", ""
        ),
        image_gen_fallback_api_style=os.getenv(
            "IMAGE_GEN_FALLBACK_API_STYLE", "openai"
        ),
        voice_host=os.getenv("VOICE_HOST", "zh-CN-XiaoxiaoNeural"),
        voice_guest=os.getenv("VOICE_GUEST", "zh-CN-YunyangNeural"),
        ffmpeg_bin_path=os.getenv("FFMPEG_BIN_PATH", "ffmpeg"),
        db_path=os.getenv("DB_PATH", "./data/podcast_store.sqlite"),
        checkpoint_db_path=os.getenv("CHECKPOINT_DB_PATH", "./data/checkpoint.sqlite"),
        output_dir=os.getenv("OUTPUT_DIR", "./output"),
        retention_days=int(os.getenv("RETENTION_DAYS", "7")),
        segment_silence_seconds=float(os.getenv("SEGMENT_SILENCE_SECONDS", "0.3")),
        image_size=os.getenv("IMAGE_SIZE", "1024x1024"),
    )
