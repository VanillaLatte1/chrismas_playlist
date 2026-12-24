import copy
import json
import uuid
from pathlib import Path

import pytest

from modules import radio_bridge as bridge
from modules.common import file_hash, read_json
from modules.lrc_writer import write_outputs


@pytest.fixture
def song(tmp_path):
    audio = tmp_path / "original.wav"
    audio.write_bytes(b"RIFF0000WAVEtest-audio")
    result = {"metadata": {"title": "검증 곡", "artist": "테스트"}, "duration": 30,
              "audio_path": str(audio), "source": {"audio_sha256": file_hash(audio)},
              "lines": [{"line": 1, "text": "첫 가사", "start": 2.5, "accepted": True},
                        {"line": 2, "text": "마지막 가사", "start": 20, "accepted": True}]}
    write_outputs(result, tmp_path / "output", "test-song")
    identifier = str(uuid.uuid4())
    context = {"version": 1, "id": identifier, "library": str(tmp_path / "radio"), "videoId": "local-" + identifier}
    return tmp_path, result, context


def test_publish_and_later_edit_reuse_track_audio_and_preserve_old_snapshot(song):
    root, result, context = song
    assert bridge.publish(root, "test-song", context, require_complete=True) == 1
    folder = Path(context["library"]) / context["id"]
    first = read_json(folder / "song.json")
    assert bridge.linked(root, "test-song")
    assert "[00:02.50]첫 가사" in first["lrcText"]
    assert read_json(folder / first["reviewFile"])["lines"][1]["text"] == "마지막 가사"
    result["lines"][0]["start"] = 3.2
    write_outputs(result, root / "output", "test-song")
    assert bridge.publish(root, "test-song") == 1
    second = read_json(folder / "song.json")
    assert second["videoId"] == first["videoId"]
    assert second["revision"] != first["revision"]
    assert second["addedAt"] == first["addedAt"]
    assert second["audioFile"] == first["audioFile"]
    assert len(list(folder.glob("audio-*.wav"))) == 1
    assert "[00:03.20]첫 가사" in second["lrcText"]
    assert (folder / first["reviewFile"]).exists()
    # Playback remains possible after clearing the original analysis cache.
    Path(result["audio_path"]).unlink()
    assert bridge.publish(root, "test-song") == 1
    assert bridge.retained_audio(root, result) == folder / first["audioFile"]


def test_pending_first_registration_fails_without_link_but_later_pending_is_visible(song):
    root, result, context = song
    result["lines"][1]["accepted"] = False
    write_outputs(result, root / "output", "test-song")
    with pytest.raises(ValueError, match="미확정"):
        bridge.publish(root, "test-song", context, require_complete=True)
    assert not bridge.linked(root, "test-song")
    result["lines"][1]["reviewed_exclusion"] = True
    write_outputs(result, root / "output", "test-song")
    bridge.publish(root, "test-song", context, require_complete=True)
    result["lines"][0]["accepted"] = False
    write_outputs(result, root / "output", "test-song")
    bridge.publish(root, "test-song")
    meta = read_json(Path(context["library"]) / context["id"] / "song.json")
    assert meta["reviewStatus"] == {"total": 2, "confirmed": 0, "pending": 1, "excluded": 1}


def test_missing_or_different_audio_does_not_create_a_link(song):
    root, result, context = song
    Path(result["audio_path"]).write_bytes(b"different")
    with pytest.raises(ValueError, match="음원"):
        bridge.publish(root, "test-song", context, require_complete=True)
    assert not bridge.linked(root, "test-song")
    assert not Path(context["library"]).exists()


def test_portable_snapshot_import_reuses_canonical_and_never_overwrites_newer_edits(song):
    root, result, context = song
    context["videoId"] = "A0FUMbDKmLA"
    bridge.publish(root, "test-song", context, require_complete=True)
    folder = Path(context["library"]) / context["id"]
    meta = read_json(folder / "song.json")
    context.update(recordId="test-song", resultPath=str(folder / meta["reviewFile"]), audioPath=str(folder / meta["audioFile"]))
    moved = root / "moved-syncnote"
    assert bridge.import_record(moved, context) == "test-song"
    saved = read_json(moved / "output/test-song.json")
    assert saved["audio_path"] == context["audioPath"]
    saved["lines"][0]["start"] = 4.0
    write_outputs(saved, moved / "output", "test-song")
    bridge.import_record(moved, context)
    assert read_json(moved / "output/test-song.json")["lines"][0]["start"] == 4.0
    bridge.publish(moved, "test-song")
    assert read_json(folder / "song.json")["videoId"] == "A0FUMbDKmLA"


def test_source_changed_during_copy_does_not_replace_published_metadata(song, monkeypatch):
    root, result, context = song
    original_copy = bridge.shutil.copyfile
    def racing_copy(source, destination):
        original_copy(source, destination)
        newer = copy.deepcopy(result)
        newer["lines"][0]["start"] = 4
        write_outputs(newer, root / "output", "test-song")
    monkeypatch.setattr(bridge.shutil, "copyfile", racing_copy)
    with pytest.raises(ValueError, match="바뀌었습니다"):
        bridge.publish(root, "test-song", context, require_complete=True)
    assert not bridge.linked(root, "test-song")
    assert not (Path(context["library"]) / context["id"] / "song.json").exists()


def test_deleted_all_lyrics_snapshot_can_be_imported_and_edited_again(song):
    from modules.lrc_writer import apply_lyric_text_edit

    root, result, context = song
    bridge.publish(root, "test-song", context, require_complete=True)
    cleared = apply_lyric_text_edit(result, "")
    write_outputs(cleared, root / "output", "test-song")
    bridge.publish(root, "test-song")
    folder = Path(context["library"]) / context["id"]
    meta = read_json(folder / "song.json")
    assert meta["reviewStatus"]["total"] == 0
    context.update(recordId="test-song", resultPath=str(folder / meta["reviewFile"]),
                   audioPath=str(folder / meta["audioFile"]))
    moved = root / "empty-reimport"
    assert bridge.import_record(moved, context) == "test-song"
    saved = read_json(moved / "output/test-song.json")
    assert saved["lines"] == []
    assert apply_lyric_text_edit(saved, "다시 넣은 가사")["lines"][0]["start"] is None


def test_request_uses_local_nonce_not_query_paths(song):
    root, _, context = song
    with pytest.raises(ValueError):
        bridge.request_context(root, "../outside")
    request_id = "a" * 64
    directory = root / ".radio/requests"
    directory.mkdir(parents=True)
    (directory / f"{request_id}.json").write_text(json.dumps(context), encoding="utf-8")
    assert bridge.request_context(root, request_id) == context
    assert bridge.publish(root, "unlinked") == 0
