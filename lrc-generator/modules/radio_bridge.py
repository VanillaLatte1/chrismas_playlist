"""Publish reviewed songs to a local radio library without changing its audio clock."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from modules.common import atomic_text, file_hash, read_json
from modules.lrc_writer import assert_saved_review_current, prepare_export, write_outputs

RECORD = re.compile(r"^[A-Za-z0-9_-]{1,100}$")
REQUEST = re.compile(r"^[a-f0-9]{64}$")


def request_context(root: Path, request_id: str) -> dict:
    if not REQUEST.fullmatch(request_id):
        raise ValueError("라디오 연결 주소가 올바르지 않습니다.")
    value = read_json(root / ".radio" / "requests" / f"{request_id}.json")
    if not value or value.get("version") != 1:
        raise ValueError("라디오에서 곡 추가 또는 싱크 편집을 다시 열어 주세요.")
    uuid.UUID(value["id"])
    if not Path(value["library"]).is_absolute():
        raise ValueError("라디오 저장 위치를 확인할 수 없습니다.")
    return value


@contextmanager
def library_lock(directory: Path):
    """OS-owned lock is released even if a publisher crashes."""
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / ".syncnote.lock").open("a+b") as handle:
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        deadline = time.monotonic() + 10
        while True:
            try:
                handle.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise OSError("다른 저장이 진행 중입니다. 잠시 후 다시 저장하세요.")
                time.sleep(.05)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)


def _links_path(root: Path, record_id: str) -> Path:
    if not RECORD.fullmatch(record_id):
        raise ValueError("저장한 곡 식별자가 올바르지 않습니다.")
    return root / ".radio" / "links" / f"{record_id}.json"


def bind_record(root: Path, record_id: str, context: dict) -> None:
    path = _links_path(root, record_id)
    with library_lock(path.parent):
        links = read_json(path) or []
        target = {key: context[key] for key in ("library", "id", "videoId")}
        links = [link for link in links if link["library"] != target["library"]]
        links.append(target)
        atomic_text(path, json.dumps(links, ensure_ascii=False))


def linked(root: Path, record_id: str) -> bool:
    return bool(read_json(_links_path(root, record_id)))


def import_record(root: Path, context: dict) -> str | None:
    """Use the canonical saved result, or import a movable radio snapshot once."""
    if not context.get("resultPath"):
        return None
    record_id = context["recordId"]
    if not RECORD.fullmatch(record_id):
        raise ValueError("곡 식별자가 올바르지 않습니다.")
    audio = Path(context["audioPath"])
    incoming = read_json(Path(context["resultPath"]))
    if not incoming or not isinstance(incoming.get("lines"), list):
        raise ValueError("이 곡의 분석 결과가 없습니다. 싱크노트에서 먼저 분석하세요.")
    expected = incoming.get("source", {}).get("audio_sha256")
    if expected and file_hash(audio) != expected:
        raise ValueError("분석에 사용한 음원과 라디오 음원이 다릅니다.")
    path = root / "output" / f"{record_id}.json"
    existing = read_json(path)
    if existing and existing.get("source", {}).get("audio_sha256") != expected:
        raise ValueError("동일한 곡 식별자의 다른 음원이 있습니다. 저장 결과를 확인하세요.")
    if not existing:
        incoming["audio_path"] = str(audio)
        write_outputs(incoming, root / "output", record_id, int(incoming.get("export", {}).get("offset_ms", 0)))
    bind_record(root, record_id, context)
    return record_id


def retained_audio(root: Path, result: dict) -> Path | None:
    """Keep registered songs playable after cache cleanup or moving a package."""
    expected = result.get("source", {}).get("audio_sha256")
    if not expected:
        return None
    for path in (root / ".radio" / "links").glob("*.json"):
        for link in read_json(path) or []:
            candidate = Path(link["library"]) / link["id"] / f"audio-{expected}.wav"
            if candidate.is_file():
                return candidate
    return None


def publish(root: Path, record_id: str, context: dict | None = None, *, require_complete=False) -> int:
    path = root / "output" / f"{record_id}.json"
    _links_path(root, record_id)
    targets = read_json(_links_path(root, record_id)) or []
    if context:
        target = {key: context[key] for key in ("library", "id", "videoId")}
        targets = [link for link in targets if link["library"] != target["library"]] + [target]
    if not targets:
        return 0
    result = read_json(path)
    offset = int(result.get("export", {}).get("offset_ms", 0))
    lrc, report = prepare_export(result, offset)
    pending = sum(not row.get("accepted") and not row.get("reviewed_exclusion") for row in result["lines"])
    if require_complete and pending:
        raise ValueError(f"미확정 {pending}줄을 검토한 뒤 라디오에 저장하세요.")
    if require_complete and not report["export"]["included"]:
        raise ValueError("라디오에 표시할 확정 가사가 없습니다.")
    from modules.player import playback_audio_path
    audio = playback_audio_path(result) or retained_audio(root, result)
    if audio is None:
        raise ValueError("등록할 원본 음원을 찾을 수 없습니다.")
    if audio.stat().st_size > 200 * 1024 * 1024:
        raise ValueError("라디오에 등록할 음원은 WAV 변환 후 200 MB 이하여야 합니다.")
    tags = result.get("metadata", {})
    if any(len(tags.get(key) or "") > 120 for key in ("title", "artist")):
        raise ValueError("곡 제목과 가수는 각각 120자 이내로 입력하세요.")
    digest = file_hash(audio)
    expected = result.get("source", {}).get("audio_sha256")
    if expected and digest != expected:
        raise ValueError("저장된 분석 결과와 원본 음원이 다릅니다.")
    for target in targets:
        folder = Path(target["library"]) / str(uuid.UUID(target["id"]))
        with library_lock(folder):
            assert_saved_review_current(path, result, offset)
            audio_file = f"audio-{digest}.wav"
            destination = folder / audio_file
            if not destination.exists():
                temporary = folder / (".audio-" + uuid.uuid4().hex)
                try:
                    shutil.copyfile(audio, temporary)
                    if file_hash(temporary) != digest:
                        raise ValueError("음원 복사 중 파일이 바뀌었습니다.")
                    temporary.replace(destination)
                finally:
                    temporary.unlink(missing_ok=True)
            snapshot = copy.deepcopy(report)
            snapshot["audio_path"] = str(destination)
            snapshot.setdefault("source", {})["audio_sha256"] = digest
            text = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, allow_nan=False)
            revision = hashlib.sha256(text.encode()).hexdigest()
            review_file = f"review-{revision}.json"
            atomic_text(folder / review_file, text)
            previous = read_json(folder / "song.json") or {}
            tags = result.get("metadata", {})
            value = {"title": tags.get("title") or "제목 없는 곡", "artist": tags.get("artist") or "아티스트 미입력",
                     "type": "audio/wav", "duration": result["duration"], "audioBytes": destination.stat().st_size,
                     "audioFile": audio_file, "reviewFile": review_file, "recordId": record_id,
                     "videoId": target["videoId"], "revision": revision, "lrcText": lrc,
                     "addedAt": previous.get("addedAt", int(time.time() * 1000)),
                     "reviewStatus": {"total": len(result["lines"]), "confirmed": report["export"]["included"],
                                      "pending": pending, "excluded": len(result["lines"]) - report["export"]["included"] - pending}}
            assert_saved_review_current(path, result, offset)
            # Metadata is the commit point; readers see an entire old or new song.
            atomic_text(folder / "song.json", json.dumps(value, ensure_ascii=False, allow_nan=False))
    if context:
        bind_record(root, record_id, context)
    return len(targets)
