from __future__ import annotations

import gc
import importlib.util
import os
import sys
import tempfile
import wave
from pathlib import Path

from config import ROOT, Settings
from modules.aligner import validate_words
from modules.common import (
    PipelineError,
    digest,
    package_version,
    read_json,
    run_command,
    write_json,
)


def detect_device(requested: str = "auto") -> tuple[str, str]:
    try:
        import ctranslate2
    except (ImportError, OSError) as exc:
        raise PipelineError("CTranslate2 로딩 실패. requirements.txt를 다시 설치하세요: " + str(exc)) from exc

    try:
        cuda = ctranslate2.get_cuda_device_count() > 0
    except RuntimeError:
        cuda = False
    if requested == "cuda" and not cuda:
        raise PipelineError("사용 가능한 NVIDIA CUDA 장치가 없습니다. --device cpu를 사용하세요.")
    device = "cuda" if requested != "cpu" and cuda else "cpu"
    try:
        supported = ctranslate2.get_supported_compute_types(device)
    except RuntimeError as exc:
        if requested == "auto":
            device = "cpu"
            supported = ctranslate2.get_supported_compute_types(device)
        else:
            raise PipelineError("CUDA 라이브러리 확인 실패. --device cpu를 사용하세요.") from exc
    preferred = "float16" if device == "cuda" else "int8"
    return device, preferred if preferred in supported else "float32"


def _whisperx_interpreter(settings: Settings) -> str | None:
    configured = settings.whisperx_python or os.environ.get("WHISPERX_PYTHON", "")
    if configured:
        return str(Path(configured).expanduser().resolve())
    local = ROOT / ".venv-whisperx" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if local.is_file():
        return str(local)
    return sys.executable if importlib.util.find_spec("whisperx") else None


def refine_with_whisperx(result: dict, audio: Path, settings: Settings, progress) -> dict:
    if not settings.whisperx:
        result["whisperx"] = {"status": "disabled"}
        return result
    executable = _whisperx_interpreter(settings)
    if not executable:
        result["whisperx"] = {"status": "fallback", "reason": "WhisperX 별도 환경 미설치"}
        return result
    progress(0.9, "WhisperX 한국어 정렬 모델 확인 및 단어 정렬")
    try:
        with tempfile.TemporaryDirectory(prefix="whisperx-", dir=settings.temp_dir) as directory:
            request, response = Path(directory) / "request.json", Path(directory) / "response.json"
            write_json(request, {"audio": str(audio), "segments": result["segments"],
                                 "language": settings.language, "device": result["device"]})
            run_command([executable, str(ROOT / "modules" / "whisperx_worker.py"),
                         str(request), str(response)], 1800)
            aligned = read_json(response)
        if not aligned or not aligned.get("words"):
            raise PipelineError("WhisperX에서 유효한 단어 정렬을 반환하지 않았습니다.")
        validate_words(aligned["words"])
        # Strict completeness is deliberate: missing aligned tokens must not silently
        # disappear and shift a chorus. Preserve the entire original fallback instead.
        from modules.aligner import normalize
        expected = normalize("".join(segment["text"] for segment in result["segments"]))
        actual = normalize("".join(word["text"] for word in aligned["words"]))
        if actual != expected or not aligned.get("complete"):
            raise PipelineError("WhisperX 정렬에 누락된 단어가 있어 원래 단어 시간을 유지합니다.")
        result["words"] = aligned["words"]
        result["whisperx"] = {"status": "aligned", "model": aligned["model"],
                              "version": aligned["version"]}
    except (PipelineError, ValueError, KeyError, TypeError, OSError) as exc:
        result["whisperx"] = {"status": "fallback", "reason": str(exc)[-1500:]}
    return result


