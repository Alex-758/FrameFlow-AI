"""统一异常类型体系。

每个异常都携带：user_message（用户可读的中文说明）与 detail（技术细节，写入日志）。
utils/error_handler.py 依据 user_message 生成界面提示，绝不把原始堆栈抛给用户。
"""
from __future__ import annotations


class FrameFlowError(Exception):
    """所有可预期的业务异常基类。"""

    default_message = "发生未知错误"

    def __init__(self, detail: str = "", *, user_message: str | None = None) -> None:
        self.detail = detail.strip()
        self.user_message = user_message or self.default_message
        text = self.user_message if not self.detail else f"{self.user_message}（{self.detail}）"
        super().__init__(text)


# ---- 环境与依赖 ----
class FFmpegNotFoundError(FrameFlowError):
    default_message = "未找到 FFmpeg，请先安装，或在设置中指定其位置"


class CudaUnavailableError(FrameFlowError):
    default_message = "当前环境没有可用的 NVIDIA CUDA，无法在 GPU 上运行 AI 模型"


# ---- 视频处理 ----
class VideoFormatNotSupportedError(FrameFlowError):
    default_message = "不支持的视频格式"


class DecodeError(FrameFlowError):
    default_message = "视频解码失败，文件可能损坏或编码不受支持"


class EncodeError(FrameFlowError):
    default_message = "视频编码失败"


class DiskSpaceError(FrameFlowError):
    default_message = "磁盘剩余空间不足，无法完成输出"


# ---- 任务 ----
class TaskCancelledError(FrameFlowError):
    """用户取消任务——是正常流程，不是错误，界面按“已取消”展示。"""

    default_message = "任务已取消"


# ---- 资源 ----
class VRAMShortageError(FrameFlowError):
    default_message = "GPU 显存不足，请降低批次大小或输出分辨率后重试"


# ---- 模型与引擎 ----
class ModelFileMissingError(FrameFlowError):
    default_message = "模型文件不存在，请先在模型管理页下载或导入"


class ModelNotAvailableError(FrameFlowError):
    default_message = "所选模型当前不可用"


class ModelLoadError(FrameFlowError):
    default_message = "模型加载失败"


class EngineNotAvailableError(FrameFlowError):
    default_message = "该处理引擎尚未实现或当前不可用"


# ---- 配置 ----
class SettingsError(FrameFlowError):
    default_message = "设置读写失败"
