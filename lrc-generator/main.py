from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from config import ROOT, Settings
from modules.common import PipelineError, read_json
from modules.lrc_writer import write_outputs
from modules.pipeline import cleanup_temp, environment_report, export_result, run_pipeline


def parser() -> argparse.ArgumentParser:
    app = argparse.ArgumentParser(description="원본 가사 + 음원 → 검토 가능한 LRC/JSON")
    commands = app.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="환경/FFmpeg/장치 진단")
    generate = commands.add_parser("generate", help="음원 분석 및 LRC 생성")
    source = generate.add_mutually_exclusive_group()
    source.add_argument("--url", help="다운로드 권한이 있는 YouTube URL")
    source.add_argument("--audio", type=Path, help="로컬 MP3/M4A/WAV")
    generate.add_argument("--lyrics", type=Path, default=ROOT / "lyrics.txt")
    generate.add_argument("--model", default="large-v3")
    generate.add_argument("--device", choices=["auto", "cpu", "cuda"], default="auto")
    generate.add_argument("--compute-type", default="auto")
    generate.add_argument("--language", default="ko")
    generate.add_argument("--no-separate", action="store_true")
    generate.add_argument("--no-whisperx", action="store_true")
    generate.add_argument("--no-auto-review", action="store_true", help="누락·반복·첫 음절 자동 재검토 생략")
    generate.add_argument("--whisperx-python", default="")
    generate.add_argument("--vad", action="store_true", help="음성 VAD 활성화 (노래 기본값: 끔)")
    generate.add_argument("--confidence", type=float, default=0.82)
    generate.add_argument("--beam-size", type=int, default=5)
    generate.add_argument("--title")
    generate.add_argument("--artist")
    generate.add_argument("--album")
    generate.add_argument("--offset-ms", type=int, default=0, help="양수: 가사 늦춤, 음수: 앞당김")
    generate.add_argument("--temp-dir", type=Path, default=ROOT / "temp")
    generate.add_argument("--output-dir", type=Path, default=ROOT / "output")
    generate.add_argument("--name", default=datetime.now().strftime("lyrics_%Y%m%d_%H%M%S"))
    cleanup = commands.add_parser("cleanup", help="분석 캐시 정리 (출력 파일 보존)")
    cleanup.add_argument("--temp-dir", type=Path, default=ROOT / "temp")
    cleanup.add_argument("--include-models", action="store_true")
    export = commands.add_parser("export", help="수정한 JSON의 start/accepted로 다시 출력")
    export.add_argument("json_file", type=Path)
    export.add_argument("--offset-ms", type=int, default=0)
    export.add_argument("--output-dir", type=Path, default=ROOT / "output")
    export.add_argument("--name", default="reviewed")
    return app


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = parser().parse_args(argv)
    try:
        if args.command == "doctor":
            report = environment_report()
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0 if report["ffmpeg"] and report["ffprobe"] and not report.get("device_error") else 1
        if args.command == "cleanup":
            print("정리 완료:", ", ".join(cleanup_temp(args.temp_dir, args.include_models)) or "정리할 캐시 없음")
            return 0
        if args.command == "export":
            result = read_json(args.json_file)
            if result is None:
                raise PipelineError("JSON 파일을 읽지 못했습니다.")
            paths = write_outputs(result, args.output_dir, args.name, args.offset_ms)
        else:
            source = args.url or (str(args.audio) if args.audio else None)
            if source is None:
                if not sys.stdin.isatty():
                    raise PipelineError("--url 또는 --audio를 지정하세요.")
                source = input("YouTube URL 또는 로컬 음원 경로: ").strip().strip('"')
            lyrics = args.lyrics.read_text(encoding="utf-8-sig")
            settings = Settings(model=args.model, language=args.language, device=args.device,
                                compute_type=args.compute_type, separate=not args.no_separate,
                                whisperx=not args.no_whisperx, whisperx_python=args.whisperx_python,
                                auto_review=not args.no_auto_review,
                                vad=args.vad, confidence_threshold=args.confidence,
                                beam_size=args.beam_size, temp_dir=args.temp_dir.resolve(),
                                output_dir=args.output_dir.resolve())
            result = run_pipeline(source, lyrics, settings,
                                  {"title": args.title, "artist": args.artist, "album": args.album},
                                  lambda p, message: print(f"[{p:3d}%] {message}", flush=True))
            paths = export_result(result, settings, args.name, args.offset_ms)
        omitted = sum(not row.get("accepted") for row in result["lines"])
        print(f"완료: {len(result['lines'])}행 / 검토 필요·제외 {omitted}행")
        review = result.get("auto_review", {})
        if review.get("enabled"):
            print(f"자동 재검토: {review['initial_pending']}줄 중 {review['recovered']}줄 복구")
            for warning in review.get("warnings", []):
                print("재검토 안내:", warning)
        if result.get("transcript", {}).get("whisperx", {}).get("status") == "fallback":
            print("WhisperX 대체 처리:", result["transcript"]["whisperx"]["reason"])
        for path in paths:
            print(path.resolve())
        return 0
    except (PipelineError, ValueError, OSError, KeyError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("사용자가 작업을 중단했습니다.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
