import copy
import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from modules.lrc_writer import review_token, write_outputs

APP = str(Path(__file__).resolve().parents[1] / "app.py")


def saved_app(tmp_path, monkeypatch):
    audio = tmp_path / "audio.wav"
    audio.write_bytes(b"RIFF0000WAVEtest")
    result = {"metadata": {"title": "저장한 곡", "artist": "가수", "album": "앨범"},
              "duration": 50, "audio_path": str(audio),
              "source": {"source": "https://www.youtube.com/watch?v=sample-song"},
              "analysis_input": {"filename": "original.wav", "source_type": "로컬 파일"},
              "saved_result": {"label": "최종본"},
              "lines": [
                  {"line": 1, "text": "첫 가사", "start": 5.123, "accepted": True,
                   "confidence": .9, "status": "manual", "reviewed_by_user": True,
                   "review_evidence": {"method": "user_time_edit"}},
                  {"line": 2, "text": "제외한 가사", "start": None, "accepted": False,
                   "confidence": .1, "status": "review", "reviewed_exclusion": True},
                  {"line": 3, "text": "마지막 가사", "start": 30.456, "accepted": True,
                   "confidence": .9, "status": "manual", "reviewed_by_user": True}]}
    paths = write_outputs(result, tmp_path / "output", "original", 200)
    monkeypatch.setattr("config.ROOT", tmp_path)
    monkeypatch.setattr("modules.player.render_sync_player", lambda *a, **kw: None)

    def no_analysis(*a, **kw):
        raise AssertionError("Loading or inserting lyrics must never start analysis")

    monkeypatch.setattr("modules.pipeline.run_pipeline", no_analysis)
    app = AppTest.from_file(APP).run(timeout=20)
    app.button(key="saved_result_original").click().run(timeout=20)
    assert not app.exception
    return app, result, paths


def test_saved_song_hydrates_input_and_preserves_draft_until_another_selection(tmp_path, monkeypatch):
    app, original, _ = saved_app(tmp_path, monkeypatch)
    revision = app.session_state["input_revision"]
    assert app.text_input(key=f"source_url_{revision}").value == original["source"]["source"]
    assert app.radio(key=f"source_type_{revision}").value == "저장된 음원"
    assert app.text_area(key=f"lyrics_text_{revision}").value == "첫 가사\n제외한 가사\n마지막 가사"
    for field in ("title", "artist", "album"):
        assert app.text_input(key=f"input_{field}_{revision}").value == original["metadata"][field]
    assert any("original.wav" in item.value for item in app.caption)
    app.session_state[f"lyrics_text_{revision}"] = "아직 저장하지 않은 입력"
    app.run(timeout=20)
    assert app.text_area(key=f"lyrics_text_{revision}").value == "아직 저장하지 않은 입력"
    other = copy.deepcopy(original)
    other["metadata"]["title"] = "다른 곡"
    other["source"]["source"] = "https://www.youtube.com/watch?v=other-song"
    other["lines"][0]["text"] = "다른 첫 가사"
    write_outputs(other, tmp_path / "output", "other")
    app.run(timeout=20)
    app.button(key="saved_result_other").click().run(timeout=20)
    next_revision = app.session_state["input_revision"]
    assert next_revision != revision
    assert app.text_input(key=f"input_title_{next_revision}").value == "다른 곡"
    assert app.text_area(key=f"lyrics_text_{next_revision}").value.startswith("다른 첫 가사")
    app.button(key="new_song").click().run(timeout=20)
    revision = app.session_state["input_revision"]
    assert app.text_input(key=f"input_title_{revision}").value == ""
    assert app.text_input(key=f"source_url_{revision}").value == ""
    assert app.text_area(key=f"lyrics_text_{revision}").value == ""


