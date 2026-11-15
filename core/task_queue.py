"""任务队列与历史记录（阶段 1 提供持久化底座，处理调度在阶段 3 实现）。

记录保存在 <LOCALAPPDATA>/FrameFlowAI/tasks.json；异常绝不影响主程序。
"""
from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from utils.file_utils import user_data_dir
from utils.logger import get_logger

log = get_logger("frameflow.tasks")


@dataclass
class TaskRecord:
    task_id: str
    name: str
    status: str = "pending"          # pending/running/paused/done/cancelled/failed
    created_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    finished_at: str = ""
    output_file: str = ""
    message: str = ""

    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "name": self.name,
            "status": self.status,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
            "output_file": self.output_file,
            "message": self.message,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "TaskRecord":
        return cls(
            task_id=str(data.get("task_id", "")),
            name=str(data.get("name", "")),
            status=str(data.get("status", "pending")),
            created_at=str(data.get("created_at", "")),
            finished_at=str(data.get("finished_at", "")),
            output_file=str(data.get("output_file", "")),
            message=str(data.get("message", "")),
        )


class TaskHistoryStore:
    """任务记录的读写（文件级，带简单锁）。"""

    def __init__(self, store_path: str | None = None) -> None:
        self._path = (
            store_path if store_path else str(user_data_dir() / "tasks.json")
        )
        self._lock = threading.Lock()

    def _load(self) -> list[dict]:
        try:
            with open(self._path, encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, list) else []
        except FileNotFoundError:
            return []
        except (OSError, json.JSONDecodeError) as exc:
            log.warning("任务记录读取失败（%s）：%s", self._path, exc)
            return []

    def _save(self, records: list[dict]) -> None:
        try:
            Path(self._path).parent.mkdir(parents=True, exist_ok=True)
            with open(self._path, "w", encoding="utf-8") as f:
                json.dump(records, f, ensure_ascii=False, indent=2)
        except OSError as exc:
            log.error("任务记录保存失败：%s", exc)

    def add(self, record: TaskRecord) -> None:
        with self._lock:
            records = self._load()
            records.append(record.to_dict())
            self._save(records)

    def update(self, task_id: str, **changes) -> None:
        with self._lock:
            records = self._load()
            for item in records:
                if item.get("task_id") == task_id:
                    item.update({k: v for k, v in changes.items() if v is not None})
            self._save(records)

    def list_all(self) -> list[TaskRecord]:
        with self._lock:
            return [TaskRecord.from_dict(item) for item in self._load()]

    def clear(self) -> None:
        with self._lock:
            self._save([])
