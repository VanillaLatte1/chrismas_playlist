from __future__ import annotations

import copy
import hashlib
import json
import math
import re
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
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
        if text != original["text"]:
            original.setdefault("review_result_before_user", copy.deepcopy(original))
            original.setdefault("original_text", original["text"])
            original.setdefault("text_edit_history", []).append({
                "before": original["text"], "after": text,
                "recorded_at": datetime.now(timezone.utc).isoformat(),
            })
            original["text"] = text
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
    return hashlib.sha256(json.dumps(snapshot, ensure_ascii=False, sort_keys=True,
                                     allow_nan=False).encode("utf-8")).hexdigest()


def assert_saved_review_current(path: Path, loaded: dict, offset_ms: int = 0) -> None:
    """Do not overwrite newer edits or recreate a result moved out of the library."""
    current = read_json(path)
    if not isinstance(current, dict) or not current.get("lines"):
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
