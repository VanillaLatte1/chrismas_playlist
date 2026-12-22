import pytest

from modules.lrc_writer import (
    apply_inline_review,
    apply_review,
    apply_tap_review,
    format_timestamp,
    prepare_export,
    review_token,
    write_outputs,
)


def sample():
    return {"metadata": {"title": "테스트", "artist": "작성자", "album": ""}, "duration": 90,
            "lines": [{"line": 1, "text": "원본 가사!", "start": 15.32, "accepted": True, "status": "matched"},
                      {"line": 2, "text": "검토할 가사", "start": None, "accepted": False, "status": "review"}]}


def test_rounding_carry_and_long_minutes():
    assert format_timestamp(59.999) == "[01:00.00]"
    assert format_timestamp(15.325) == "[00:15.33]"
    assert format_timestamp(3601.2) == "[60:01.20]"


def test_offset_once_and_omission_and_original_not_mutated():
    original = sample()
    lrc, report = prepare_export(original, 200)
    assert "[00:15.52]원본 가사!" in lrc
    assert "[offset:0]" in lrc
    assert "검토할 가사" not in lrc
    assert report["export"]["omitted"] == 1
    assert original["lines"][0]["start"] == 15.32
    assert prepare_export(report, 200)[0] == lrc


@pytest.mark.parametrize("timestamp", [-1, float("nan"), float("inf"), 100])
def test_invalid_manual_time_rejected(timestamp):
    result = sample()
    result["lines"][0]["start"] = timestamp
    with pytest.raises(ValueError):
        prepare_export(result)


def test_negative_offset_is_not_silently_clamped():
    with pytest.raises(ValueError):
        prepare_export(sample(), -20000)


@pytest.mark.parametrize("start,offset_ms,duration", [
    (89.0, 2000, 90.0),
    (89.0, 1001, 90.0),  # Still invalid when rounding would hide the overrun.
    (89.005, 1000, 90.006),  # The exported centisecond exceeds the audio length.
])
def test_offset_beyond_audio_duration_is_rejected(start, offset_ms, duration):
    result = sample()
    result["duration"] = duration
    result["lines"][0]["start"] = start
    with pytest.raises(ValueError, match="1행: offset 적용 후 시간이 음원 범위를 벗어났습니다"):
        prepare_export(result, offset_ms)


@pytest.mark.parametrize("start,offset_ms,duration", [
    (89.0, 999, 90.0),
    (89.0, 1000, 90.0),
    (89.004, 1000, 90.006),
])
def test_offset_within_audio_duration_including_endpoint_is_allowed(start, offset_ms, duration):
    result = sample()
    result["duration"] = duration
    result["lines"][0]["start"] = start
    lrc, report = prepare_export(result, offset_ms)
    assert "[01:30.00]원본 가사!" in lrc
    assert report["lines"][0]["effective_start"] <= duration
    assert result["lines"][0]["start"] == start


def test_offset_without_known_duration_remains_supported():
    result = sample()
    result.pop("duration")
    lrc, _ = prepare_export(result, 100000)
    assert "[01:55.32]원본 가사!" in lrc


def test_invalid_offset_preserves_existing_output_files(tmp_path):
    result = sample()
    result["lines"][0]["start"] = 89.0
    paths = write_outputs(result, tmp_path, "reviewed")
    original = [path.read_bytes() for path in paths]
    with pytest.raises(ValueError, match="offset 적용 후 시간이 음원 범위를 벗어났습니다"):
        write_outputs(result, tmp_path, "reviewed", 2000)
    assert [path.read_bytes() for path in paths] == original


def test_duplicate_or_reversed_time_is_not_sorted_silently():
    result = sample()
    result["lines"][1].update(start=15.321, accepted=True)
    with pytest.raises(ValueError):
        prepare_export(result)


def test_accepting_without_time_is_error():
    result = sample()
    result["lines"][1]["accepted"] = True
    with pytest.raises(ValueError):
        prepare_export(result)


