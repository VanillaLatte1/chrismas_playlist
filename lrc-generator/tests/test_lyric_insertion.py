import copy
import json

import pytest

from modules.lrc_writer import (
    apply_inline_review,
    apply_lyric_additions,
    apply_lyric_text_edit,
    apply_review,
    apply_tap_review,
    assert_saved_review_current,
    insert_lyrics,
    lyric_text_changed,
    plan_lyric_additions,
    prepare_export,
    review_token,
    write_outputs,
)


def saved_song(offset_ms=120):
    rows = [
        {"line": 1, "text": "첫 가사", "start": 10.0, "candidate_start": 9.9,
         "accepted": True, "confidence": .91, "status": "manual", "issues": [],
         "reviewed_by_user": True, "review_evidence": {"method": "user_tap_sync"},
         "automatic_result_before_review": {"line": 1, "start": 9.9, "accepted": False}},
        {"line": 2, "text": "제외한 가사", "start": None, "candidate_start": 15.0,
         "accepted": False, "confidence": .1, "status": "review", "issues": ["no_match"],
         "reviewed_exclusion": True, "review_decision": "exclude_unverified_background_adlib",
         "review_reason": "확인할 근거 없음", "word_indices": [2]},
        {"line": 3, "text": "끝 가사", "start": 30.0, "candidate_start": 29.9,
         "accepted": True, "confidence": .9, "status": "manual", "issues": [],
         "review_evidence": {"method": "user_time_edit", "source_line": 3},
         "original_text": "원문", "text_edit_history": [{"before": "원문", "after": "끝 가사"}]},
    ]
    result = {
        "metadata": {"title": "합성 테스트", "artist": "", "album": ""},
        "duration": 90, "source": {"audio_sha256": "synthetic"}, "audio_path": "test.wav",
        "lines": rows, "transcript": {"words": [{"text": "합성", "start": 10, "end": 11}]},
        "auto_review": {"status": "completed", "remaining": 1,
                        "evidence": {"working_lines": copy.deepcopy(rows),
                                     "verified_lines": [1, 3], "observations": {"3": []}}},
        "agent_review": {"adjusted_lines": [3], "direct_listening_performed": False},
        "review_summary": {"status": "completed", "total": 3, "confirmed": 2,
                           "excluded": 1, "pending": 0, "basis": "All three rows reviewed.",
                           "user_tap_confirmed_lines": [1], "user_listening_confirmed_lines": [3],
                           "reviewed_at": "earlier", "direct_listening_performed": False},
        "user_tap_review": {"saved_at": "earlier", "lines": [1, 3]},
        "saved_result": {"label": "최종본", "status": "completed", "other": "retained"},
    }
    return prepare_export(result, offset_ms)[1]


@pytest.mark.parametrize("after_line,index", [(0, 0), (1, 1), (2, 2), (3, 3)])
def test_inserts_at_explicit_position_preserving_every_existing_row(after_line, index):
    original = saved_song()
    before = copy.deepcopy(original)
    changed = insert_lyrics(original, "반복\r\n\r\n반복\n새 구절", after_line, 120)
    assert original == before
    assert [row["text"] for row in changed["lines"]] == (
        [r["text"] for r in original["lines"][:index]] + ["반복", "반복", "새 구절"]
        + [r["text"] for r in original["lines"][index:]])
    assert [r["line"] for r in changed["lines"]] == list(range(1, 7))
    remaining = changed["lines"][:index] + changed["lines"][index + 3:]
    for old, current in zip(original["lines"], remaining):
        assert {**current, "line": old["line"]} == old
    for row in changed["lines"][index:index + 3]:
        assert row["start"] is None and row["candidate_start"] is None and row["end"] is None
        assert row["accepted"] is False and row["exported"] is False
        assert row["confidence"] == 0 and row["status"] == "review"
        assert row["issues"] == ["manual_addition"]
        assert row["review_evidence"]["analysis_performed"] is False
        assert row["review_evidence"]["direct_listening_performed"] is False
    assert prepare_export(changed, 120)[0] == prepare_export(original, 120)[0]
    assert changed["export"]["offset_ms"] == 120
    assert changed["export"]["omitted"] == 4
    assert changed["review_summary"]["pending"] == 3
    assert changed["review_summary"]["confirmed"] == 2
    assert changed["review_summary"]["excluded"] == 1
    assert changed["review_summary"]["status"] == "incomplete"


