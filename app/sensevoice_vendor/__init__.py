"""SenseVoiceSmall 去 torch vendor 包。

拷自 funasr-onnx==0.4.1，仅 sensevoice_bin.py 有改动（见其文件头注释）。
独立成包的原因：上游 funasr_onnx/__init__.py 无条件导入含 torch 的
sensevoice_bin，在无 torch 环境下导入其任何子模块都会连带失败——
现有 Paraformer 路径能跑只依赖 sys.modules 缓存的侥幸（见
docs/sensevoice-migration-plan.md §2.3/§2.9）。本包彻底脱离该依赖。

注：不含上游 postprocess_utils.rich_transcription_postprocess——它把情绪/事件
标签渲染成 emoji，对"转文字"是噪音；调用方直接 re.sub 剥标签（见
funasr_server.py transcribe_audio）。
"""

from .sensevoice_bin import SenseVoiceSmall

__all__ = ["SenseVoiceSmall"]
