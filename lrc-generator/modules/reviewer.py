"""Evidence-based second pass: regional ASR, context CTC and vocal onsets.

No song IDs, lyric phrases or hand-entered times are used. An unresolved line
remains excluded; forced alignment alone is not proof that a lyric was sung.
"""
from __future__ import annotations

import copy
import math
import tempfile
from collections import defaultdict
from pathlib import Path

from rapidfuzz.fuzz import ratio

from config import ROOT, Settings
from modules.aligner import align_lyrics, normalize, validate_words
from modules.common import (
    PipelineError,
    convert_wav,
    digest,
    file_hash,
    read_json,
    run_command,
    write_json,
)
from modules.lrc_writer import centiseconds, prepare_export
from modules.transcriber import _whisperx_interpreter, load_mono_pcm, transcribe_regions

REVIEW_VERSION = 1


def retry_windows(rows: list[dict], duration: float) -> list[dict]:
    """Bound missing/weak rows by neighboring evidence, never by lyric spacing."""
    weak = {"no_match", "missing_onset", "word_boundary", "insufficient_text",
            "low_asr_probability", "low_confidence", "large_gap"}
    intervals = []
    for index, row in enumerate(rows):
        if row.get("accepted") or not weak.intersection(row.get("issues", [])):
            continue
        before = next((r for r in reversed(rows[:index]) if r.get("candidate_start") is not None), None)
        after = next((r for r in rows[index + 1:] if r.get("candidate_start") is not None), None)
        low = max(0, (before["candidate_start"] if before else 0) - 2)
        high = min(duration, (after.get("end") or after["candidate_start"] + 3) + 2 if after else duration)
        if row.get("end") is not None:
            high = min(duration, max(high, row["end"] + 1))
        if high > low:
            intervals.append((low, high))
    merged = []
    for low, high in sorted(intervals):
        if merged and low <= merged[-1][1] + 2:
            merged[-1] = (merged[-1][0], max(high, merged[-1][1]))
        else:
            merged.append((low, high))
    windows = []
    for low, high in merged:
        count = max(1, math.ceil((high - low) / 48))
        for index in range(count):
            left, right = low + (high - low) * index / count, low + (high - low) * (index + 1) / count
            windows.append({"start": round(max(0, left - 3), 3), "end": round(min(duration, right + 3), 3),
                            "core_start": left, "core_end": right})
    return windows


def merge_regions(original: list[dict], regions: list[dict], protected_indices: set[int] | None = None) -> list[dict]:
    def inside(word, region):
        middle = (word["start"] + word["end"]) / 2
        return region["window"]["core_start"] <= middle < region["window"]["core_end"]

    protected_indices = protected_indices or set()
    protected = [word for index, word in enumerate(original) if index in protected_indices]
    def overlaps_anchor(word):
        middle = (word["start"] + word["end"]) / 2
        return any(anchor["start"] <= middle <= anchor["end"] for anchor in protected)
    words = [w for index, w in enumerate(original)
             if index in protected_indices or not any(inside(w, region) for region in regions)]
    words += [w for region in regions for w in region["words"] if inside(w, region) and not overlaps_anchor(w)]
    words.sort(key=lambda w: (w["start"], w["end"]))
    unique = []
    for word in words:
        if unique and normalize(unique[-1]["text"]) == normalize(word["text"]):
            previous = unique[-1]
            overlap = min(previous["end"], word["end"]) - max(previous["start"], word["start"])
            if overlap > 0.5 * min(previous["end"] - previous["start"], word["end"] - word["start"]):
                if word.get("probability", 0) > previous.get("probability", 0):
                    unique[-1] = word
                continue
        unique.append(word)
    validate_words(unique)
    return unique


