from pathlib import Path

import pytest


@pytest.mark.parametrize("pending", [False, True])
def test_radio_analysis_review_publish_and_edit_flow(tmp_path, monkeypatch, pending):
    import copy
    import json
    import uuid
    from modules.common import file_hash

    audio = tmp_path / "song.wav"
    audio.write_bytes(b"RIFF0000WAVEtest-audio")
    result = {"metadata": {"title": "통합 검증", "artist": "테스트"}, "duration": 40,
              "audio_path": str(audio), "source": {"audio_sha256": file_hash(audio)},
              "lines": [{"line": 1, "text": "첫 가사", "start": 2, "accepted": True,
                         "confidence": .9, "status": "matched"},
                        {"line": 2, "text": "다음 가사", "start": 20 if not pending else None,
                         "candidate_start": 20, "accepted": not pending, "confidence": .4,
                         "status": "review" if pending else "matched"}]}
    monkeypatch.setattr("modules.pipeline.run_pipeline", lambda *a, **kw: copy.deepcopy(result))
    monkeypatch.setattr("modules.player.render_sync_player", lambda *a, **kw: None)
    monkeypatch.setattr("config.ROOT", tmp_path)
    (tmp_path / "lyrics.txt").write_text("", encoding="utf-8")
    identifier = str(uuid.uuid4())
    context = {"version": 1, "id": identifier, "library": str(tmp_path / "library"), "videoId": "local-" + identifier}
    requests = tmp_path / ".radio/requests"
    requests.mkdir(parents=True)
    (requests / ("a" * 64 + ".json")).write_text(json.dumps(context), encoding="utf-8")
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"))
    app.query_params["radio_session"] = "a" * 64
    app.run(timeout=20)
    app.text_input(key="source_url_1").set_value("https://www.youtube.com/watch?v=test")
    app.text_area(key="lyrics_text_1").set_value("첫 가사\n다음 가사")
    app.button(key="analyze").click().run(timeout=20)
    finish_analysis(app)
    assert not app.exception
    assert app.button(key="publish_radio").disabled == pending
    assert not (tmp_path / "library" / identifier / "song.json").exists()
    if pending:
        return
    app.button(key="publish_radio").click().run(timeout=20)
    assert not app.exception
    assert not app.error, [error.value for error in app.error]
    meta_path = tmp_path / "library" / identifier / "song.json"
    published = json.loads(meta_path.read_text(encoding="utf-8"))
    assert "[00:02.00]첫 가사" in published["lrcText"]
    next(item for item in app.number_input if item.label.startswith("전체 offset")).set_value(200)
    next(item for item in app.button if item.label == "수정 적용 및 파일 저장").click().run(timeout=20)
    assert not app.exception
    assert not app.error
    updated = json.loads(meta_path.read_text(encoding="utf-8"))
    assert "[00:02.20]첫 가사" in updated["lrcText"]
    assert updated["videoId"] == published["videoId"]
    assert updated["revision"] != published["revision"]
from streamlit.testing.v1 import AppTest


def test_app_initial_render_does_not_start_models():
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py")).run(timeout=20)
    assert not app.exception
    assert not app.title
    assert app.sidebar.button(key="new_song").label == "새 노래 추가"
    assert [tab.label for tab in app.tabs] == ["음원 및 가사 입력", "가사 싱크 검토", "전체 가사·곡 정보 편집", "음원 추출"]
    assert not any(b.label in {"환경 진단", "임시 분석 파일 정리", "저장 결과 불러오기"} for b in app.button)
    assert not any(item.label == "저장한 분석 결과" for item in app.selectbox)
    assert app.text_input(key="source_url_0").value == ""
    assert app.text_area(key="lyrics_text_0").value == ""
    assert next(item for item in app.selectbox if item.label == "Whisper 모델").value == "large-v3"
    assert next(item for item in app.checkbox if item.label == "누락·반복 가사 자동 재검토").value


def test_analysis_error_is_visible(monkeypatch):
    from modules.common import PipelineError
    def fail(*args, **kwargs):
        raise PipelineError("테스트 음원 추출 실패")
    monkeypatch.setattr("modules.pipeline.run_pipeline", fail)
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py")).run(timeout=20)
    app.text_input(key="source_url_0").set_value("https://www.youtube.com/watch?v=test")
    app.text_area(key="lyrics_text_0").set_value("테스트 가사")
    app.button(key="analyze").click().run(timeout=20)
    finish_analysis(app)
    assert not app.exception
    assert any("테스트 음원 추출 실패" in error.value for error in app.error)


