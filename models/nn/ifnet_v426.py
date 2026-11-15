"""Practical-RIFE 4.25/4.26 IFNet_HDv3（推理版），MIT (c) 2021 hzwer。

改自与官方 4.26 权重发布配套的推理实现（权重拓扑不变）：
- 键名改为 ModuleList `blocks`（与 Comfy-Org safetensors 重打包一致）；
- 端点特征编码缓存由调用方控制；warp 坐标固定 FP32（卷积可用 FP16）；
- 输入尺寸需为 32 的倍数（由引擎层 pad/crop）。
"""
from __future__ import annotations

import torch
from torch import nn
from torch.nn import functional as F


def _conv(in_planes: int, out_planes: int) -> nn.Sequential:
    return nn.Sequential(nn.Conv2d(in_planes, out_planes, 3, 2, 1), nn.LeakyReLU(0.2, True))


class Head(nn.Module):
    """端点特征编码器：3 通道图像 → 13 通道特征（供级联块使用）。"""

    def __init__(self):
        super().__init__()
        self.cnn0 = nn.Conv2d(3, 16, 3, 2, 1)
        self.cnn1 = nn.Conv2d(16, 16, 3, 1, 1)
        self.cnn2 = nn.Conv2d(16, 16, 3, 1, 1)
        self.cnn3 = nn.ConvTranspose2d(16, 4, 4, 2, 1)
        self.relu = nn.LeakyReLU(0.2, True)

    def forward(self, x):
        return self.cnn3(self.relu(self.cnn2(self.relu(self.cnn1(self.relu(self.cnn0(x)))))))


class ResConv(nn.Module):
    def __init__(self, c: int):
        super().__init__()
        self.conv = nn.Conv2d(c, c, 3, 1, 1)
        self.beta = nn.Parameter(torch.ones(1, c, 1, 1))
        self.relu = nn.LeakyReLU(0.2, True)

    def forward(self, x):
        return self.relu(self.conv(x) * self.beta + x)


class IFBlock(nn.Module):
    def __init__(self, in_planes: int, c: int):
        super().__init__()
        self.conv0 = nn.Sequential(_conv(in_planes, c // 2), _conv(c // 2, c))
        self.convblock = nn.Sequential(*(ResConv(c) for _ in range(8)))
        self.lastconv = nn.Sequential(
            nn.ConvTranspose2d(c, 4 * 13, 4, 2, 1), nn.PixelShuffle(2)
        )

    def forward(self, x, flow, scale):
        x = F.interpolate(x, scale_factor=1.0 / scale, mode="bilinear", align_corners=False)
        if flow is not None:
            small_flow = F.interpolate(
                flow, scale_factor=1.0 / scale, mode="bilinear", align_corners=False
            ) / scale
            x = torch.cat((x, small_flow), 1)
        tmp = self.lastconv(self.convblock(self.conv0(x)))
        tmp = F.interpolate(tmp, scale_factor=scale, mode="bilinear", align_corners=False)
        return tmp[:, :4] * scale, tmp[:, 4:5], tmp[:, 5:]


class RifeNetwork(nn.Module):
    """v4.26 HDv3：timestep 感知的 5 级联流推断。

    forward(img0, img1, timestep, f0, f1)：
      img0/img1: (B,3,H,W) 归一化 [0,1]；timestep: (B,1,1,1) 或可 expand；
      f0/f1: Head(img0)/Head(img1) 的端点特征。
    """

    def __init__(self, lite: bool = False, scale: float = 1.0):
        super().__init__()
        self.blocks = nn.ModuleList(
            [
                IFBlock(15, 192),
                IFBlock(28, 128),
                IFBlock(28, 96),
                IFBlock(28, 64),
                IFBlock(28, 24 if lite else 32),
            ]
        )
        self.encode = Head()
        self.scales = [s / scale for s in ([32, 16, 8, 4, 1] if lite else [16, 8, 4, 2, 1])]
        self.register_buffer("grid", torch.empty(0), persistent=False)
        self.height = 0
        self.width = 0

    def configure_grid(self, height: int, width: int, device) -> None:
        if self.grid.shape[-2:] == (height, width) and self.grid.device == torch.device(device):
            return
        horizontal = torch.linspace(-1, 1, width, device=device, dtype=torch.float32).view(
            1, 1, 1, width
        ).expand(1, 1, height, width)
        vertical = torch.linspace(-1, 1, height, device=device, dtype=torch.float32).view(
            1, 1, height, 1
        ).expand(1, 1, height, width)
        self.grid = torch.cat((horizontal, vertical), 1)
        self.height, self.width = height, width

    def warp(self, image: torch.Tensor, flow: torch.Tensor) -> torch.Tensor:
        self.configure_grid(image.shape[2], image.shape[3], image.device)
        normal = torch.cat(
            (
                flow[:, :1].float() / ((self.width - 1.0) / 2.0),
                flow[:, 1:2].float() / ((self.height - 1.0) / 2.0),
            ),
            1,
        )
        grid = (self.grid + normal).permute(0, 2, 3, 1)
        return F.grid_sample(
            image.float(), grid, mode="bilinear", padding_mode="border", align_corners=True
        ).to(image.dtype)

    def forward(self, img0, img1, timestep, f0, f1):
        timestep = timestep.expand_as(img0[:, :1])
        warped0, warped1, flow = img0, img1, None
        mask = None
        feat = None
        for block, scale in zip(self.blocks, self.scales):
            if flow is None:
                flow, mask, feat = block(
                    torch.cat((img0, img1, f0, f1, timestep), 1), None, scale
                )
            else:
                wf0, wf1 = self.warp(f0, flow[:, :2]), self.warp(f1, flow[:, 2:4])
                delta, mask, feat = block(
                    torch.cat((warped0, warped1, wf0, wf1, timestep, mask, feat), 1),
                    flow, scale,
                )
                flow = flow + delta
            warped0, warped1 = self.warp(img0, flow[:, :2]), self.warp(img1, flow[:, 2:4])
        mask = torch.sigmoid(mask)
        return warped0 * mask + warped1 * (1 - mask)
