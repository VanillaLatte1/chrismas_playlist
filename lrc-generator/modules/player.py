"""Browser lyric playback with speed controls, scrollable review and audio recovery."""
from __future__ import annotations

import base64
from collections.abc import Callable
from pathlib import Path

import streamlit as st

from modules.common import file_hash
from modules.lrc_writer import centiseconds, format_timestamp, prepare_export, review_token

ASSETS = Path(__file__).with_name("player_assets")
_player = st.components.v2.component(
    "lrc_sync_player",
    html=(ASSETS / "player.html").read_text(encoding="utf-8"),
    css=(ASSETS / "player.css").read_text(encoding="utf-8"),
    js=(ASSETS / "player.js").read_text(encoding="utf-8"),
)


def player_lyrics(result: dict, offset_ms: int = 0) -> list[dict]:
    """Preview exactly the exported LRC times, including centisecond rounding."""
    _, report = prepare_export(result, offset_ms)
    return [
        {"line": row["line"], "text": row["text"],
         "excluded": bool(row.get("reviewed_exclusion")),
         "start": centiseconds(row["effective_start"]) / 100 if row["exported"] else None,
         "timestamp": format_timestamp(row["effective_start"])[1:-1]
         if row["exported"] else "미확정"}
        for row in report["lines"]
    ]


@st.cache_data(show_spinner=False, max_entries=1)
def _audio_data_uri(path: str, size: int, modified_ns: int) -> str:
    # Metadata keys invalidate the cache when the source file changes. Preserve the
    # original PCM WAV: lossy preview encoding can introduce another timing offset.
    return "data:audio/wav;base64," + base64.b64encode(Path(path).read_bytes()).decode("ascii")


@st.cache_data(show_spinner=False, max_entries=64)
def _audio_hash(path: str, size: int, modified_ns: int) -> str:
    return file_hash(Path(path))


def playback_audio_path(result: dict, library: Path | None = None) -> Path | None:
    """Recover a cleaned cache only from a byte-identical retained recording."""
    path = Path(result["audio_path"])
    if path.is_file():
        return path
    expected_hash = result.get("source", {}).get("audio_sha256")
    if not expected_hash:
        return None
    library = library if library is not None else Path(__file__).resolve().parents[2] / "audio"
    for candidate in sorted(library.glob("*.wav")):
        info = candidate.stat()
        if _audio_hash(str(candidate), info.st_size, info.st_mtime_ns) == expected_hash:
            return candidate
    from modules.radio_bridge import retained_audio
    return retained_audio(Path(__file__).resolve().parents[1], result)


def render_sync_player(result: dict, *, offset_ms: int, key: str,
                       record_id: str = "loaded", saved_token: str | None = None,
                       draft_token: str | None = None, save_error: str | None = None,
                       save_response: dict | None = None,
                       on_save: Callable[[dict], None] | None = None) -> dict | None:
    try:
        audio_path = playback_audio_path(result)
        if audio_path is None:
            st.warning("재생할 원본 음원이 없습니다. 같은 음원으로 다시 분석하세요.")
            return
        lines = player_lyrics(result, offset_ms)
        info = audio_path.stat()
        audio_uri = _audio_data_uri(str(audio_path), info.st_size, info.st_mtime_ns)

        def save_changed():
            payload = st.session_state.get(key, {}).get("save")
            if payload is not None and on_save is not None:
                on_save(payload)

        response = _player(data={"audio": audio_uri, "lines": lines,
                                "duration": result.get("duration"),
                                "token": draft_token or review_token(result, offset_ms),
                                "record_id": record_id, "saved_token": saved_token,
                                "save_error": save_error, "save_response": save_response},
                           key=key, height="content", on_save_change=save_changed)
        return response.save
    except (ValueError, OSError) as exc:
        st.error(f"가사 플레이어를 준비할 수 없습니다: {exc}")