def test_adding_lyrics_preserves_sync_exclusions_offset_and_export(tmp_path, monkeypatch):
    app, _, paths = saved_app(tmp_path, monkeypatch)
    before = json.loads(paths[1].read_text(encoding="utf-8"))
    lrc_before = paths[0].read_bytes()
    revision = app.session_state["input_revision"]
    assert app.button(key="edit_lyrics").disabled
    actions = [button.label for button in app.button if button.key in {"edit_lyrics", "analyze"}]
    assert actions == ["가사 수정", "재분석 · 새 결과로 저장"]
    assert not any("additional_lyrics" in (area.key or "") for area in app.text_area)
    app.text_area(key=f"lyrics_text_{revision}").set_value(
        "첫 가사\n추가한 가사\n추가한 가사\n제외한 가사\n마지막 가사").run(timeout=20)
    assert not app.button(key="edit_lyrics").disabled
    app.button(key="edit_lyrics").click().run(timeout=20)
    assert not app.exception and not app.error
    saved = json.loads(paths[1].read_text(encoding="utf-8"))
    assert [row["text"] for row in saved["lines"]] == ["첫 가사", "추가한 가사", "추가한 가사", "제외한 가사", "마지막 가사"]
    for old, current in zip(before["lines"], [saved["lines"][0], *saved["lines"][3:]]):
        assert {k: v for k, v in old.items() if k != "line"} == {k: v for k, v in current.items() if k != "line"}
    assert saved["export"]["offset_ms"] == 200
    assert paths[0].read_bytes() == lrc_before
    assert review_token(before, 200) != review_token(saved, 200)
    assert len(list((tmp_path / "output").glob("*.json"))) == 1
    assert app.session_state["workspace_tab"] == "가사 싱크 검토"
    assert app.session_state["run_id"] == "original"
    assert app.button(key="edit_lyrics").disabled
    app.button(key="saved_result_original").click().run(timeout=20)
    revision = app.session_state["input_revision"]
    assert app.text_area(key=f"lyrics_text_{revision}").value.count("추가한 가사") == 2


def test_failed_addition_preserves_files_and_draft(tmp_path, monkeypatch):
    app, result, paths = saved_app(tmp_path, monkeypatch)
    revision = app.session_state["input_revision"]
    text = "첫 가사\n새 가사\n제외한 가사\n마지막 가사"
    result["lines"][0]["start"] = 7
    write_outputs(result, tmp_path / "output", "original", 200)
    before = [path.read_bytes() for path in paths]
    app.text_area(key=f"lyrics_text_{revision}").set_value(text).run(timeout=20)
    app.button(key="edit_lyrics").click().run(timeout=20)
    assert not app.exception and app.error
    assert [path.read_bytes() for path in paths] == before
    assert app.text_area(key=f"lyrics_text_{revision}").value == text


@pytest.mark.parametrize("text", [
    "첫 가사\n제외한 가사\n마지막 가사",
    "\n첫 가사\n\n제외한 가사\n마지막 가사\n",
])
def test_edit_button_disabled_without_changes(tmp_path, monkeypatch, text):
    app, _, paths = saved_app(tmp_path, monkeypatch)
    before = [path.read_bytes() for path in paths]
    revision = app.session_state["input_revision"]
    field = app.text_area(key=f"lyrics_text_{revision}")
    field.set_value(text).run(timeout=20)
    assert not app.exception
    assert app.button(key="edit_lyrics").disabled
    assert not app.button(key="analyze").disabled
    assert [path.read_bytes() for path in paths] == before


def test_reverting_changes_disables_edit_button_again(tmp_path, monkeypatch):
    app, _, _ = saved_app(tmp_path, monkeypatch)
    revision = app.session_state["input_revision"]
    field_key = f"lyrics_text_{revision}"
    original = app.text_area(key=field_key).value
    app.text_area(key=field_key).set_value(original + "\n새 가사").run(timeout=20)
    assert not app.button(key="edit_lyrics").disabled
    app.text_area(key=field_key).set_value(original).run(timeout=20)
    assert app.button(key="edit_lyrics").disabled


@pytest.mark.parametrize("text,kept_indices", [
    ("첫 가사\n마지막 가사", [0, 2]),
    ("제외한 가사\n마지막 가사", [1, 2]),
    ("첫 가사\n제외한 가사", [0, 1]),
    ("", []),
])
def test_deleting_lyrics_enables_and_saves_without_reanalysis(tmp_path, monkeypatch, text, kept_indices):
    app, _, paths = saved_app(tmp_path, monkeypatch)
    original = json.loads(paths[1].read_text(encoding="utf-8"))
    revision = app.session_state["input_revision"]
    app.text_area(key=f"lyrics_text_{revision}").set_value(text).run(timeout=20)
    assert not app.button(key="edit_lyrics").disabled
    app.button(key="edit_lyrics").click().run(timeout=20)
    assert not app.exception and not app.error
    saved = json.loads(paths[1].read_text(encoding="utf-8"))
    assert [row["text"] for row in saved["lines"]] == text.splitlines()
    assert saved["export"]["offset_ms"] == 200
    for index, row in zip(kept_indices, saved["lines"]):
        before = original["lines"][index]
        assert {k: v for k, v in row.items() if k != "line"} == {k: v for k, v in before.items() if k != "line"}
    assert app.button(key="edit_lyrics").disabled
    assert "analysis_job" not in app.session_state
    app.button(key="saved_result_original").click().run(timeout=20)
    assert not app.exception and not app.error
    assert app.session_state["result"]["lines"] == saved["lines"]
    if not text:
        revision = app.session_state["input_revision"]
        app.text_area(key=f"lyrics_text_{revision}").set_value("다시 넣는 가사").run(timeout=20)
        app.button(key="edit_lyrics").click().run(timeout=20)
        assert not app.exception and not app.error
        restored = json.loads(paths[1].read_text(encoding="utf-8"))
        assert restored["lines"][0]["text"] == "다시 넣는 가사"
        assert restored["lines"][0]["start"] is None


