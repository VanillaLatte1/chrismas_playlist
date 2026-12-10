"""Optional alignment worker, executed by a separate virtual environment."""
import importlib.metadata
import json
import os
import sys
from pathlib import Path


def main():
    import torch

    torch.set_num_threads(min(8, os.cpu_count() or 4))
    from whisperx.alignment import (
        DEFAULT_ALIGN_MODELS_HF,
        DEFAULT_ALIGN_MODELS_TORCH,
        align,
        load_align_model,
    )
    from whisperx.audio import load_audio

    request = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    language, device = request["language"], request["device"]
    available = {**DEFAULT_ALIGN_MODELS_HF, **DEFAULT_ALIGN_MODELS_TORCH}
    if language not in available:
        raise RuntimeError(f"WhisperX에는 {language} 기본 정렬 모델이 없습니다.")
    model, metadata = load_align_model(language_code=language, device=device)
    result = align(request["segments"], model, metadata, load_audio(request["audio"]),
                   device, interpolate_method="ignore", return_char_alignments=False)
    words, complete = [], True
    for word in result.get("word_segments", []):
        if word.get("start") is None or word.get("end") is None or word["end"] <= word["start"]:
            complete = False
            continue
        words.append({"text": word["word"], "start": word["start"], "end": word["end"],
                      "probability": word.get("score", 0.5), "source": "whisperx"})
    Path(sys.argv[2]).write_text(json.dumps({"words": words, "complete": complete,
        "model": available[language], "version": importlib.metadata.version("whisperx")},
        ensure_ascii=False, allow_nan=False), encoding="utf-8")


if __name__ == "__main__":
    main()