def test_utf8_write_and_path_sanitization(tmp_path):
    lrc, report = write_outputs(sample(), tmp_path, "../../테스트")
    assert lrc.parent == tmp_path
    assert "원본 가사!" in lrc.read_text(encoding="utf-8")
    assert "검토할 가사" in report.read_text(encoding="utf-8")


def test_review_edits_lyrics_and_preserves_original_evidence():
    result = sample()
    edits = [{"line": 1, "start": 15.32, "accepted": True},
             {"line": 2, "start": 20.1, "accepted": True, "text": "바꾼 가사"}]
    reviewed = apply_review(result, edits)
    assert reviewed["lines"][1]["text"] == "바꾼 가사"
    assert reviewed["lines"][1]["original_text"] == "검토할 가사"
    assert reviewed["lines"][1]["review_result_before_user"] == result["lines"][1]
    assert reviewed["lines"][1]["status"] == "manual"
    assert result["lines"][1]["start"] is None


def test_inline_edit_changes_confirmed_line_and_applies_offset_exactly_once():
    result = sample()
    result["lines"][1].update(start=30, accepted=True)
    edit = {"kind": "line_edit", "line": 1, "time": 16.5, "token": review_token(result, 500)}
    reviewed = apply_inline_review(result, edit, 500)
    assert reviewed["lines"][0]["start"] == 16
    assert reviewed["lines"][1] == result["lines"][1]
    assert "[00:16.50]원본 가사!" in prepare_export(reviewed, 500)[0]
    assert result["lines"][0]["start"] == 15.32
    assert reviewed["lines"][0]["reviewed_by_user"]


@pytest.mark.parametrize("patch", [
    {"token": "stale"}, {"line": True}, {"line": 99}, {"kind": "unknown"},
    {"time": True}, {"time": "16"}, {"time": float("nan")}, {"time": -1}, {"time": 91},
])
def test_invalid_inline_edits_are_rejected(patch):
    result = sample()
    edit = {"kind": "line_edit", "line": 1, "time": 16.5, "token": review_token(result), **patch}
    with pytest.raises(ValueError):
        apply_inline_review(result, edit)


def test_inline_edit_checks_following_lyric_and_negative_raw_time():
    result = sample()
    result["lines"][1].update(start=20, accepted=True)
    with pytest.raises(ValueError):
        apply_inline_review(result, {"kind": "line_edit", "line": 1, "time": 20,
                                     "token": review_token(result)})
    with pytest.raises(ValueError):
        apply_inline_review(result, {"kind": "line_edit", "line": 1, "time": .1,
                                     "token": review_token(result, 500)}, 500)


def test_tap_batch_preserves_original_and_exports_audio_clock_with_offset_once():
    import copy
    result = sample()
    result["review_summary"] = {"pending": 1, "confirmed": 1, "direct_listening_performed": False}
    original = copy.deepcopy(result)
    batch = {"token": review_token(result, 200), "entries": [{"line": 2, "time": 20.25}]}
    reviewed = apply_tap_review(result, batch, 200)
    assert reviewed["lines"][1]["start"] == 20.05
    assert "[00:20.25]검토할 가사" in prepare_export(reviewed, 200)[0]
    assert reviewed["lines"][0] == original["lines"][0]
    assert reviewed["review_summary"]["pending"] == 0
    assert reviewed["review_summary"]["status"] == "completed"
    assert reviewed["review_summary"]["direct_listening_performed"] is False
    assert reviewed["lines"][1]["review_evidence"]["method"] == "user_tap_sync"
    assert result == original


@pytest.mark.parametrize("entries", [
    [], [{"line": 2, "time": True}], [{"line": 2, "time": float("nan")}],
    [{"line": 2, "time": 91}], [{"line": 2, "time": -1}],
    [{"line": 2, "time": 15.321}], [{"line": 1, "time": 15}],
    [{"line": 2, "time": 20}, {"line": 2, "time": 21}],
    [{"line": 3, "time": 20}], [{"line": True, "time": 20}],
])
def test_invalid_tap_batches_do_not_mutate_saved_result(entries):
    import copy
    result = sample()
    before = copy.deepcopy(result)
    with pytest.raises(ValueError):
        apply_tap_review(result, {"token": review_token(result), "entries": entries})
    assert result == before


