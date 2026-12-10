import copy

import numpy as np
import pytest

from config import Settings
from main import parser
from modules.aligner import align_lyrics
from modules.review_worker import target_alignment
from modules.reviewer import (
    alignment_jobs,
    automatic_review,
    choose_onset,
    confirmation_jobs,
    merge_regions,
    observations,
    refinement_jobs,
    regional_consensus,
    resolve_rows,
    retry_windows,
    run_ctc,
    vocal_evidence,
)


def words(*values):
    return [{"text": text, "start": start, "end": start + .6, "probability": .96}
            for text, start in values]


def evidence(start, source="mix", kind="context", job=None):
    return {"start": start, "end": start + 2, "first_score": .9, "mean_score": .85,
            "source": source, "kind": kind, "job": job or source + kind}


def test_review_enabled_by_default_and_cli_opt_out():
    assert Settings().auto_review
    assert not parser().parse_args(["generate"]).no_auto_review
    assert parser().parse_args(["generate", "--no-auto-review"]).no_auto_review


def test_no_pending_does_not_load_optional_models(monkeypatch):
    monkeypatch.setattr("modules.reviewer._whisperx_interpreter", lambda *_: pytest.fail("model lookup"))
    result = {"lines": [{"line": 1, "accepted": True}]}
    assert automatic_review(result, Settings())["auto_review"]["status"] == "not_needed"


def test_disabled_review_does_not_load_models(monkeypatch):
    monkeypatch.setattr("modules.reviewer._whisperx_interpreter", lambda *_: pytest.fail("model lookup"))
    result = {"lines": [{"line": 1, "accepted": False}]}
    assert automatic_review(result, Settings(auto_review=False))["auto_review"]["status"] == "disabled"


def test_missing_region_is_bounded_and_long_regions_have_context_overlap():
    rows = align_lyrics("앞 노래\n빠진 가사\n뒤 노래", words(("앞", 10), ("노래", 11), ("뒤", 120), ("노래", 121)))
    windows = retry_windows(rows, 150)
    assert windows and all(0 <= w["start"] < w["end"] <= 150 for w in windows)
    assert all(w["end"] - w["start"] <= 54 for w in windows)
    assert windows[0]["core_start"] < 20 and windows[-1]["core_end"] > 120
    assert windows[0]["end"] > windows[1]["start"]


def test_overlap_merge_does_not_duplicate_recognized_phrase():
    original = words(("시작", 1), ("옛", 6), ("끝", 20))
    regions = [
        {"window": {"core_start": 4, "core_end": 10}, "words": words(("다시", 6), ("후렴", 10))},
        {"window": {"core_start": 10, "core_end": 15}, "words": words(("후렴", 10), ("노래", 13))},
    ]
    merged = merge_regions(original, regions)
    assert [w["text"] for w in merged] == ["시작", "다시", "후렴", "노래", "끝"]


def test_regional_retry_cannot_remove_already_matched_echo():
    original = words(("앞", 2), ("후렴", 10), ("짧은 메아리", 15), ("뒤", 20))
    retry = [{"window": {"core_start": 8, "core_end": 25},
              "words": words(("후렴", 10.1), ("뒤", 20.1))}]
    merged = merge_regions(original, retry, {2})
    assert [w["text"] for w in merged] == ["앞", "후렴", "짧은 메아리", "뒤"]


def test_ctc_window_reaches_back_to_previous_evidence_for_sustained_note():
    rows = [{"line": 1, "text": "앞 노래", "candidate_start": 20, "end": 24.8},
            {"line": 2, "text": "긴 첫 음절", "candidate_start": 32, "end": 37},
            {"line": 3, "text": "다음 가사", "candidate_start": 44, "end": 50}]
    jobs = alignment_jobs(rows, {2}, 60)
    assert jobs[0]["start"] < 25 and jobs[0]["end"] < 38
    context = next(j for j in jobs if j["kind"] == "context")
    assert context["char_offset"] == 3
    assert context["text"] == "앞 노래 긴 첫 음절"
    local = next(j for j in jobs if j["kind"] == "local")
    assert local["start"] > 31


