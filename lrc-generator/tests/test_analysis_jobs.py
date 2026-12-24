from threading import Event

import pytest
from streamlit.testing.v1 import AppTest

from config import Settings
from modules.analysis_jobs import AnalysisRunner, get_analysis_runner
from modules.common import PipelineError


def result_for(root):
    return {"metadata": {"title": "분석 테스트"}, "duration": 30,
            "audio_path": str(root / "audio.wav"),
            "lines": [{"line": 1, "text": "첫 가사", "start": 2, "accepted": True,
                       "confidence": .9, "status": "matched"}]}


@pytest.mark.parametrize("fail", [False, True])
def test_worker_blocks_duplicates_preserves_upload_and_releases_after_finish(tmp_path, monkeypatch, fail):
    entered, release = Event(), Event()
    upload = tmp_path / "upload.wav"
    upload.write_bytes(b"audio")
    calls = []

    def analyze(source, lyrics, settings, progress, **kwargs):
        calls.append(source)
        progress(35, "보컬 분리")
        entered.set()
        assert release.wait(10)
        assert upload.exists()
        if fail:
            raise PipelineError("테스트 분석 실패")
        return result_for(tmp_path)

    monkeypatch.setattr("modules.pipeline.run_pipeline", analyze)
    runner = AnalysisRunner(tmp_path)
    job = runner.start(str(upload), "첫 가사", Settings(), upload)
    try:
        assert entered.wait(5)
        assert runner.current() is job
        assert job.snapshot().percent == 35
        assert job.snapshot().running
        with pytest.raises(PipelineError, match="이미 진행 중"):
            runner.start("other", "가사", Settings())
        assert len(calls) == 1
    finally:
        release.set()
        assert job.done.wait(5)
    assert not upload.exists()
    assert not job.snapshot().running
    assert bool(job.snapshot().error) == fail
    assert (tmp_path / "output" / f"{job.run_id}.json").exists() != fail
    monkeypatch.setattr("modules.pipeline.run_pipeline", lambda *a, **kw: result_for(tmp_path))
    next_job = runner.start("next", "가사", Settings())
    assert next_job.done.wait(5)
    assert not next_job.snapshot().error


@pytest.mark.parametrize("fail", [False, True])
def test_app_shows_live_progress_and_disables_start_across_reruns_and_sessions(tmp_path, monkeypatch, fail):
    from pathlib import Path

    entered, release = Event(), Event()

    def analyze(source, lyrics, settings, progress, **kwargs):
        progress(35, "Demucs 보컬 분리")
        entered.set()
        assert release.wait(20)
        if fail:
            raise PipelineError("테스트 분석 실패")
        return result_for(tmp_path)

    monkeypatch.setattr("config.ROOT", tmp_path)
    monkeypatch.setattr("modules.pipeline.run_pipeline", analyze)
    monkeypatch.setattr("modules.player.render_sync_player", lambda *a, **kw: None)
    app_path = str(Path(__file__).resolve().parents[1] / "app.py")
    app = AppTest.from_file(app_path).run(timeout=20)
    app.text_input(key="source_url_0").set_value("https://www.youtube.com/watch?v=test")
    app.text_area(key="lyrics_text_0").set_value("첫 가사")
    app.button(key="analyze").click().run(timeout=20)
    job = get_analysis_runner(tmp_path).current()
    try:
        assert entered.wait(5)
        assert not app.exception
        assert app.button(key="analyze").disabled
        assert "35%" in app.get("progress")[0].proto.text
        assert "Demucs 보컬 분리" in app.get("progress")[0].proto.text
        assert any("경과" in item.value for item in app.caption)
        job.progress(65, "단어 타임스탬프 추출")
        app.run(timeout=20)
        assert app.button(key="analyze").disabled
        assert "65%" in app.get("progress")[0].proto.text
        assert app.text_area(key="lyrics_text_0").value == "첫 가사"
        other = AppTest.from_file(app_path).run(timeout=20)
        assert other.button(key="analyze").disabled
        assert "65%" in other.get("progress")[0].proto.text
    finally:
        release.set()
        assert job.done.wait(5)
    app.run(timeout=20)
    other.run(timeout=20)
    assert not app.exception and not other.exception
    assert not app.button(key="analyze").disabled
    assert not other.button(key="analyze").disabled
    assert not app.get("progress")
    if fail:
        assert any("테스트 분석 실패" in error.value for error in app.error)
        assert "result" not in app.session_state
    else:
        assert app.session_state["workspace_tab"] == "가사 싱크 검토"
        assert app.session_state["result"]["metadata"]["title"] == "분석 테스트"
        assert app.button(key=f"saved_result_{job.run_id}").label == "분석 테스트"


def test_save_failure_does_not_report_success(tmp_path, monkeypatch):
    monkeypatch.setattr("modules.pipeline.run_pipeline", lambda *a, **kw: result_for(tmp_path))

    def fail_save(*a, **kw):
        raise OSError("저장 공간 부족")

    monkeypatch.setattr("modules.analysis_jobs.write_outputs", fail_save)
    job = AnalysisRunner(tmp_path).start("test", "가사", Settings())
    assert job.done.wait(5)
    assert job.snapshot().error == "저장 공간 부족"
    assert not job.snapshot().running
    assert job.snapshot().percent < 100