def alignment_jobs(rows: list[dict], pending: set[int], duration: float) -> list[dict]:
    jobs = []
    for index, row in enumerate(rows):
        candidate = row.get("candidate_start")
        if row["line"] not in pending or candidate is None or row.get("end") is None:
            continue
        before = rows[index - 1] if index else None
        after = rows[index + 1] if index + 1 < len(rows) else None
        low = candidate - 0.7
        if before and before.get("end") is not None:
            low = min(low, before["end"] - 0.15)
        low = max(0, low, candidate - 15)
        high = min(duration, row["end"] + (2.5 if after is None else .65))
        if after and after.get("candidate_start") is not None and after["candidate_start"] > candidate:
            high = min(high, after["candidate_start"] - 0.02)
        if high <= low or high <= candidate:
            continue
        base = {"id": f"{row['line']}:wide", "line": row["line"], "kind": "wide",
                "start": low, "end": high, "text": row["text"], "target_text": row["text"]}
        jobs.append(base)
        # A long instrumental gap can make broad forced alignment absorb unrelated
        # sounds. Keep an independent window around the unprompted ASR candidate.
        local_start = max(0, candidate - .7)
        if local_start - low > .3:
            jobs.append({**base, "id": f"{row['line']}:local", "kind": "local", "start": local_start})
        if before and before.get("candidate_start") is not None:
            start = max(0, before["candidate_start"] - 0.55)
            if high - start <= 45:
                jobs.append({**base, "id": f"{row['line']}:context", "kind": "context", "start": start,
                             "text": before["text"] + " " + row["text"],
                             "char_offset": len(normalize(before["text"]))})
    return jobs


def run_ctc(sources: dict[str, Path], jobs: list[dict], settings: Settings, device: str) -> dict:
    executable = _whisperx_interpreter(settings) if settings.whisperx else None
    if not executable:
        raise PipelineError("WhisperX 환경이 없어 첫 음절 정밀 정렬을 생략했습니다.")
    worker = ROOT / "modules/review_worker.py"
    identity = {"sources": {k: file_hash(v) for k, v in sources.items()},
                "worker": file_hash(worker), "python": executable, "language": settings.language,
                "device": device, "version": REVIEW_VERSION}
    key = digest({**identity, "jobs": jobs})
    cached = settings.temp_dir / "review" / "ctc" / f"{key}.json"
    job_paths = {j["id"]: settings.temp_dir / "review" / "ctc_jobs" / f"{digest({**identity, 'job': j})}.json"
                 for j in jobs}
    result = read_json(cached)
    if result is not None and set(result) == {job["id"] for job in jobs}:
        for job in jobs:
            if not job_paths[job["id"]].is_file():
                write_json(job_paths[job["id"]], result[job["id"]])
        return result
    if not jobs:
        return {}
    result, missing = {}, []
    for job in jobs:
        item = read_json(job_paths[job["id"]])
        if item is not None and set(item) == set(sources):
            result[job["id"]] = item
        else:
            missing.append(job)
    if missing:
        with tempfile.TemporaryDirectory(prefix="review-ctc-", dir=settings.temp_dir) as directory:
            request, response = Path(directory) / "request.json", Path(directory) / "response.json"
            write_json(request, {"sources": {k: str(v) for k, v in sources.items()}, "jobs": missing,
                                 "language": settings.language, "device": device})
            run_command([executable, str(worker), str(request), str(response)], 1800)
            generated = read_json(response)
        if not isinstance(generated, dict) or set(generated) != {job["id"] for job in missing}:
            raise PipelineError("정밀 정렬 결과가 누락되어 자동 확정하지 않았습니다.")
        result.update(generated)
        for job in missing:
            write_json(job_paths[job["id"]], result[job["id"]])
    if not isinstance(result, dict) or set(result) != {job["id"] for job in jobs}:
        raise PipelineError("정밀 정렬 결과가 누락되어 자동 확정하지 않았습니다.")
    write_json(cached, result)
    return result


def observations(jobs: list[dict], aligned: dict) -> dict[int, list[dict]]:
    output = defaultdict(list)
    for job in jobs:
        for source, evidence in aligned.get(job["id"], {}).items():
            chars = evidence.get("chars", [])
            if (not evidence.get("valid") or not chars or evidence.get("timed_fraction", 0) < 0.8
                    or evidence.get("mean_score", 0) < 0.45):
                continue
            first = chars[0]
            if any(not isinstance(first.get(k), (int, float)) or not math.isfinite(first[k])
                   for k in ("start", "end", "score")) or first["score"] < 0.55:
                continue
            if not job["start"] <= first["start"] < first["end"] <= job["end"]:
                continue
            output[job["line"]].append({"start": first["start"], "end": chars[-1].get("end"),
                "first_score": first["score"], "mean_score": evidence["mean_score"],
                "source": source, "kind": job["kind"], "job": job["id"]})
    return dict(output)


