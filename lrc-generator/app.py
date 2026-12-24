from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

import pandas as pd
import streamlit as st

from config import ROOT, Settings
from modules import radio_bridge
from modules.analysis_jobs import get_analysis_runner
from modules.clip_ui import render_clip
from modules.common import PipelineError, atomic_text, read_json
from modules.live_inputs import watch_lyrics_input
from modules.lrc_writer import (
    apply_inline_review,
    apply_lyric_text_edit,
    apply_review,
    apply_tap_review,
    assert_saved_review_current,
    lyric_text_changed,
    prepare_export,
    review_token,
    write_outputs,
)
from modules.player import playback_audio_path, render_sync_player

ISSUES = {
    "missing_onset": "첫 음절 근거 부족", "word_boundary": "단어 중간에서 줄 시작",
    "insufficient_text": "가사 일치 부족", "low_asr_probability": "인식 점수 낮음",
    "large_gap": "줄 내부에 긴 무음/간격", "low_confidence": "매칭 점수 낮음",
    "ambiguous_repeat": "반복 구간 구분 필요", "non_increasing_onset": "시작 시간 중복/역전",
    "no_match": "일치하는 인식 결과 없음",
    "review_unverified": "재인식 후보 있음 · 첫 음절 추가 확인 필요",
    "manual_addition": "추가한 가사 · 시작 시간 지정 필요",
}


def save_review_revision(reviewed: dict, offset_ms: int, *, tap_token: str | None = None):
    """All editing surfaces update the loaded file and reject stale saved results."""
    name = st.session_state["run_id"]
    assert_saved_review_current(
        ROOT / "output" / f"{name}.json", st.session_state["result"],
        int(st.session_state.get("offset_ms", 0)),
    )
    write_outputs(reviewed, ROOT / "output", name, offset_ms)
    st.session_state["result"] = reviewed
    st.session_state["offset_ms"] = offset_ms
    st.session_state["disk_review_token"] = review_token(reviewed, offset_ms)
    st.session_state["review_revision"] = st.session_state.get("review_revision", 0) + 1
    st.session_state["refresh_song_inputs"] = True
    if tap_token:
        st.session_state["tap_saved_token"] = tap_token
    else:
        st.session_state.pop("tap_saved_token", None)
    try:
        radio_bridge.publish(ROOT, name)
        st.session_state.pop("radio_sync_error", None)
    except (ValueError, OSError, KeyError) as exc:
        # The local edit was saved; a disconnected library must not undo it.
        st.session_state["radio_sync_error"] = f"가사는 저장했지만 라디오에 반영하지 못했습니다: {exc}"


INPUT_TAB = "음원 및 가사 입력"
REVIEW_TAB = "가사 싱크 검토"
EDITOR_TAB = "전체 가사·곡 정보 편집"
CLIP_TAB = "음원 추출"


def start_new_song():
    """Open an empty input draft without touching any saved song or timing."""
    st.session_state["input_revision"] = st.session_state.get("input_revision", 0) + 1
    st.session_state["workspace_tab"] = INPUT_TAB
    for key in ("result", "run_id", "offset_ms", "disk_review_token", "review_revision",
                "tap_saved_token", "tap_error", "player_save_response", "saved_notice", "load_error", "next_workspace_tab",
                "refresh_song_inputs", "input_record_id", "analysis_error", "lyrics_edit_error"):
        st.session_state.pop(key, None)


def load_saved_result(path: Path):
    """A sidebar selection validates and opens the saved song in one action."""
    try:
        loaded = read_json(path)
        if not loaded or not isinstance(loaded.get("lines"), list) or "audio_path" not in loaded:
            raise ValueError("이 프로그램의 분석 결과 JSON이 아닙니다.")
        offset = int(loaded.get("export", {}).get("offset_ms", 0))
        prepare_export(loaded, offset)
        st.session_state.update({
            "result": loaded, "offset_ms": offset, "run_id": path.stem,
            "disk_review_token": review_token(loaded, offset),
            "review_revision": st.session_state.get("review_revision", 0) + 1,
            "workspace_tab": REVIEW_TAB,
            "refresh_song_inputs": True,
        })
        for key in ("tap_saved_token", "tap_error", "player_save_response", "saved_notice", "load_error",
                    "analysis_error", "lyrics_edit_error"):
            st.session_state.pop(key, None)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        st.session_state["load_error"] = str(exc)


