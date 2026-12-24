"""Send native textarea drafts without waiting for blur or Ctrl+Enter."""
from pathlib import Path

import streamlit as st

_watch = st.components.v2.component(
    "lrc_lyrics_input_watch",
    js=Path(__file__).with_name("live_inputs.js").read_text(encoding="utf-8"),
)


def watch_lyrics_input(revision: int):
    field_key = f"lyrics_text_{revision}"
    bridge_key = f"lyrics_live_{revision}"

    def update_draft():
        # Late browser events from a previously selected song must not cross records.
        if st.session_state.get("input_revision", 0) != revision:
            return
        value = st.session_state.get(bridge_key, {}).get("text")
        if isinstance(value, str):
            st.session_state[field_key] = value

    st.html(f"<style>.st-key-{bridge_key} {{ display: none; }}</style>")
    _watch(data={"field": field_key, "value": st.session_state.get(field_key, "")},
           key=bridge_key, height=1, on_text_change=update_draft)
