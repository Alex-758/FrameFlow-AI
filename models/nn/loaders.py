"""权重加载工具：兼容官方发布的多种容器格式。

支持：.pth（torch pickle，含 params_ema / params 包裹或直接键）、
.safetensors（Comfy-Org 重打包）、键名带 module. / n0 前缀清理。
"""
from __future__ import annotations

from pathlib import Path

import torch

from utils.logger import get_logger

log = get_logger("frameflow.models.weights")


def unwrap_state_dict(data: dict) -> dict:
    """去掉 params_ema / params / module. 包装，返回纯键值。"""
    if "params_ema" in data and isinstance(data["params_ema"], dict):
        data = data["params_ema"]
    elif "params" in data and isinstance(data["params"], dict):
        data = data["params"]
    cleaned = {}
    for key, value in data.items():
        if key.startswith("module."):
            key = key[len("module."):]
        cleaned[key] = value
    return cleaned


_ESRGAN_KEY_MAP = {
    "model.0.": "conv_first.",
    "model.3.": "conv_up1.",
    "model.6.": "conv_up2.",
    "model.8.": "conv_hr.",
    "model.10.": "conv_last.",
}


def remap_legacy_esrgan_keys(state: dict) -> dict:
    """老版 ESRGAN RRDBNet 键名（model.N.*）→ basicsr RRDBNet 键名。

    老版布局（4x-UltraSharp 等社区模型）：
      model.0=conv_first；model.1=trunk（sub.0~N-1 为 RRDB，sub.N 为 conv_body）；
      model.3=conv_up1；model.6=conv_up2；model.8=conv_hr；model.10=conv_last。
    """
    if "conv_first.weight" in state or "model.0.weight" not in state:
        return state
    remapped = {}
    import re

    trunk_indices = {int(m.group(1)) for m in (
        re.match(r"model\.1\.sub\.(\d+)\.", k) for k in state
    ) if m}
    conv_body_index = max(trunk_indices) if trunk_indices else -1

    for key, value in state.items():
        new_key = key
        m = re.match(r"model\.1\.sub\.(\d+)\.RDB(\d)\.conv(\d)\.0\.(.+)", key)
        if m:
            idx, rdb, conv, rest = m.group(1), m.group(2).lower(), m.group(3), m.group(4)
            new_key = f"body.{idx}.rdb{rdb}.conv{conv}.{rest}"
        elif key.startswith("model.1.sub.") and int(key.split(".")[3]) == conv_body_index:
            new_key = "conv_body." + key.split(".", 4)[4]
        else:
            for old_prefix, new_prefix in _ESRGAN_KEY_MAP.items():
                if key.startswith(old_prefix):
                    new_key = new_prefix + key[len(old_prefix):]
                    break
        remapped[new_key] = value
    log.info("检测到老版 ESRGAN 键名，已重映射为 RRDBNet 键名（%d 个张量）", len(remapped))
    return remapped


def load_weights(net: torch.nn.Module, weight_path: str | Path) -> None:
    """把官方权重加载进网络；strict 校验，失败给出可读错误（键名诊断）。"""
    path = Path(weight_path)
    if not path.is_file():
        raise FileNotFoundError(f"权重文件不存在：{path}")

    if path.suffix.lower() == ".safetensors":
        from safetensors.torch import load_file

        raw = load_file(str(path))
        state = unwrap_state_dict(raw)
    else:
        raw = torch.load(str(path), map_location="cpu", weights_only=False)
        state = unwrap_state_dict(raw if isinstance(raw, dict) else {"state": raw})
    state = remap_legacy_esrgan_keys(state)

    try:
        net.load_state_dict(state, strict=True)
    except RuntimeError as exc:
        missing, unexpected = _diff_keys(net, state)
        detail = f"缺失 {len(missing)} 键 / 多余 {len(unexpected)} 键"
        sample = "；".join((missing[:2] + unexpected[:2]))
        raise RuntimeError(
            f"权重结构与网络不匹配（{detail}）：{sample}"
        ) from exc
    log.info("权重加载成功：%s（%d 个参数张量）", path.name, len(state))


def _diff_keys(net: torch.nn.Module, state: dict) -> tuple[list[str], list[str]]:
    net_keys = set(net.state_dict().keys())
    state_keys = set(state.keys())
    return sorted(net_keys - state_keys), sorted(state_keys - net_keys)
