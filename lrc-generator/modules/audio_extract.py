"""Local file clipping. No lyric analysis, model loading or network inputs."""
from __future__ import annotations

import json
import math
import re
import uuid
from pathlib import Path

from modules.common import PipelineError, require_ffmpeg, run_command

FORMATS = {"mp3": ["-c:a", "libmp3lame", "-b:a", "128k"],
           "wav": ["-c:a", "pcm_s16le"]}
INPUT_TYPES = ("mp3", "wav", "m4a", "aac", "flac", "ogg", "webm", "mp4", "mov", "mkv")
LOCAL_INPUT = ["-protocol_whitelist", "file", "-format_whitelist",
               "wav,mp3,aac,flac,ogg,mov,mp4,m4a,3gp,3g2,mj2,matroska,webm"]


def format_time(ms: int) -> str:
    seconds, remainder = divmod(ms, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}" + (f".{remainder:03}" if remainder else "")


def parse_time(text: str) -> int:
    value = text.strip()
    if not re.fullmatch(r"[0-9]{1,5}(?::[0-5]?[0-9]){0,2}(?:\.[0-9]{1,3})?", value):
        raise PipelineError("시간은 시:분:초 또는 분:초로 입력해 주세요. 소수점은 세 자리까지 가능합니다.")
    whole, _, decimal = value.partition(".")
    seconds = 0
    for part in whole.split(":"):
        seconds = seconds * 60 + int(part)
    return seconds * 1000 + int(decimal.ljust(3, "0"))


def validate_range(start: int, end: int, duration: int) -> None:
    if start < 0 or end > duration:
        raise PipelineError(f"시간은 00:00:00부터 {format_time(duration)} 사이로 입력해 주세요.")
    if start >= end:
        raise PipelineError("끝 지점은 시작 지점보다 뒤여야 합니다.")


def probe_duration(path: Path) -> int:
    if (path.suffix.lower().lstrip(".") not in INPUT_TYPES or path.drive.startswith("\\\\")
            or not path.is_file()):
        raise PipelineError("PC에 저장된 오디오 또는 동영상 파일을 선택해 주세요.")
    require_ffmpeg()
    try:
        info = json.loads(run_command([
            "ffprobe", "-v", "error", *LOCAL_INPUT, "-select_streams", "a:0",
            "-show_entries", "stream=index,duration:format=duration", "-of", "json",
            str(path.resolve())], timeout=60))
        stream = info["streams"][0]
        seconds = float(stream.get("duration") or info["format"]["duration"])
        if not math.isfinite(seconds) or not 0 < seconds < 86400:
            raise ValueError
        return max(1, round(seconds * 1000))
    except (PipelineError, KeyError, IndexError, ValueError, TypeError) as exc:
        raise PipelineError("음원 길이를 확인할 수 없습니다. 소리가 포함된 정상 파일인지 확인해 주세요.") from exc


def export_clip(source: Path, directory: Path, title: str, start: int, end: int, fmt: str) -> Path:
    if fmt not in FORMATS:
        raise PipelineError("MP3 또는 WAV 형식을 선택해 주세요.")
    validate_range(start, end, probe_duration(source))
    directory.mkdir(parents=True, exist_ok=True)
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", title).strip(" .")[:55] or "clip"
    times = "-".join(format_time(t).replace(":", "") for t in (start, end))
    target = directory / f"{name}_{times}_{uuid.uuid4().hex[:8]}.{fmt}"
    partial = target.with_suffix(".partial." + fmt)
    try:
        # Input seeking avoids decoding hours of audio before a short selection.
        run_command(["ffmpeg", "-nostdin", "-v", "error", "-n", *LOCAL_INPUT,
                     "-ss", f"{start / 1000:.3f}", "-i", str(source.resolve()),
                     "-t", f"{(end - start) / 1000:.3f}", "-map", "0:a:0", "-map_metadata", "-1",
                     "-map_chapters", "-1", "-ar", "44100", "-ac", "2", *FORMATS[fmt],
                     str(partial)])
        if abs(probe_duration(partial) - (end - start)) > 150:
            raise PipelineError("추출 길이가 선택한 구간과 다릅니다. 원본 파일과 구간을 확인해 주세요.")
        partial.replace(target)
        return target
    finally:
        partial.unlink(missing_ok=True)