def test_tap_draft_cannot_cross_recordings_offsets_revisions_or_exclusions():
    import copy
    result = sample()
    batch = {"token": review_token(result), "entries": [{"line": 2, "time": 20}]}
    for changed in [dict(result, source="another-recording"),
                    dict(result, metadata={"title": "변경한 제목"}),
                    dict(result, audio_path="different.wav")]:
        with pytest.raises(ValueError, match="바뀌었습니다"):
            apply_tap_review(changed, batch)
    with pytest.raises(ValueError, match="바뀌었습니다"):
        apply_tap_review(result, batch, 100)
    changed = copy.deepcopy(result)
    changed["lines"][0]["start"] = 16
    with pytest.raises(ValueError, match="바뀌었습니다"):
        apply_tap_review(changed, batch)
    result["lines"][1]["reviewed_exclusion"] = True
    batch["token"] = review_token(result)
    with pytest.raises(ValueError, match="제외한 가사"):
        apply_tap_review(result, batch)


def test_partial_tap_batch_checks_confirmed_following_boundary_and_keeps_other_rows_pending():
    result = sample()
    result["lines"].extend([
        {"line": 3, "text": "같은 후렴", "start": None, "accepted": False},
        {"line": 4, "text": "확정 후렴", "start": 30, "accepted": True},
    ])
    batch = {"token": review_token(result), "entries": [{"line": 2, "time": 31}]}
    with pytest.raises(ValueError, match="이전 확정 행"):
        apply_tap_review(result, batch)
    batch["entries"][0]["time"] = 20
    reviewed = apply_tap_review(result, batch)
    assert reviewed["review_summary"]["pending"] == 1
    assert not reviewed["lines"][2]["accepted"]


@pytest.mark.parametrize("accepted", [False, True])
def test_text_only_edit_preserves_evidence_and_roundtrips(tmp_path, accepted):
    import copy
    import json

    result = sample()
    row = result["lines"][0]
    row.update(accepted=accepted, reviewed_exclusion=not accepted,
               review_evidence={"method": "asr", "recognized_text": row["text"]})
    original = copy.deepcopy(result)
    edits = copy.deepcopy(result["lines"])
    edits[0]["text"] = "수정한 가사"
    reviewed = apply_review(result, edits)
    for key, value in row.items():
        if key != "text":
            assert reviewed["lines"][0][key] == value
    assert reviewed["lines"][0]["review_result_before_user"] == row
    assert review_token(result) != review_token(reviewed)
    paths = write_outputs(reviewed, tmp_path, "edited")
    saved = json.loads(paths[1].read_text(encoding="utf-8"))
    assert saved["lines"][0]["text"] == "수정한 가사"
    assert ("[00:15.32]수정한 가사" in paths[0].read_text(encoding="utf-8")) == accepted
    edits[0]["text"] = "다시 수정"
    second = apply_review(saved, edits)
    assert second["lines"][0]["original_text"] == row["text"]
    assert second["lines"][0]["review_result_before_user"] == row
    assert len(second["lines"][0]["text_edit_history"]) == 2
    assert result == original


@pytest.mark.parametrize("text", [None, "", "  ", 123, float("nan"), "첫 줄\n둘째 줄", "가사\r", "가사\x00"])
def test_invalid_text_preserves_files(tmp_path, text):
    import copy

    result = sample()
    original = copy.deepcopy(result)
    paths = write_outputs(result, tmp_path, "edited")
    before = [p.read_bytes() for p in paths]
    edits = copy.deepcopy(result["lines"])
    edits[1]["text"] = text
    with pytest.raises(ValueError, match="가사는"):
        write_outputs(apply_review(result, edits), tmp_path, "edited")
    assert [p.read_bytes() for p in paths] == before
    assert result == original
