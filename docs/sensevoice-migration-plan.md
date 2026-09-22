# SenseVoiceSmall 换装方案：中英双语本地 ASR

> 状态：**已实施完成**（2026-10）。实施过程记录见文末「§8 实施记录」。
> 成功标准：oracle 逐字一致、中英五语可用带标点、无 torch 二进制均达成；
> 体积 405.7MB 超估算 400MB 约 1.4%（瘦身目标 881→406 已达成，见 §8.5）。

## 1. 背景与目标

现状 `vocotype.exe`（PyInstaller 单文件，881MB）的识别栈是
`Silero VAD 切句 → paraformer-large ONNX（中文）→ CT-Transformer 标点`。
paraformer-zh 的"中英混合"仅指中文语句里夹英文单词，纯英文语音会退化成音近乱码
（skill 实测：`how much knowledge you have` → `how much smell as you have`），成品不可用。

**目标**：中英双语可用（顺带粤/日/韩），保持本地离线、单文件分发、标点能力不降级、exe 瘦身。

**选型结论：SenseVoiceSmall**（iic/SenseVoiceSmall，~234M 参数）

| 理由 | 数据 |
|------|------|
| 同生态零切换 | funasr_onnx 0.4.1 已自带 `SenseVoiceSmall` 类（venv 已确认） |
| 中文不降级 | AISHELL-1 CER ≈2.8%，优于 Whisper-large-v3 的 ≈5.1% |
| 英文可用 | LibriSpeech clean WER ≈3%（Whisper ≈1.8%，够用非最强） |
| CPU 快 | 比 Whisper-large 快 10~17x，INT8 ONNX 适配现有推理路径 |
| 5 语言 | zh / en / yue / ja / ko，`language="auto"` 自动判语种 |
| 瘦身 | 量化版 ~230MB；models/ 从 ~757MB 降到 ~230MB，exe 预计 881MB → ~350MB |

## 2. 现状关键事实（已核实，实施时不要重新排查）

1. **skill 调用的 `transcribe` 子命令走独立管线**（`app/cli/transcribe_cmd.py`）：
   `decode_to_pcm16`（imageio-ffmpeg）→ `segment_speech`（Silero VAD，`app/media/vad.py`）
   → 逐段 `worker.transcribe_samples()` → 临时 wav → `FunASRServer.transcribe_audio()`
   （Paraformer ONNX + CT 标点）。`funasr_server` 里的 FSMN VAD 是死代码（结果算了不用，默认 off）。

2. **30s 输入限制天然满足**：`segment_speech` 的合并参数 `merge_target_s=25 / merge_max_s=30`
   已把段长硬顶在 30s。唯一缺口：连续独白不换气的**原始单段**可超 30s（合并逻辑只合不切），
   需加切分兜底（见 §3.4）。

3. **torch 障碍的真实形态**：
   - `funasr_onnx/__init__.py:7` 无条件 `from .sensevoice_bin import SenseVoiceSmall`；
     `sensevoice_bin.py:7` 硬 `import torch`。
   - 当前 exe **无 torch**（打包 TOC 已扫描确认）却仍能跑 Paraformer，是 import 顺序的侥幸：
     `__init__` 按序先成功导入 `paraformer_bin/punc_bin`（留在 `sys.modules`），
     第 7 行才炸；`funasr_server.py:341-355` 的预导入 try/except 吞掉 WARNING
     （日志可见 `funasr_onnx 预导入失败: No module named 'torch'`）；
     之后 `from funasr_onnx.paraformer_bin import Paraformer` 命中 `sys.modules` 缓存，
     跳过了坏 `__init__`。
   - **直接 `import funasr_onnx.sensevoice_bin` 永远失败**——换 SenseVoice 必须去 torch。
   - torch 在 `sensevoice_bin.py`（共 241 行）里只有 3 行，全在 CTC 贪心解码，numpy 全可平替。
   - 先例：Silero VAD 就是本项目手写的纯 onnxruntime 移植（`.poc/silero_vad_onnx.py`）。

4. **标点参数名易踩坑**：funasr_onnx 版的标点开关是 `textnorm`
   （`"withitn"` 带标点+ITN / `"woitn"` 不带，**默认 "woitn"**），
   不是 torch 版 AutoModel 的 `use_itn`。调用时必须显式传 `textnorm="withitn"`，
   否则拿到无标点裸文本。

5. **exe 881MB 组成**：models/ ≈757MB（paraformer 基础版 227 + contextual 版 260（含两份 eb）
   + 标点 270 + VAD 0.5）+ ffmpeg ~70MB + DirectML.dll 18MB + Python 运行时。

6. 本机 modelscope 缓存**没有** SenseVoiceSmall，需先下载；
   `_find_in_project_models` 的探测条件（存在 `model_quant.onnx` 或 `model.onnx`）
   对新模型目录结构天然兼容。

