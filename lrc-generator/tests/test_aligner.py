import unicodedata

import pytest

from modules.aligner import align_lyrics, normalize


def words(*items):
    return [{"text": text, "start": start, "end": start + 0.8,
             "probability": 0.96, "source": "faster-whisper"} for text, start in items]


def test_normalize_korean_spacing_punctuation_and_jamo():
    assert normalize(unicodedata.normalize("NFD", "높이 계신, 주께!")) == "높이계신주께"


def test_exact_lines_keep_user_text_and_first_word_onset():
    result = align_lyrics("여기 저 빛이\n높이 계신, 주께!", words(
        ("여기", 15.32), ("저", 16.0), ("빛이", 17.0), ("높이계신", 19.45), ("주께", 21.0)))
    assert [row["start"] for row in result] == [15.32, 19.45]
    assert result[1]["text"] == "높이 계신, 주께!"
    assert all(row["status"] == "matched" for row in result)


def test_repeated_chorus_uses_different_occurrences_in_order():
    result = align_lyrics("영광을 주께\n함께하자\n영광을 주께", words(
        ("영광을", 10), ("주께", 12), ("함께하자", 30), ("영광을", 50), ("주께", 52)))
    assert [row["start"] for row in result] == [10, 30, 50]


def test_instrumental_and_outro_do_not_get_inserted_lines():
    result = align_lyrics("푸른 바다\n우리 노래", words(
        ("구독하세요", 0), ("푸른", 18), ("바다", 20), ("우리", 70), ("노래", 72), ("감사합니다", 100)))
    assert len(result) == 2
    assert [row["start"] for row in result] == [18, 70]


def test_missing_first_syllable_has_no_committed_start():
    row = align_lyrics("여기 저 빛이 우리를", words(("기", 10), ("저", 11), ("빛이", 12), ("우리를", 13)))[0]
    assert row["start"] is None
    assert row["status"] == "review"


def test_line_inside_word_is_not_interpolated():
    rows = align_lyrics("영광을\n높이계신주께", words(("영광을높이계신주께", 10)))
    assert rows[1]["start"] is None
    assert "word_boundary" in rows[1]["issues"]


def test_missing_repeat_marks_occurrence_ambiguity():
    rows = align_lyrics("나는 유향을 드려\n나는 유향을 드려", words(
        ("나는", 10), ("유향을", 12), ("드려", 13)))
    assert all(row["status"] != "matched" for row in rows)
    assert all(row["start"] is None for row in rows)


def test_low_probability_is_reviewed():
    data = words(("영광을", 1), ("주께", 2))
    for word in data:
        word["probability"] = 0.05
    row = align_lyrics("영광을 주께", data)[0]
    assert row["status"] == "review"
    assert row["start"] is None


def test_no_speech_does_not_invent_timing():
    rows = align_lyrics("첫 가사\n둘째 가사", [])
    assert all(row["start"] is None and row["status"] == "unmatched" for row in rows)


def test_empty_and_blank_lyrics_rejected():
    with pytest.raises(ValueError):
        align_lyrics(" \n\n", [])


def test_bad_timestamps_rejected():
    with pytest.raises(ValueError):
        align_lyrics("노래", [{"text": "노래", "start": float("nan"), "end": 2}])


def test_out_of_order_words_rejected():
    with pytest.raises(ValueError):
        align_lyrics("우리 노래", words(("우리", 20), ("노래", 10)))


def test_typo_keeps_original_lyric():
    row = align_lyrics("저 아기 메시야께 경배하리라", words(
        ("저", 10), ("아기", 11), ("메시아께", 12), ("경배하리라", 14)))[0]
    assert row["text"] == "저 아기 메시야께 경배하리라"
    assert row["candidate_start"] == 10
    assert row["confidence"] > 0.8


def test_forced_char_alignment_can_resolve_word_boundary():
    data = words(("영광을주께", 10))
    data[0]["chars"] = [{"char": c, "start": 10 + i * 0.2} for i, c in enumerate("영광을주께")]
    rows = align_lyrics("영광을\n주께", data)
    assert rows[1]["start"] == pytest.approx(10.6)


def test_long_unexplained_gap_requires_review():
    row = align_lyrics("우리 함께 노래해", words(("우리", 1), ("함께", 30), ("노래해", 31)))[0]
    assert row["start"] is None
    assert "large_gap" in row["issues"]


def test_centisecond_collision_is_review_not_export_failure():
    rows = align_lyrics("가나다\n라마바", words(("가나다", 10.001), ("라마바", 10.004)))
    assert rows[0]["start"] == 10.001
    assert rows[1]["start"] is None
    assert "non_increasing_onset" in rows[1]["issues"]


def test_short_echo_inside_full_chorus_is_not_extra_occurrence():
    rows = align_lyrics("영광을 높이계신 주께\n높이계신 주께", words(
        ("영광을", 10), ("높이계신", 11), ("주께", 12), ("높이계신", 20), ("주께", 22)))
    assert [row["start"] for row in rows] == [10, 20]
