from __future__ import annotations

import re
import shutil
import tempfile
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from config import CACHE_VERSION
from modules.common import PipelineError, convert_wav, digest, file_hash, read_json, write_json


def canonical_youtube_url(url: str) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or parsed.username or parsed.password:
        raise PipelineError("올바른 YouTube URL을 입력하세요.")
    host = (parsed.hostname or "").lower()
    if host == "youtu.be":
        video_id = parsed.path.strip("/").split("/")[0]
    elif host in {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}:
        parts = parsed.path.strip("/").split("/")
        video_id = (parts[1] if len(parts) == 2 and parts[0] in {"shorts", "embed", "live"}
                    else parse_qs(parsed.query).get("v", [""])[0])
    else:
        raise PipelineError("YouTube URL만 지원합니다. 다른 음원은 로컬 파일로 입력하세요.")
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        raise PipelineError("YouTube 영상 ID를 찾지 못했습니다.")
    return f"https://www.youtube.com/watch?v={video_id}"


def acquire_audio(source: str, cache_dir: Path, progress=lambda fraction, message: None) -> dict:
    is_url = source.lower().startswith(("http://", "https://"))
    canonical = canonical_youtube_url(source) if is_url else None
    path = None if is_url else Path(source).expanduser().resolve()
    if path is not None and (not path.is_file() or path.suffix.lower() not in {".mp3", ".m4a", ".wav"}):
        raise PipelineError("존재하는 MP3, M4A, WAV 파일을 선택하세요.")
    identity = canonical if is_url else file_hash(path)
    key = digest({"version": CACHE_VERSION, "source": identity, "conversion": "stereo-44100-s16"})
    folder = cache_dir / "audio" / key
    target, manifest = folder / "audio.wav", folder / "source.json"
    saved = read_json(manifest)
    if (saved and target.is_file() and target.stat().st_size > 44
            and file_hash(target) == saved.get("audio_sha256")):
        progress(1, "기존 음원 캐시 사용")
        return {**saved, "audio_path": str(target), "cache_hit": True}
    folder.mkdir(parents=True, exist_ok=True)
    title = path.stem if path else ""
    meta = {"title": title, "artist": "", "album": "", "source": canonical or path.name}
    if is_url:
        import yt_dlp

        with tempfile.TemporaryDirectory(prefix="download-", dir=folder) as directory:
            def hook(event):
                total = event.get("total_bytes") or event.get("total_bytes_estimate")
                if total:
                    progress(min(0.9, event.get("downloaded_bytes", 0) / total * 0.9), "음원 다운로드")

            options = {
                "format": "bestaudio/best", "noplaylist": True, "quiet": True,
                "outtmpl": str(Path(directory) / "source.%(ext)s"), "socket_timeout": 30,
                "retries": 2, "fragment_retries": 2, "progress_hooks": [hook],
                "noprogress": True,
                "match_filter": lambda info, **kwargs: "실시간 방송은 지원하지 않습니다." if info.get("is_live") else None,
                "js_runtimes": {name: {} for name in ("deno", "node") if shutil.which(name)},
            }
            try:
                with yt_dlp.YoutubeDL(options) as downloader:
                    info = downloader.extract_info(canonical, download=True)
                    if not info or info.get("is_live"):
                        raise PipelineError("실시간 방송은 지원하지 않습니다.")
                    downloaded = Path(downloader.prepare_filename(info))
                if not downloaded.is_file():
                    raise PipelineError("다운로드한 음원 파일을 찾지 못했습니다.")
                convert_wav(downloaded, target)
                meta.update(title=info.get("track") or info.get("title") or "",
                            artist=info.get("artist") or "", album=info.get("album") or "")
            except yt_dlp.utils.DownloadError as exc:
                raise PipelineError(
                    "YouTube 음원 추출에 실패했습니다. 사용 권한이 있는 로컬 MP3/M4A/WAV를 입력하세요. "
                    "yt-dlp 업데이트와 Node/Deno 설치도 확인하세요.\n" + str(exc)[-1500:]
                ) from exc
    else:
        convert_wav(path, target)
    meta["audio_sha256"] = file_hash(target)
    write_json(manifest, meta)
    progress(1, "WAV 변환 완료")
    return {**meta, "audio_path": str(target), "cache_hit": False}
