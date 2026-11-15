"""模型扫描器：读取内置注册表，对模型目录做真实磁盘核对与 SHA256 深度校验。

- 扫描（快速）：核对每个文件是否存在、大小是否与注册表一致。
- 深度校验（阶段 5）：逐文件 SHA256 与注册表比对，用于下载后/怀疑损坏时。
- 引擎可用性来自 engines.registry 的真实注册查询（阶段 3 起直通引擎在册；
  AI 引擎随阶段 5+ 注册，届时模型页状态自动翻转）。
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

from utils.logger import get_logger

log = get_logger("frameflow.models")


@dataclass
class ModelFileStatus:
    path: str
    expected_size: int
    actual_size: int | None
    exists: bool
    size_ok: bool

    @property
    def status_text(self) -> str:
        if not self.exists:
            return "缺失"
        if not self.size_ok:
            return f"大小不符（期望 {self.expected_size}，实际 {self.actual_size}）"
        return "正常"


@dataclass
class ModelStatus:
    id: str
    name: str
    display_type: str
    version: str
    engine: str
    license: str
    availability: str
    notes: str
    files: list[ModelFileStatus] = field(default_factory=list)

    @property
    def total_expected_size(self) -> int:
        return sum(f.expected_size for f in self.files)

    @property
    def files_ready(self) -> int:
        return sum(1 for f in self.files if f.exists and f.size_ok)

    @property
    def engine_available(self) -> bool:
        try:
            from engines.registry import build_default_registry

            return build_default_registry().is_available(self.engine)
        except Exception:
            return False

    @property
    def status_text(self) -> str:
        if self.availability == "not-downloaded":
            return "未下载（官方渠道当前不可达，详见根目录 MANIFEST）"
        if self.availability == "build-local":
            return "待本机构建（阶段 6 编译 TensorRT 引擎）"
        ready = self.files_ready
        total = len(self.files)
        if total == 0:
            return "注册表未定义文件"
        if ready == total:
            return "文件已就绪"
        if ready == 0:
            return "未下载（文件缺失）"
        return f"文件不完整（{ready}/{total}）"

    @property
    def engine_text(self) -> str:
        return "引擎已实现" if self.engine_available else "引擎未实现（阶段 5+ 启用）"


class ModelManager:
    def __init__(self, registry_path: str | Path | None = None) -> None:
        self._registry_path = (
            Path(registry_path)
            if registry_path
            else Path(__file__).resolve().parent / "model_registry.json"
        )
        self._registry: dict = {}
        self.load_registry()

    def load_registry(self) -> None:
        try:
            self._registry = json.loads(
                self._registry_path.read_text(encoding="utf-8")
            )
        except (OSError, json.JSONDecodeError) as exc:
            log.error("模型注册表读取失败（%s）：%s", self._registry_path, exc)
            self._registry = {"models": []}

    @property
    def models(self) -> list[dict]:
        return self._registry.get("models", [])

    def scan(self, model_dir: str | Path) -> list[ModelStatus]:
        """扫描模型目录，返回每个注册模型的真实状态（快速核对：存在性 + 大小）。"""
        base = Path(model_dir)
        results: list[ModelStatus] = []
        for entry in self.models:
            files: list[ModelFileStatus] = []
            for spec in entry.get("files", []):
                path = base / entry["id"] / spec["path"]
                if spec.get("size", 0) == 0 and not (base / entry["id"]).exists():
                    # 注册表里 size=0 表示“尚不存在、由本机生成”的文件（如 TRT engine）
                    files.append(ModelFileStatus(spec["path"], 0, None, False, False))
                    continue
                exists = path.is_file()
                actual = path.stat().st_size if exists else None
                size_ok = bool(exists and actual == spec.get("size"))
                files.append(ModelFileStatus(spec["path"], spec.get("size", 0), actual, exists, size_ok))
            results.append(
                ModelStatus(
                    id=entry["id"],
                    name=entry["name"],
                    display_type=entry.get("display_type", ""),
                    version=entry.get("version", ""),
                    engine=entry.get("engine", ""),
                    license=entry.get("license", ""),
                    availability=entry.get("availability", "registry"),
                    notes=entry.get("notes", ""),
                    files=files,
                )
            )
        return results

    # ---- 阶段 5：SHA256 深度校验（用于下载后/怀疑损坏时的真实性核对）----
    def deep_verify(self, model_dir: str | Path) -> list[tuple[ModelStatus, str]]:
        """逐文件 SHA256 与注册表比对。返回 [(ModelStatus, 结论文本)]。

        结论文本：“SHA256 全部一致（N 个文件）” / “不一致：文件名（前8位对比）” /
        “注册表未提供 SHA256，跳过”。
        """
        base = Path(model_dir)
        report: list[tuple[ModelStatus, str]] = []
        for status in self.scan(base):
            entry = next((m for m in self.models if m["id"] == status.id), {})
            ok_parts: list[str] = []
            mismatch: list[str] = []
            skipped: list[str] = []
            for file_spec in entry.get("files", []):
                expected = file_spec.get("sha256", "")
                if not expected:
                    skipped.append(file_spec["path"])
                    continue
                actual = self._sha256(base / status.id / file_spec["path"])
                if actual is None:
                    mismatch.append(f"{file_spec['path']}（文件缺失）")
                elif actual == expected:
                    ok_parts.append(file_spec["path"])
                else:
                    mismatch.append(
                        f"{file_spec['path']}（{actual[:8]}… ≠ {expected[:8]}…）"
                    )
            if mismatch:
                verdict = "SHA256 不一致：" + "；".join(mismatch)
            elif ok_parts:
                verdict = f"SHA256 全部一致（{len(ok_parts)} 个文件）"
            else:
                verdict = "注册表未提供 SHA256，跳过"
            if skipped and not mismatch:
                verdict += f"；另有 {len(skipped)} 个文件无哈希基准"
            report.append((status, verdict))
            log.info("深度校验 %s：%s", status.id, verdict)
        return report

    @staticmethod
    def _sha256(path: Path) -> str | None:
        if not path.is_file():
            return None
        digest = hashlib.sha256()
        try:
            with open(path, "rb") as f:
                for chunk in iter(lambda: f.read(1024 * 1024), b""):
                    digest.update(chunk)
        except OSError as exc:
            log.warning("SHA256 读取失败（%s）：%s", path, exc)
            return None
        return digest.hexdigest()
