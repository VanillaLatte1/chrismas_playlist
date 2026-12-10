from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any


class PipelineError(RuntimeError):
    """Actionable pipeline failure safe to display in the local interface."""


def package_version(name: str) -> str:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "not-installed"


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def file_hash(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def write_json(path: Path, value: Any) -> None:
    atomic_text(path, json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False))


def read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def run_command(args: list[str], timeout: int = 3600) -> str:
    try:
        result = subprocess.run(
            args, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, check=False,
            env={**os.environ, "PYTHONUTF8": "1"},
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except FileNotFoundError as exc:
        raise PipelineError(f"실행 파일을 찾지 못했습니다: {args[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise PipelineError(f"처리 시간 제한({timeout}초)을 초과했습니다: {args[0]}") from exc
    if result.returncode:
        detail = (result.stderr or result.stdout)[-2500:]
        if any(s in detail.lower() for s in ["out of memory", "bad allocation", "cannot allocate"]):
            detail = "메모리가 부족합니다. small/base 모델, CPU, 보컬 분리 해제를 시도하세요.\n" + detail
        raise PipelineError(f"{Path(args[0]).name} 실행 실패 ({result.returncode})\n{detail}")
    return result.stdout


def require_ffmpeg() -> None:
    missing = [name for name in ("ffmpeg", "ffprobe") if not shutil.which(name)]
    if missing:
        raise PipelineError(f"{', '.join(missing)}가 PATH에 없습니다. README의 FFmpeg 설치를 확인하세요.")


def audio_duration(path: Path) -> float:
    result = run_command(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=noprint_wrappers=1:nokey=1", str(path)], 60)
    try:
        value = float(result.strip())
        if not 0 < value < 86400:
            raise ValueError
        return value
    except ValueError as exc:
        raise PipelineError("유효한 음원 길이를 읽지 못했습니다.") from exc


def convert_wav(source: Path, target: Path, *, mono: bool = False) -> Path:
    require_ffmpeg()
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.stem + ".partial.wav")
    try:
        run_command(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(source),
                     "-vn", "-ac", "1" if mono else "2", "-ar", "16000" if mono else "44100",
                     "-c:a", "pcm_s16le", str(partial)])
        audio_duration(partial)
        os.replace(partial, target)
    finally:
        partial.unlink(missing_ok=True)
    return target
