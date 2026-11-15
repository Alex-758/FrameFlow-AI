"""RIFE v4.25/4.26 IFNet_HDv3 网络结构，改自 Practical-RIFE（MIT）。

改动：warper 本地化；去掉模块级 device（统一用输入张量的设备）；
IFNet 增加显式 timestep 模式的中点推理封装由引擎层实现。
"""
from __future__ import annotations

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

from models.nn.warplayer import warp


def _conv(in_planes, out_planes, kernel_size=3, stride=1, padding=1, dilation=1):
    return nn.Sequential(
        nn.Conv2d(in_planes, out_planes, kernel_size=kernel_size, stride=stride,
                  padding=padding, dilation=dilation, bias=True),
        nn.PReLU(out_planes),
    )


class IFBlock(nn.Module):
    def __init__(self, in_planes, c=64):
        super().__init__()
        self.conv0 = nn.Sequential(
            _conv(in_planes, c // 2, 3, 2, 1),
            _conv(c // 2, c, 3, 2, 1),
        )
        self.convblock0 = nn.Sequential(_conv(c, c), _conv(c, c))
        self.convblock1 = nn.Sequential(_conv(c, c), _conv(c, c))
        self.convblock2 = nn.Sequential(_conv(c, c), _conv(c, c))
        self.convblock3 = nn.Sequential(_conv(c, c), _conv(c, c))
        self.conv1 = nn.Sequential(
            nn.ConvTranspose2d(c, c // 2, 4, 2, 1),
            nn.PReLU(c // 2),
            nn.ConvTranspose2d(c // 2, 4, 4, 2, 1),
        )
        self.conv2 = nn.Sequential(
            nn.ConvTranspose2d(c, c // 2, 4, 2, 1),
            nn.PReLU(c // 2),
            nn.ConvTranspose2d(c // 2, 1, 4, 2, 1),
        )

    def forward(self, x, flow, scale=1):
        x = F.interpolate(x, scale_factor=1.0 / scale, mode="bilinear",
                          align_corners=False, recompute_scale_factor=False)
        flow = F.interpolate(flow, scale_factor=1.0 / scale, mode="bilinear",
                             align_corners=False, recompute_scale_factor=False) * (1.0 / scale)
        feat = self.conv0(torch.cat((x, flow), 1))
        feat = self.convblock0(feat) + feat
        feat = self.convblock1(feat) + feat
        feat = self.convblock2(feat) + feat
        feat = self.convblock3(feat) + feat
        flow = self.conv1(feat)
        mask = self.conv2(feat)
        flow = F.interpolate(flow, scale_factor=scale, mode="bilinear",
                             align_corners=False, recompute_scale_factor=False) * scale
        mask = F.interpolate(mask, scale_factor=scale, mode="bilinear",
                             align_corners=False, recompute_scale_factor=False)
        return flow, mask


class IFNet(nn.Module):
    """输入：concat(img0, img1) 共 6 通道 + flow(4) + mask(1) = 11 通道。"""

    def __init__(self):
        super().__init__()
        self.block0 = IFBlock(7 + 4, c=90)
        self.block1 = IFBlock(7 + 4, c=90)
        self.block2 = IFBlock(7 + 4, c=90)

    def forward(self, x, scale_list=(4, 2, 1), ensemble=True, ada=True):
        channel = x.shape[1] // 2
        img0 = x[:, :channel]
        img1 = x[:, channel:]
        device = x.device
        warped_img0 = img0
        warped_img1 = img1
        flow = torch.zeros_like(x[:, :4], device=device)
        mask = torch.zeros_like(x[:, :1], device=device)
        block = [self.block0, self.block1, self.block2]

        for i in range(3):
            f0, m0 = block[i](
                torch.cat((warped_img0[:, :3], warped_img1[:, :3], mask), 1),
                flow, scale=scale_list[i],
            )
            if ensemble:
                f1, m1 = block[i](
                    torch.cat((warped_img1[:, :3], warped_img0[:, :3], -mask), 1),
                    torch.cat((flow[:, 2:4], flow[:, :2]), 1), scale=scale_list[i],
                )
                f0 = (f0 + torch.cat((f1[:, 2:4], f1[:, :2]), 1)) / 2
                m0 = (m0 + (-m1)) / 2
            flow = flow + f0
            mask = mask + m0
            warped_img0 = warp(img0, flow[:, :2])
            warped_img1 = warp(img1, flow[:, 2:4])

        # 第三层结果合成中间帧（warped_img0/1 与 mask 均为第三块的输出）
        mask = torch.sigmoid(mask)
        merged = warped_img0 * mask + warped_img1 * (1 - mask)
        return merged

    @torch.no_grad()
    def midpoint(self, img0, img1, ensemble=False) -> torch.Tensor:
        """单次中点推理（t=0.5），输入 (B,6,H,W) 归一化 [0,1]。返回 (B,3,H,W)。"""
        x = torch.cat((img0, img1), 1)
        return self.forward(x, scale_list=(4, 2, 1), ensemble=ensemble)
