"""L3 端到端测试：跑真实 `main.py transcribe` 子命令。

默认 ASR 已切换 SenseVoiceSmall（中英粤日韩五语，见 docs/sensevoice-migration-plan.md）。

需要外部依赖：
- 测试音频在 res/test/test1.mp3（中文）、res/test/en.mp3（英文）
- Volcengine 场景额外需要 env VOLC_APP_KEY + VOLC_ACCESS_KEY

不在 unittest discover 范围内：手动跑 `python test/test_e2e_real_audio.py [--scenarios <list>]`。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Optional


PROJECT_ROOT = Path(__file__).resolve().parents[1]
PYTHON = PROJECT_ROOT / ".venv" / "Scripts" / "python.exe"
if not PYTHON.exists():
    PYTHON = Path(sys.executable)
MAIN_PY = PROJECT_ROOT / "main.py"
AUDIO = PROJECT_ROOT / "res" / "test" / "test1.mp3"
EN_AUDIO = PROJECT_ROOT / "res" / "test" / "en.mp3"


def _write_config(work_dir: Path, name: str, config: dict) -> Path:
    """把 config dict 写到 work_dir/name.json 并返回路径。"""
    p = work_dir / f"{name}.json"
    p.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def _run_transcribe(
    config_path: Optional[Path], out_path: Path, audio: Path = AUDIO
) -> tuple[int, str, str]:
    cmd = [str(PYTHON), str(MAIN_PY), "transcribe", str(audio), "-o", str(out_path)]
    if config_path is not None:
        cmd += ["--config", str(config_path)]
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", env=env)
    return proc.returncode, proc.stdout, proc.stderr


def _read_output(out_path: Path) -> str:
    if not out_path.exists():
        return "<NO OUTPUT FILE>"
    return out_path.read_text(encoding="utf-8").strip()


# ---------- 场景 ----------


def scenario_replacements(work_dir: Path) -> bool:
    """场景 1：仅替换词典。不下载新模型、最轻量。"""
    print("\n" + "=" * 60)
    print("SCENARIO 1: replacements only (no model download)")
    print("=" * 60)

    cfg = _write_config(work_dir, "replace", {
        "backend": "funasr",
        "replacements": [
            {"from": "英雄", "to": "<HERO>"},
            {"from": "升级", "to": "升 级"},
        ],
    })
    out = work_dir / "replace.txt"
    rc, _stdout, stderr = _run_transcribe(cfg, out)
    text = _read_output(out)
    print(f"exit code   : {rc}")
    print(f"transcribed : {text}")

    ok = rc == 0 and "<HERO>" in text and "升 级" in text
    print(f"verdict     : {'PASS' if ok else 'FAIL'}  (期望含 <HERO> 与 '升 级')")
    if not ok and stderr:
        print(f"stderr (tail):\n{stderr[-500:]}")
    return ok


def scenario_hotword_ignored(work_dir: Path) -> bool:
    """场景 2：SenseVoice 下热词被忽略（不下载 ContextualParaformer，仅 WARNING）。"""
    print("\n" + "=" * 60)
    print("SCENARIO 2: SenseVoice + hotword（热词被忽略，无 contextual 下载）")
    print("=" * 60)

    # baseline：默认配置（SenseVoice，无热词）
    print("\n[baseline] 默认配置（SenseVoice）...")
    baseline_out = work_dir / "sv_baseline.txt"
    rc1, _, stderr1 = _run_transcribe(None, baseline_out)
    baseline_text = _read_output(baseline_out)
    print(f"  exit: {rc1} | text: {baseline_text}")

    # with hotword
    print("\n[hotword] 配置 asr.hotword='英雄 升级'（SenseVoice 应忽略）...")
    cfg = _write_config(work_dir, "sv_hot", {
        "backend": "funasr",
        "asr": {"hotword": "英雄 升级"},
    })
    hot_out = work_dir / "sv_hot.txt"
    rc2, _stdout2, stderr2 = _run_transcribe(cfg, hot_out)
    hot_text = _read_output(hot_out)
    print(f"  exit: {rc2} | text: {hot_text}")

    # 关键日志校验：SenseVoice 不支持热词，应记 WARNING 且不下载 contextual
    warn_seen = "不支持热词" in stderr2
    no_contextual = ("ContextualParaformer" not in stderr2) and ("contextual" not in stderr2)
    print(f"\n关键日志检测: '不支持热词' 出现在 stderr = {warn_seen}")
    print(f"             : 无 ContextualParaformer 下载 = {no_contextual}")

    ok = rc1 == 0 and rc2 == 0 and warn_seen and no_contextual
    print(f"verdict     : {'PASS' if ok else 'FAIL'}  (期望两次 exit=0 + 热词忽略 WARNING + 无 contextual 下载)")
    if not ok:
        if stderr2:
            print(f"hotword stderr (tail):\n{stderr2[-500:]}")
    return ok


def scenario_english(work_dir: Path) -> bool:
    """场景 4：英文识别（SenseVoice 五语），断言英文文本 + 句末标点。"""
    print("\n" + "=" * 60)
    print("SCENARIO 4: English transcription (SenseVoice)")
    print("=" * 60)

    out = work_dir / "en.txt"
    rc, _stdout, stderr = _run_transcribe(None, out, audio=EN_AUDIO)
    text = _read_output(out)
    print(f"exit code   : {rc}")
    print(f"transcribed : {text}")

    # SenseVoice 英文样本官方参考：含 "presented him with" 与数字 "50"，句末带标点
    lower = text.lower()
    ok = (
        rc == 0
        and "presented him with" in lower
        and "50" in text
        and text.rstrip().endswith(".")
    )
    print(f"verdict     : {'PASS' if ok else 'FAIL'}  (期望含英文句子、数字 50、句末句号)")
    if not ok and stderr:
        print(f"stderr (tail):\n{stderr[-500:]}")
    return ok


def scenario_volcengine_hotword(work_dir: Path) -> bool:
    """场景 3：Volcengine 后端 + 热词。需 env VOLC_APP_KEY + VOLC_ACCESS_KEY。"""
    print("\n" + "=" * 60)
    print("SCENARIO 3: Volcengine + hotword (cloud, requires env VOLC_APP_KEY/VOLC_ACCESS_KEY)")
    print("=" * 60)

    app_key = os.environ.get("VOLC_APP_KEY")
    access_key = os.environ.get("VOLC_ACCESS_KEY")
    if not app_key or not access_key:
        print("SKIP: env VOLC_APP_KEY / VOLC_ACCESS_KEY 未设置")
        return True  # skip ≠ fail

    cfg = _write_config(work_dir, "volc_hot", {
        "backend": "volcengine",
        "volcengine": {"app_key": app_key, "access_key": access_key},
        "asr": {"hotword": "英雄 升级"},
        "logging": {"level": "DEBUG"},
    })
    out = work_dir / "volc_hot.txt"
    rc, _stdout, stderr = _run_transcribe(cfg, out)
    text = _read_output(out)
    print(f"exit code   : {rc}")
    print(f"transcribed : {text}")

    log_seen = "注入" in stderr and "上下文热词" in stderr
    print(f"关键日志检测: '注入 N 个上下文热词' 出现在 stderr = {log_seen}")

    ok = rc == 0
    print(f"verdict     : {'PASS' if ok else 'FAIL'}  (期望 exit=0；日志检测仅供参考，可能未到 DEBUG 级别)")
    if not ok and stderr:
        print(f"stderr (tail):\n{stderr[-500:]}")
    return ok


# ---------- 主流程 ----------


ALL_SCENARIOS = {
    "replace": scenario_replacements,
    "hotword": scenario_hotword_ignored,
    "english": scenario_english,
    "volc": scenario_volcengine_hotword,
}


def main():
    parser = argparse.ArgumentParser(description="E2E 真实音频测试")
    parser.add_argument(
        "--scenarios",
        default=",".join(ALL_SCENARIOS.keys()),
        help=f"逗号分隔的场景列表，可选: {','.join(ALL_SCENARIOS.keys())}（默认全跑）",
    )
    parser.add_argument(
        "--keep-temp",
        action="store_true",
        help="保留临时工作目录（默认跑完删除）",
    )
    args = parser.parse_args()

    if not AUDIO.exists():
        print(f"ERROR: 测试音频不存在: {AUDIO}", file=sys.stderr)
        sys.exit(1)
    if not MAIN_PY.exists():
        print(f"ERROR: main.py 不存在: {MAIN_PY}", file=sys.stderr)
        sys.exit(1)

    requested = [s.strip() for s in args.scenarios.split(",") if s.strip()]
    unknown = [s for s in requested if s not in ALL_SCENARIOS]
    if unknown:
        print(f"ERROR: 未知场景 {unknown}; 可选: {list(ALL_SCENARIOS.keys())}", file=sys.stderr)
        sys.exit(2)

    work_dir = Path(tempfile.mkdtemp(prefix="vocotype_e2e_"))
    print(f"工作目录: {work_dir}")
    print(f"测试音频: {AUDIO}")
    print(f"Python  : {PYTHON}")

    results: dict[str, bool] = {}
    try:
        for name in requested:
            results[name] = ALL_SCENARIOS[name](work_dir)
    finally:
        if not args.keep_temp:
            shutil.rmtree(work_dir, ignore_errors=True)
        else:
            print(f"\n(已保留工作目录: {work_dir})")

    print("\n" + "=" * 60)
    print("汇总")
    print("=" * 60)
    for name, ok in results.items():
        print(f"  {name:10s} : {'PASS' if ok else 'FAIL'}")

    all_ok = all(results.values())
    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    main()