def test_result_review_saves_valid_offset_and_preserves_files_after_invalid_offset(tmp_path, monkeypatch):
    import copy

    result = {"metadata": {"title": "검증", "artist": "", "album": ""}, "duration": 50,
        "audio_path": str(tmp_path / "missing.wav"), "transcript": {"whisperx": {"status": "fallback", "reason": "test"}},
        "lines": [{"line": 1, "text": "우리 노래", "start": 10.0, "candidate_start": 10.0, "confidence": 0.9,
                   "accepted": True, "status": "matched", "issues": []},
                  {"line": 2, "text": "다음 가사", "start": None, "candidate_start": 20.0, "confidence": 0.4,
                   "accepted": False, "status": "review", "issues": ["low_confidence"]}]}
    monkeypatch.setattr("modules.pipeline.run_pipeline", lambda *a, **kw: copy.deepcopy(result))
    (tmp_path / "lyrics.txt").write_text("검증", encoding="utf-8")
    monkeypatch.setattr("config.ROOT", tmp_path)
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py")).run(timeout=20)
    app.text_input(key="source_url_0").set_value("https://www.youtube.com/watch?v=test")
    app.text_area(key="lyrics_text_0").set_value("우리 노래\n다음 가사")
    app.button(key="analyze").click().run(timeout=20)
    finish_analysis(app)
    assert not app.exception
    assert any("다음 가사" in w.value for w in app.warning)
    next(item for item in app.number_input if item.label.startswith("전체 offset")).set_value(200)
    next(b for b in app.button if b.label == "수정 적용 및 파일 저장").click().run(timeout=20)
    assert not app.exception
    assert app.session_state["offset_ms"] == 200
    assert [toast.value for toast in app.get("toast")] == ["수정한 가사를 저장했습니다."]
    assert not app.success
    lrc = next((tmp_path / "output").glob("*.lrc")).read_text(encoding="utf-8")
    assert "[00:10.20]우리 노래" in lrc
    assert "다음 가사" not in lrc

    saved_files = {path: path.read_bytes() for path in (tmp_path / "output").iterdir() if path.is_file()}
    next(item for item in app.number_input if item.label.startswith("전체 offset")).set_value(41000)
    next(b for b in app.button if b.label == "수정 적용 및 파일 저장").click().run(timeout=20)
    assert not app.exception
    assert any("offset 적용 후 시간이 음원 범위를 벗어났습니다" in error.value for error in app.error)
    assert app.session_state["offset_ms"] == 200
    assert {path: path.read_bytes() for path in (tmp_path / "output").iterdir() if path.is_file()} == saved_files
    assert not app.get("toast")


def player_callback_stub(queue):
    """Exercise the real callback-before-render flow without browser JavaScript."""
    def mount(*args, **kwargs):
        import streamlit as st

        st.session_state["test_player_key"] = kwargs["key"]
        st.session_state["test_player_response"] = kwargs.get("save_response")

        def submit():
            kwargs["on_save"](queue.pop(0))

        st.button("플레이어 저장 테스트", key="test_player_save", on_click=submit)
    return mount


@pytest.mark.parametrize("older_session", [False, True])
def test_tap_batch_saves_once_and_refreshes_counts_without_running_models(tmp_path, monkeypatch, older_session):
    import json

    from modules.lrc_writer import review_token, write_outputs

    result = {"metadata": {"title": "일괄 검증"}, "duration": 50,
              "audio_path": str(tmp_path / "missing.wav"),
              "lines": [{"line": 1, "text": "첫 줄", "start": 10, "accepted": True,
                         "confidence": .9, "status": "matched"},
                        {"line": 2, "text": "두 번째 줄", "start": None, "accepted": False,
                         "confidence": .4, "status": "review"}]}
    (tmp_path / "lyrics.txt").write_text("검증", encoding="utf-8")
    write_outputs(result, tmp_path / "output", "tap-test")
    monkeypatch.setattr("config.ROOT", tmp_path)
    issued_token = "previous-token-version" if older_session else review_token(result)
    batches = [{"token": issued_token, "entries": [{"line": 2, "time": 20.5}]}]
    monkeypatch.setattr("modules.player.render_sync_player", player_callback_stub(batches))
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"))
    app.session_state["result"] = result
    app.session_state["run_id"] = "tap-test"
    app.session_state["offset_ms"] = 0
    app.session_state["disk_review_token"] = issued_token
    app.run(timeout=20)
    app.button(key="test_player_save").click().run(timeout=20)
    assert not app.exception
    assert not app.error
    assert "[00:20.50]두 번째 줄" in (tmp_path / "output/tap-test.lrc").read_text(encoding="utf-8")
    saved = json.loads((tmp_path / "output/tap-test.json").read_text(encoding="utf-8"))
    assert saved["review_summary"]["confirmed"] == 2
    assert app.session_state["result"]["lines"][1]["accepted"]
    assert app.session_state["tap_saved_token"] == issued_token
    assert app.session_state["test_player_key"] == "player_tap-test"
    assert app.session_state["test_player_response"]["ok"]


