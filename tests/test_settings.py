"""设置服务单元测试：默认加载、持久化、损坏回退、类型访问。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from config.settings import SettingsService


class SettingsServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.config_dir = Path(self._tmp.name)
        self.settings = SettingsService(config_dir=self.config_dir)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_defaults_loaded(self) -> None:
        self.assertEqual(self.settings.get("appearance.theme"), "light")
        self.assertEqual(self.settings.get("output.format"), "mp4")
        self.assertEqual(self.settings.get("output.quality_crf"), 18)
        self.assertTrue(self.settings.get("output.audio_keep"))

    def test_unknown_key_returns_default(self) -> None:
        self.assertEqual(self.settings.get("no.such.key", "fallback"), "fallback")

    def test_set_and_persist_across_instances(self) -> None:
        self.settings.set("output.format", "mkv")
        self.settings.set("output.quality_crf", 22)
        reloaded = SettingsService(config_dir=self.config_dir)
        self.assertEqual(reloaded.get("output.format"), "mkv")
        self.assertEqual(reloaded.get_int("output.quality_crf"), 22)

    def test_nested_set_overrides_leaf_only(self) -> None:
        self.settings.set("output.codec", "libx265")
        self.assertEqual(self.settings.get("output.format"), "mp4")  # 兄弟键不受影响
        self.assertEqual(self.settings.get("output.codec"), "libx265")

    def test_corrupt_user_file_falls_back_and_backs_up(self) -> None:
        user_file = self.config_dir / "settings.json"
        user_file.write_text("{ 这不是 JSON", encoding="utf-8")
        recovered = SettingsService(config_dir=self.config_dir)
        self.assertEqual(recovered.get("appearance.theme"), "light")
        backup = self.config_dir / "settings.json.corrupt"
        self.assertTrue(backup.exists())

    def test_atomic_write_leaves_no_tmp(self) -> None:
        self.settings.set("output.overwrite", True)
        self.assertFalse((self.config_dir / "settings.json.tmp").exists())
        data = json.loads((self.config_dir / "settings.json").read_text(encoding="utf-8"))
        self.assertTrue(data["output"]["overwrite"])

    def test_typed_helpers(self) -> None:
        self.settings.set("output.quality_crf", 20)
        self.assertEqual(self.settings.get_int("output.quality_crf"), 20)
        # 类型不符时回退默认
        self.assertEqual(self.settings.get_int("app.language", 0), 0)
        self.assertEqual(self.settings.get_str("log.level", "INFO"), "INFO")


if __name__ == "__main__":
    unittest.main()