def test_context_character_mapping_preserves_target_and_rejects_missing_chars():
    job = {"target_text": "그 얘기!", "char_offset": 2}
    chars = [{"char": c, "start": i, "end": i+.5, "score": .9} for i,c in enumerate("앞말그얘기")]
    result = target_alignment({"segments": [{"chars": chars}]}, job)
    assert result["valid"] and result["chars"][0]["start"] == 2
    assert not target_alignment({"segments": [{"chars": chars[:-1]}]}, job)["valid"]


def test_zero_score_or_untimed_first_character_is_not_evidence():
    job = {"id": "2:context", "line": 2, "kind": "context", "start": 0, "end": 10}
    aligned = {job["id"]: {"mix": {"valid": True, "timed_fraction": 1, "mean_score": .9,
                                       "chars": [{"char": "그", "start": 3, "end": 3.02, "score": 0}]}}}
    assert observations([job], aligned) == {}


def test_wide_ctc_agreement_cannot_steal_previous_syllable():
    row = {"text": "그 얘기", "matched_text": "그 얘기", "word_indices": [1, 2]}
    audio = np.ones(16000 * 15, dtype=np.float32) * .2
    wrong = [evidence(5, "mix", "wide"), evidence(5.02, "vocals", "wide")]
    assert choose_onset(row, wrong, audio, 2) is None
    correct = [evidence(7, "mix", "context"), evidence(7.01, "vocals", "refine"), evidence(7, "mix", "refine")]
    assert choose_onset(row, wrong + correct, audio, 2)["start"] == 7.01


def test_forced_alignment_does_not_certify_unrecognized_lyrics():
    row = {"text": "다른 원문", "matched_text": "광고 안내", "word_indices": [1]}
    proofs = [evidence(2), evidence(2, "vocals", "refine")]
    assert choose_onset(row, proofs, np.zeros(16000 * 10), 2) is None


def test_context_disambiguates_previous_final_syllable_even_when_it_has_energy():
    audio = np.zeros(16000 * 15, dtype=np.float32)
    audio[5*16000:10*16000] = .2
    row = {"text": "너는 작지 않도다", "matched_text": "너는 작지 않도다", "word_indices": [1]}
    previous = [evidence(5, "mix", "wide"), evidence(5, "vocals", "refine")]
    current = [evidence(7, "mix", "context"), evidence(7.01, "vocals", "refine")]
    assert choose_onset(row, previous + current, audio, 2)["start"] == 7.01


def test_refinement_keeps_audio_before_an_early_ctc_onset():
    row = {"line": 1, "text": "긴 음절"}
    base = {"id": "1:wide", "line": 1, "kind": "wide", "start": 5, "end": 12,
            "text": row["text"], "target_text": row["text"]}
    jobs = refinement_jobs([row], [base], {1: [evidence(5.05)]}, np.zeros(240000))
    assert jobs[0]["start"] < 5


def test_disputed_context_gets_narrow_confirmation_without_repeating_agreed_jobs():
    jobs = [{"id": "2:wide", "line": 2, "kind": "wide", "start": 3, "end": 12,
             "text": "가사", "target_text": "가사"}]
    observed = {2: [evidence(5, "mix", "refine"), evidence(5, "vocals", "refine"),
                    evidence(7, "vocals", "context")]}
    retry = confirmation_jobs(jobs, observed, 2)
    assert len(retry) == 1 and retry[0]["start"] == pytest.approx(6.85)
    observed[2] += [evidence(7, "mix", "refine"), evidence(7, "vocals", "refine")]
    assert confirmation_jobs(jobs, observed, 2) == []


def test_sustained_onset_requires_continuous_vocals_and_real_ctc_agreement():
    audio = np.zeros(16000 * 15, dtype=np.float32)
    audio[2*16000:10*16000] = .2
    row = {"text": "영광을", "matched_text": "영광을", "word_indices": [1]}
    proofs = [evidence(2, "mix", "wide"), evidence(2, "mix", "refine"), evidence(8, "vocals", "wide")]
    accepted = choose_onset(row, proofs, audio, 2)
    assert accepted["start"] == 2 and accepted["sustained_note"]["continuous"]
    audio[4*16000:5*16000] = 0
    assert choose_onset(row, proofs, audio, 2) is None


