#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
FunASR模型配置
统一管理模型名称、版本等配置
"""

import os

# 模型版本，可通过环境变量覆盖
MODEL_REVISION = os.environ.get("FUNASR_MODEL_REVISION", "v2.0.5")

# 模型配置（默认使用 ONNX 版本，仍可通过环境变量覆盖）
# ASR 默认 SenseVoiceSmall：中英粤日韩五语，标点走模型原生 textnorm="withitn"。
# 旧默认 iic/speech_paraformer-large_asr_nat-zh-cn-16k-common-vocab8404-onnx
# 仅中文为主，纯英文退化成音近乱码（见 docs/sensevoice-migration-plan.md）。
MODELS = {
    "asr": {
        "name": os.environ.get(
            "FUNASR_ASR_MODEL",
            "iic/SenseVoiceSmall",
        ),
        "type": "asr",
    },
    "vad": {
        "name": os.environ.get(
            "FUNASR_VAD_MODEL",
            "iic/speech_fsmn_vad_zh-cn-16k-common-onnx",
        ),
        "type": "vad",
    },
    # punc 模型仅作 SenseVoice 标点兜底（config asr.use_punc=true 时启用），
    # 不再进入默认下载清单；模型文件是否随包分发见迁移方案决策点 3。
    "punc": {
        "name": os.environ.get(
            "FUNASR_PUNC_MODEL",
            "iic/punc_ct-transformer_zh-cn-common-vocab272727-onnx",
        ),
        "type": "punc",
    },
}

# 获取模型列表（用于下载脚本）
def get_models_for_download():
    """返回用于下载的模型配置列表"""
    return [
        {
            "name": MODELS["asr"]["name"],
            "type": "asr",
        },
        {
            "name": MODELS["vad"]["name"],
            "type": "vad",
        },
    ]

