"""Order-preserving character DP; timestamps always come from observed evidence.

Whitespace/punctuation are removed only for comparison. No interpolation, uniform
line spacing, lyric prompting, or forced insertion into instrumental regions.
Confidence is an engineering score, NOT a calibrated probability of correctness.
"""
from __future__ import annotations

import math
import unicodedata
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from rapidfuzz.fuzz import ratio


def normalize(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFC", text).casefold() if c.isalnum())


def validate_words(words: list[dict]) -> None:
    previous = -1.0
    for word in words:
        start, end = float(word["start"]), float(word["end"])
        probability = float(word.get("probability", 0.5))
        if not all(math.isfinite(v) for v in (start, end, probability)):
            raise ValueError("타임스탬프/신뢰도에 NaN 또는 무한대가 있습니다.")
        if start < 0 or end <= start or start < previous or not 0 <= probability <= 1:
            raise ValueError("단어 시간 순서, 길이 또는 신뢰도가 올바르지 않습니다.")
        previous = start


def _align_chars(reference: str, observed: str) -> dict[int, int]:
    """Global reference, semi-global observed alignment with one-to-one consumption."""
    n, m = len(reference), len(observed)
    if (n + 1) * (m + 1) > 30_000_000:
        raise ValueError("정렬 입력이 너무 큽니다. 긴 음원을 곡 단위로 나눠 주세요 (DP 3천만 셀 제한).")
    trace = [bytearray(m + 1) for _ in range(n + 1)]
    prev = [0.0] * (m + 1)  # Free leading ASR noise / intro hallucinations.
    for i, char in enumerate(reference, 1):
        curr = [-1.5 * i] + [0.0] * m
        trace[i][0] = 1
        for j, other in enumerate(observed, 1):
            diagonal = prev[j - 1] + (3.0 if char == other else -2.0)
            delete, insert = prev[j] - 1.5, curr[j - 1] - 0.7
            best = max(diagonal, delete, insert)
            curr[j] = best
            trace[i][j] = 0 if best == diagonal else 1 if best == delete else 2
        prev = curr
    j = max(range(m + 1), key=prev.__getitem__)  # Free trailing ASR noise.
    i, pairs = n, {}
    while i > 0:
        direction = trace[i][j]
        if j > 0 and direction == 0:
            pairs[i - 1] = j - 1
            i, j = i - 1, j - 1
        elif direction == 1 or j == 0:
            i -= 1
        else:
            j -= 1
    return pairs


def align_lyrics(lyrics: str, words: list[dict], threshold: float = 0.82) -> list[dict]:
    lines = [line.strip() for line in lyrics.lstrip("\ufeff").splitlines() if line.strip()]
    if not lines or not any(normalize(line) for line in lines):
        raise ValueError("가사를 한 줄 이상 입력하세요.")
    validate_words(words)
    normalized = [normalize(line) for line in lines]
    observed, owners, positions = "", [], []
    for idx, word in enumerate(words):
        value = normalize(word["text"])
        observed += value
        owners.extend([idx] * len(value))
        positions.extend(range(len(value)))
    reference = "".join(normalized)
    pairs = _align_chars(reference, observed)
    results, cursor = [], 0
    for number, (original, norm) in enumerate(zip(lines, normalized), 1):
        local = [(k - cursor, pairs[k]) for k in range(cursor, cursor + len(norm)) if k in pairs]
        exact = [(i, j) for i, j in local if norm[i] == observed[j]]
        row = {"line": number, "text": original, "start": None, "candidate_start": None,
               "end": None, "confidence": 0.0, "status": "unmatched", "issues": [],
               "matched_text": "", "word_indices": [], "timing_source": None,
               "accepted": False}
        if exact:
            selected = sorted({owners[j] for _, j in local})
            first_i, first_j = exact[0]
            first_word = words[owners[first_j]]
            candidate = float(first_word["start"])
            char_position = positions[first_j]
            # Only use genuine character timestamps; never spread a word uniformly.
            timed_chars = [c for c in first_word.get("chars", []) if normalize(c.get("char", ""))]
            char_timed = (len(timed_chars) == len(normalize(first_word["text"]))
                          and char_position < len(timed_chars)
                          and timed_chars[char_position].get("start") is not None)
            if char_timed:
                candidate = float(timed_chars[char_position]["start"])
                char_timed = math.isfinite(candidate) and first_word["start"] <= candidate <= first_word["end"]
                if not char_timed:
                    candidate = float(first_word["start"])
            coverage = len(exact) / max(1, len(norm))
            span = observed[local[0][1]:local[-1][1] + 1]
            similarity = ratio(norm, span) / 100
            probability = sum(words[k].get("probability", 0.5) for k in selected) / len(selected)
            confidence = 0.45 * coverage + 0.35 * similarity + 0.20 * probability
            issues = []
            anchors = min(2, len(norm))
            if first_i != 0 or exact[:anchors] != [(i, first_j + i) for i in range(anchors)]:
                issues.append("missing_onset")
            if char_position > 0 and not char_timed:
                issues.append("word_boundary")
            if coverage < 0.70 or len(exact) < min(3, len(norm)):
                issues.append("insufficient_text")
            if probability < 0.45:
                issues.append("low_asr_probability")
            if any(words[b]["start"] - words[a]["end"] > 8 for a, b in zip(selected, selected[1:])):
                issues.append("large_gap")
            if confidence < threshold:
                issues.append("low_confidence")
            row.update(candidate_start=round(candidate, 4), end=words[selected[-1]]["end"],
                       confidence=round(confidence, 4), status="review" if issues else "matched",
                       issues=issues, matched_text=" ".join(words[k]["text"] for k in selected),
                       word_indices=selected, timing_source=first_word.get("source", "word"))
            if not issues:
                row.update(start=round(candidate, 4), accepted=True)
        else:
            row["issues"].append("no_match")
        results.append(row)
        cursor += len(norm)

    # Missing/extra identical choruses can admit equally plausible paths. Do not
    # pretend the DP tie-break tells us which occurrence was actually sung.
    groups = defaultdict(list)
    for norm, row in zip(normalized, results):
        if norm:
            groups[norm].append(row)
    for norm, group in groups.items():
        recognized_count = observed.count(norm)
        matched_count = sum(row["status"] == "matched" for row in group)
        # A short echo may also be a substring of a preceding full chorus.
        # Compare textual occurrence counts, not just standalone lyric lines.
        ambiguous = recognized_count > reference.count(norm) or (len(group) > 1 and matched_count < len(group))
        if ambiguous:
            for row in group:
                row["issues"].append("ambiguous_repeat")
                row.update(start=None, accepted=False,
                           status="review" if row["candidate_start"] is not None else "unmatched")
    last = -1
    for row in results:
        if row["start"] is not None:
            units = int((Decimal(str(row["start"])) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
            if units <= last:
                row["issues"].append("non_increasing_onset")
                row.update(start=None, accepted=False, status="review")
            else:
                last = units
    return results
