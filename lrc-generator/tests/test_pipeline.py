import json
import math
import wave
from pathlib import Path

import pytest

from config import Settings
from modules.common import PipelineError, atomic_text, require_ffmpeg
from modules.downloader import acquire_audio, canonical_youtube_url
from modules.pipeline import cache_lock, cleanup_temp, run_pipeline
from modules.transcriber import refine_with_whisperx


@pytest.mark.parametrize("url", ["https://youtu.be/_RRHcSpqkMo?t=5", "https://www.youtube.com/watch?v=_RRHcSpqkMo&list=xxx",
                                "https://youtube.com/shorts/_RRHcSpqkMo"])
def test_canonical_video_identity(url):
    assert canonical_youtube_url(url) == "https://www.youtube.com/watch?v=_RRHcSpqkMo"


@pytest.mark.parametrize("url", ["https://evil.example/watch?v=_RRHcSpqkMo", "file:///etc/passwd", "https://youtube.com.evil/watch?v=_RRHcSpqkMo"])
def test_non_youtube_rejected(url):
    with pytest.raises(PipelineError):
        canonical_youtube_url(url)


def test_missing_ffmpeg_is_actionable(monkeypatch):
    monkeypatch.setattr("modules.common.shutil.which", lambda name: None)
    with pytest.raises(PipelineError, match="FFmpeg"):
        require_ffmpeg()


def test_cleanup_is_bounded_and_preserves_outputs_models(tmp_path):
    cache = tmp_path / "cache"
    atomic_text(cache / ".lrc-generator-cache", "lrc-generator-v1\n")
    atomic_text(cache / "audio" / "test.wav", "test")
    atomic_text(cache / "models" / "model.bin", "test")
    atomic_text(tmp_path / "output" / "song.lrc", "test")
    assert cleanup_temp(cache) == ["audio"]
    assert (cache / "models/model.bin").is_file()
    assert (tmp_path / "output/song.lrc").is_file()


def test_cleanup_refuses_unknown_folder(tmp_path):
    with pytest.raises(PipelineError):
        cleanup_temp(tmp_path)


def test_cleanup_refuses_active_pipeline(tmp_path):
    cache = tmp_path / "cache"
    atomic_text(cache / ".lrc-generator-cache", "lrc-generator-v1\n")
    with cache_lock(cache):
        with pytest.raises(PipelineError, match="실행 중"):
            cleanup_temp(cache)


def test_whisperx_missing_uses_word_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr("modules.transcriber._whisperx_interpreter", lambda settings: None)
    result = {"words": [{"text": "가사", "start": 1, "end": 2}], "segments": []}
    output = refine_with_whisperx(result, tmp_path / "audio.wav", Settings(), lambda *a: None)
    assert output["whisperx"]["status"] == "fallback"
    assert output["words"][0]["start"] == 1


def test_whisperx_runtime_failure_is_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr("modules.transcriber._whisperx_interpreter", lambda settings: "fake-python")
    def fail(*a, **kw):
        raise PipelineError("unsupported ko model")
    monkeypatch.setattr("modules.transcriber.run_command", fail)
    result = {"words": [], "segments": [], "device": "cpu"}
    output = refine_with_whisperx(result, tmp_path / "audio.wav", Settings(temp_dir=tmp_path), lambda *a: None)
    assert output["whisperx"]["status"] == "fallback"
    assert "unsupported ko" in output["whisperx"]["reason"]


def test_local_audio_ffmpeg_cache_and_changed_content(tmp_path):
    import shutil
    if not shutil.which("ffmpeg"):
        pytest.skip("FFmpeg not installed")
    import struct
    source = tmp_path / "sample.wav"
    def make_audio(frequency):
        with wave.open(str(source), "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            wav.writeframes(b"".join(struct.pack("<h", int(1000 * math.sin(i * frequency / 16000))) for i in range(16000)))
    make_audio(440)
    first = acquire_audio(str(source), tmp_path / "cache")
    second = acquire_audio(str(source), tmp_path / "cache")
    assert not first["cache_hit"] and second["cache_hit"]
    assert first["audio_path"] == second["audio_path"]
    make_audio(880)
    third = acquire_audio(str(source), tmp_path / "cache")
    assert third["audio_path"] != first["audio_path"]


def test_pipeline_uses_original_lyrics_with_mocked_model(tmp_path, monkeypatch):
    import shutil
    if not shutil.which("ffmpeg"):
        pytest.skip("FFmpeg not installed")
    audio = tmp_path / "silence.wav"
    with wave.open(str(audio), "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        wav.writeframes(b"\0\0" * 16000 * 5)
    words = [{"text": "우리", "start": 1.0, "end": 2.0, "probability": 0.95},
             {"text": "노래", "start": 2.0, "end": 3.0, "probability": 0.95}]
    monkeypatch.setattr("modules.pipeline.transcribe", lambda *a: {"words": words, "whisperx": {"status": "disabled"}})
    result = run_pipeline(str(audio), "우리 노래!", Settings(separate=False, whisperx=False, temp_dir=tmp_path / "cache"))
    assert result["lines"][0]["text"] == "우리 노래!"
    assert result["lines"][0]["start"] == 1
    assert Path(result["analysis_audio_path"]).is_file()
    json.dumps(result, allow_nan=False)