def test_preserves_historical_evidence_and_maps_live_references_across_insertions():
    original = saved_song()
    changed = insert_lyrics(original, "추가", 0, 120)
    for field in ("auto_review", "transcript", "agent_review"):
        assert changed[field] == original[field]
    assert changed["user_tap_review"] == {"saved_at": "earlier", "lines": [2, 4]}
    assert changed["review_summary"]["user_tap_confirmed_lines"] == [2]
    assert changed["review_summary"]["user_listening_confirmed_lines"] == [4]
    assert changed["saved_result"] == {"other": "retained"}
    history = changed["lyric_insertion_history"][0]
    assert history["line_mapping"] == [{"before": 1, "after": 2},
                                        {"before": 2, "after": 3},
                                        {"before": 3, "after": 4}]
    assert history["previous_review_summary"] == original["review_summary"]
    assert history["previous_saved_result"] == original["saved_result"]
    assert history["previous_user_tap_review"] == original["user_tap_review"]
    assert history["inserted_lines"] == [1]
    twice = insert_lyrics(changed, "추가", 2, 120)
    assert twice["lyric_insertion_history"][0] == history
    assert twice["user_tap_review"]["lines"] == [2, 5]
    assert twice["review_summary"]["user_listening_confirmed_lines"] == [5]
    assert twice["auto_review"] == original["auto_review"]
    changed["lines"][1]["automatic_result_before_review"]["start"] = 999
    changed["auto_review"]["evidence"]["verified_lines"].append(999)
    assert original == saved_song()


@pytest.mark.parametrize("lyrics", [None, 42, "", " \n\r\n ", "\ufeff", "가사\x00", "가사\t텍스트", "가사\x7f"])
def test_rejects_invalid_lyrics_without_touching_source_or_files(tmp_path, lyrics):
    original = saved_song()
    before = copy.deepcopy(original)
    paths = write_outputs(original, tmp_path, "song", 120)
    contents = [p.read_bytes() for p in paths]
    with pytest.raises(ValueError):
        write_outputs(insert_lyrics(original, lyrics, 1, 120), tmp_path, "song", 120)
    assert original == before
    assert [p.read_bytes() for p in paths] == contents


@pytest.mark.parametrize("position", [-1, 4, True, False, 1.0, "1", None])
def test_rejects_invalid_positions_without_touching_source(position):
    original = saved_song()
    before = copy.deepcopy(original)
    with pytest.raises(ValueError):
        insert_lyrics(original, "추가", position, 120)
    assert original == before


@pytest.mark.parametrize("offset_ms", [True, .5, "120", -20000, 90000])
def test_validates_export_offset_before_returning(offset_ms):
    original = saved_song()
    before = copy.deepcopy(original)
    with pytest.raises(ValueError):
        insert_lyrics(original, "추가", 1, offset_ms)
    assert original == before


def test_stale_taps_and_disk_revision_are_rejected_then_new_tap_confirms_inserted_row(tmp_path):
    original = saved_song()
    old_token = review_token(original, 120)
    changed = insert_lyrics(original, "추가", 1, 120)
    assert review_token(changed, 120) != old_token
    paths = write_outputs(changed, tmp_path, "song", 120)
    saved = json.loads(paths[1].read_text(encoding="utf-8"))
    assert_saved_review_current(paths[1], saved, 120)
    with pytest.raises(ValueError, match="바뀌었습니다"):
        assert_saved_review_current(paths[1], original, 120)
    with pytest.raises(ValueError, match="바뀌었습니다"):
        apply_tap_review(saved, {"token": old_token, "entries": [{"line": 2, "time": 20.12}]}, 120)
    reviewed = apply_tap_review(saved, {"token": review_token(saved, 120),
                                      "entries": [{"line": 2, "time": 20.12}]}, 120)
    assert reviewed["lines"][1]["start"] == 20.0
    assert reviewed["lines"][1]["review_result_before_user"]["issues"] == ["manual_addition"]
    assert reviewed["review_summary"]["pending"] == 0
    assert "[00:20.12]추가" in prepare_export(reviewed, 120)[0]


