"""Original-lyric CTC jobs in the optional isolated WhisperX environment."""
from __future__ import annotations

import json
import math
import os
import sys
import unicodedata
from pathlib import Path


def normalized(text):
    return "".join(c for c in unicodedata.normalize("NFC", text).casefold() if c.isalnum())


def target_alignment(result, job):
    chars = [c for segment in result.get("segments", []) for c in segment.get("chars", [])
             if normalized(c.get("char", ""))]
    offset = job.get("char_offset", 0)
    expected = normalized(job["target_text"])
    selected = chars[offset:offset + len(expected)]
    if "".join(normalized(c["char"]) for c in selected) != expected:
        return {"chars": [], "valid": False, "reason": "CTC 문자 누락"}
    timed = [c for c in selected if all(isinstance(c.get(k), (int, float))
             and math.isfinite(c[k]) for k in ("start", "end", "score"))
             and c["end"] > c["start"]]
    return {"chars": selected, "valid": bool(timed),
            "timed_fraction": len(timed) / max(1, len(expected)),
            "mean_score": sum(c["score"] for c in timed) / max(1, len(timed))}


def main():
    import torch

    torch.set_num_threads(min(8, os.cpu_count() or 4))
    from whisperx.alignment import align, load_align_model
    from whisperx.audio import load_audio

    request = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    language, device = request["language"], request["device"]
    try:
        model, metadata = load_align_model(language, device, model_cache_only=True)
    except (OSError, ValueError):
        model, metadata = load_align_model(language, device)
    results = {}
    for source, path in request["sources"].items():
        audio = load_audio(path)
        for job in request["jobs"]:
            aligned = align([{"start": job["start"], "end": job["end"], "text": job["text"]}],
                            model, metadata, audio, device, interpolate_method="ignore",
                            return_char_alignments=True)
            results.setdefault(job["id"], {})[source] = target_alignment(aligned, job)
    Path(sys.argv[2]).write_text(json.dumps(results, ensure_ascii=False, allow_nan=False), encoding="utf-8")


if __name__ == "__main__":
    main()