def transcribe(audio: Path, audio_hash: str, settings: Settings, progress) -> dict:
    device, default_compute = detect_device(settings.device)
    compute = default_compute if settings.compute_type == "auto" else settings.compute_type
    key = digest({"audio": audio_hash, "model": settings.model, "language": settings.language,
                  "device": device, "compute": compute, "vad": settings.vad,
                  "beam": settings.beam_size, "faster_whisper": package_version("faster-whisper"),
                  "ctranslate2": package_version("ctranslate2"), "v": 1})
    cache = settings.temp_dir / "transcripts" / f"{key}.json"
    result = read_json(cache)
    if result is not None:
        try:
            validate_words(result["words"])
            result["cache_hit"] = True
        except (ValueError, KeyError, TypeError):
            result = None
    if result is None:
        from faster_whisper import WhisperModel

        model = None
        try:
            progress(0, f"Whisper {settings.model} 로딩 ({device}/{compute})")
            model = WhisperModel(settings.model, device=device, compute_type=compute,
                                 cpu_threads=min(8, os.cpu_count() or 4), num_workers=1,
                                 download_root=str(settings.temp_dir / "models" / "whisper"))
            segments, info = model.transcribe(
                str(audio), language=settings.language, word_timestamps=True,
                vad_filter=settings.vad, beam_size=settings.beam_size,
                condition_on_previous_text=False, temperature=0.0,
            )
            result = {"model": settings.model, "language": info.language, "device": device,
                      "compute_type": compute, "duration": info.duration, "words": [],
                      "segments": [], "cache_hit": False}
            for segment in segments:
                result["segments"].append({"start": segment.start, "end": segment.end,
                                           "text": segment.text})
                for word in segment.words or []:
                    if word.end > word.start:
                        result["words"].append({"text": word.word, "start": word.start,
                                                "end": word.end, "probability": word.probability,
                                                "source": "faster-whisper"})
                progress(min(0.85, segment.end / max(info.duration, 1) * 0.85), "단어 타임스탬프 추출")
            validate_words(result["words"])
            write_json(cache, result)
        except Exception as exc:
            message = str(exc)
            if isinstance(exc, MemoryError) or any(s in message.lower() for s in ("out of memory", "bad allocation")):
                message = "메모리가 부족합니다. --model small --device cpu 또는 --no-separate를 사용하세요. " + message
            elif device == "cuda":
                message = "CUDA 12/cuDNN 9 설치를 확인하거나 --device cpu를 사용하세요. " + message
            raise PipelineError("음성 인식 실패: " + message) from exc
        finally:
            del model
            gc.collect()
    if settings.whisperx:
        executable = _whisperx_interpreter(settings)
        signature = None
        if executable and Path(executable).is_file():
            stat = Path(executable).stat()
            signature = (executable, stat.st_mtime_ns, stat.st_size)
        xcache = settings.temp_dir / "transcripts" / f"{key}-wx-{digest(signature)[:12]}.json"
        refined = read_json(xcache)
        if refined and refined.get("whisperx", {}).get("status") == "aligned":
            try:
                validate_words(refined["words"])
                return {**refined, "cache_hit": True}
            except (KeyError, ValueError, TypeError):
                pass
        result = refine_with_whisperx(result, audio, settings, progress)
        if result["whisperx"]["status"] == "aligned":
            write_json(xcache, result)
    else:
        result["whisperx"] = {"status": "disabled"}
    progress(1, "타임스탬프 추출 완료")
    return result


def load_mono_pcm(audio: Path):
    """Read our FFmpeg-generated PCM without another decoder/model dependency."""
    import numpy as np

    with wave.open(str(audio), "rb") as stream:
        if (stream.getnchannels(), stream.getsampwidth(), stream.getframerate()) != (1, 2, 16000):
            raise PipelineError("재검토 음원은 mono/16 kHz/16-bit WAV여야 합니다.")
        return np.frombuffer(stream.readframes(stream.getnframes()), dtype="<i2").astype(np.float32) / 32768


def transcribe_regions(sources: dict[str, Path], windows: list[dict], settings: Settings,
                       progress=lambda p, m: None) -> dict[str, list[dict]]:
    """Retry bounded clips without lyric prompts; keep each source independent."""
    from modules.common import file_hash

    device, default_compute = detect_device(settings.device)
    compute = default_compute if settings.compute_type == "auto" else settings.compute_type
    output, model = {}, None
    total = max(1, len(sources) * len(windows))
    try:
        for source_number, (name, path) in enumerate(sources.items()):
            audio, audio_hash = None, file_hash(path)
            output[name] = []
            for number, window in enumerate(windows):
                key = digest({"audio": audio_hash, "window": window, "model": settings.model,
                              "language": settings.language, "device": device, "compute": compute,
                              "beam": settings.beam_size, "version": package_version("faster-whisper"),
                              "ctranslate2": package_version("ctranslate2"), "review_asr": 1})
                cache = settings.temp_dir / "review" / "regions" / f"{key}.json"
                item = read_json(cache)
                if item:
                    try:
                        validate_words(item["words"])
                    except (KeyError, TypeError, ValueError):
                        item = None
                progress((source_number * len(windows) + number) / total,
                         f"누락 구간 재인식 · {name} {number + 1}/{len(windows)}")
                if item is None:
                    if model is None:
                        from faster_whisper import WhisperModel

                        model = WhisperModel(settings.model, device=device, compute_type=compute,
                                             cpu_threads=min(8, os.cpu_count() or 4), num_workers=1,
                                             download_root=str(settings.temp_dir / "models" / "whisper"))
                    if audio is None:
                        audio = load_mono_pcm(path)
                    start, end = window["start"], window["end"]
                    segments, _ = model.transcribe(audio[int(start * 16000):int(end * 16000)],
                        language=settings.language, word_timestamps=True, vad_filter=False,
                        condition_on_previous_text=False, temperature=0.0, beam_size=settings.beam_size)
                    item = {"window": window, "words": [], "segments": []}
                    for segment in segments:
                        item["segments"].append({"start": start + segment.start, "end": start + segment.end,
                                                 "text": segment.text})
                        item["words"].extend({"text": w.word, "start": round(start + w.start, 4),
                            "end": round(start + w.end, 4), "probability": w.probability,
                            "source": "regional_faster_whisper"}
                            for w in segment.words or [] if w.end > w.start)
                    validate_words(item["words"])
                    write_json(cache, item)
                output[name].append(item)
        progress(1, "누락 구간 재인식 완료")
        return output
    except (RuntimeError, OSError, ValueError, MemoryError) as exc:
        raise PipelineError("구간 재인식 실패: " + str(exc)[-1500:]) from exc
    finally:
        del model
        gc.collect()
