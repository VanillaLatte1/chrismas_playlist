from __future__ import annotations

import sys
from pathlib import Path

from config import Settings
from modules.common import (
    PipelineError,
    digest,
    package_version,
    read_json,
    run_command,
    write_json,
)


def separate_vocals(audio: Path, audio_hash: str, settings: Settings, progress) -> tuple[Path, dict]:
    if not settings.separate:
        return audio, {"enabled": False, "cache_hit": False}
    try:
        import torch
    except (ImportError, OSError) as exc:
        raise PipelineError("Demucs/PyTorch 로딩 실패. requirements.txt를 다시 설치하세요: " + str(exc)) from exc

    # MPS does not implement every HTDemucs operation. CPU is a reliable Mac fallback.
    device = "cuda" if settings.device != "cpu" and torch.cuda.is_available() else "cpu"
    key = digest({"audio": audio_hash, "model": settings.demucs_model,
                  "demucs": package_version("demucs"), "device": device, "segment": 7, "v": 1})
    folder = settings.temp_dir / "separated" / key
    vocals = folder / settings.demucs_model / audio.stem / "vocals.wav"
    cached = read_json(folder / "complete.json")
    if cached and vocals.is_file() and vocals.stat().st_size > 44:
        return vocals, {**cached, "cache_hit": True}
    folder.mkdir(parents=True, exist_ok=True)
    progress(0, f"Demucs 보컬 분리 ({device}, 첫 실행 시 모델 다운로드)")
    args = [sys.executable, "-m", "demucs", "--two-stems", "vocals",
            "--segment", "7", "--shifts", "0", "-n", settings.demucs_model,
            "-d", device, "-o", str(folder), str(audio)]
    if package_version("demucs") != "4.0.1":
        args.extend(["--other-method", "none"])
    run_command(args, 7200)
    if not vocals.is_file():
        raise PipelineError("Demucs 실행 후 vocals.wav를 찾지 못했습니다.")
    meta = {"enabled": True, "device": device, "model": settings.demucs_model,
            "path": str(vocals), "version": package_version("demucs")}
    write_json(folder / "complete.json", meta)
    progress(1, "보컬 분리 완료")
    return vocals, {**meta, "cache_hit": False}