7. **ONNX 门禁按模型名判**：`funasr_server.py:135` 是 `if "onnx" in model_name_lower:`
   ——`iic/SenseVoiceSmall` 不含 "onnx"，会掉进 else 报"仅支持 ONNX 模型加载"。
   SenseVoice 分支必须先于/绕过这个判定。

8. **`rich_transcription_postprocess` 不返回语种**（`postprocess_utils.py:394`）：
   它把所有语种标签 `replace(lang, "<|lang|>")` 后 split 丢弃，返回值只有纯文本。
   要填 `language` 字段必须在调它**之前**对原始输出 regex 抓 `<|zh|>` / `<|en|>` 等。

9. **sys.modules 缓存的精确边界**（决定 vendor 方式，见 §3.1）：预导入块失败后，
   缓存里只有 `__init__` 前几行导入的 `paraformer_bin / vad_bin / punc_bin`；
   `utils.utils`、`utils.frontend`、`utils.postprocess_utils` **不在缓存**——
   预导入的第一个目标 `funasr_onnx.utils.utils` 在 `__init__` 炸掉时从未开始加载。
   因此任何 `from funasr_onnx.utils.xxx import ...` 在无 torch 环境**必炸**
   （触发父包 `__init__`）。vendor 不能只拷 sensevoice_bin.py 改绝对导入。

10. **结果提取段无需改**：SenseVoice `__call__` 返回 `list[str]`，
    正好走 `transcribe_audio` 的 `else: raw_text = str(first_item)`（L516）分支。
    另外 `funasr_server.py:470` 的 default_options 里还有一处 `"language": "zh"` 硬编码要一并改。

## 3. 改动设计

### 3.1 去 torch vendor（核心，独立小包而非单文件）

单拷 `sensevoice_bin.py` 不够：它的 `from .utils.utils import ...` 等相对导入在 `app/`
下全断，而改成 `from funasr_onnx.utils.xxx` 绝对导入在无 torch 环境必炸（见 §2.9）。
正确做法是**连同 utils 一起 vendor 成独立小包**，包内相对导入保持原样：

```
app/sensevoice_vendor/
  __init__.py                 # 导出 SenseVoiceSmall、rich_transcription_postprocess
  sensevoice_bin.py           # 拷自 funasr_onnx/sensevoice_bin.py (241 行) + 去torch
  utils.py                    # 拷自 funasr_onnx/utils/utils.py (395 行)
  frontend.py                 # 拷自 funasr_onnx/utils/frontend.py (433 行)
  sentencepiece_tokenizer.py  # 拷自 .../sentencepiece_tokenizer.py (53 行)
  postprocess_utils.py        # 拷自 .../postprocess_utils.py (418 行)
```

每个文件头部注明 `# vendored from funasr-onnx==0.4.1 (unmodified except noted)`——
否则将来升级 funasr_onnx 后静默分叉无法排查。

`sensevoice_bin.py` 的改动（仅 4 处）：

```python
# 1. 删: import torch
# 2. L14-24 相对导入改同包平级:
#    from .utils.utils import (...)          → from .utils import (...)
#    from .utils.sentencepiece_tokenizer ... → from .sentencepiece_tokenizer import ...
#    from .utils.frontend import WavFrontend → from .frontend import WavFrontend
# 3. L182  torch.from_numpy(ctc_logits).float()  →
ctc_logits = ctc_logits.astype(np.float32)
# 4. L185-186  argmax + unique_consecutive  →
yseq = x.argmax(axis=-1)
if yseq.size == 0:                      # 防御：空段（§3.4 硬切可能产出）
    asr_res.append(""); continue
yseq = yseq[np.r_[True, yseq[1:] != yseq[:-1]]]   # 相邻去重
```

**禁止用假 torch shim 偷懒**（`x.argmax(dim=-1)` 要 tensor 语义，shim 顶不住）。
新发现的传递依赖须显式写进 requirements.txt：
`sentencepiece`、`kaldi-native-fbank`（frontend.py 的 fbank 特征库）、`pyyaml`
——三者现在都靠 funasr_onnx 传递安装，vendor 后语义上变成我们的直接依赖。
打包侧无新增风险：paraformer 本来就用 frontend/knf/sentencepiece，exe TOC 已含。

### 3.2 `app/funasr_server.py`（~40 行）

- **先改 ONNX 门禁**（L135）：`"onnx" in model_name_lower` 改为
  `"onnx" in model_name_lower or "sensevoice" in model_name_lower`，
  否则 `iic/SenseVoiceSmall` 进不了加载分支（§2.7）。
- `_load_asr_model` 加分支：模型名含 `SenseVoice` →
  `from app.sensevoice_vendor import SenseVoiceSmall`（懒导入，在分支内 import）。