def render_saved_results():
    with st.sidebar:
        st.button("새 노래 추가", icon=":material/add:", key="new_song", width="stretch",
                  on_click=start_new_song)
        st.subheader("저장한 분석 결과")
        saved_files = sorted((ROOT / "output").glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        with st.container(key="saved_results"):
            for path in saved_files:
                try:
                    saved = read_json(path)
                    title = saved.get("metadata", {}).get("title") or path.stem
                    rows = saved.get("lines", [])
                    pending = sum(not row.get("accepted") and not row.get("reviewed_exclusion") for row in rows)
                    final = " · 최종본" if saved.get("saved_result", {}).get("label") == "최종본" else ""
                    detail = f"{title}{final} · {len(rows)}줄 · 미확정 {pending}줄"
                except (OSError, ValueError, TypeError, AttributeError):
                    title, detail = path.stem, "저장 파일을 확인할 수 없습니다."
                selected = st.session_state.get("run_id") == path.stem
                st.button(title, key=f"saved_result_{path.stem}", width="stretch", wrap=False,
                          type="primary" if selected else "tertiary", help=detail,
                          on_click=load_saved_result, args=(path,))
        if not saved_files:
            st.caption("분석한 곡이 여기에 표시됩니다.")
        if error := st.session_state.pop("load_error", None):
            st.error(error)


def populate_song_inputs():
    """Seed new widget keys only when loading/saving a song, never on ordinary reruns."""
    result = st.session_state.get("result")
    record_id = st.session_state.get("run_id")
    refresh = st.session_state.pop("refresh_song_inputs", False)
    if not result or (not refresh and st.session_state.get("input_record_id") == record_id):
        return
    revision = st.session_state.get("input_revision", 0) + 1
    st.session_state["input_revision"] = revision
    st.session_state["input_record_id"] = record_id
    original = result.get("analysis_input", {})
    source = str(original.get("url") or result.get("source", {}).get("source") or "")
    url = source if source.startswith(("https://", "http://")) else ""
    # The retained recording may differ from its original URL after an audio correction.
    st.session_state[f"source_type_{revision}"] = "저장된 음원"
    st.session_state[f"source_url_{revision}"] = url
    st.session_state[f"lyrics_text_{revision}"] = "\n".join(row["text"] for row in result["lines"])
    for field in ("title", "artist", "album"):
        st.session_state[f"input_{field}_{revision}"] = result.get("metadata", {}).get(field, "")


def render_input():
    revision = st.session_state.get("input_revision", 0)
    loaded = st.session_state.get("result")
    saved_audio = (playback_audio_path(loaded) or radio_bridge.retained_audio(ROOT, loaded)) if loaded else None
    if loaded:
        st.caption("음원이나 전체 가사를 바꿔 재분석하면 새 결과로 저장됩니다. 기존 검토본은 유지됩니다.")
    with st.container(border=True, key="analysis_input"):
        source_options = ["YouTube URL", "로컬 파일"] + (["저장된 음원"] if loaded else [])
        source_type = st.radio("음원 입력", source_options, horizontal=True,
                               key=f"source_type_{revision}")
        if loaded:
            filename = loaded.get("analysis_input", {}).get("filename")
            st.caption("저장된 음원: " + (filename or loaded.get("metadata", {}).get("title") or "선택한 곡"))
            if saved_audio is None:
                st.caption("저장된 음원을 찾을 수 없습니다. 재분석하려면 YouTube URL 또는 새 로컬 파일을 선택하세요.")
        url = st.text_input("YouTube URL", placeholder="https://www.youtube.com/watch?v=…",
                            key=f"source_url_{revision}")
        upload = st.file_uploader("로컬 음원 (MP3, M4A, WAV)", type=["mp3", "m4a", "wav"],
                                  key=f"source_upload_{revision}")
        st.caption("다운로드·분석 권한이 있는 음원을 사용하세요. URL 추출 실패 시 로컬 파일을 선택하세요.")
        tag_columns = st.columns(3)
        tags = {field: column.text_input(label, key=f"input_{field}_{revision}")
                for field, label, column in zip(("title", "artist", "album"),
                                                ("곡 제목", "아티스트", "앨범명"), tag_columns)}
        lyrics_upload = st.file_uploader("가사 파일 (선택, UTF-8)", type=["txt"],
                                         key=f"lyrics_upload_{revision}")
        lyrics = st.text_area("원본 가사 — 한 줄에 한 가사", height=240,
                              placeholder="가사를 줄바꿈 그대로 붙여 넣으세요.", key=f"lyrics_text_{revision}")
        if loaded:
            watch_lyrics_input(revision)
        st.caption("재분석할 때는 가사 파일의 내용이 우선합니다. 가사 수정은 위 입력란의 내용을 저장합니다.")
        with st.expander("모델 및 처리 설정"):
            left, right = st.columns(2)
            with left:
                model = st.selectbox("Whisper 모델", ["large-v3", "large-v3-turbo", "medium", "small", "base", "tiny"], key="analysis_model")
                device = st.selectbox("장치", ["auto", "cpu", "cuda"], key="analysis_device")
                separate = st.checkbox("Demucs 보컬 분리", value=True, key="analysis_separate")
            with right:
                whisperx = st.checkbox("WhisperX 사용 가능 시 정렬", value=True, key="analysis_whisperx")
                whisperx_python = st.text_input("WhisperX Python 경로 (선택)", help="별도 .venv-whisperx의 python 실행 파일", key="analysis_whisperx_python")
                threshold = st.slider("자동 매칭 신뢰도 기준", 0.50, 1.0, 0.82, 0.01, key="analysis_threshold")
                vad = st.checkbox("음성 VAD 활성화", value=False, help="조용하거나 길게 부르는 가사가 누락될 수 있습니다.", key="analysis_vad")
        auto_review = st.checkbox("누락·반복 가사 자동 재검토", value=True, key="analysis_auto_review",
            help="미확정 줄을 구간 재인식하고 원음·분리 보컬·앞뒤 가사와 다시 대조합니다. 추가 시간이 걸립니다.")
        can_edit = False
        edit_help = "원본 가사를 추가·삭제·수정하면 활성화됩니다. 재분석 없이 저장합니다."
        if loaded:
            try:
                can_edit = lyric_text_changed(loaded, lyrics)
            except ValueError as exc:
                edit_help = str(exc)
        busy = st.session_state.get("analysis_busy", False)
        edit_lyrics = False
        with st.container(horizontal=True, horizontal_alignment="right", key="input_actions"):
            if loaded:
                edit_lyrics = st.button("가사 수정", key="edit_lyrics", disabled=busy or not can_edit,
                                        help=edit_help)
            submitted = st.button("재분석 · 새 결과로 저장" if loaded else "음원 분석 시작",
                                  type="primary", key="analyze", disabled=busy)

    if edit_lyrics:
        try:
            offset = int(st.session_state.get("offset_ms", 0))
            reviewed = apply_lyric_text_edit(loaded, lyrics, offset)
            save_review_revision(reviewed, offset)
            st.session_state.pop("lyrics_edit_error", None)
            st.session_state["next_workspace_tab"] = REVIEW_TAB
            st.session_state["saved_notice"] = "가사를 수정했습니다."
            st.rerun()
        except (ValueError, OSError) as exc:
            st.session_state["lyrics_edit_error"] = str(exc)
    if error := st.session_state.get("lyrics_edit_error"):
        st.error(error)

    if submitted:
        upload_path = None
        try:
            if lyrics_upload is not None:
                lyrics = lyrics_upload.getvalue().decode("utf-8-sig")
            settings = Settings(model=model, device=device, separate=separate, whisperx=whisperx,
                                whisperx_python=whisperx_python, confidence_threshold=threshold, vad=vad,
                                auto_review=auto_review, temp_dir=ROOT / "temp", output_dir=ROOT / "output")
            if not lyrics.strip():
                raise PipelineError("원본 가사를 입력하세요.")
            input_info = {"source_type": source_type, "url": url.strip()}
            if source_type == "로컬 파일":
                if upload is None:
                    raise PipelineError("로컬 음원 파일을 업로드하세요.")
                folder = ROOT / "temp" / "uploads"
                folder.mkdir(parents=True, exist_ok=True)
                atomic_text(ROOT / "temp" / ".lrc-generator-cache", "lrc-generator-v1\n")
                path = folder / (uuid.uuid4().hex + Path(upload.name).suffix.lower())
                path.write_bytes(upload.getvalue())
                upload_path = path
                source = str(path)
                input_info["filename"] = upload.name
            elif source_type == "저장된 음원":
                if saved_audio is None:
                    raise PipelineError("저장된 음원을 찾을 수 없습니다. 새 음원을 선택하세요.")
                source = str(saved_audio)
                input_info["filename"] = loaded.get("analysis_input", {}).get("filename", "")
            else:
                source = url.strip()
                if not source:
                    raise PipelineError("YouTube URL을 입력하세요.")
            st.session_state["analysis_job"] = get_analysis_runner(ROOT).start(
                source, lyrics, settings, upload_path,
                metadata=tags if loaded else {k: v for k, v in tags.items() if v.strip()},
                input_info=input_info, parent_run_id=st.session_state.get("run_id"))
        except (PipelineError, ValueError, OSError) as exc:
            if upload_path is not None:
                upload_path.unlink(missing_ok=True)
            st.session_state["analysis_error"] = str(exc)
        else:
            st.session_state.pop("analysis_error", None)
            st.rerun()
    if error := st.session_state.get("analysis_error"):
        st.error(error)


def collect_analysis_result():
    job = st.session_state.get("analysis_job")
    if job is None or not job.done.is_set():
        return
    st.session_state.pop("analysis_job", None)
    if error := job.snapshot().error:
        st.session_state["analysis_error"] = error
        return
    load_saved_result(job.output_dir / f"{job.run_id}.json")
    if "load_error" not in st.session_state:
        st.session_state["saved_notice"] = "분석 완료. 재생하며 가사별 시작 시간을 검토하세요."


@st.fragment(run_every=1)
def render_analysis_progress():
    job = get_analysis_runner(ROOT).current()
    status = job.snapshot() if job else None
    busy = bool(status and status.running)
    own_job = st.session_state.get("analysis_job")
    if busy != st.session_state.get("analysis_busy", False) or (own_job and own_job.done.is_set()):
        st.rerun()
    if busy:
        elapsed = max(0, int(time.monotonic() - status.started_at))
        st.progress(status.percent, text=f"분석 중 · {status.percent}% · {status.message}")
        st.caption(f"경과 {elapsed // 60:02d}:{elapsed % 60:02d} · 처리 단계에 따라 진행률이 잠시 유지될 수 있습니다.")



def show_processing_notices(result: dict):
    """Explain processing fallbacks once per song and message set, not on each rerun."""
    review = result.get("auto_review", {})
    messages = list(review.get("warnings", [])) if review.get("enabled") else []
    fallback = result.get("transcript", {}).get("whisperx", {})
    if fallback.get("status") == "fallback":
        messages.append("WhisperX 대신 faster-whisper 단어 시간을 사용했습니다. " + fallback.get("reason", ""))
    messages = list(dict.fromkeys(message.strip() for message in messages if message.strip()))
    if not messages:
        return
    identity = (st.session_state.get("run_id", "loaded"), tuple(messages))
    seen = st.session_state.setdefault("processing_notices_seen", set())
    if identity not in seen:
        st.toast("**분석 처리 안내**\n\n" + "\n\n".join(messages), icon=":material/info:", duration=10)
        seen.add(identity)


def save_player_request(payload: dict, record_id: str):
    """A component callback saves before its fragment redraws, without an app rerun."""
    if record_id != st.session_state.get("run_id"):
        return
    request_id = payload.get("request_id") if isinstance(payload, dict) else None
    previous = st.session_state.get("player_save_response") or {}
    if request_id and previous.get("request_id") == request_id:
        return
    try:
        result = st.session_state["result"]
        offset = int(st.session_state.get("offset_ms", 0))
        draft_token = st.session_state.get("disk_review_token") or review_token(result, offset)
        if not isinstance(payload, dict) or payload.get("token") != draft_token:
            raise ValueError("곡이나 저장된 가사가 바뀌었습니다. 최신 결과를 불러와 다시 기록하세요.")
        apply_change = apply_inline_review if payload.get("kind") == "line_edit" else apply_tap_review
        reviewed = apply_change(result, {**payload, "token": review_token(result, offset)}, offset)
        save_review_revision(reviewed, offset, tap_token=payload["token"])
        st.session_state.pop("tap_error", None)
        st.session_state["player_save_response"] = {"request_id": request_id, "ok": True}
    except (ValueError, KeyError, TypeError, OSError) as exc:
        st.session_state["tap_error"] = str(exc)
        st.session_state["player_save_response"] = {
            "request_id": request_id, "ok": False, "error": str(exc),
        }


@st.fragment
def render_review():
    result = st.session_state["result"]
    rows = result["lines"]
    pending = sum(not row.get("accepted") for row in rows)
    st.subheader(result.get("metadata", {}).get("title") or "가사 싱크 검토")
    tap_error = st.session_state.get("tap_error")
    a, b, c = st.columns(3)
    a.metric("전체 가사", len(rows))
    b.metric("출력 선택", len(rows) - pending)
    c.metric("검토·제외", pending)
    review = result.get("auto_review", {})
    if review.get("enabled"):
        with st.container(border=True, key="auto_review_summary"):
            with st.container(horizontal=True, vertical_alignment="center", key="auto_review_header"):
                st.markdown("**자동 재검토 결과**" + (" · 캐시 사용" if review.get("cache_hit") else ""),
                            width="stretch")
                render_downloads()
            initial, recovered, remaining = st.columns(3)
            initial.markdown(f"최초 미확정 **{review['initial_pending']}줄**")
            recovered.markdown(f"자동 복구 **{review['recovered']}줄**")
            remaining.markdown(f"현재 검토·제외 **{pending}줄**")
    else:
        with st.container(horizontal=True, horizontal_alignment="right"):
            render_downloads()
    show_processing_notices(result)
    # Retain the token issued to this loaded session across development reloads.
    # Disk conflict checks below compare the actual saved snapshots, not token versions.
    draft_token = st.session_state.get("disk_review_token") or review_token(
        result, int(st.session_state.get("offset_ms", 0)))
    record_id = st.session_state.get("run_id", "loaded")
    render_sync_player(
        result, offset_ms=int(st.session_state.get("offset_ms", 0)),
        key=f"player_{record_id}", record_id=record_id,
        saved_token=st.session_state.get("tap_saved_token"),
        draft_token=draft_token,
        save_error=tap_error,
        save_response=st.session_state.get("player_save_response"),
        on_save=lambda payload: save_player_request(payload, record_id),
    )
    if tap_error:
        st.error(tap_error)
    if error := st.session_state.get("radio_sync_error"):
        st.error(error)
    if pending:
        with st.expander(f"검토가 필요한 {pending}개 가사", expanded=True):
            for row in rows:
                if not row.get("accepted"):
                    issues = ", ".join(ISSUES.get(issue, issue) for issue in row.get("issues", []))
                    st.warning(f"{row['line']}. {row['text']} — {issues or '출력 제외'}")


def render_editor():
    result = st.session_state["result"]
    rows = result["lines"]
    st.subheader(result.get("metadata", {}).get("title") or "곡 정보 편집")
    data = pd.DataFrame([{
        "line": row["line"], "text": row["text"], "start": row.get("start"),
        "candidate_start": row.get("candidate_start"), "confidence": row["confidence"],
        "accepted": row.get("accepted", False),
        "status": "검토" if not row.get("accepted") else "수동" if row["status"] == "manual"
        else "자동 재검토" if row["status"] == "auto_reviewed" else "자동",
        "matched_text": row.get("review_evidence", {}).get("recognized_text", row.get("matched_text", "")),
    } for row in rows], columns=["line", "text", "start", "candidate_start", "confidence",
                                "accepted", "status", "matched_text"])
    data = data.astype({"line": int, "confidence": float, "accepted": bool})
    # Ensure empty start columns remain editable numeric columns.
    data["start"] = pd.to_numeric(data["start"], errors="coerce")
    data["candidate_start"] = pd.to_numeric(data["candidate_start"], errors="coerce")
    with st.form("review_form"):
        tags = result.get("metadata", {})
        c1, c2, c3 = st.columns(3)
        title = c1.text_input("곡 제목", tags.get("title", ""))
        artist = c2.text_input("아티스트", tags.get("artist", ""))
        album = c3.text_input("앨범명", tags.get("album", ""))
        editor_key = f"review_editor_{st.session_state.get('run_id', 'loaded')}_{st.session_state.get('review_revision', 0)}"
        # Include the header, borders and horizontal scrollbar as well as every
        # row; height="content" leaves a small vertical scroll area on Windows.
        edited = st.data_editor(data, hide_index=True, key=editor_key, width="stretch",
            height=(len(data) + 1) * 36 + 20, row_height=36,
            disabled=["line", "candidate_start", "confidence", "status", "matched_text"],
            column_config={
                "line": st.column_config.NumberColumn("행"), "text": st.column_config.TextColumn("가사", width="large", required=True),
                "start": st.column_config.NumberColumn("시작(초)", min_value=0.0, step=0.01, format="%.2f"),
                "candidate_start": st.column_config.NumberColumn("참고 후보(초)", format="%.2f"),
                "confidence": st.column_config.ProgressColumn("매칭 점수", min_value=0, max_value=1, format="%.2f"),
                "accepted": st.column_config.CheckboxColumn("LRC에 포함"),
                "status": st.column_config.TextColumn("상태"),
                "matched_text": st.column_config.TextColumn("대응 인식 결과"),
            })
        offset_ms = st.number_input("전체 offset (밀리초, 양수는 늦춤)", value=int(st.session_state.get("offset_ms", 0)), step=10)
        st.caption("가사 셀을 더블 클릭해 내용을 수정한 뒤 저장하세요. 검토 행은 시작 시간을 입력하고 ‘LRC에 포함’을 선택하세요. 점수는 최초 매칭 점수이며 정확도 확률이 아닙니다. 자동 재검토의 근거는 JSON에 별도로 기록됩니다.")
        saved = st.form_submit_button("수정 적용 및 파일 저장")
    if saved:
        try:
            reviewed = apply_review(result, edited.to_dict("records"))
            reviewed["metadata"] = {"title": title, "artist": artist, "album": album}
            prepare_export(reviewed, int(offset_ms))
            save_review_revision(reviewed, int(offset_ms))
            st.session_state["saved_notice"] = True
            st.rerun()
        except (ValueError, OSError) as exc:
            st.error(str(exc))


def render_downloads(key_prefix: str = ""):
    result = st.session_state["result"]
    try:
        lrc, report = prepare_export(result, int(st.session_state.get("offset_ms", 0)))
        with st.container(horizontal=True, horizontal_alignment="right", width="content", gap="small"):
            st.download_button("LRC 다운로드", lrc.encode("utf-8"), "lyrics.lrc", "text/plain; charset=utf-8",
                               key=key_prefix + "download_lrc", on_click="ignore")
            st.download_button("검토 JSON 다운로드", json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8"),
                               "lyrics.json", "application/json", key=key_prefix + "download_json", on_click="ignore")
    except ValueError as exc:
        st.error(str(exc))


def connect_radio():
    request_id = st.query_params.get("radio_session")
    if not request_id or st.session_state.get("radio_request_id") == request_id:
        return
    try:
        context = radio_bridge.request_context(ROOT, request_id)
        record = radio_bridge.import_record(ROOT, context)
        start_new_song()
        st.session_state["radio_context"] = context
        st.session_state["radio_request_id"] = request_id
        if record:
            load_saved_result(ROOT / "output" / f"{record}.json")
    except (ValueError, OSError, KeyError) as exc:
        st.error(f"라디오 연결을 열지 못했습니다: {exc}")
        st.stop()


def render_radio_save():
    context = st.session_state.get("radio_context")
    if not context:
        return
    result = st.session_state["result"]
    pending = sum(not row.get("accepted") and not row.get("reviewed_exclusion") for row in result["lines"])
    name = st.session_state["run_id"]
    registered = radio_bridge.linked(ROOT, name)
    if registered:
        st.caption("라디오에 연결된 곡입니다. 수정한 가사를 저장하면 재생 화면에 자동 반영됩니다.")
    elif pending:
        st.caption(f"미확정 {pending}줄을 검토한 뒤 라디오에 저장하세요.")
    if st.button("라디오에 다시 반영" if registered else "검토 완료 · 라디오에 저장",
                 key="publish_radio", type="secondary" if registered else "primary", disabled=bool(pending)):
        try:
            assert_saved_review_current(ROOT / "output" / f"{name}.json", result,
                                        int(st.session_state.get("offset_ms", 0)))
            radio_bridge.publish(ROOT, name, context, require_complete=True)
            context.update(recordId=name, resultPath=str(ROOT / "output" / f"{name}.json"),
                           audioPath=str(radio_bridge.retained_audio(ROOT, result) or result["audio_path"]))
            atomic_text(ROOT / ".radio" / "requests" / f"{st.session_state['radio_request_id']}.json",
                        json.dumps(context, ensure_ascii=False))
            st.session_state.pop("radio_sync_error", None)
            st.toast("라디오에 저장했습니다. 플레이리스트에 자동 반영됩니다.", icon=":material/check_circle:")
        except (ValueError, OSError, KeyError) as exc:
            st.error(str(exc))


def main():
    st.set_page_config(page_title="싱크노트", page_icon="🎵", layout="wide",
                       initial_sidebar_state="collapsed" if st.query_params.get("radio_session") else "auto")
    st.logo(Path(__file__).resolve().parent / "static" / "syncnote-logo-first.png", size=48)
    tab_background = st.get_option("theme.backgroundColor") or (
        "#171614" if st.context.theme.type == "dark" else "#ffffff")
    st.html("""<style>
      [data-testid="stMainBlockContainer"] { padding-block: 4.5rem; }
      [data-testid="stSidebarHeader"] { margin-top: 8px; margin-bottom: 8px; }
      [data-testid="stToastContainer"] {
        top: auto !important; bottom: 20px; right: 20px; left: auto;
        width: min(440px, calc(100vw - 40px)); padding: 0;
      }
      [data-testid="stToast"] { width: 100%; margin: 0; }
      .st-key-new_song button { justify-content: flex-start; border-radius: 8px; }
      .st-key-new_song button > div { justify-content: flex-start; }
      .st-key-saved_results button { justify-content: flex-start; border: 0; border-radius: 8px; padding: 10px 12px; }
      .st-key-saved_results button > div { justify-content: flex-start; }
      .st-key-saved_results button p { text-align: left; }
      .st-key-saved_results button[kind="primary"] {
        color: inherit; background: rgba(128,128,128,.18);
      }
      .st-key-saved_results button:hover { background: rgba(128,128,128,.12); }
      .st-key-saved_results { gap: 4px; }
      .st-key-workspace_tab [role="tablist"] {
        position: sticky; top: 56px; z-index: 10; background: __TAB_BACKGROUND__;
      }
    </style>""".replace("__TAB_BACKGROUND__", tab_background))
    connect_radio()
    collect_analysis_result()
    populate_song_inputs()
    job = get_analysis_runner(ROOT).current()
    st.session_state["analysis_busy"] = bool(job and job.snapshot().running)
    render_analysis_progress()
    if not st.session_state.get("radio_context"):
        render_saved_results()
    if requested_tab := st.session_state.pop("next_workspace_tab", None):
        st.session_state["workspace_tab"] = requested_tab
    input_tab, review_tab, editor_tab, clip_tab = st.tabs(
        [INPUT_TAB, REVIEW_TAB, EDITOR_TAB, CLIP_TAB], key="workspace_tab", on_change="rerun",
        default=REVIEW_TAB if "result" in st.session_state else INPUT_TAB,
    )
    # Keep the forms mounted to retain input while moving between tabs. The
    # player only mounts on review, so hidden tabs cannot keep playing audio.
    with input_tab:
        render_input()
    with clip_tab:
        if clip_tab.open:
            render_clip()
    if "result" not in st.session_state:
        with review_tab:
            st.info("왼쪽에서 저장한 곡을 선택하거나, 음원 및 가사 입력 탭에서 분석을 시작하세요.")
        with editor_tab:
            st.info("저장한 곡을 선택하면 전체 가사와 곡 정보를 편집할 수 있습니다.")
        return
    notice = st.session_state.pop("saved_notice", None)
    if error := st.session_state.get("radio_sync_error"):
        st.error(error)
    if notice:
        st.toast(notice if isinstance(notice, str) else "수정한 가사를 저장했습니다.",
                 icon=":material/check_circle:", duration=4)
    with review_tab:
        if review_tab.open:
            render_radio_save()
            render_review()
    with editor_tab:
        render_editor()
        render_downloads(key_prefix="editor_")


if __name__ == "__main__":
    main()
