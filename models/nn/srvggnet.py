"""SRVGGNetCompact（realesr-animevideov3 / realesr-general-x4v3 架构），
改自 Real-ESRGAN srvgg_arch.py（BSD-3-Clause）。去注册器装饰器，其余一致。

注意：animevideov3 以 upscale=4 训练但支持 x2/x3 推理——推理前把
net.upscale 属性改为目标倍率即可（权重按 reshaped pixel-shuffle 兼容）。
"""
from __future__ import annotations

import torch
from torch import nn
from torch.nn import functional as F


class SRVGGNetCompact(nn.Module):
    def __init__(
        self,
        num_in_ch: int = 3,
        num_out_ch: int = 3,
        num_feat: int = 64,
        num_conv: int = 16,
        upscale: int = 4,
        act_type: str = "prelu",
    ):
        super().__init__()
        self.num_in_ch = num_in_ch
        self.num_out_ch = num_out_ch
        self.num_feat = num_feat
        self.num_conv = num_conv
        self.upscale = upscale
        self.act_type = act_type

        self.body = nn.ModuleList()
        self.body.append(nn.Conv2d(num_in_ch, num_feat, 3, 1, 1))
        if act_type == "relu":
            activation = nn.ReLU(inplace=True)
        elif act_type == "leakyrelu":
            activation = nn.LeakyReLU(negative_slope=0.1, inplace=True)
        else:  # prelu（官方发布模型均为此）
            activation = nn.PReLU(num_parameters=num_feat)
        self.body.append(activation)

        for _ in range(num_conv):
            self.body.append(nn.Conv2d(num_feat, num_feat, 3, 1, 1))
            if act_type == "relu":
                self.body.append(nn.ReLU(inplace=True))
            elif act_type == "leakyrelu":
                self.body.append(nn.LeakyReLU(negative_slope=0.1, inplace=True))
            else:
                self.body.append(nn.PReLU(num_parameters=num_feat))

        self.body.append(nn.Conv2d(num_feat, num_out_ch * upscale * upscale, 3, 1, 1))
        self.upsampler = nn.PixelShuffle(upscale)

    def forward(self, x):
        out = x
        for module in self.body:
            out = module(out)
        out = self.upsampler(out)
        base = F.interpolate(x, scale_factor=self.upscale, mode="nearest")
        out += base
        return out