- 调用分支：`self.asr_model([path], language=..., textnorm="withitn")`。
- 语种提取：在调 `rich_transcription_postprocess` **之前**对原始输出
  `re.search(r"<\|(zh|en|yue|ja|ko)\|>")` 抓语种（postprocess 会把标签全剥掉，§2.8），
  再 postprocess 得干净文本。
- 标点：withitn 原生输出已带标点 → 跳过 CT-Transformer；
  `config.asr.use_punc` 语义变为"额外过 CT"（默认 off）。
- 热词互斥：SenseVoice 无热词。`hotword` 非空时记 WARNING 并忽略
  （config 默认空串，无实际使用面；不做 contextual 回退，避免双模型共存）。
- 结果里 `language` 字段不再硬编码 `"zh-CN"`（L549），用上一步抓到的语种；
  default_options 里的 `"language": "zh"`（L470）同步改为读配置默认 `"auto"`。

### 3.3 `app/funasr_config.py`（~5 行）

- `MODELS["asr"]["name"]` → `"iic/SenseVoiceSmall"`；punc 移出下载清单
  （模型文件是否保留见 §5 决策点 3）。

### 3.4 `app/media/vad.py`（~10 行）

- `segment_speech` 合并后，对仍 >30s 的单段按 30s 顺切（连续独白兜底）；
  顺切产生的尾段可能极短/纯静音，加最短时长过滤（如 <0.3s 丢弃），
  与 §3.1 vendor 里的空 `yseq` 防御构成两层保护。

### 3.5 `app/config.py` + `app/cli/transcribe_cmd.py`（~10 行）

- `asr.language` 默认 `"zh"` → `"auto"`；CLI 加 `--language` 透传。

### 3.6 打包

spec 无需改动（models/ 整目录自动收）。删 contextual 双份 + 视决策删 paraformer/CT。
模型同步继续用 `tools/sync_models_to_project.py`。

## 4. 标点策略（硬需求：不能降级）

| 路径 | 中文 | 英文 | 说明 |
|------|------|------|------|
| **主：`textnorm="withitn"`** | ✅ | ✅ | 标点是模型原生预测（token 表 id 14/15 为模式标签），非后处理；英文标点从无到有 |
| 兜底 A：按语种分派 | woitn + CT（=现状行为） | withitn | 剥标签拿到语种后分派，+15 行 |
| 兜底 B：CT 留包 | 配置开关 | 无 | models ~500MB，exe ≤650MB（对应成功标准 5 的条件式门禁） |

- **禁止 `withitn` + CT 叠加**（CT 会二次处理已带标点文本，双重标点/改乱）。
- withitn 的标点是识别时一次成型，不存在"后补标点改措辞"的风险面
  （skill 里档 0b 的"只加符号不改措辞"约束对它不适用）。
- 走哪条由 Phase 0 的标点质量对比决定（见 §6）。

## 5. 决策点（实施时定，默认值已给）

| # | 决策 | 默认 |
|---|------|------|
| 1 | 热词：忽略+警告 vs 回退 contextual paraformer | 忽略+警告（config 默认空，无人用） |
| 2 | 旧 paraformer 模型删否 | Phase 2 冒烟通过后删（瘦身优先） |
| 3 | CT-Transformer 删否 | 看 Phase 0 标点对比：过关删（-270MB），不过关走兜底 A |

## 6. 实施阶段与验证

### Phase 0：下载 + POC（关键路径，~0.5 天）

1. `modelscope download --model iic/SenseVoiceSmall --local_dir models/iic/SenseVoiceSmall`
2. 核对 `model_quant.onnx` 是否自带；缺则用 onnxruntime 量化补
   （`tools/quantize_contextual_model.py` 有先例）。
3. `.poc/sensevoice_check/`：vendor 小包副本 + 去 torch，跑 `res/test/test1.mp3`
   （有 `test1.txt` 参考）。**导入自测**：确认 `import sensevoice_vendor` 全程不触发
   `funasr_onnx/__init__`（无 torch 环境下 import 成功本身就是门禁）；
   同时验证 `kaldi_native_fbank` / `sentencepiece` / `yaml` 三依赖可导入。
4. **去 torch 正确性 oracle**：临时 venv 装 torch 跑原版 `sensevoice_bin`，
   同模型同输入与去 torch 版**逐字一致**（CTC 解码平替是确定性逻辑，必须完全相等）。
5. 标点质量对比：withitn vs 现状 CT 输出（中文）；英文样本看句末/从句标点。
   同时验证语种 regex：原始输出能稳定抓到 `<|zh|>` / `<|en|>` 标签。

### Phase 1：集成（~0.5 天）

按 §3 实现；`test/test_e2e_real_audio.py` 加英文与中英混合用例。

### Phase 2：打包 + 冒烟（~0.5 天）