def vocal_evidence(audio, start: float, later: float | None = None) -> dict:
    """RMS corroborates a CTC onset; it never supplies a lyric time by itself."""
    import numpy as np

    frame = 160
    low, high = max(0, int((start - 0.35) * 16000)), min(len(audio), int((max(start + .4, later or start) + .1) * 16000))
    sample = audio[low:high]
    sample = sample[:len(sample) // frame * frame]
    if len(sample) < frame * 5:
        return {"onset_supported": False, "continuous": False}
    rms = np.sqrt((sample.reshape(-1, frame) ** 2).mean(axis=1))
    times = low / 16000 + np.arange(len(rms)) * .01
    threshold = max(.006, float(np.quantile(rms, .9)) * .12)
    active = rms > threshold
    near = (times >= start - .13) & (times <= start + .08)
    transitions = active & ~np.r_[False, active[:-1]]
    onset = bool(np.any(transitions & near))
    after = active[(times >= start + .04) & (times <= start + .20)]
    # Presence is weaker than a sustained onset: short syllables can contain
    # consonant closures. Use it only with independent local ASR/CTC agreement.
    voiced = len(after) > 0 and float(after.mean()) >= .4
    onset = onset and len(after) > 0 and float(after.mean()) >= .75
    continuous = False
    if later is not None and .8 <= later - start <= 12:
        middle = active[(times >= start + .08) & (times <= later)]
        longest = run = 0
        for value in middle:
            run = 0 if value else run + 1
            longest = max(longest, run)
        continuous = len(middle) > 0 and float(middle.mean()) >= .8 and longest <= 25
    return {"onset_supported": onset, "voiced": voiced, "continuous": continuous,
            "threshold": round(threshold, 5)}


def refinement_jobs(rows: list[dict], jobs: list[dict], observed: dict, audio) -> list[dict]:
    output = []
    for row in rows:
        evidence = observed.get(row["line"], [])
        base = next((j for j in jobs if j["line"] == row["line"] and j["kind"] == "wide"), None)
        if not base:
            continue
        candidates = []
        for item in sorted(evidence, key=lambda e: e["start"]):
            if item["kind"] not in {"context", "local"} and not vocal_evidence(audio, item["start"])["onset_supported"]:
                continue
            if all(abs(item["start"] - value) > .16 for value in candidates):
                candidates.append(item["start"])
        for index, value in enumerate(candidates[:3]):
            output.append({**base, "id": f"{row['line']}:refine{index}", "kind": "refine",
                           "start": max(0, value - .55)})
    return output


def confirmation_jobs(jobs: list[dict], observed: dict, source_count: int) -> list[dict]:
    """Recheck unresolved contextual boundaries with less preceding syllable audio."""
    output = []
    for base in (j for j in jobs if j["kind"] == "wide"):
        evidence = observed.get(base["line"], [])
        candidates = []
        for item in sorted(evidence, key=lambda e: e["start"]):
            if item["kind"] not in {"context", "local"}:
                continue
            nearby = [e for e in evidence if e["kind"] == "refine" and abs(e["start"] - item["start"]) <= .16]
            if len({e["source"] for e in nearby}) >= min(2, source_count):
                continue
            if all(abs(item["start"] - value) > .16 for value in candidates):
                candidates.append(item["start"])
        for index, value in enumerate(candidates[:3]):
            output.append({**base, "id": f"{base['line']}:confirm{index}", "kind": "refine",
                           "start": max(0, value - .15)})
    return output


def choose_onset(row: dict, evidence: list[dict], audio, source_count: int) -> dict | None:
    """Require ASR text plus repeated window/source evidence, not a score boost."""
    lexical = ratio(normalize(row["text"]), normalize(row.get("matched_text", ""))) / 100
    if lexical < .65 or not row.get("word_indices"):
        return None
    candidates = []
    for item in sorted(evidence, key=lambda e: e["start"]):
        if not any(abs(item["start"] - c) <= .16 for c in candidates):
            candidates.append(item["start"])
    # Prefer a boundary that survives the preceding lyric context. Energy alone
    # may mark the previous line's final syllable as another plausible onset.
    candidates.sort(key=lambda start: not (
        any(e["kind"] == "context" and abs(e["start"] - start) <= .16 for e in evidence)
        and any(e["kind"] == "refine" and abs(e["start"] - start) <= .16 for e in evidence)))
    for start in candidates:
        support = [e for e in evidence if abs(e["start"] - start) <= .16]
        kinds, sources = {e["kind"] for e in support}, {e["source"] for e in support}
        contextual = "context" in kinds
        boundary = vocal_evidence(audio, start)
        # Breath or legato singing may have no silence-to-voice transition. Two
        # local CTC sources can still corroborate an independently recognized
        # first syllable close to the ASR boundary, with voiced audio present.
        local_sources = {e["source"] for e in support if e["kind"] == "local" and e["first_score"] >= .8}
        local = (len(local_sources) >= 2 and boundary.get("voiced", False)
                 and abs(start - row.get("candidate_start", -100)) <= 1
                 and normalize(row["text"])[:2] == normalize(row.get("matched_text", ""))[:2])
        # Wide-window alignment can steal the previous line's last syllable.
        # A local refinement must agree, and either context or a real vocal onset must support it.
        crosschecked = ("refine" in kinds and len(sources) >= min(2, source_count)
                        and (contextual or boundary["onset_supported"] or local))
        sustained = None
        if not crosschecked and "refine" in kinds and boundary["onset_supported"]:
            for later in evidence:
                if later["source"] not in sources and later["start"] > start + .8:
                    signal = vocal_evidence(audio, start, later["start"])
                    if signal["continuous"] and len({e["job"] for e in support}) >= 2:
                        sustained = {"later_ctc_start": later["start"], **signal}
                        crosschecked = True
                        break
        if crosschecked:
            # Keep a genuine model boundary, never an average/interpolated position.
            best = next((e for e in support if e["source"] == "vocals" and e["kind"] == "refine"),
                        max(support, key=lambda e: e["first_score"]))
            return {"start": best["start"], "end": best["end"], "lexical_similarity": round(lexical, 4),
                    "observations": support, "vocal_onset": boundary, "sustained_note": sustained,
                    "method": "automatic_context_ctc_and_audio_review"}
    return None


def regional_consensus(variants: dict, pending: set[int], audio) -> dict:
    """Conservative word-time fallback when character alignment is unavailable."""
    verified = {}
    for line in pending:
        support = []
        for name, variant in variants.items():
            row = variant["lines"][line - 1]
            if not row.get("accepted") or row["confidence"] < .90:
                continue
            if ratio(normalize(row["text"]), normalize(row.get("matched_text", ""))) < 90:
                continue
            support.append({"source": name, "start": row["start"], "end": row.get("end")})
        for item in support:
            agreeing = [s for s in support if abs(s["start"] - item["start"]) <= .15]
            if len(agreeing) >= 2 and vocal_evidence(audio, item["start"])["onset_supported"]:
                verified[line] = {**item, "method": "regional_asr_consensus", "observations": agreeing}
                break
    return verified


def resolve_rows(original: list[dict], working: list[dict], verified: dict, words: list[dict],
                 duration: float) -> list[dict]:
    """Resolve repeated occurrences jointly and preserve every original acceptance."""
    rows = copy.deepcopy(original)
    groups = defaultdict(list)
    for row in working:
        groups[normalize(row["text"])].append(row)
    reference = "".join(normalize(r["text"]) for r in working)
    observed = "".join(normalize(w["text"]) for w in words)
    blocked = set()
    for norm, group in groups.items():
        if not norm or not any("ambiguous_repeat" in r.get("issues", []) for r in group):
            continue
        indices = [set(r.get("word_indices", [])) for r in group]
        missing = any(not original[r["line"] - 1].get("accepted") and r["line"] not in verified for r in group)
        reused = any(a & b for i, a in enumerate(indices) for b in indices[i + 1:])
        if missing or reused or observed.count(norm) > reference.count(norm):
            blocked.update(r["line"] for r in group)
    for index, row in enumerate(rows):
        if row.get("accepted") or row["line"] in blocked or row["line"] not in verified:
            continue
        evidence = verified[row["line"]]
        start = evidence["start"]
        end = evidence.get("end") or working[index].get("end")
        before = next((r for r in reversed(rows[:index]) if r.get("accepted")), None)
        after = next((r for r in original[index + 1:] if r.get("accepted")), None)
        if (not isinstance(start, (int, float)) or not math.isfinite(start) or not 0 <= start < duration
                or not isinstance(end, (int, float)) or not math.isfinite(end) or not start < end <= duration
                or (before and centiseconds(start) <= centiseconds(before["start"]))
                or (after and centiseconds(start) >= centiseconds(after["start"]))):
            continue
        row["automatic_result_before_review"] = copy.deepcopy(row)
        evidence = {**evidence, "recognized_text": working[index].get("matched_text", "")}
        row.update(start=start, end=end, accepted=True,
                   status="auto_reviewed", issues=[], resolved_issues=original[index].get("issues", []),
                   timing_source=evidence.get("method", "automatic_context_ctc_and_audio_review"), reviewed_by_user=False,
                   review_evidence=evidence)
    for group in groups.values():
        if (any("ambiguous_repeat" in r.get("issues", []) for r in group)
                and any(not rows[r["line"] - 1].get("accepted") for r in group)):
            for member in group:
                index = member["line"] - 1
                if not original[index].get("accepted"):
                    rows[index] = copy.deepcopy(original[index])
    return rows


def automatic_review(result: dict, settings: Settings, progress=lambda p, m: None) -> dict:
    original = result["lines"]
    pending = {r["line"] for r in original if not r.get("accepted")}
    summary = {"enabled": settings.auto_review, "version": REVIEW_VERSION, "initial_pending": len(pending),
               "recovered": 0, "remaining": len(pending), "cache_hit": False, "warnings": [],
               "direct_listening_performed": False}
    result["auto_review"] = summary
    if not settings.auto_review or not pending:
        summary["status"] = "disabled" if not settings.auto_review else "not_needed"
        return result
    executable = _whisperx_interpreter(settings) if settings.whisperx else None
    signature = None
    if executable and Path(executable).is_file():
        signature = (executable, Path(executable).stat().st_mtime_ns)
    key = digest({"audio": result["source"]["audio_sha256"], "analysis": file_hash(Path(result["analysis_audio_path"])),
                  "lyrics": [r["text"] for r in original], "initial": original,
                  "settings": {k: v for k, v in vars(settings).items() if k not in {"temp_dir", "output_dir"}},
                  "worker": file_hash(ROOT / "modules/review_worker.py"), "python": signature,
                  "reviewer": file_hash(Path(__file__)), "version": REVIEW_VERSION})
    cache = settings.temp_dir / "review" / f"{key}.json"
    cached = read_json(cache)
    if cached:
        try:
            if [(r["line"], r["text"], r["confidence"]) for r in cached["lines"]] != [
                    (r["line"], r["text"], r["confidence"]) for r in original]:
                raise ValueError("재검토 캐시의 원본 가사가 다릅니다.")
            if any(a.get("accepted") and a != b for a, b in zip(original, cached["lines"])):
                raise ValueError("재검토 캐시가 기존 확정 행을 변경했습니다.")
            prepare_export({**result, "lines": cached["lines"]})
            result["lines"] = cached["lines"]
            result["auto_review"] = {**cached["summary"], "cache_hit": True}
            progress(1, "정밀 재검토 캐시 사용")
            return result
        except (AssertionError, KeyError, ValueError, TypeError):
            pass
    try:
        progress(0, "미확정 가사 자동 재검토 준비")
        mix = settings.temp_dir / "analysis" / f"{digest({'mix': result['source']['audio_sha256'], 'review_pcm': 1})}.wav"
        if not mix.is_file():
            convert_wav(Path(result["audio_path"]), mix, mono=True)
        analysis = Path(result["analysis_audio_path"])
        sources = {"mix": mix}
        if file_hash(mix) != file_hash(analysis):
            sources["vocals"] = analysis
        lyrics = "\n".join(r["text"] for r in original)
        words, working = result["transcript"]["words"], original
        windows = retry_windows(original, result["duration"])
        summary["retry_windows"] = windows
        variants = {"initial": {"words": words, "lines": original}}
        if windows:
            regional = transcribe_regions(sources, windows, settings, lambda p, m: progress(p * .45, m))
            anchors = {i for row in original if row.get("accepted") for i in row.get("word_indices", [])}
            for source, regions in regional.items():
                merged = merge_regions(words, regions, anchors)
                variants[source] = {"words": merged,
                                    "lines": align_lyrics(lyrics, merged, settings.confidence_threshold)}
            def quality(variant):
                return sum(r["confidence"] + .05 * bool(r.get("accepted")) for r in variant["lines"])
            selected = max(variants, key=lambda name: quality(variants[name]))
            words, working = variants[selected]["words"], variants[selected]["lines"]
            summary["sequence_source"] = selected
        progress(.45, "앞뒤 가사·원음·분리 보컬 첫 음절 대조")
        jobs = alignment_jobs(working, pending, result["duration"])
        vocal_audio = load_mono_pcm(sources.get("vocals", mix))
        evidence, verified = {}, {}
        try:
            aligned = run_ctc(sources, jobs, settings, result["transcript"].get("device", "cpu"))
            evidence = observations(jobs, aligned)
            refinements = refinement_jobs(working, jobs, evidence, vocal_audio)
            progress(.7, "긴 첫 음절과 앞 가사 겹침 재확인")
            refined = run_ctc(sources, refinements, settings, result["transcript"].get("device", "cpu"))
            for line, items in observations(refinements, refined).items():
                evidence.setdefault(line, []).extend(items)
            confirmations = confirmation_jobs(jobs, evidence, len(sources))
            if confirmations:
                progress(.88, "서로 다른 첫 음절 후보 좁은 구간으로 최종 대조")
                confirmed = run_ctc(sources, confirmations, settings, result["transcript"].get("device", "cpu"))
                for line, items in observations(confirmations, confirmed).items():
                    evidence.setdefault(line, []).extend(items)
            for row in working:
                if row["line"] in pending:
                    accepted = choose_onset(row, evidence.get(row["line"], []), vocal_audio, len(sources))
                    if accepted:
                        verified[row["line"]] = accepted
        except (PipelineError, OSError, ValueError) as exc:
            summary["warnings"].append(str(exc)[-1500:])
            verified = regional_consensus(variants, pending, vocal_audio)
        result["lines"] = resolve_rows(original, working, verified, words, result["duration"])
        for row, candidate in zip(result["lines"], working):
            if (not row.get("accepted") and row.get("candidate_start") is None
                    and candidate.get("candidate_start") is not None and candidate["confidence"] >= .7):
                row["automatic_result_before_review"] = copy.deepcopy(row)
                row.update(candidate_start=candidate["candidate_start"], status="review",
                           issues=[i for i in row["issues"] if i != "no_match"] + ["review_unverified"])
        summary["evidence"] = {"working_lines": working, "observations": evidence,
                               "verified_lines": sorted(verified), "sources": list(sources)}
        summary["status"] = "partial" if summary["warnings"] else "completed"
    except (PipelineError, ValueError, KeyError, TypeError, OSError, MemoryError) as exc:
        summary["status"] = "partial"
        summary["warnings"].append(str(exc)[-1500:])
    summary["remaining"] = sum(not r.get("accepted") for r in result["lines"])
    summary["recovered"] = len(pending) - summary["remaining"]
    if summary["status"] == "completed":
        write_json(cache, {"lines": result["lines"], "summary": summary})
    progress(1, f"자동 재검토 완료 · {summary['recovered']}줄 복구 / {summary['remaining']}줄 검토 필요")
    return result
