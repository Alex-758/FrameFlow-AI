"""资源管理器：显存预算校验 + CUDA OOM 识别（4GB 显存基线的守门人）。

策略：
- 预算 = NVML 空闲显存 × 安全系数（默认 0.8，桌面系统本身占用一部分显存）；
- 引擎声明 get_required_vram_mb，任务启动前校验，不足直接拒绝（显式报错）；
- CUDA OOM 检测用于阶段 5 AI 引擎运行期：识别后降批重试（4→2→1），最多 2 次，
  仍失败终止任务——不无限重试（规范 8）。
"""
from __future__ import annotations

from engines.base_engine import BaseEngine
from utils.logger import get_logger

log = get_logger("frameflow.resource")

VRAM_SAFETY_FACTOR = 0.8
OOM_MARKERS = ("CUDA out of memory", "cudaErrorMemoryAllocation", "CUDNN_STATUS_ALLOC_FAILED")


def check_vram_for_engine(
    engine: BaseEngine,
    width: int,
    height: int,
    batch_size: int,
    monitor_service,
) -> None:
    """任务启动前的显存预算校验。不占 GPU 的引擎（needs_gpu=False）直接放行。"""
    if not engine.needs_gpu:
        return
    required = engine.get_required_vram_mb(width, height, batch_size)
    if required <= 0:
        return
    if monitor_service is None:
        log.warning("监控服务不可用，无法校验显存预算（引擎声明需要 %sMB）", required)
        return
    monitor_service.gpu_monitor.start()
    snapshot = monitor_service.gpu_monitor.sample()
    if snapshot is None:
        # GPU 存在但监控不可用：交给引擎的 validate_environment 在加载时把关
        log.warning("GPU 采样不可用，跳过启动前显存预算（由引擎环境校验兜底）")
        return
    budget = int((snapshot["vram_total_mb"] - snapshot["vram_used_mb"]) * VRAM_SAFETY_FACTOR)
    if required > budget:
        from core.exceptions import VRAMShortageError

        raise VRAMShortageError(
            f"需要 {required}MB，预算 {budget}MB",
            user_message=(
                f"显存预算不足：该任务预计需要约 {required}MB，"
                f"当前可用预算 {budget}MB（已预留系统余量）。"
                "请降低输出分辨率或减小批次后重试"
            ),
        )
    log.info("显存预算通过：需要 %sMB / 预算 %sMB", required, budget)


def detect_cuda_oom(stderr_text: str) -> bool:
    """识别引擎 stderr 中的 CUDA OOM 标记。"""
    return any(marker in stderr_text for marker in OOM_MARKERS)