def test_tap_save_rejects_concurrent_disk_edit_and_preserves_user_draft(tmp_path, monkeypatch):
    import copy

    from modules.lrc_writer import review_token, write_outputs

    result = {"metadata": {}, "duration": 50, "audio_path": str(tmp_path / "a.wav"),
              "lines": [{"line": 1, "text": "첫 줄", "start": 10, "accepted": True,
                         "confidence": .9, "status": "matched"},
                        {"line": 2, "text": "두 번째", "start": None, "accepted": False,
                         "confidence": .4, "status": "review"}]}
    changed = copy.deepcopy(result)
    changed["lines"][0]["start"] = 11
    (tmp_path / "lyrics.txt").write_text("검증", encoding="utf-8")
    paths = write_outputs(changed, tmp_path / "output", "tap-test")
    before = [p.read_bytes() for p in paths]
    monkeypatch.setattr("config.ROOT", tmp_path)
    batches = [{"token": review_token(result), "entries": [{"line": 2, "time": 20}]}]
    monkeypatch.setattr("modules.player.render_sync_player", player_callback_stub(batches))
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"))
    app.session_state["result"] = result
    app.session_state["run_id"] = "tap-test"
    app.session_state["disk_review_token"] = review_token(result)
    app.run(timeout=20)
    app.button(key="test_player_save").click().run(timeout=20)
    assert not app.exception
    assert any("다른 화면에서" in error.value for error in app.error)
    assert [p.read_bytes() for p in paths] == before
    assert not app.session_state["result"]["lines"][1]["accepted"]


def loaded_final_fixture(tmp_path, monkeypatch):
    from modules.lrc_writer import write_outputs

    result = {"metadata": {"title": "여기 저 빛이", "artist": "Sample Artist", "album": ""},
              "duration": 172.55542, "audio_path": str(tmp_path / "audio.wav"),
              "saved_result": {"label": "최종본"},
              "lines": [{"line": n, "text": "경배드리자" if n == 24 else f"가사 {n}",
                         "start": 156.0695 if n == 24 else float(n * 5), "accepted": True,
                         "confidence": .9, "status": "matched"} for n in range(1, 25)]}
    (tmp_path / "lyrics.txt").write_text("검증", encoding="utf-8")
    paths = write_outputs(result, tmp_path / "output", "final")
    write_outputs(result, tmp_path / "output/archive", "old")
    monkeypatch.setattr("config.ROOT", tmp_path)
    changes = []
    monkeypatch.setattr("modules.player.render_sync_player", player_callback_stub(changes))
    def no_analysis(*args, **kwargs):
        raise AssertionError("Editing saved results must not run models")
    monkeypatch.setattr("modules.pipeline.run_pipeline", no_analysis)
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py")).run(timeout=20)
    choices = [item for item in app.sidebar.button if (item.key or "").startswith("saved_result_")]
    assert len(choices) == 1 and "최종본" in choices[0].proto.help
    app.button(key="saved_result_final").click().run(timeout=20)
    assert not app.exception
    assert app.session_state["workspace_tab"] == "가사 싱크 검토"
    assert not any(item.label == "수정할 가사" for item in app.selectbox)
    return app, result, paths, changes


