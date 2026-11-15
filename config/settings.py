"""设置服务：出厂默认值 + 用户配置目录持久化。

设计要点：
- defaults.json 随程序只读分发；用户修改写入 <APPDATA>/FrameFlowAI/settings.json。
- 原子写入（临时文件 + replace），避免断电/崩溃产生半截文件。
- 用户配置损坏时自动备份并回退默认值，绝不因配置问题崩溃。
- 点号路径访问（如 "output.format"），类型与默认值以 defaults.json 为准。
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from utils.file_utils import user_config_dir

log = logging.getLogger("frameflow.settings")


def _deep_merge(base: dict, override: dict) -> dict:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _get_by_path(data: dict, dotted: str) -> object:
    node: object = data
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            raise KeyError(dotted)
        node = node[part]
    return node


def _set_by_path(data: dict, dotted: str, value: object) -> None:
    parts = dotted.split(".")
    node = data
    for part in parts[:-1]:
        child = node.setdefault(part, {})
        if not isinstance(child, dict):
            raise SettingsWriteError(f"配置路径冲突：{dotted}")
        node = child
    node[parts[-1]] = value


class SettingsWriteError(Exception):
    pass


class SettingsService:
    def __init__(
        self,
        config_dir: str | Path | None = None,
        defaults_path: str | Path | None = None,
    ) -> None:
        self._defaults_path = (
            Path(defaults_path)
            if defaults_path
            else Path(__file__).resolve().parent / "defaults.json"
        )
        self.config_dir = Path(config_dir) if config_dir else user_config_dir()
        self.user_path = self.config_dir / "settings.json"
        self._values: dict = {}
        self.load()

    # ---- 读写 ----
    def load(self) -> None:
        """加载出厂默认值，再叠加用户配置；损坏时备份并回退。"""
        self._values = self._load_defaults()
        user_values = self._load_user_values()
        if user_values:
            self._values = _deep_merge(self._values, user_values)

    def _load_defaults(self) -> dict:
        try:
            return json.loads(self._defaults_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            log.error("出厂默认配置读取失败：%s", exc)
            return {}

    def _load_user_values(self) -> dict:
        if not self.user_path.exists():
            return {}
        try:
            data = json.loads(self.user_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except json.JSONDecodeError as exc:
            backup = self.user_path.with_suffix(".json.corrupt")
            try:
                os.replace(self.user_path, backup)
                log.warning("用户配置损坏（%s），已备份为 %s 并回退默认值", exc, backup.name)
            except OSError:
                log.warning("用户配置损坏且备份失败：%s", exc)
            return {}
        except OSError as exc:
            log.warning("用户配置读取失败：%s", exc)
            return {}

    def save(self) -> None:
        """原子写入用户配置（仅用户改过的语义即可全量写，量很小）。"""
        try:
            self.config_dir.mkdir(parents=True, exist_ok=True)
            tmp_path = self.user_path.with_suffix(".json.tmp")
            tmp_path.write_text(
                json.dumps(self._values, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(tmp_path, self.user_path)
        except OSError as exc:
            log.error("设置保存失败：%s", exc)
            raise SettingsWriteError(str(exc)) from exc

    # ---- 访问 ----
    def get(self, key: str, default: object = None) -> object:
        try:
            return _get_by_path(self._values, key)
        except KeyError:
            return default

    def set(self, key: str, value: object, *, save: bool = True) -> None:
        try:
            _set_by_path(self._values, key, value)
        except SettingsWriteError:
            log.error("设置项 %s 写入失败：路径冲突", key)
            return
        if save:
            self.save()

    def get_bool(self, key: str, default: bool = False) -> bool:
        value = self.get(key, default)
        return bool(value) if isinstance(value, bool) else default

    def get_int(self, key: str, default: int = 0) -> int:
        value = self.get(key, default)
        return int(value) if isinstance(value, (int, float)) else default

    def get_str(self, key: str, default: str = "") -> str:
        value = self.get(key, default)
        return value if isinstance(value, str) else default

    # ---- 测试与调试 ----
    def snapshot(self) -> dict:
        return json.loads(json.dumps(self._values, ensure_ascii=False))
