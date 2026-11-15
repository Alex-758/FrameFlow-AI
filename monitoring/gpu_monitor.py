"""GPU 监控：NVML 封装（真实数据；不可用时如实降级，绝不伪造）。"""
from __future__ import annotations

from utils.logger import get_logger

log = get_logger("frameflow.monitor.gpu")


class GpuMonitor:
    def __init__(self) -> None:
        self._nvml = None
        self._handle = None
        self._error = ""
        self._started = False

    @property
    def error(self) -> str:
        return self._error

    @property
    def available(self) -> bool:
        return self._started and self._handle is not None

    def start(self) -> None:
        if self._started:
            return
        try:
            import pynvml

            self._nvml = pynvml
            pynvml.nvmlInit()
            self._handle = pynvml.nvmlDeviceGetHandleByIndex(0)
            self._started = True
            name = pynvml.nvmlDeviceGetName(self._handle)
            log.info("NVML 初始化成功：%s", name)
        except Exception as exc:  # 驱动缺失 / 非 NVIDIA / NVML 异常 → 如实降级
            self._error = f"GPU 监控不可用：{type(exc).__name__}: {exc}"
            self._started = True
            log.warning(self._error)

    def sample(self) -> dict | None:
        """采样一次。不可用返回 None；字段缺失时对应键为 None（真实值，不凑数）。"""
        if not self.available:
            return None
        try:
            mem = self._nvml.nvmlDeviceGetMemoryInfo(self._handle)
            util = self._nvml.nvmlDeviceGetUtilizationRates(self._handle)
            data: dict = {
                "name": self._nvml.nvmlDeviceGetName(self._handle),
                "vram_used_mb": int(mem.used / 1048576),
                "vram_total_mb": int(mem.total / 1048576),
                "gpu_util": int(util.gpu),
                "temp_c": None,
                "power_w": None,
            }
            try:
                data["temp_c"] = int(
                    self._nvml.nvmlDeviceGetTemperature(self._handle, self._nvml.NVML_TEMPERATURE_GPU)
                )
            except Exception:
                pass  # 温度不支持时保持 None
            try:
                data["power_w"] = round(
                    self._nvml.nvmlDeviceGetPowerUsage(self._handle) / 1000, 1
                )
            except Exception:
                pass  # 功耗不支持时保持 None
            return data
        except Exception as exc:
            log.warning("GPU 采样失败：%s", exc)
            return None

    def shutdown(self) -> None:
        if self._nvml is not None and self.available:
            try:
                self._nvml.nvmlShutdown()
            except Exception:
                pass
        self._handle = None
        self._started = False
