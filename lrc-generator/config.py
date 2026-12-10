"""Shared CLI/UI configuration. No model is loaded at import time."""
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CACHE_VERSION = 1


@dataclass(frozen=True)
class Settings:
    model: str = "large-v3"
    language: str = "ko"
    device: str = "auto"
    compute_type: str = "auto"
    separate: bool = True
    demucs_model: str = "htdemucs"
    whisperx: bool = True
    whisperx_python: str = ""
    vad: bool = False  # Speech VAD can discard quiet/sustained singing.
    beam_size: int = 5
    confidence_threshold: float = 0.82
    auto_review: bool = True
    temp_dir: Path = ROOT / "temp"
    output_dir: Path = ROOT / "output"

    def __post_init__(self):
        if self.device not in {"auto", "cpu", "cuda"}:
            raise ValueError("장치는 auto, cpu, cuda 중 하나여야 합니다.")
        if not 0.5 <= self.confidence_threshold <= 1:
            raise ValueError("신뢰도 기준은 0.5~1 범위여야 합니다.")
        if self.beam_size < 1:
            raise ValueError("beam_size는 1 이상이어야 합니다.")