def test_loaded_final_can_edit_confirmed_last_line_in_place_and_reload(tmp_path, monkeypatch):
    import json

    from modules.lrc_writer import review_token
    app, original, paths, changes = loaded_final_fixture(tmp_path, monkeypatch)
    changes.append({"kind": "line_edit", "line": 24, "time": 157.25, "token": review_token(original)})
    app.button(key="test_player_save").click().run(timeout=20)
    assert not app.exception and not app.error
    saved = json.loads(paths[1].read_text(encoding="utf-8"))
    assert saved["lines"][:-1] == json.loads((tmp_path / "output/archive/old.json").read_text(encoding="utf-8"))["lines"][:-1]
    assert saved["lines"][-1]["start"] == 157.25
    assert saved["lines"][-1]["accepted"] and saved["lines"][-1]["reviewed_by_user"]
    assert saved["lines"][-1]["review_result_before_user"]["start"] == original["lines"][-1]["start"]
    assert saved["export"]["included"] == 24
    assert "[02:37.25]경배드리자" in paths[0].read_text(encoding="utf-8")
    assert len(list((tmp_path / "output").glob("*.json"))) == 1
    app.button(key="saved_result_final").click().run(timeout=20)
    assert not app.exception
    assert app.session_state["result"]["lines"][-1]["start"] == 157.25


@pytest.mark.parametrize("value", [110.0, 200.0])
def test_single_line_invalid_time_preserves_saved_final(tmp_path, monkeypatch, value):
    from modules.lrc_writer import review_token
    app, original, paths, changes = loaded_final_fixture(tmp_path, monkeypatch)
    before = [p.read_bytes() for p in paths]
    changes.append({"kind": "line_edit", "line": 24, "time": value, "token": review_token(original)})
    app.button(key="test_player_save").click().run(timeout=20)
    assert not app.exception and app.error
    assert [p.read_bytes() for p in paths] == before


def test_player_ack_is_idempotent_and_allows_retry_without_changing_key(tmp_path, monkeypatch):
    import json

    app, _, paths, changes = loaded_final_fixture(tmp_path, monkeypatch)
    key = app.session_state["test_player_key"]
    token = app.session_state["disk_review_token"]
    invalid = {"request_id": "bad-time", "kind": "line_edit", "line": 24,
               "time": 200, "token": token}
    changes.append(invalid)
    before = [path.read_bytes() for path in paths]
    app.button(key="test_player_save").click().run(timeout=20)
    assert not app.exception
    assert app.session_state["player_save_response"]["request_id"] == "bad-time"
    assert not app.session_state["player_save_response"]["ok"]
    assert app.session_state["disk_review_token"] == token
    assert [path.read_bytes() for path in paths] == before

    request = {**invalid, "request_id": "retry-time", "time": 157.25}
    changes.append(request)
    app.button(key="test_player_save").click().run(timeout=20)
    assert not app.exception and not app.error
    assert app.session_state["player_save_response"] == {"request_id": "retry-time", "ok": True}
    after = [path.read_bytes() for path in paths]
    assert json.loads(after[1])["lines"][-1]["start"] == 157.25
    revision = app.session_state["review_revision"]

    changes.append(request)
    app.button(key="test_player_save").click().run(timeout=20)
    assert not app.exception and not app.error
    assert [path.read_bytes() for path in paths] == after
    assert app.session_state["review_revision"] == revision
    assert app.session_state["test_player_key"] == key

    app.button(key="saved_result_final").click().run(timeout=20)
    assert "player_save_response" not in app.session_state


@pytest.mark.parametrize("action", ["changed", "changed_text", "archived"])
def test_single_line_edit_rejects_changed_or_archived_result(tmp_path, monkeypatch, action):
    from modules.lrc_writer import review_token, write_outputs
    app, original, paths, changes = loaded_final_fixture(tmp_path, monkeypatch)
    token = review_token(original)
    if action in {"changed", "changed_text"}:
        if action == "changed_text":
            original["lines"][-1]["text"] = "다른 화면에서 바꾼 가사"
        else:
            original["lines"][-1]["start"] = 158.0
        write_outputs(original, tmp_path / "output", "final")
    else:
        for p in paths:
            p.rename(tmp_path / "output/archive" / p.name)
    before = {p: p.read_bytes() for p in (tmp_path / "output").glob("*.*")}
    changes.append({"kind": "line_edit", "line": 24, "time": 157.25, "token": token})
    app.button(key="test_player_save").click().run(timeout=20)
    assert not app.exception and app.error
    assert {p: p.read_bytes() for p in (tmp_path / "output").glob("*.*")} == before