def test_silence_never_supplies_an_onset():
    assert not vocal_evidence(np.zeros(16000 * 20), 3, 10)["onset_supported"]


def test_breathy_onset_needs_local_crosscheck_and_voiced_audio():
    row = {"text": "함께하자", "matched_text": "함께하자", "word_indices": [1], "candidate_start": 3.7}
    proofs = [evidence(4, "mix", "local"), evidence(4.02, "vocals", "local"),
              evidence(4.01, "vocals", "refine")]
    audio = np.ones(16000 * 10, dtype=np.float32) * .2
    assert choose_onset(row, proofs, audio, 2)["start"] == 4.01
    assert choose_onset(row, proofs, np.zeros_like(audio), 2) is None
    assert choose_onset(row, proofs[1:], audio, 2) is None
    # A short voiced syllable interrupted by consonant closures is not silence.
    articulated = np.zeros_like(audio)
    articulated[int(4.04*16000):int(4.09*16000)] = .2
    articulated[int(4.13*16000):int(4.18*16000)] = .2
    assert choose_onset(row, proofs, articulated, 2)["start"] == 4.01


def test_word_fallback_requires_two_recognitions_and_vocal_onset():
    data = words(("우리", 2), ("노래", 3))
    variant = {"lines": align_lyrics("우리 노래", data)}
    audio = np.zeros(16000 * 10, dtype=np.float32)
    audio[2*16000:4*16000] = .2
    assert regional_consensus({"mix": variant}, {1}, audio) == {}
    verified = regional_consensus({"mix": variant, "vocals": variant}, {1}, audio)
    assert verified[1]["method"] == "regional_asr_consensus"
    assert regional_consensus({"mix": variant, "vocals": variant}, {1}, np.zeros_like(audio)) == {}


def test_refinement_requires_context_or_signal_start():
    row = {"line": 1, "text": "노래"}
    jobs = [{"id": "1:wide", "line": 1, "kind": "wide", "start": 0, "end": 10,
             "text": "노래", "target_text": "노래"}]
    assert refinement_jobs([row], jobs, {1: [evidence(4, kind="wide")]}, np.zeros(160000)) == []


def test_incomplete_repeat_group_cannot_be_mass_approved():
    data = words(("후렴", 10))
    rows = align_lyrics("후렴\n후렴", data)
    verified = {2: {"start": 10, "end": 11}}
    resolved = resolve_rows(rows, rows, verified, data, 30)
    assert not any(r["accepted"] for r in resolved)


def test_review_keeps_original_text_confidence_and_existing_accepted_times():
    data = words(("앞말", 2), ("틀린가사", 5), ("뒷말", 10))
    original = align_lyrics("앞말\n틀린가사\n뒷말", data)
    original[1].update(start=None, accepted=False, issues=["low_confidence"], confidence=.4, status="review")
    before = copy.deepcopy(original)
    output = resolve_rows(original, original, {2: {"start": 5.03, "end": 6}}, data, 20)
    assert original == before
    assert output[0] == before[0] and output[2] == before[2]
    assert output[1]["text"] == "틀린가사" and output[1]["confidence"] == .4
    assert output[1]["status"] == "auto_reviewed" and not output[1]["reviewed_by_user"]


@pytest.mark.parametrize("start", [1, 2.001, 10, 25, float("nan")])
def test_recovered_start_cannot_cross_accepted_neighbors_or_audio_bounds(start):
    data = words(("앞", 2), ("중간", 5), ("뒤", 10))
    rows = align_lyrics("앞\n중간\n뒤", data)
    rows[1].update(start=None, accepted=False)
    result = resolve_rows(rows, rows, {2: {"start": start, "end": 6}}, data, 20)
    assert not result[1]["accepted"]


