import shutil
import wave
from pathlib import Path

import pytest

from modules.audio_extract import (
    export_clip,
    format_time,
    parse_time,
    probe_duration,
    validate_range,
)
from modules.common import PipelineError


@pytest.mark.parametrize(("text", "ms"), [
    ("0", 0), ("01:02.3", 62300), ("1:23:45.678", 5025678), ("180:00", 10800000),
    ("03:00:00", 10800000), ("70.005", 70005),
])
def test_times(text, ms):
    assert parse_time(text) == ms
    assert parse_time(format_time(ms)) == ms


@pytest.mark.parametrize("text", ["", "-2", "1:60", "0:60:00", "abc", "1:1:1:1", "2.1234", "NaN"])
def test_invalid_time(text):
    with pytest.raises(PipelineError):
        parse_time(text)


@pytest.mark.parametrize(("a", "b"), [(0, 0), (-1, 2), (5, 4), (1, 10001)])
def test_invalid_range(a, b):
    with pytest.raises(PipelineError):
        validate_range(a, b, 10000)


def silent(path, seconds=4):
    with wave.open(str(path), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(8000)
        stream.writeframes(bytes(seconds * 16000))


requires_ffmpeg = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
                                     reason="FFmpeg unavailable")


@requires_ffmpeg
def test_export_and_safety(tmp_path):
    src = tmp_path / "원본.wav"
    silent(src)
    before = src.read_bytes()
    assert probe_duration(src) == 4000
    for fmt in ("mp3", "wav"):
        clip = export_clip(src, tmp_path, "묵상", 750, 2250, fmt)
        assert clip.suffix == "." + fmt
        assert abs(probe_duration(clip) - 1500) <= 80
        assert export_clip(src, tmp_path, "묵상", 750, 2250, fmt) != clip
    assert before == src.read_bytes()
    with pytest.raises(PipelineError):
        export_clip(src, tmp_path, "invalid", 0, 5000, "wav")
    with pytest.raises(PipelineError):
        export_clip(src, tmp_path, "invalid", 0, 2000, "exe")
    assert not list(tmp_path.glob("*.partial*"))


@requires_ffmpeg
def test_reject_non_audio_and_urls(tmp_path):
    src = tmp_path / "bad.mp3"
    src.write_bytes(b"invalid audio")
    with pytest.raises(PipelineError):
        probe_duration(src)
    with pytest.raises(PipelineError):
        probe_duration(Path("https://example.invalid/not-local.mp3"))


@requires_ffmpeg
def test_direct_file_selection_and_clip_workspace(tmp_path, monkeypatch):
    import sys

    import streamlit as st
    from streamlit.testing.v1 import AppTest

    from modules import clip_ui

    if sys.platform != "win32":
        pytest.skip("Windows file selection")
    src = tmp_path / "local.wav"
    silent(src)
    option = st.get_option
    monkeypatch.setattr(st, "get_option", lambda k: "127.0.0.1" if k == "server.address" else option(k))
    monkeypatch.setattr(clip_ui, "_choose_file", lambda: str(src))
    monkeypatch.setattr(clip_ui, "ROOT", tmp_path)
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py")).run(timeout=20)
    app.session_state["workspace_tab"] = "음원 추출"
    app.run(timeout=20)
    app.button(key="clip_open").click().run(timeout=20)
    assert not app.exception
    assert app.text_input(key="clip_end").value == "00:00:04"
    app.text_input(key="clip_start").set_value("00:02").run(timeout=20)
    app.radio(key="clip_format").set_value("WAV").run(timeout=20)
    next(b for b in app.button if b.label == "음원 추출").click().run(timeout=20)
    assert not app.exception and not app.error
    assert probe_duration(next((tmp_path / "output" / "clips").glob("*.wav"))) == 2000
    assert probe_duration(src) == 4000
    assert "result" not in app.session_state
    next(b for b in app.button if b.label == "파일 변경").click().run(timeout=20)
    assert "clip_source" not in app.session_state