@pytest.mark.parametrize("inline", [True, False])
def test_manual_time_edit_confirms_inserted_row_and_updates_current_counts(inline):
    changed = insert_lyrics(saved_song(), "추가", 1, 120)
    if inline:
        reviewed = apply_inline_review(changed, {"kind": "line_edit", "line": 2,
                                                "time": 20.12,
                                                "token": review_token(changed, 120)}, 120)
    else:
        edits = copy.deepcopy(changed["lines"])
        edits[1].update(start=20.0, accepted=True)
        reviewed = apply_review(changed, edits)
    assert "[00:20.12]추가" in prepare_export(reviewed, 120)[0]
    assert reviewed["review_summary"]["pending"] == 0
    assert reviewed["review_summary"]["confirmed"] == 3
    assert reviewed["review_summary"]["status"] == "completed"


def test_existing_nonsequential_ids_are_explicit_positions_not_list_indices():
    original = saved_song(0)
    original["lines"][1]["line"] = 7
    original["lines"][2]["line"] = 9
    changed = insert_lyrics(original, "추가", 7)
    assert [r["text"] for r in changed["lines"]] == ["첫 가사", "제외한 가사", "추가", "끝 가사"]
    assert [r["line"] for r in changed["lines"]] == [1, 2, 3, 4]


@pytest.mark.parametrize("ids", [[1, 1, 3], [True, 2, 3], [0, 2, 3], [1, "2", 3]])
def test_ambiguous_existing_ids_are_rejected(ids):
    original = saved_song()
    for row, number in zip(original["lines"], ids):
        row["line"] = number
    with pytest.raises(ValueError):
        insert_lyrics(original, "추가", 0, 120)


def test_existing_pending_rows_and_negative_offset_survive_insertion():
    original = saved_song(-120)
    original["lines"][2].update(start=None, accepted=False, issues=["review_unverified"])
    original = prepare_export(original, -120)[1]
    changed = insert_lyrics(original, "\ufeff추가\n추가", 1, -120)
    assert changed["review_summary"]["pending"] == 3
    assert {**changed["lines"][-1], "line": 3} == original["lines"][-1]
    assert prepare_export(changed, -120)[0] == prepare_export(original, -120)[0]


def test_failed_new_row_confirmation_preserves_saved_files_and_existing_sync(tmp_path):
    changed = insert_lyrics(saved_song(), "추가", 1, 120)
    before = copy.deepcopy(changed)
    paths = write_outputs(changed, tmp_path, "song", 120)
    contents = [path.read_bytes() for path in paths]
    for time in (10.12, 30.12):
        with pytest.raises(ValueError, match="이전 확정 행"):
            reviewed = apply_tap_review(changed, {"token": review_token(changed, 120),
                                                "entries": [{"line": 2, "time": time}]}, 120)
            write_outputs(reviewed, tmp_path, "song", 120)
    assert changed == before
    assert [path.read_bytes() for path in paths] == contents


def test_player_exposes_inserted_rows_for_tapping_without_a_playback_cue():
    from modules.player import player_lyrics

    original = saved_song()
    changed = insert_lyrics(original, "추가", 1, 120)
    preview = player_lyrics(changed, 120)
    assert preview[1] == {"line": 2, "text": "추가", "excluded": False,
                          "start": None, "timestamp": "미확정"}
    assert [row["start"] for row in preview] == [10.12, None, None, 30.12]


