import copy

import pytest

from modules.player import playback_audio_path, player_lyrics


@pytest.fixture
def song():
    return {"duration": 100, "lines": [
        {"line": 1, "text": "반복 후렴", "start": 10.235, "accepted": True},
        {"line": 2, "text": "미확정", "start": None, "candidate_start": 20, "accepted": False},
        {"line": 3, "text": "반복 후렴", "start": 30.0, "accepted": True},
    ]}


def test_preview_uses_exact_export_rounding_and_offset(song):
    original = copy.deepcopy(song)
    rows = player_lyrics(song, 120)
    assert rows[0]["start"] == 10.36
    assert rows[0]["timestamp"] == "00:10.36"
    assert rows[2]["start"] == 30.12
    assert rows[0]["line"] != rows[2]["line"]
    assert song == original


def test_unconfirmed_candidate_is_not_displayed_as_timed_lyric(song):
    row = player_lyrics(song)[1]
    assert row["start"] is None
    assert row["timestamp"] == "미확정"


def test_invalid_timeline_cannot_be_previewed_as_valid(song):
    song["lines"][2]["start"] = 9
    with pytest.raises(ValueError, match="이전 확정 행"):
        player_lyrics(song)


def test_offset_beyond_audio_duration_cannot_be_previewed(song):
    song["lines"][2]["start"] = 99.0
    with pytest.raises(ValueError, match="3행: offset 적용 후 시간이 음원 범위를 벗어났습니다"):
        player_lyrics(song, 2000)


def test_player_mounts_with_real_audio_file(tmp_path, monkeypatch):
    import wave
    from pathlib import Path

    from streamlit.testing.v1 import AppTest

    audio = tmp_path / "preview.wav"
    with wave.open(str(audio), "wb") as wav:
        wav.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        wav.writeframes(b"\x00\x00" * 8000)
    result = {"audio_path": str(audio), "duration": 1, "metadata": {},
              "lines": [{"line": 1, "text": "확인", "start": 0.5, "confidence": 1,
                         "accepted": True, "status": "matched"}]}
    monkeypatch.setattr("modules.pipeline.run_pipeline", lambda *a, **kw: result)
    monkeypatch.setattr("config.ROOT", tmp_path)
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py")).run(timeout=20)
    app.text_input(key="source_url_0").set_value("https://www.youtube.com/watch?v=test")
    app.text_area(key="lyrics_text_0").set_value("확인")
    app.button(key="analyze").click().run(timeout=20)
    if "analysis_job" in app.session_state:
        assert app.session_state["analysis_job"].done.wait(5)
        app.run(timeout=20)
    assert not app.exception
    assert not app.error
    assert len([item for item in app.get("bidi_component") if item.key.startswith("player_")]) == 1


def test_deleted_cache_uses_only_byte_identical_retained_audio(tmp_path):
    from modules.common import file_hash

    library = tmp_path / "library"
    library.mkdir()
    wrong = library / "same-title.wav"
    wrong.write_bytes(b"another recording")
    matching = library / "retained.wav"
    matching.write_bytes(b"original recording")
    result = {"audio_path": str(tmp_path / "removed.wav"),
              "source": {"audio_sha256": file_hash(matching)}}
    before = copy.deepcopy(result)
    assert playback_audio_path(result, library) == matching
    assert result == before
    matching.write_bytes(b"changed recording")
    assert playback_audio_path(result, library) is None
    result["source"] = {}
    assert playback_audio_path(result, library) is None


def test_existing_audio_does_not_require_library_lookup(tmp_path):
    audio = tmp_path / "original.wav"
    audio.write_bytes(b"original")
    assert playback_audio_path({"audio_path": str(audio)}, tmp_path / "missing") == audio


def test_player_callback_reads_trigger_and_sends_save_ack(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from modules import player

    audio = tmp_path / "source.wav"
    audio.write_bytes(b"RIFF0000WAVE")
    song = {"audio_path": str(audio), "lines": [], "metadata": {}}
    state, rendered, saved = {}, [], []
    monkeypatch.setattr(player.st, "session_state", state)
    monkeypatch.setattr(player, "_audio_data_uri", lambda *a: "data:audio/wav;base64,test")

    def component(**kwargs):
        rendered.append(kwargs)
        return SimpleNamespace(save=None)

    monkeypatch.setattr(player, "_player", component)
    response = {"request_id": "edit-1", "ok": True}
    player.render_sync_player(song, offset_ms=0, key="player_song", on_save=saved.append,
                              save_response=response)
    request = {"request_id": "edit-1", "kind": "line_edit", "line": 1, "time": 2}
    state["player_song"] = {"save": request}
    rendered[0]["on_save_change"]()
    assert saved == [request]
    assert rendered[0]["data"]["save_response"] == response
