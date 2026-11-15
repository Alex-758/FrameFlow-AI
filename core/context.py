"""核心侧服务装配（依赖注入容器）。

GUI 层（gui.app_context）只从这里取服务，不直接 import core 内部模块。
阶段 1 仅装配：设置、模型扫描器、FFmpeg 环境检测。
后续阶段逐步加入：TaskManager（阶段 3）、MonitorService/ResourceManager（阶段 4）、
EngineRegistry/ModelManager 完整版（阶段 5）。
"""
from __future__ import annotations

from config.settings import SettingsService
from utils.file_utils import (
    default_models_dir,
    default_output_dir,
    default_temp_dir,
    resolve_configured_dir,
)

APP_NAME = "FrameFlow AI"
APP_VERSION = "0.1.0"


class CoreContext:
    def __init__(self, settings: SettingsService | None = None) -> None:
        self.settings = settings or SettingsService()
        self._model_manager = None
        self._ffmpeg_env: dict | None = None

    # ---- 路径解析（设置值 + 合理默认）----
    @property
    def models_dir(self):
        return resolve_configured_dir(
            self.settings.get_str("models.directory"), default_models_dir()
        )

    @property
    def temp_dir(self):
        return resolve_configured_dir(
            self.settings.get_str("task.temp_directory"), default_temp_dir()
        )

    @property
    def output_dir(self):
        return resolve_configured_dir(
            self.settings.get_str("output.directory"), default_output_dir()
        )

    # ---- 服务 ----
    @property
    def model_manager(self):
        if self._model_manager is None:
            from models.model_manager import ModelManager

            self._model_manager = ModelManager()
        return self._model_manager

    def probe_video(self, source):
        """FFprobe 解析视频信息（阶段 2）。FFmpeg 未就绪时抛出可读异常。"""
        from core.exceptions import FFmpegNotFoundError

        env = self.ffmpeg_environment()
        if not env.get("ffprobe"):
            raise FFmpegNotFoundError(
                user_message=(
                    "未检测到 FFmpeg/FFprobe：请将 ffmpeg.exe 与 ffprobe.exe 放入项目"
                    " bin/ffmpeg/ 目录，加入 PATH，或在设置页指定位置后重启"
                )
            )
        from core.video_info import probe_video

        return probe_video(source, env["ffprobe"])

    def ffmpeg_environment(self, refresh: bool = False) -> dict:
        """FFmpeg 环境检测结果（带缓存；设置页点“立即检测”时 refresh=True）。"""
        if refresh or self._ffmpeg_env is None:
            from utils.ffmpeg_utils import check_environment

            self._ffmpeg_env = check_environment(
                self.settings.get_str("ffmpeg.custom_path")
            )
        return self._ffmpeg_env