def test_empty_timeline_accepts_first_pending_row():
    result = {"metadata": {}, "duration": 90, "lines": []}
    changed = insert_lyrics(result, "첫 가사", 0)
    assert changed["lines"][0]["line"] == 1
    assert changed["review_summary"]["pending"] == 1
    assert "첫 가사" not in prepare_export(changed)[0]
    assert result["lines"] == []


@pytest.mark.parametrize("lyrics,groups", [
    ("앞\n첫 가사\n제외한 가사\n끝 가사", [{"after_line": 0, "lyrics": "앞"}]),
    ("첫 가사\n중간\n제외한 가사\n끝 가사", [{"after_line": 1, "lyrics": "중간"}]),
    ("첫 가사\n제외한 가사\n끝 가사\n뒤", [{"after_line": 3, "lyrics": "뒤"}]),
    ("앞\n첫 가사\n중간1\n중간2\n제외한 가사\n다음\n끝 가사\n뒤", [
        {"after_line": 0, "lyrics": "앞"}, {"after_line": 1, "lyrics": "중간1\n중간2"},
        {"after_line": 2, "lyrics": "다음"}, {"after_line": 3, "lyrics": "뒤"}]),
])
def test_full_text_plan_and_application_preserve_existing_rows(lyrics, groups):
    original = saved_song()
    before = copy.deepcopy(original)
    assert plan_lyric_additions(original, lyrics) == groups
    changed = apply_lyric_additions(original, lyrics, 120)
    assert [row["text"] for row in changed["lines"]] == lyrics.splitlines()
    for old in original["lines"]:
        current = next(row for row in changed["lines"] if row["text"] == old["text"])
        assert {**current, "line": old["line"]} == old
    assert prepare_export(changed, 120)[0] == prepare_export(original, 120)[0]
    assert changed["export"]["offset_ms"] == 120
    assert changed["review_summary"]["pending"] == len(lyrics.splitlines()) - 3
    assert len(changed["lyric_insertion_history"]) == len(groups)
    assert changed["auto_review"] == before["auto_review"]
    assert changed["agent_review"] == before["agent_review"]
    assert original == before


@pytest.mark.parametrize("lyrics", [
    "첫 가사\n제외한 가사\n끝 가사",
    "\n 첫 가사 \n\n제외한 가사\r\n끝 가사\n\n",
    "\ufeff첫 가사\n제외한 가사\n끝 가사",
])
def test_unchanged_or_separator_only_full_text_is_noop(lyrics):
    original = saved_song()
    before = copy.deepcopy(original)
    assert plan_lyric_additions(original, lyrics) == []
    with pytest.raises(ValueError, match="새로 추가된 가사가 없습니다"):
        apply_lyric_additions(original, lyrics, 120)
    assert original == before


@pytest.mark.parametrize("lyrics", [
    "", "\n \n", "제외한 가사\n끝 가사", "첫 가사\n제외한 가사",
    "첫 가사\n수정한 가사\n끝 가사", "끝 가사\n제외한 가사\n첫 가사",
    "추가\n첫 가사\n수정한 가사\n끝 가사\n추가",
])
def test_full_text_edit_delete_or_reorder_rejects_before_any_insertion(tmp_path, monkeypatch, lyrics):
    original = saved_song()
    before = copy.deepcopy(original)
    paths = write_outputs(original, tmp_path, "song", 120)
    contents = [p.read_bytes() for p in paths]

    def unexpected_insert(*args, **kwargs):
        pytest.fail("The full text must be validated before inserting any group.")

    monkeypatch.setattr("modules.lrc_writer.insert_lyrics", unexpected_insert)
    with pytest.raises(ValueError, match="기존 가사의 내용과 순서를 유지"):
        write_outputs(apply_lyric_additions(original, lyrics, 120), tmp_path, "song", 120)
    assert original == before
    assert [p.read_bytes() for p in paths] == contents


