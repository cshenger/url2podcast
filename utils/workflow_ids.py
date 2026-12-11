"""用于 API 提交与图初始化的共享任务标识符。"""

from datetime import datetime, timezone
from uuid import uuid4


def new_task_metadata() -> tuple[str, str]:
    return uuid4().hex, datetime.now(timezone.utc).isoformat()