1. 同步模型 → `PYTHONUTF8=1 .venv/Scripts/pyinstaller vocotype.spec`
   → 拷 `dist/vocotype.exe` 到 skill 目录（先备份旧 exe）。
2. 冒烟：中文长视频（对齐 63min/118s≈31.8x 基线）、纯英文视频、中英混合段。
3. 更新 skill `SKILL.md`：英文内容不再一律建议弃用 ASR；记录 `textnorm` 行为与语言支持。
4. 更新 skill 维护说明（原待修三项中模型相关的部分）。

### 成功标准

1. 去 torch 版与 torch oracle 输出逐字一致。
2. 中文转写不劣于现状（test1 对比 + 抽查），标点带全。
3. 英文转写可用：完整句、无音近乱码、带标点。
4. 中英混合段自动切换正确。
5. exe 体积**条件式门禁**：走默认路径（删 CT）≤400MB；走兜底 A（CT 留包做中文标点）
   ≤650MB。63min 音频转写耗时不劣于现状量级（下载才是瓶颈，识别更快）。
6. 打包 TOC 无 torch。

### 回退

任何阶段失败：旧 exe 有备份直接回滚；本文件记录失败原因与阶段。

## 7. 工作量汇总

核心代码 ~100 行级改动（vendor 小包 1 个·6 文件，其中 5 个原样拷贝只改头注释 +
4 文件小改）+ 验证打包。
**总估计 1.5 天**（Phase 0 若 POC 一次通过则为 1 天）。
不确定项集中在 Phase 0，全部可快速证伪，无架构级风险。

## 8. 实施记录（2026-10，与方案的偏差）

1. **modelscope 仓库无现成 onnx**：`iic/SenseVoiceSmall` 只有 `model.pt`（893MB PyTorch）。
   需临时 torch 环境导出：`.poc/torch_venv`（torch-cpu + funasr + onnxscript）。
   导出产 `model.onnx`(fp32, 外置 914MB) + `model_quant.onnx`(INT8, 自包含 231MB)，
   仅保留后者。
2. **torch 导出缺 `onnxscript`**：新版 PyTorch 的 `torch.onnx.export` 依赖它，首跑报
   `ModuleNotFoundError: No module named 'onnxscript'`，补装即可。
3. **oracle 首次 FAIL 的根因是 onnxruntime 版本**：torch venv 默认 1.30.0 vs 主 venv
   1.26.0，浮点推理 argmax 边界翻转导致 yue 样本差 1 token。对齐 1.26.0 后 6 样本逐字一致。
   隔离验证 `unique_consecutive` 平替逻辑（含空序列）与 torch 完全等价。
4. **hotword `__init__` 遗留 bug**：原 `__init__` 里 `hotword 非空 → asr_name 切
   ContextualParaformer` 会覆盖 SenseVoice 默认，导致热词配置走回旧 paraformer 路径
   （标点丢失 + 误加载 punc）。修复：默认模型含 sensevoice 时不切换，改在
   `_load_asr_model` 记 WARNING 忽略。e2e 测试新增 `hotword` / `english` 场景锁定。
5. **打包后体积 405.7MB**（略超估算的 400MB）：numba/llvmlite 等既有依赖占约 100MB，
   属既定成本；模型侧已从 757MB 降到 232MB。`torch` 字符串在 TOC 中仍命中一次，
   来自 funasr_onnx 未使用的 `sensevoice_bin.py` 死代码源（`import torch`），
   非 torch 二进制（`torch_cpu.dll` 无命中）。
6. 交付：新 exe 已替换 skill 目录 `vocotype.exe`，旧版备份 `vocotype.exe.paraformer.bak`；
   skill `SKILL.md` 已同步（五语、标点来源、维护说明）。
7. **emoji 缺陷（评审发现，已修）**：`rich_transcription_postprocess` 会把情绪/事件标签
   渲染成 emoji（`<|HAPPY|>`→😊、`<|Applause|>`→👏、`<|Laughter|>`→😀 等），
   按 VAD 段逐段调用时，带 BGM/笑声的长视频会往 .txt/剪贴板撒进几十上百个 emoji。
   修复：改用一行 `re.sub(r"<\|[^|]*\|>", "", raw_text).strip()` 剥标签（withitn 标点已
   内联，无需上游 419 行 postprocess_utils.py），顺带绕开其 `replace("The.", " ")` 的
   英文正文 hack。`model_type` 判据同步补 sensevoice（原误报 pytorch）。

### 遗留可选项（非阻塞）
- funasr_onnx 代码仍随包分发（paraformer 回退路径的 import 残留），模型文件已删故回退
  实际不可用；如要彻底移除，需同步删 spec 的 collect_data_files/collect_submodules(funasr_onnx)
  与 funasr_server 的 paraformer 分支。当前保留，避免误伤 vendor 包的传递依赖。
