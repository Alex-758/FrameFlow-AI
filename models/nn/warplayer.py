"""反向 warp（grid_sample 实现），改自 Practical-RIFE warplayer.py（MIT）。

改动：去掉模块级 device 与缓存键的全局态（按输入设备即时构建网格），
避免多线程/多设备下的隐式共享。
"""
from __future__ import annotations

import torch


def warp(ten_input: torch.Tensor, ten_flow: torch.Tensor) -> torch.Tensor:
    """ten_input: (B,C,H,W)；ten_flow: (B,2,H,W) 像素位移。双线性 border 填充。"""
    device = ten_flow.device
    ten_horizontal = torch.linspace(-1.0, 1.0, ten_flow.shape[3], device=device).view(
        1, 1, 1, ten_flow.shape[3]
    ).expand(ten_flow.shape[0], -1, ten_flow.shape[2], -1)
    ten_vertical = torch.linspace(-1.0, 1.0, ten_flow.shape[2], device=device).view(
        1, 1, ten_flow.shape[2], 1
    ).expand(ten_flow.shape[0], -1, -1, ten_flow.shape[3])
    grid = torch.cat([ten_horizontal, ten_vertical], 1)

    ten_flow = torch.cat(
        [
            ten_flow[:, 0:1, :, :] / ((ten_input.shape[3] - 1.0) / 2.0),
            ten_flow[:, 1:2, :, :] / ((ten_input.shape[2] - 1.0) / 2.0),
        ],
        1,
    )
    g = (grid + ten_flow).permute(0, 2, 3, 1)
    return torch.nn.functional.grid_sample(
        input=ten_input, grid=g, mode="bilinear", padding_mode="border", align_corners=True
    )
