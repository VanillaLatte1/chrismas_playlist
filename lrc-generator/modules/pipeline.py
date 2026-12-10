from __future__ import annotations

import platform
import shutil
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from filelock import FileLock, Timeout

from config import Settings
from modules.aligner import align_lyrics
from modules.common import (
    PipelineError,
    atomic_text,
    audio_duration,
    convert_wav,
    digest,
    file_hash,
    package_version,
    require_ffmpeg,
)
from modules.downloader import acquire_audio
from modules.lrc_writer import write_outputs
from modules.reviewer import automatic_review
from modules.separator import separate_vocals
from modules.transcriber import transcribe


def cache_lock(temp_dir: Path) -> FileLock:
    temp_dir.parent.mkdir(parents=True, exist_ok=True)
    return FileLock(str(temp_dir.parent / f".{temp_dir.name}.lrc.lock"), timeout=0)


def run_pipeline(source: str, lyrics: str, settings: Settings, metadata: dict | None = None,
                 progress=lambda percent, message: None) -> dict:
    if not lyrics.strip():
        raise PipelineError("원본 가사를 입력하세요.")
    require_ffmpeg()
    try:
        with cache_lock(settings.temp_dir):
            settings.temp_dir.mkdir(parents=True, exist_ok=True)
            atomic_text(settings.temp_dir / ".lrc-generator-cache", "lrc-generator-v1\n")
            progress(0, "음원 준비")
            source_info = acquire_audio(source, settings.temp_dir,
                                        lambda p, m: progress(int(p * 15), m))
            original_audio = Path(source_info["audio_path"])
            duration = audio_duration(original_audio)
            audio, separation = separate_vocals(original_audio, source_info["audio_sha256"], settings,
                                                lambda p, m: progress(15 + int(p * 30), m))
            progress(45, "분석용 모노 16 kHz WAV 준비")
            analysis_key = digest({"source": file_hash(audio), "conversion": "mono-16000-s16-v1"})
            analysis_audio = settings.temp_dir / "analysis" / f"{analysis_key}.wav"
            if not analysis_audio.is_file():
                convert_wav(audio, analysis_audio, mono=True)
            transcript = transcribe(analysis_audio, file_hash(analysis_audio), settings,
                                    lambda p, m: progress(48 + int(p * 27), m))
            progress(76, "원본 가사와 시간 순서 정렬")
            rows = align_lyrics(lyrics, transcript["words"], settings.confidence_threshold)
            tags = {key: source_info.get(key, "") for key in ("title", "artist", "album")}
            tags.update({k: v for k, v in (metadata or {}).items() if v is not None})
            result = {
                "schema_version": 1, "created_at": datetime.now(timezone.utc).isoformat(),
                "metadata": tags, "source": source_info, "duration": duration,
                "audio_path": str(original_audio), "analysis_audio_path": str(analysis_audio),
                "settings": {k: str(v) if isinstance(v, Path) else v for k, v in asdict(settings).items()},
                "separation": separation, "transcript": transcript, "lines": rows,
                "confidence_note": "문자 유사도·일치 비율·ASR 점수의 휴리스틱. 실제 정확도 확률이 아닙니다.",
                "timing_note": "첫 음절의 관측 가능한 단어/문자 시작 추정. 청취 검토가 필요합니다.",
                "versions": {name: package_version(name) for name in
                             ("faster-whisper", "ctranslate2", "demucs", "torch", "yt-dlp")},
            }
            result = automatic_review(result, settings, lambda p, m: progress(77 + int(p * 22), m))
            progress(100, "분석 및 자동 재검토 완료")
            return result
    except Timeout as exc:
        raise PipelineError("다른 분석 또는 캐시 정리가 실행 중입니다. 완료 후 다시 시도하세요.") from exc
    except MemoryError as exc:
        raise PipelineError("메모리가 부족합니다. 모델을 줄이고 보컬 분리를 해제하세요.") from exc


def cleanup_temp(temp_dir: Path, include_models: bool = False) -> list[str]:
    root = temp_dir.resolve()
    if temp_dir.is_symlink() or not (root / ".lrc-generator-cache").is_file():
        raise PipelineError("이 프로그램의 캐시 표시가 없는 폴더는 정리하지 않습니다.")
    if (root / ".lrc-generator-cache").read_text(encoding="utf-8").strip() != "lrc-generator-v1":
        raise PipelineError("캐시 표시가 올바르지 않습니다.")
    removed = []
    try:
        with cache_lock(root):
            for name in ["audio", "separated", "analysis", "transcripts", "review", "uploads"] + (["models"] if include_models else []):
                target = root / name
                if target.is_symlink() or (target.exists() and target.resolve().parent != root):
                    raise PipelineError(f"안전한 캐시 경로가 아닙니다: {name}")
                if target.is_dir():
                    # Reject junctions/symlinks anywhere in a cleanup target.
                    if any(p.is_symlink() or (hasattr(p, "is_junction") and p.is_junction()) for p in target.rglob("*")):
                        raise PipelineError(f"캐시 안에 링크가 있어 정리를 중단했습니다: {name}")
                    shutil.rmtree(target)
                    removed.append(name)
    except Timeout as exc:
        raise PipelineError("분석 실행 중에는 캐시를 정리할 수 없습니다.") from exc
    return removed


def environment_report() -> dict:
    import psutil

    from modules.transcriber import detect_device
    report = {"python": platform.python_version(), "platform": platform.platform(),
              "machine": platform.machine(), "free_ram_gb": round(psutil.virtual_memory().available / 2**30, 2),
              "ffmpeg": shutil.which("ffmpeg"), "ffprobe": shutil.which("ffprobe"),
              "javascript": shutil.which("deno") or shutil.which("node"),
              "packages": {name: package_version(name) for name in
                           ("faster-whisper", "ctranslate2", "demucs", "torch", "streamlit", "yt-dlp", "whisperx")}}
    try:
        report["asr_device"], report["asr_compute_type"] = detect_device()
        import torch
        report["torch_cuda"] = torch.cuda.is_available()
        report["torch_mps"] = torch.backends.mps.is_available()
    except Exception as exc:
        report["device_error"] = str(exc)
    return report


def export_result(result: dict, settings: Settings, name: str, offset_ms: int = 0):
    return write_outputs(result, settings.output_dir, name, offset_ms)