def test_sidebar_click_switches_song_and_tab_without_changing_saved_files(tmp_path, monkeypatch):
    import copy

    from modules.lrc_writer import write_outputs

    app, original, _, _ = loaded_final_fixture(tmp_path, monkeypatch)
    second = copy.deepcopy(original)
    second["metadata"]["title"] = "두 번째 곡"
    second["lines"][-1]["start"] = 160.0
    write_outputs(second, tmp_path / "output", "second")
    app.session_state["workspace_tab"] = "전체 가사·곡 정보 편집"
    app.run(timeout=20)
    before = {p: p.read_bytes() for p in (tmp_path / "output").glob("*.*")}
    app.button(key="saved_result_second").click().run(timeout=20)
    assert not app.exception
    assert app.session_state["run_id"] == "second"
    assert app.session_state["workspace_tab"] == "가사 싱크 검토"
    assert app.session_state["result"]["lines"][-1]["start"] == 160.0
    assert {p: p.read_bytes() for p in (tmp_path / "output").glob("*.*")} == before


def test_invalid_sidebar_result_preserves_loaded_song(tmp_path, monkeypatch):
    app, _, _, _ = loaded_final_fixture(tmp_path, monkeypatch)
    (tmp_path / "output/broken.json").write_text("invalid json", encoding="utf-8")
    app.run(timeout=20)
    app.button(key="saved_result_broken").click().run(timeout=20)
    assert not app.exception and app.error
    assert app.session_state["run_id"] == "final"


def test_processing_toast_is_once_per_song_and_save_toast_does_not_repeat(tmp_path, monkeypatch):
    from modules.lrc_writer import review_token, write_outputs

    app, original, _, changes = loaded_final_fixture(tmp_path, monkeypatch)
    original["auto_review"] = {"enabled": True, "initial_pending": 10, "recovered": 0,
                               "warnings": ["첫 음절 정밀 정렬을 생략했습니다."]}
    original["transcript"] = {"whisperx": {"status": "fallback", "reason": "별도 환경 미설치"}}
    write_outputs(original, tmp_path / "output", "final")
    app.button(key="saved_result_final").click().run(timeout=20)
    assert not app.exception
    assert len(app.get("toast")) == 1
    assert "첫 음절 정밀 정렬" in app.get("toast")[0].value
    assert "faster-whisper" in app.get("toast")[0].value
    assert any("자동 재검토 결과" in item.value for item in app.markdown)
    assert any("현재 검토·제외 **0줄**" in item.value for item in app.markdown)
    assert not app.info and not app.warning

    for tab in ("전체 가사·곡 정보 편집", "가사 싱크 검토"):
        app.session_state["workspace_tab"] = tab
        app.run(timeout=20)
        assert not app.exception and not app.get("toast")
    changes.append({"kind": "line_edit", "line": 24, "time": 157.25, "token": review_token(original)})
    app.button(key="test_player_save").click().run(timeout=20)
    assert not app.exception and not app.error
    assert app.session_state["player_save_response"]["ok"]
    assert not app.get("toast")
    assert not app.success
    app.run(timeout=20)
    assert not app.get("toast")
    app.button(key="saved_result_final").click().run(timeout=20)
    assert not app.get("toast")

    write_outputs(original, tmp_path / "output", "second")
    app.run(timeout=20)
    app.button(key="saved_result_second").click().run(timeout=20)
    assert not app.exception and len(app.get("toast")) == 1