def test_editing_text_preserves_times_and_exclusion(tmp_path, monkeypatch):
    app, _, paths = saved_app(tmp_path, monkeypatch)
    revision = app.session_state["input_revision"]
    app.text_area(key=f"lyrics_text_{revision}").set_value(
        "첫 가사 수정\n제외한 가사\n마지막 가사").run(timeout=20)
    assert not app.button(key="edit_lyrics").disabled
    app.button(key="edit_lyrics").click().run(timeout=20)
    assert not app.exception and not app.error
    saved = json.loads(paths[1].read_text(encoding="utf-8"))
    assert [row["start"] for row in saved["lines"]] == [5.123, None, 30.456]
    assert saved["lines"][0]["text"] == "첫 가사 수정"
    assert saved["lines"][1]["reviewed_exclusion"]
    assert "[00:05.32]첫 가사 수정" in paths[0].read_text(encoding="utf-8")
    assert app.button(key="edit_lyrics").disabled


@pytest.mark.parametrize("use_saved_audio", [True, False])
def test_reanalysis_uses_edited_inputs_and_saves_separate_result(tmp_path, monkeypatch, use_saved_audio):
    app, original, paths = saved_app(tmp_path, monkeypatch)
    before = [path.read_bytes() for path in paths]
    revision = app.session_state["input_revision"]
    calls = []

    def analyze(source, lyrics, settings, metadata, progress):
        calls.append((source, lyrics, metadata))
        result = copy.deepcopy(original)
        result["metadata"] = metadata
        result["lines"][0]["start"] = 8
        return result

    monkeypatch.setattr("modules.pipeline.run_pipeline", analyze)
    if not use_saved_audio:
        app.radio(key=f"source_type_{revision}").set_value("YouTube URL")
        app.text_input(key=f"source_url_{revision}").set_value("https://www.youtube.com/watch?v=replacement")
    app.text_input(key=f"input_title_{revision}").set_value("재분석 제목")
    app.text_area(key=f"lyrics_text_{revision}").set_value("수정한 전체 가사")
    assert app.button(key="analyze").label == "재분석 · 새 결과로 저장"
    app.button(key="analyze").click().run(timeout=20)
    if "analysis_job" in app.session_state:
        assert app.session_state["analysis_job"].done.wait(5)
        app.run(timeout=20)
    assert not app.exception and not app.error
    assert calls[0][0] == (original["audio_path"] if use_saved_audio else "https://www.youtube.com/watch?v=replacement")
    assert calls[0][1] == "수정한 전체 가사"
    assert calls[0][2] == {"title": "재분석 제목", "artist": "가수", "album": "앨범"}
    assert [path.read_bytes() for path in paths] == before
    assert app.session_state["run_id"] != "original"
    assert app.session_state["result"]["reanalysis_of"] == "original"
    assert app.session_state["result"]["analysis_input"]["lyrics"] == "수정한 전체 가사"
    assert len(list((tmp_path / "output").glob("*.json"))) == 2


def test_missing_saved_audio_does_not_start_reanalysis(tmp_path, monkeypatch):
    app, original, paths = saved_app(tmp_path, monkeypatch)
    Path(original["audio_path"]).unlink()
    before = [path.read_bytes() for path in paths]
    app.button(key="analyze").click().run(timeout=20)
    assert not app.exception
    assert any("저장된 음원을 찾을 수 없습니다" in item.value for item in app.error)
    assert [path.read_bytes() for path in paths] == before