def test_full_text_repeat_matching_is_stable_and_preserves_excluded_occurrence():
    original = saved_song()
    original["lines"][0]["text"] = "반복"
    original["lines"][1]["text"] = "반복"
    lyrics = "반복\n반복\n반복\n끝 가사\n반복"
    assert plan_lyric_additions(original, lyrics) == [
        {"after_line": 2, "lyrics": "반복"}, {"after_line": 3, "lyrics": "반복"}]
    changed = apply_lyric_additions(original, lyrics, 120)
    assert changed["lines"][:2] == original["lines"][:2]
    assert changed["lines"][1]["reviewed_exclusion"] is True
    assert changed["lines"][2]["issues"] == ["manual_addition"]
    assert changed["lines"][4]["issues"] == ["manual_addition"]


def test_full_text_matching_strips_comparison_text_without_editing_saved_text():
    original = saved_song()
    original["lines"][0]["text"] = "  첫 가사  "
    changed = apply_lyric_additions(original, "첫 가사\n 추가 \n제외한 가사\n끝 가사", 120)
    assert changed["lines"][0] == original["lines"][0]
    assert changed["lines"][1]["text"] == "추가"
    assert prepare_export(changed, 120)[0] == prepare_export(original, 120)[0]


def test_full_text_multiple_groups_use_positions_when_ids_are_nonsequential():
    original = saved_song()
    for row, number in zip(original["lines"], [30, 4, 90]):
        row["line"] = number
    original["user_tap_review"]["lines"] = [30, 90]
    original["review_summary"]["user_tap_confirmed_lines"] = [30]
    original["review_summary"]["user_listening_confirmed_lines"] = [90]
    lyrics = "앞\n첫 가사\n중간\n제외한 가사\n다음\n끝 가사\n뒤"
    assert [g["after_line"] for g in plan_lyric_additions(original, lyrics)] == [0, 30, 4, 90]
    changed = apply_lyric_additions(original, lyrics, 120)
    assert [r["text"] for r in changed["lines"]] == lyrics.splitlines()
    assert [r["line"] for r in changed["lines"]] == list(range(1, 8))
    assert changed["user_tap_review"]["lines"] == [2, 6]
    assert changed["review_summary"]["user_tap_confirmed_lines"] == [2]
    assert changed["review_summary"]["user_listening_confirmed_lines"] == [6]


@pytest.mark.parametrize("offset_ms", [-120, 120])
def test_full_text_additions_invalidate_old_tap_and_allow_new_confirmation(offset_ms):
    original = saved_song(offset_ms)
    lyrics = "첫 가사\n중간\n제외한 가사\n끝 가사\n뒤"
    changed = apply_lyric_additions(original, lyrics, offset_ms)
    batch = {"token": review_token(original, offset_ms),
             "entries": [{"line": 2, "time": 20 + offset_ms / 1000}]}
    with pytest.raises(ValueError, match="바뀌었습니다"):
        apply_tap_review(changed, batch, offset_ms)
    batch["token"] = review_token(changed, offset_ms)
    reviewed = apply_tap_review(changed, batch, offset_ms)
    assert reviewed["lines"][1]["start"] == 20
    assert reviewed["review_summary"]["pending"] == 1
    assert reviewed["lines"][-1]["start"] is None


def test_full_text_later_insertion_failure_never_mutates_input(tmp_path, monkeypatch):
    original = saved_song()
    before = copy.deepcopy(original)
    paths = write_outputs(original, tmp_path, "song", 120)
    contents = [p.read_bytes() for p in paths]
    calls = []

    def fail_second(result, lyrics, after_line, offset_ms):
        calls.append(after_line)
        if len(calls) == 2:
            raise ValueError("simulated insertion failure")
        return insert_lyrics(result, lyrics, after_line, offset_ms)

    monkeypatch.setattr("modules.lrc_writer.insert_lyrics", fail_second)
    with pytest.raises(ValueError, match="simulated insertion failure"):
        write_outputs(apply_lyric_additions(original, "앞\n첫 가사\n제외한 가사\n끝 가사\n뒤", 120),
                      tmp_path, "song", 120)
    assert calls == [3, 0]
    assert original == before
    assert [p.read_bytes() for p in paths] == contents