def test_new_song_clears_draft_and_adds_separate_result_preserving_saved_song(tmp_path, monkeypatch):
    import copy

    app, original, paths, _ = loaded_final_fixture(tmp_path, monkeypatch)
    before = [path.read_bytes() for path in paths]
    loaded_lines = copy.deepcopy(app.session_state["result"]["lines"])
    revision = app.session_state["input_revision"]
    app.text_input(key=f"source_url_{revision}").set_value("https://www.youtube.com/watch?v=old-draft")
    app.text_area(key=f"lyrics_text_{revision}").set_value("입력 중이던 가사")
    # Form changes are only sent when submitted. Seed the model preference
    # retained from a prior analysis, then verify that new-song reset keeps it.
    app.session_state["analysis_model"] = "small"
    app.run(timeout=20)
    old_upload_ids = [item.proto.id for item in app.get("file_uploader")]

    app.button(key="new_song").click().run(timeout=20)
    assert not app.exception
    assert app.session_state["workspace_tab"] == "음원 및 가사 입력"
    assert "result" not in app.session_state
    assert "run_id" not in app.session_state
    assert "disk_review_token" not in app.session_state
    revision = app.session_state["input_revision"]
    assert app.text_input(key=f"source_url_{revision}").value == ""
    assert app.text_area(key=f"lyrics_text_{revision}").value == ""
    assert next(item for item in app.selectbox if item.label == "Whisper 모델").value == "small"
    assert set(old_upload_ids).isdisjoint(item.proto.id for item in app.get("file_uploader"))
    assert [path.read_bytes() for path in paths] == before

    app.button(key="saved_result_final").click().run(timeout=20)
    assert not app.exception
    assert app.session_state["result"]["lines"] == loaded_lines
    app.button(key="new_song").click().run(timeout=20)
    assert app.session_state["input_revision"] > revision
    revision = app.session_state["input_revision"]
    assert app.text_input(key=f"source_url_{revision}").value == ""
    assert app.text_area(key=f"lyrics_text_{revision}").value == ""

    next_result = copy.deepcopy(original)
    next_result["metadata"]["title"] = "새로운 노래"
    calls = []
    def analyze(source, lyrics, settings, **kwargs):
        calls.append((source, lyrics, settings.model))
        return next_result
    monkeypatch.setattr("modules.pipeline.run_pipeline", analyze)
    app.text_input(key=f"source_url_{revision}").set_value("https://www.youtube.com/watch?v=new-song")
    app.text_area(key=f"lyrics_text_{revision}").set_value("새로운 가사")
    app.button(key="analyze").click().run(timeout=20)
    finish_analysis(app)
    assert not app.exception and not app.error
    assert calls == [("https://www.youtube.com/watch?v=new-song", "새로운 가사", "small")]
    new_id = app.session_state["run_id"]
    assert new_id != "final"
    assert app.session_state["workspace_tab"] == "가사 싱크 검토"
    assert app.button(key=f"saved_result_{new_id}").label == "새로운 노래"
    assert len(list((tmp_path / "output").glob("*.json"))) == 2
    assert [path.read_bytes() for path in paths] == before
    app.button(key="saved_result_final").click().run(timeout=20)
    assert app.session_state["result"]["lines"] == loaded_lines


@pytest.mark.parametrize("invalid_text", ["", "  ", None, "첫 줄\n둘째 줄"])
def test_full_editor_saves_text_and_preserves_files_on_invalid_input(tmp_path, monkeypatch, invalid_text):
    import json

    app, original, paths, _ = loaded_final_fixture(tmp_path, monkeypatch)
    columns = json.loads(app.get("dataframe")[0].proto.columns)
    assert not columns["text"].get("disabled", False)
    editor_key = f"review_editor_final_{app.session_state['review_revision']}"
    app.session_state[editor_key] = {"edited_rows": {"0": {"text": "수정한 첫 가사"}},
                                     "added_rows": [], "deleted_rows": []}
    next(b for b in app.button if b.label == "수정 적용 및 파일 저장").click().run(timeout=20)
    assert not app.exception and not app.error
    saved = json.loads(paths[1].read_text(encoding="utf-8"))
    assert saved["lines"][0]["text"] == "수정한 첫 가사"
    assert saved["lines"][0]["start"] == original["lines"][0]["start"]
    assert saved["lines"][0]["accepted"] == original["lines"][0]["accepted"]
    assert "[00:05.00]수정한 첫 가사" in paths[0].read_text(encoding="utf-8")
    app.button(key="saved_result_final").click().run(timeout=20)
    assert app.session_state["result"]["lines"][0]["text"] == "수정한 첫 가사"
    before = [p.read_bytes() for p in paths]
    editor_key = f"review_editor_final_{app.session_state['review_revision']}"
    app.session_state[editor_key] = {"edited_rows": {"0": {"text": invalid_text}},
                                     "added_rows": [], "deleted_rows": []}
    next(b for b in app.button if b.label == "수정 적용 및 파일 저장").click().run(timeout=20)
    assert not app.exception and app.error
    assert [p.read_bytes() for p in paths] == before
    assert app.session_state["result"]["lines"][0]["text"] == "수정한 첫 가사"


def finish_analysis(app):
    """Wait for the fake background pipeline, then collect its result in the UI."""
    job = app.session_state["analysis_job"] if "analysis_job" in app.session_state else None
    if job is not None:
        assert job.done.wait(5)
        app.run(timeout=20)
