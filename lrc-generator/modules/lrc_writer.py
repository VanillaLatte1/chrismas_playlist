from __future__ import annotations

import copy
import hashlib
import json
import math
import re
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from difflib import SequenceMatcher
from pathlib import Path

from modules.common import atomic_text, read_json, write_json


def centiseconds(seconds: float) -> int:
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError("시간은 0 이상의 유한한 숫자여야 합니다.")
    return int((Decimal(str(seconds)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def format_timestamp(seconds: float) -> str:
    minutes, remaining = divmod(centiseconds(seconds), 6000)
    seconds_part, fraction = divmod(remaining, 100)
    return f"[{minutes:02d}:{seconds_part:02d}.{fraction:02d}]"


def _tag(value: str) -> str:
    return re.sub(r"[\[\]\r\n]", " ", str(value)).strip()


def prepare_export(result: dict, offset_ms: int = 0) -> tuple[str, dict]:
    if isinstance(offset_ms, bool) or not isinstance(offset_ms, int):
        raise ValueError("offset은 정수 밀리초로 입력하세요.")
    exported = copy.deepcopy(result)
    metadata = exported.get("metadata", {})
    lines = [f"[ti:{_tag(metadata.get('title', ''))}]",
             f"[ar:{_tag(metadata.get('artist', ''))}]",
             f"[al:{_tag(metadata.get('album', ''))}]", "[offset:0]", ""]
    last = -1
    included = 0
    duration = exported.get("duration")
    for row in exported["lines"]:
        row["exported"] = False
        row["effective_start"] = None
        if not row.get("accepted", False):
            continue
        start = row.get("start")
        if start is None or isinstance(start, bool) or not isinstance(start, (int, float)):
            raise ValueError(f"{row['line']}행: 확정할 시작 시간을 입력하세요.")
        if not math.isfinite(start) or start < 0 or (duration is not None and start > duration):
            raise ValueError(f"{row['line']}행: 시간이 음원 범위를 벗어났습니다.")
        # Sum decimal timestamps before returning to float. Binary addition can
        # turn 10.235 + .120 into 10.354999..., rounding a centisecond too early.
        adjusted = float(Decimal(str(start)) + Decimal(offset_ms) / 1000)
        if adjusted < 0:
            raise ValueError(f"{row['line']}행: offset 적용 후 시간이 음수가 됩니다.")
        value = centiseconds(adjusted)
        # Check both the adjusted time and the rounded timestamp written to LRC.
        if duration is not None and (adjusted > duration or value / 100 > duration):
            raise ValueError(f"{row['line']}행: offset 적용 후 시간이 음원 범위를 벗어났습니다.")
        if value <= last:
            raise ValueError(f"{row['line']}행: 시간이 이전 확정 행보다 늦어야 합니다 (0.01초 단위).")
        last = value
        row.update(exported=True, effective_start=adjusted)
        lines.append(format_timestamp(adjusted) + row["text"])
        included += 1
    exported["export"] = {"offset_ms": offset_ms, "offset_mode": "baked_into_timestamps",
                          "lrc_offset_header": 0, "included": included,
                          "omitted": len(exported["lines"]) - included}
    return "\n".join(lines) + "\n", exported


def write_outputs(result: dict, output_dir: Path, name: str, offset_ms: int = 0) -> tuple[Path, Path]:
    safe_name = re.sub(r"[^\w.-]+", "_", name, flags=re.UNICODE).strip("._")[:100] or "lyrics"
    # Prefix prevents Windows reserved basenames such as CON/NUL.
    if safe_name.upper() in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                             *(f"LPT{i}" for i in range(1, 10))}:
        safe_name = "song_" + safe_name
    lrc, exported = prepare_export(result, offset_ms)
    output_dir.mkdir(parents=True, exist_ok=True)
    lrc_path, json_path = output_dir / f"{safe_name}.lrc", output_dir / f"{safe_name}.json"
    atomic_text(lrc_path, lrc)
    write_json(json_path, exported)
    return lrc_path, json_path


def _review_counts(result: dict) -> dict:
    rows = result["lines"]
    confirmed = sum(bool(row.get("accepted")) for row in rows)
    excluded = sum(not row.get("accepted") and bool(row.get("reviewed_exclusion"))
                   for row in rows)
    pending = len(rows) - confirmed - excluded
    return {"status": "incomplete" if pending else "completed", "total": len(rows),
            "confirmed": confirmed, "pending": pending, "excluded": excluded}


def _lyric_text_lines(lyrics: str) -> list[str]:
    if (not isinstance(lyrics, str)
            or any((ord(char) < 32 and char not in "\r\n") or ord(char) == 127
                   for char in lyrics)):
        raise ValueError("가사를 줄바꿈으로 구분해 입력하세요. 제어 문자는 사용할 수 없습니다.")
    return [line.strip() for line in lyrics.lstrip("\ufeff").splitlines() if line.strip()]


def _lyric_row_numbers(result: dict) -> list[int]:
    if not isinstance(result, dict) or not isinstance(result.get("lines"), list):
        raise ValueError("저장된 가사 행을 불러올 수 없습니다.")
    numbers = [row.get("line") if isinstance(row, dict) else None for row in result["lines"]]
    if (any(type(number) is not int or number <= 0 for number in numbers)
            or len(set(numbers)) != len(numbers)):
        raise ValueError("저장된 가사 행 번호가 올바르지 않습니다.")
    return numbers


def plan_lyric_additions(result: dict, lyrics: str) -> list[dict]:
    """Find additions while retaining every original row as an ordered subsequence.

    Compare stripped nonblank lines, but never rewrite existing row text. Equal
    repeated phrases are matched left to right to the earliest available input
    occurrence; text alone cannot distinguish an insertion before an identical
    original from one after it. Groups use original line IDs, not list indices.
    """
    texts = _lyric_text_lines(lyrics)
    _lyric_row_numbers(result)
    groups, cursor, after_line = [], 0, 0
    for row in result["lines"]:
        original = row.get("text")
        if not isinstance(original, str) or not original.strip():
            raise ValueError("저장된 가사 내용을 불러올 수 없습니다.")
        start = cursor
        while cursor < len(texts) and texts[cursor] != original.strip():
            cursor += 1
        if cursor == len(texts):
            raise ValueError("기존 가사의 내용과 순서를 유지하고 새 가사만 추가하세요.")
        if cursor > start:
            groups.append({"after_line": after_line, "lyrics": "\n".join(texts[start:cursor])})
        cursor += 1
        after_line = row["line"]
    if cursor < len(texts):
        groups.append({"after_line": after_line, "lyrics": "\n".join(texts[cursor:])})
    return groups


def apply_lyric_additions(result: dict, lyrics: str, offset_ms: int = 0) -> dict:
    """Validate the entire edited lyric text, then apply all additions atomically."""
    groups = plan_lyric_additions(result, lyrics)
    if not groups:
        raise ValueError("새로 추가된 가사가 없습니다.")
    positions = {row["line"]: index for index, row in enumerate(result["lines"])}
    reviewed = result
    # Later insertions do not move earlier anchors. Resolve each anchor through
    # its original position because insert_lyrics renumbers even nonsequential IDs.
    for group in reversed(groups):
        after_line = group["after_line"]
        current_line = reviewed["lines"][positions[after_line]]["line"] if after_line else 0
        reviewed = insert_lyrics(reviewed, group["lyrics"], current_line, offset_ms)
    return reviewed


def _saved_lyric_texts(result: dict) -> list[str]:
    _lyric_row_numbers(result)
    texts = []
    for row in result["lines"]:
        text = row.get("text")
        if not isinstance(text, str) or not text.strip() or len(text.splitlines()) != 1:
            raise ValueError("저장된 가사 내용을 불러올 수 없습니다.")
        texts.append(text.strip())
    return texts


def lyric_text_changed(result: dict, lyrics: str) -> bool:
    """Ignore blank separators and surrounding whitespace when detecting edits."""
    return _saved_lyric_texts(result) != _lyric_text_lines(lyrics)


def _record_text_edit(row: dict, text: str, now: str) -> None:
    if text != row["text"]:
        row.setdefault("review_result_before_user", copy.deepcopy(row))
        row.setdefault("original_text", row["text"])
        row.setdefault("text_edit_history", []).append({
            "before": row["text"], "after": text, "recorded_at": now,
        })
        row["text"] = text


def _pending_lyric_row(text: str, line: int, now: str) -> dict:
    return {
        "line": line, "text": text, "start": None, "candidate_start": None,
        "end": None, "confidence": 0.0, "status": "review", "issues": ["manual_addition"],
        "matched_text": "", "word_indices": [], "timing_source": None, "accepted": False,
        "review_evidence": {"method": "user_lyric_insertion", "recorded_at": now,
                            "analysis_performed": False, "direct_listening_performed": False,
                            "note": "User supplied text only; no timing inferred or audio reviewed."},
    }


def _remap_lyric_review(reviewed: dict, previous: dict, mapping: dict, now: str) -> None:
    summary = {**_review_counts(reviewed), "updated_at": now,
               "basis": "Current row counts after user lyric editing; "
                        "no new analysis or direct listening performed."}
    for key in ("user_tap_confirmed_lines", "user_listening_confirmed_lines"):
        if key in previous:
            summary[key] = [mapping[number] for number in previous[key] if number in mapping]
    reviewed["review_summary"] = summary
    if isinstance(reviewed.get("user_tap_review"), dict):
        taps = reviewed["user_tap_review"]
        if "lines" in taps:
            taps["lines"] = [mapping[number] for number in taps["lines"] if number in mapping]


def _clear_final_label(reviewed: dict) -> None:
    if isinstance(reviewed.get("saved_result"), dict):
        saved = reviewed["saved_result"]
        if saved.get("label") == "최종본":
            saved.pop("label")
        if saved.get("status") in {"completed", "final"}:
            saved.pop("status")


def apply_lyric_text_edit(result: dict, lyrics: str, offset_ms: int = 0) -> dict:
    """Apply an ordered text diff without inferring any new timing.

    Exact matching blocks anchor existing rows (SequenceMatcher, autojunk off).
    Each replacement block pairs old/new rows in order, retaining their timing
    and review decisions; surplus new rows are pending and surplus old rows are
    archived. Repeated identical lines use deterministic earliest-block ties,
    since text alone cannot identify which occurrence a user intended to edit.
    """
    originals, texts = _saved_lyric_texts(result), _lyric_text_lines(lyrics)
    if originals == texts:
        raise ValueError("변경된 가사가 없습니다.")
    reviewed = copy.deepcopy(result)
    old_rows = reviewed["lines"]
    rows, mapping, deleted, added = [], {}, [], []
    now = datetime.now(timezone.utc).isoformat()
    for operation, old_start, old_end, new_start, new_end in SequenceMatcher(
            None, originals, texts, autojunk=False).get_opcodes():
        old_block, new_block = old_rows[old_start:old_end], texts[new_start:new_end]
        paired = min(len(old_block), len(new_block))
        for row, text in zip(old_block[:paired], new_block[:paired]):
            if operation != "equal":
                _record_text_edit(row, text, now)
            number = len(rows) + 1
            mapping[row["line"]] = number
            row["line"] = number
            rows.append(row)
        deleted.extend(copy.deepcopy(old_block[paired:]))
        for text in new_block[paired:]:
            number = len(rows) + 1
            rows.append(_pending_lyric_row(text, number, now))
            added.append(number)
    reviewed["lines"] = rows
    history = {
        "recorded_at": now, "method": "user_lyric_text_edit",
        "line_mapping": [{"before": row["line"], "after": mapping.get(row["line"])}
                         for row in result["lines"]],
        "deleted_rows": deleted, "inserted_lines": added,
        "previous_insertion_count": len(result.get("lyric_insertion_history", [])),
        "previous_text_edit_count": len(result.get("lyric_text_edit_history", [])),
        "historical_evidence_scope": "Unchanged evidence retains its earlier line numbers. "
                                     "Apply insertion and text-edit mappings in recorded order; "
                                     "a null destination identifies a deleted row.",
        "analysis_performed": False, "direct_listening_performed": False,
    }
    for key in ("review_summary", "saved_result", "user_tap_review"):
        if key in result:
            history[f"previous_{key}"] = copy.deepcopy(result[key])
    reviewed.setdefault("lyric_text_edit_history", []).append(history)
    _remap_lyric_review(reviewed, result.get("review_summary", {}), mapping, now)
    if reviewed["review_summary"]["pending"] or not rows:
        _clear_final_label(reviewed)
    return prepare_export(reviewed, offset_ms)[1]


def insert_lyrics(result: dict, lyrics: str, after_line: int, offset_ms: int = 0) -> dict:
    """Insert untimed lyrics after an existing line ID (0 means before all rows).

    Blank separators are ignored, but repeated phrases remain separate rows.
    Pass the loaded export offset, as with the other review APIs. Historical ASR,
    review evidence and nested row snapshots retain their original numbering;
    the ordered insertion history maps each pre-insertion revision to the next.
    Only current summary/tap references are remapped. No analysis is performed.
    """
    texts = _lyric_text_lines(lyrics)
    if not texts:
        raise ValueError("추가할 가사를 한 줄 이상 입력하세요.")
    numbers = _lyric_row_numbers(result)
    if type(after_line) is not int or (after_line != 0 and after_line not in numbers):
        raise ValueError("가사를 추가할 위치를 다시 선택하세요.")
    index = 0 if after_line == 0 else numbers.index(after_line) + 1
    reviewed = copy.deepcopy(result)
    now = datetime.now(timezone.utc).isoformat()
    additions = [_pending_lyric_row(text, index + i + 1, now) for i, text in enumerate(texts)]
    mapping = {number: i + 1 + (len(additions) if i >= index else 0)
               for i, number in enumerate(numbers)}
    history = {
        "recorded_at": now, "after_line": after_line,
        "line_mapping": [{"before": number, "after": mapping[number]} for number in numbers],
        "inserted_lines": [row["line"] for row in additions],
        "previous_text_edit_count": len(result.get("lyric_text_edit_history", [])),
        "historical_evidence_scope": "Unchanged evidence retains its pre-insertion line numbers. "
                                     "Apply insertion and text-edit mappings in recorded order "
                                     "to locate current rows.",
        "analysis_performed": False, "direct_listening_performed": False,
    }
    for key in ("review_summary", "saved_result", "user_tap_review"):
        if key in result:
            history[f"previous_{key}"] = copy.deepcopy(result[key])
    reviewed.setdefault("lyric_insertion_history", []).append(history)
    reviewed["lines"][index:index] = additions
    for number, row in enumerate(reviewed["lines"], 1):
        row["line"] = number

    # Historical prose may claim completion or refer to old row numbers. Keep it
    # in the history above, rather than presenting it as the current review.
    _remap_lyric_review(reviewed, result.get("review_summary", {}), mapping, now)
    _clear_final_label(reviewed)
    # Recompute derived export fields, preserve the offset, and validate the
    # complete existing timeline before callers can write either output file.
    return prepare_export(reviewed, offset_ms)[1]


def apply_review(result: dict, edits: list[dict]) -> dict:
    """Apply lyric and timing edits while retaining original analysis evidence."""
    reviewed = copy.deepcopy(result)
    if len(edits) != len(reviewed["lines"]):
        raise ValueError("수정 표의 행 수가 원본 가사와 다릅니다.")
    for original, edit in zip(reviewed["lines"], edits):
        if int(edit["line"]) != original["line"]:
            raise ValueError("가사 행 순서를 바꿀 수 없습니다.")
        text = edit.get("text", original["text"])
        if (not isinstance(text, str) or not text.strip()
                or text.splitlines() != [text]
                or any(ord(char) < 32 or ord(char) == 127 for char in text)):
            raise ValueError(f"{original['line']}행: 가사는 빈칸이나 줄바꿈 없이 한 줄로 입력하세요.")
        _record_text_edit(original, text, datetime.now(timezone.utc).isoformat())
        value = edit.get("start")
        if value is not None:
            value = float(value)
            if not math.isfinite(value):
                value = None
        accepted = bool(edit.get("accepted", False))
        if value != original.get("start") or accepted != original.get("accepted"):
            original.setdefault("review_result_before_user", copy.deepcopy(original))
            original.update(start=value, accepted=accepted, status="manual",
                            reviewed_by_user=True, timing_source="user_time_edit")
            original["review_evidence"] = {
                "method": "user_time_edit", "start_seconds": value,
                "recorded_at": datetime.now(timezone.utc).isoformat(),
                "agent_direct_listening_performed": False,
            }
            if accepted:
                original.update(issues=[], reviewed_exclusion=False, review_decision="confirmed")
                original.pop("review_reason", None)
            if value is not None and original.get("end") is not None and value >= original["end"]:
                original["review_evidence"]["discarded_original_end"] = original["end"]
                original["end"] = None
    if reviewed.get("lyric_insertion_history") or reviewed.get("lyric_text_edit_history"):
        reviewed["review_summary"].update(_review_counts(reviewed))
    return reviewed


def review_token(result: dict, offset_ms: int = 0) -> str:
    """Bind a tap draft to this recording, lyric order and saved timeline."""
    snapshot = {
        "source": result.get("source"), "audio": result.get("audio_path"),
        "metadata": result.get("metadata"),
        "duration": result.get("duration"), "offset_ms": offset_ms,
        "lines": [{k: row.get(k) for k in
                   ("line", "text", "start", "accepted", "reviewed_exclusion")}
                  for row in result["lines"]],
    }
    if result.get("lyric_text_edit_history"):
        # Editing text back to its former value must not revive an old tap draft.
        snapshot["lyric_text_revision"] = len(result["lyric_text_edit_history"])
    return hashlib.sha256(json.dumps(snapshot, ensure_ascii=False, sort_keys=True,
                                     allow_nan=False).encode("utf-8")).hexdigest()


def assert_saved_review_current(path: Path, loaded: dict, offset_ms: int = 0) -> None:
    """Do not overwrite newer edits or recreate a result moved out of the library."""
    current = read_json(path)
    if not isinstance(current, dict) or not isinstance(current.get("lines"), list):
        raise ValueError("저장 결과가 이동되었거나 없습니다. 목록에서 최종본을 다시 불러오세요.")
    current_offset = int(current.get("export", {}).get("offset_ms", 0))
    if review_token(current, current_offset) != review_token(loaded, offset_ms):
        raise ValueError("다른 화면에서 저장 결과가 바뀌었습니다. 최신 결과를 불러오세요.")


def apply_inline_review(result: dict, edit: dict, offset_ms: int = 0) -> dict:
    """Edit one line using the same audio-clock timestamp displayed by the player."""
    if not isinstance(edit, dict) or edit.get("token") != review_token(result, offset_ms):
        raise ValueError("곡이나 저장된 가사가 바뀌었습니다. 최신 결과를 불러와 다시 수정하세요.")
    number, time = edit.get("line"), edit.get("time")
    if edit.get("kind") != "line_edit" or type(number) is not int or not any(
            row["line"] == number for row in result["lines"]):
        raise ValueError("수정할 가사를 찾을 수 없습니다.")
    if (isinstance(time, bool) or not isinstance(time, (int, float))
            or not math.isfinite(time) or time < 0
            or (result.get("duration") is not None and time > result["duration"])):
        raise ValueError("음원 범위 안의 시작 시간을 입력하세요.")
    start = float(Decimal(str(centiseconds(time) / 100)) - Decimal(offset_ms) / 1000)
    edits = [{"line": row["line"], "start": start if row["line"] == number else row.get("start"),
              "accepted": True if row["line"] == number else row.get("accepted", False)}
             for row in result["lines"]]
    reviewed = apply_review(result, edits)
    prepare_export(reviewed, offset_ms)
    return reviewed


def apply_tap_review(result: dict, batch: dict, offset_ms: int = 0) -> dict:
    """Apply explicit user taps only; failed batches leave the original untouched."""
    if not isinstance(batch, dict) or batch.get("token") != review_token(result, offset_ms):
        raise ValueError("곡이나 저장된 가사가 바뀌었습니다. 최신 결과를 불러와 다시 기록하세요.")
    entries = batch.get("entries")
    if not isinstance(entries, list) or not entries or len(entries) > len(result["lines"]):
        raise ValueError("저장할 시작점 기록이 없습니다.")
    reviewed = copy.deepcopy(result)
    rows = {row["line"]: row for row in reviewed["lines"]}
    seen = set()
    now = datetime.now(timezone.utc).isoformat()
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("시작점 기록 형식이 올바르지 않습니다.")
        number, time = entry.get("line"), entry.get("time")
        if type(number) is not int or number not in rows or number in seen:
            raise ValueError("가사 행이 없거나 중복된 기록입니다.")
        seen.add(number)
        row = rows[number]
        if row.get("accepted") or row.get("reviewed_exclusion"):
            raise ValueError(f"{number}행: 이미 확정했거나 제외한 가사는 일괄 기록으로 바꿀 수 없습니다.")
        if (isinstance(time, bool) or not isinstance(time, (int, float))
                or not math.isfinite(time) or time < 0
                or (result.get("duration") is not None and time > result["duration"])):
            raise ValueError(f"{number}행: 시간이 음원 범위를 벗어났습니다.")
        # A tap is an audio-clock time. Remove the saved display offset exactly once.
        raw_start = float(Decimal(str(centiseconds(time) / 100))
                          - Decimal(offset_ms) / 1000)
        before = copy.deepcopy(row)
        row.setdefault("review_result_before_user", before)
        row.update(start=raw_start, accepted=True, status="manual", issues=[],
                   reviewed_by_user=True, review_decision="confirmed")
        row.pop("review_reason", None)
        row["review_evidence"] = {
            "method": "user_tap_sync", "audio_time_seconds": time,
            "offset_ms": offset_ms, "recorded_at": now,
            "agent_direct_listening_performed": False,
            "note": "User marked the phrase onset during playback; precision depends on the tap.",
        }
        if row.get("end") is not None and row["end"] <= raw_start:
            row["review_evidence"]["discarded_original_end"] = row["end"]
            row["end"] = None
    # Check the whole ordered timeline, including unchanged confirmed neighbors.
    prepare_export(reviewed, offset_ms)
    confirmed = sum(bool(row.get("accepted")) for row in reviewed["lines"])
    excluded = sum(not row.get("accepted") and bool(row.get("reviewed_exclusion"))
                   for row in reviewed["lines"])
    pending = len(rows) - confirmed - excluded
    summary = copy.deepcopy(reviewed.get("review_summary", {}))
    summary.update(status="incomplete" if pending else "completed", total=len(rows),
                   confirmed=confirmed, pending=pending, excluded=excluded, reviewed_at=now,
                   user_tap_confirmed_lines=[row["line"] for row in reviewed["lines"]
                       if row.get("review_evidence", {}).get("method") == "user_tap_sync"])
    reviewed["review_summary"] = summary
    reviewed["user_tap_review"] = {"saved_at": now, "lines": sorted(seen)}
    return reviewed