def test_full_text_empty_existing_timeline_can_receive_first_lyrics():
    original = {"metadata": {}, "lines": []}
    assert plan_lyric_additions(original, "\n \n") == []
    assert plan_lyric_additions(original, "첫\n첫") == [{"after_line": 0, "lyrics": "첫\n첫"}]
    changed = apply_lyric_additions(original, "첫\n첫")
    assert [r["text"] for r in changed["lines"]] == ["첫", "첫"]
    assert changed["review_summary"]["pending"] == 2


@pytest.mark.parametrize("lyrics,changed", [
    ("첫 가사\n제외한 가사\n끝 가사", False),
    ("\ufeff 첫 가사 \n\n제외한 가사\r\n 끝 가사 \n", False),
    ("수정 가사\n제외한 가사\n끝 가사", True),
    ("첫 가사\n끝 가사", True),
    ("새 가사\n첫 가사\n제외한 가사\n끝 가사", True),
    ("", True),
])
def test_text_changed_detects_add_delete_and_edit_but_ignores_blank_separators(lyrics, changed):
    original = saved_song()
    before = copy.deepcopy(original)
    assert lyric_text_changed(original, lyrics) is changed
    assert original == before
    if not changed:
        with pytest.raises(ValueError, match="변경된 가사가 없습니다"):
            apply_lyric_text_edit(original, lyrics, 120)


def test_mixed_text_edit_delete_and_add_preserve_timing_and_archive_deleted_rows():
    original = saved_song()
    before = copy.deepcopy(original)
    changed = apply_lyric_text_edit(original, "고친 첫 가사\n끝 가사\n새 가사", 120)
    assert [r["text"] for r in changed["lines"]] == ["고친 첫 가사", "끝 가사", "새 가사"]
    assert changed["lines"][0]["start"] == 10
    assert changed["lines"][0]["review_evidence"] == original["lines"][0]["review_evidence"]
    assert changed["lines"][0]["original_text"] == "첫 가사"
    assert changed["lines"][0]["review_result_before_user"] == original["lines"][0]
    assert changed["lines"][0]["text_edit_history"][-1]["after"] == "고친 첫 가사"
    assert {**changed["lines"][1], "line": 3} == original["lines"][2]
    assert changed["lines"][2]["start"] is None
    assert changed["lines"][2]["issues"] == ["manual_addition"]
    assert changed["review_summary"]["pending"] == 1
    assert changed["review_summary"]["excluded"] == 0
    assert changed["user_tap_review"]["lines"] == [1, 2]
    assert changed["review_summary"]["user_listening_confirmed_lines"] == [2]
    history = changed["lyric_text_edit_history"][0]
    assert history["deleted_rows"] == [original["lines"][1]]
    assert history["line_mapping"] == [{"before": 1, "after": 1}, {"before": 2, "after": None},
                                        {"before": 3, "after": 2}]
    assert history["inserted_lines"] == [3]
    assert history["previous_review_summary"] == original["review_summary"]
    for field in ("auto_review", "transcript", "agent_review"):
        assert changed[field] == original[field]
    assert changed["saved_result"] == {"other": "retained"}
    lrc, _ = prepare_export(changed, 120)
    assert "[00:10.12]고친 첫 가사" in lrc
    assert "[00:30.12]끝 가사" in lrc
    assert "새 가사" not in lrc
    assert original == before


def test_text_replacement_preserves_exclusion_and_existing_text_history():
    original = saved_song()
    changed = apply_lyric_text_edit(original, "첫 가사\n고친 제외 가사\n고친 끝 가사", 120)
    for old, row in zip(original["lines"], changed["lines"]):
        for key in ("start", "candidate_start", "accepted", "status", "issues", "confidence",
                    "reviewed_exclusion", "review_decision", "review_reason", "review_evidence"):
            assert row.get(key) == old.get(key)
    assert changed["lines"][2]["original_text"] == "원문"
    assert changed["lines"][2]["text_edit_history"][:-1] == original["lines"][2]["text_edit_history"]
    assert changed["lines"][1]["reviewed_exclusion"] is True
    assert changed["review_summary"]["excluded"] == 1
    assert changed["review_summary"]["pending"] == 0
    assert "고친 제외 가사" not in prepare_export(changed, 120)[0]


