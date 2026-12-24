"""Independent local audio export workspace in Syncnote."""
from __future__ import annotations

import os
import shutil
import sys
from datetime import datetime, time, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import streamlit as st

from config import ROOT
from modules.audio_extract import (
    INPUT_TYPES,
    export_clip,
    format_time,
    parse_time,
    probe_duration,
    validate_range,
)
from modules.common import PipelineError, run_command


def _choose_file() -> str:
    # Isolate Tk from Streamlit's worker threads. Only a native selection supplies a path.
    return run_command([sys.executable, "-m", "modules.clip_ui"], timeout=600).strip()


def _clock(ms: int) -> time:
    return (datetime.min + timedelta(milliseconds=ms)).time()


def _set_fields(start: int, end: int) -> None:
    state = st.session_state
    state.clip_start, state.clip_end = format_time(start), format_time(end)
    state.clip_selection = (start, end)


def _slider_changed() -> None:
    a, b = st.session_state.clip_range
    _set_fields(parse_time(a.isoformat(timespec="milliseconds")),
                parse_time(b.isoformat(timespec="milliseconds")))


def _fields_changed(duration: int) -> None:
    state = st.session_state
    try:
        a, b = parse_time(state.clip_start), parse_time(state.clip_end)
        validate_range(a, b, duration)
    except PipelineError:
        return  # Leave invalid input visible for correction.
    state.clip_selection = (a, b)
    state.clip_range = (_clock(a), _clock(b))


def _reset_range(duration: int) -> None:
    _set_fields(0, duration)
    st.session_state.clip_range = (time(), _clock(duration))


def _clear_source() -> None:
    state = st.session_state
    if folder := state.pop("clip_folder", None):
        folder.cleanup()
    for key in ("clip_source", "clip_result", "clip_selection", "clip_range", "clip_start",
                "clip_end", "clip_upload"):
        state.pop(key, None)


def _select_source() -> None:
    state = st.session_state
    upload = st.file_uploader("오디오 또는 동영상 파일", type=list(INPUT_TYPES),
                              key="clip_upload", max_upload_size=200)
    direct = False
    if os.name == "nt" and st.get_option("server.address") in {"localhost", "127.0.0.1"}:
        direct = st.button("PC에서 직접 열기", icon=":material/folder_open:", key="clip_open")
        st.caption("200MB보다 큰 파일은 PC에서 직접 열어 주세요. 원본을 업로드하지 않고 처리합니다.")
    if not upload and not direct:
        return
    folder = None
    try:
        if direct:
            chosen = _choose_file()
            if not chosen:
                return
            path = Path(chosen)
            title = path.name
        else:
            folder = TemporaryDirectory(prefix="syncnote-clip-")
            title = Path(upload.name).name
            path = Path(folder.name) / ("input" + Path(title).suffix.lower())
            upload.seek(0)
            with path.open("wb") as out:
                shutil.copyfileobj(upload, out)
        duration = probe_duration(path)
        info = path.stat()
    except (OSError, PipelineError) as exc:
        if folder:
            folder.cleanup()
        st.error(str(exc))
        return
    state.clip_source = (path, title, duration, info.st_size, info.st_mtime_ns)
    state.clip_folder = folder
    _reset_range(duration)
    st.rerun()


def _preview(path: Path, start: int, end: int) -> None:
    with TemporaryDirectory(prefix="syncnote-preview-") as folder:
        sections = [("선택한 구간", start, end)] if end - start <= 20000 else [
            ("시작 부분 10초", start, start + 10000), ("끝 부분 10초", end - 10000, end)]
        for column, (label, a, b) in zip(st.columns(len(sections)), sections):
            clip = export_clip(path, Path(folder), "preview", a, b, "mp3")
            column.caption(label)
            column.audio(clip.read_bytes(), format="audio/mpeg")


def render_clip() -> None:
    state = st.session_state
    if not state.get("clip_source"):
        with st.container(border=True):
            st.subheader("음원 추출")
            st.caption("가사 없이 전체 음원이나 원하는 구간을 MP3 또는 WAV로 저장합니다.")
            _select_source()
        return
    path, title, duration, size, modified = state.clip_source
    with st.container(border=True):
        heading, change = st.columns([4, 1], vertical_alignment="center")
        heading.text(title)
        heading.caption("전체 길이  " + format_time(duration))
        change.button("파일 변경", on_click=_clear_source, width="stretch")
        if "clip_start" not in state:
            _set_fields(*state.clip_selection)
        if "clip_range" not in state:
            state.clip_range = tuple(map(_clock, state.clip_selection))
        st.slider("추출 구간", time(), _clock(duration), step=timedelta(milliseconds=1),
                  format="HH:mm:ss", key="clip_range", on_change=_slider_changed)
        left, right, reset = st.columns([2, 2, 1], vertical_alignment="bottom")
        for column, key, label in [(left, "clip_start", "시작 지점"), (right, "clip_end", "끝 지점")]:
            column.text_input(label, key=key, on_change=_fields_changed, args=(duration,),
                              help="시:분:초 또는 분:초 형식으로 입력하세요. 예) 01:20:05.500")
        reset.button("전체 구간", on_click=_reset_range, args=(duration,), width="stretch")
        try:
            start, end = parse_time(state.clip_start), parse_time(state.clip_end)
            validate_range(start, end, duration)
            info = path.stat()
            if (info.st_size, info.st_mtime_ns) != (size, modified):
                raise PipelineError("원본 파일이 변경되었습니다. 다시 선택해 주세요.")
        except PipelineError as exc:
            st.error(str(exc))
            return
        except OSError:
            st.error("원본 파일을 찾지 못했습니다. 다시 선택해 주세요.")
            return
        st.caption(f"선택한 길이  {format_time(end - start)}")
        fmt = st.radio("저장 형식", ("MP3", "WAV"), horizontal=True, key="clip_format").lower()
        preview, save = st.columns(2)
        try:
            if preview.button("구간 미리 듣기", icon=":material/play_arrow:", width="stretch"):
                _preview(path, start, end)
            if save.button("음원 추출", type="primary", icon=":material/content_cut:", width="stretch"):
                with st.spinner("선택한 구간을 저장하고 있습니다."):
                    result = export_clip(path, ROOT / "output" / "clips", Path(title).stem, start, end, fmt)
                    state.clip_result = ((start, end, fmt), result)
            selection, result = state.get("clip_result", (None, None))
            if selection == (start, end, fmt) and result.is_file():
                st.success("음원 추출이 완료되었습니다.")
                st.code(str(result), language=None)
                if result.stat().st_size <= 128 * 1024 * 1024:
                    mime = "audio/mpeg" if fmt == "mp3" else "audio/wav"
                    st.download_button(f"{fmt.upper()} 다운로드", result.read_bytes(), result.name,
                                       mime=mime, on_click="ignore")
        except (OSError, PipelineError) as exc:
            st.error(f"음원 처리 실패\n\n{exc}")


if __name__ == "__main__":
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    print(filedialog.askopenfilename(parent=root, title="오디오 또는 동영상 파일 선택",
                                   filetypes=[("미디어 파일", " ".join("*." + t for t in INPUT_TYPES))]))
    root.destroy()