def review_fixture(tmp_path):
    import wave

    from modules.common import file_hash

    audio = tmp_path / "song.wav"
    pcm = np.zeros(16000 * 8, dtype="<i2")
    pcm[2*16000:4*16000] = 6000
    with wave.open(str(audio), "wb") as stream:
        stream.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        stream.writeframes(pcm.tobytes())
    data = words(("우리", 2), ("노래", 3))
    rows = align_lyrics("우리 노래", data)
    rows[0].update(start=None, accepted=False, status="review", confidence=.7, issues=["low_confidence"])
    result = {"source": {"audio_sha256": file_hash(audio)}, "audio_path": str(audio),
              "analysis_audio_path": str(audio), "duration": 8, "lines": rows,
              "transcript": {"words": data, "device": "cpu"}}
    settings = Settings(temp_dir=tmp_path / "cache")
    settings.temp_dir.mkdir()
    return result, settings


def test_review_cache_reuses_evidence_but_changed_lyrics_invalidate(tmp_path, monkeypatch):
    result, settings = review_fixture(tmp_path)
    calls = []
    monkeypatch.setattr("modules.reviewer.retry_windows", lambda *_: [])
    def align(sources, jobs, *_):
        calls.append(jobs)
        return {job["id"]: {source: {"valid": True, "timed_fraction": 1, "mean_score": .9,
            "chars": [{"char": c, "start": 2 + i*.1, "end": 2.1+i*.1, "score": .9}
                      for i,c in enumerate("우리노래")]} for source in sources} for job in jobs}
    monkeypatch.setattr("modules.reviewer.run_ctc", align)
    first = automatic_review(copy.deepcopy(result), settings)
    assert first["auto_review"]["recovered"] == 1 and len(calls) == 2
    second = automatic_review(copy.deepcopy(result), settings)
    assert second["auto_review"]["cache_hit"] and len(calls) == 2
    result["lines"][0]["text"] += "!"
    changed = automatic_review(result, settings)
    assert not changed["auto_review"]["cache_hit"] and len(calls) == 4
    assert changed["lines"][0]["text"] == "우리 노래!"


def test_review_stage_failure_preserves_initial_result(tmp_path, monkeypatch):
    from modules.common import PipelineError

    result, settings = review_fixture(tmp_path)
    before = copy.deepcopy(result["lines"])
    def fail(*_):
        raise PipelineError("테스트 메모리 부족")
    monkeypatch.setattr("modules.reviewer.transcribe_regions", fail)
    reviewed = automatic_review(result, settings)
    assert reviewed["lines"] == before
    assert reviewed["auto_review"]["status"] == "partial"
    assert "메모리 부족" in reviewed["auto_review"]["warnings"][0]


def test_ctc_reuses_completed_jobs_when_only_one_window_changes(tmp_path, monkeypatch):
    import json
    import sys
    from pathlib import Path

    from modules.common import write_json

    source = tmp_path / "source.wav"
    source.write_bytes(b"source bytes")
    monkeypatch.setattr("modules.reviewer._whisperx_interpreter", lambda *_: sys.executable)
    calls = []
    def worker(command, timeout):
        request = json.loads(Path(command[2]).read_text(encoding="utf-8"))
        calls.append([job["id"] for job in request["jobs"]])
        write_json(Path(command[3]), {job["id"]: {"mix": {"valid": False, "chars": []}}
                                      for job in request["jobs"]})
    monkeypatch.setattr("modules.reviewer.run_command", worker)
    settings = Settings(temp_dir=tmp_path)
    first = {"id": "1:wide", "start": 1, "end": 3}
    second = {"id": "2:wide", "start": 4, "end": 6}
    run_ctc({"mix": source}, [first], settings, "cpu")
    run_ctc({"mix": source}, [first, second], settings, "cpu")
    run_ctc({"mix": source}, [first, second], settings, "cpu")
    run_ctc({"mix": source}, [{**first, "start": .5}, second], settings, "cpu")
    assert calls == [["1:wide"], ["2:wide"], ["1:wide"]]