@pytest.mark.parametrize("lyrics", [
    "앞\n첫 가사\n제외한 가사\n끝 가사",
    "첫 가사\n중간\n제외한 가사\n끝 가사",
    "첫 가사\n제외한 가사\n끝 가사\n뒤",
    "앞\n첫 가사\n중간\n제외한 가사\n끝 가사\n뒤",
])
def test_text_edit_pure_insertions_preserve_all_exact_anchors(lyrics):
    original = saved_song()
    changed = apply_lyric_text_edit(original, lyrics, 120)
    for old in original["lines"]:
        row = next(r for r in changed["lines"] if r["text"] == old["text"])
        assert {**row, "line": old["line"]} == old
    assert prepare_export(changed, 120)[0] == prepare_export(original, 120)[0]


def test_text_edit_repeated_phrases_use_context_and_deterministic_exact_anchors():
    original = saved_song()
    original["lines"][0]["text"] = "반복"
    original["lines"][2]["text"] = "반복"
    changed = apply_lyric_text_edit(original, "반복\n반복", 120)
    assert changed["lines"][0] == original["lines"][0]
    assert {**changed["lines"][1], "line": 3} == original["lines"][2]
    assert changed["lyric_text_edit_history"][0]["deleted_rows"] == [original["lines"][1]]
    again = apply_lyric_text_edit(original, "반복\n반복", 120)
    assert again["lines"] == changed["lines"]
    assert again["lyric_text_edit_history"][0]["line_mapping"] == (
        changed["lyric_text_edit_history"][0]["line_mapping"])


def test_text_edit_replace_block_pairs_rows_in_order_with_nonsequential_ids():
    original = saved_song()
    for row, number in zip(original["lines"], [30, 4, 90]):
        row["line"] = number
    original["user_tap_review"]["lines"] = [30, 90]
    original["review_summary"]["user_tap_confirmed_lines"] = [30]
    original["review_summary"]["user_listening_confirmed_lines"] = [90]
    changed = apply_lyric_text_edit(original, "다른 첫\n다른 둘\n다른 셋\n추가", 120)
    assert [r["start"] for r in changed["lines"]] == [10, None, 30, None]
    assert [r["accepted"] for r in changed["lines"]] == [True, False, True, False]
    assert changed["user_tap_review"]["lines"] == [1, 3]
    assert changed["review_summary"]["user_listening_confirmed_lines"] == [3]
    assert changed["lyric_text_edit_history"][0]["line_mapping"] == [
        {"before": 30, "after": 1}, {"before": 4, "after": 2}, {"before": 90, "after": 3}]


def test_delete_all_saves_empty_timeline_and_can_restore_new_pending_rows(tmp_path):
    original = saved_song()
    before = copy.deepcopy(original)
    empty = apply_lyric_text_edit(original, "\n \n", 120)
    assert empty["lines"] == []
    assert empty["lyric_text_edit_history"][0]["deleted_rows"] == original["lines"]
    assert empty["review_summary"]["total"] == 0
    assert empty["export"]["included"] == 0
    assert empty["user_tap_review"]["lines"] == []
    assert empty["review_summary"]["user_listening_confirmed_lines"] == []
    assert empty["saved_result"] == {"other": "retained"}
    paths = write_outputs(empty, tmp_path, "empty", 120)
    saved = json.loads(paths[1].read_text(encoding="utf-8"))
    assert_saved_review_current(paths[1], saved, 120)
    with pytest.raises(ValueError, match="바뀌었습니다"):
        assert_saved_review_current(paths[1], original, 120)
    assert not lyric_text_changed(saved, "")
    restored = apply_lyric_text_edit(saved, "첫 가사\n끝 가사", 120)
    assert all(row["start"] is None and not row["accepted"] for row in restored["lines"])
    assert restored["lyric_text_edit_history"][0] == empty["lyric_text_edit_history"][0]
    assert restored["review_summary"]["pending"] == 2
    assert original == before


@pytest.mark.parametrize("lyrics", [None, 5, "첫 가사\x00", "첫 가사\t"])
def test_invalid_full_text_edit_leaves_source_and_saved_files_unchanged(tmp_path, lyrics):
    original = saved_song()
    before = copy.deepcopy(original)
    paths = write_outputs(original, tmp_path, "song", 120)
    contents = [path.read_bytes() for path in paths]
    with pytest.raises(ValueError):
        write_outputs(apply_lyric_text_edit(original, lyrics, 120), tmp_path, "song", 120)
    assert original == before
    assert [path.read_bytes() for path in paths] == contents


@pytest.mark.parametrize("offset_ms", [True, .5, -20000, 90000])
def test_full_text_edit_validates_entire_remaining_timeline(offset_ms):
    original = saved_song()
    before = copy.deepcopy(original)
    with pytest.raises(ValueError):
        apply_lyric_text_edit(original, "수정\n제외한 가사\n끝 가사", offset_ms)
    assert original == before


def test_text_edit_stale_taps_stay_stale_after_reverting_text():
    original = saved_song()
    batch = {"token": review_token(original, 120), "entries": [{"line": 2, "time": 20.12}]}
    changed = apply_lyric_text_edit(original, "바뀐 가사\n제외한 가사\n끝 가사", 120)
    reverted = apply_lyric_text_edit(changed, "첫 가사\n제외한 가사\n끝 가사", 120)
    for result in (changed, reverted):
        assert review_token(result, 120) != batch["token"]
        with pytest.raises(ValueError, match="바뀌었습니다"):
            apply_tap_review(result, batch, 120)


@pytest.mark.parametrize("method", ["tap", "inline", "table"])
def test_new_row_from_text_edit_can_be_confirmed_and_summary_refreshes(method):
    changed = apply_lyric_text_edit(saved_song(), "첫 가사\n추가\n제외한 가사\n끝 가사", 120)
    if method == "tap":
        reviewed = apply_tap_review(changed, {"token": review_token(changed, 120),
                                            "entries": [{"line": 2, "time": 20.12}]}, 120)
    elif method == "inline":
        reviewed = apply_inline_review(changed, {"kind": "line_edit", "line": 2, "time": 20.12,
                                                "token": review_token(changed, 120)}, 120)
    else:
        edits = copy.deepcopy(changed["lines"])
        edits[1].update(start=20.0, accepted=True)
        reviewed = apply_review(changed, edits)
    assert reviewed["review_summary"]["pending"] == 0
    assert reviewed["review_summary"]["confirmed"] == 3
    assert reviewed["review_summary"]["excluded"] == 1
    assert "[00:20.12]추가" in prepare_export(reviewed, 120)[0]


def test_full_text_edit_keeps_earlier_insertion_history_and_deleted_row_edit_history():
    original = insert_lyrics(saved_song(), "추가", 1, 120)
    changed = apply_lyric_text_edit(original, "첫 가사\n고친 추가\n제외한 가사\n끝 가사", 120)
    deleted = apply_lyric_text_edit(changed, "첫 가사\n제외한 가사\n끝 가사", 120)
    assert deleted["lyric_insertion_history"] == original["lyric_insertion_history"]
    assert deleted["lyric_text_edit_history"][0] == changed["lyric_text_edit_history"][0]
    archived = deleted["lyric_text_edit_history"][1]["deleted_rows"][0]
    assert archived == changed["lines"][1]
    assert archived["text_edit_history"][0]["before"] == "추가"
    assert deleted["lyric_text_edit_history"][1]["previous_text_edit_count"] == 1
    assert deleted["lyric_text_edit_history"][1]["previous_insertion_count"] == 1
