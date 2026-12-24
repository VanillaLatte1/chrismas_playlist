// Pure timeline functions are also exercised with Node's built-in test runner.
export function activeIndex(lines, time) {
  let low = 0, high = lines.length;
  while (low < high) {
    const middle = Math.floor((low + high) / 2);
    if (lines[middle].start <= time) low = middle + 1;
    else high = middle;
  }
  return low - 1;
}

export function clockText(seconds) {
  if (!Number.isFinite(seconds)) return "--:--";
  const ticks = Math.max(0, Math.floor(seconds * 100 + 1e-7));
  const minutes = Math.floor(ticks / 6000);
  return `${String(minutes).padStart(2, "0")}:${String(Math.floor(ticks / 100) % 60).padStart(2, "0")}.${String(ticks % 100).padStart(2, "0")}`;
}

export function lineEditRequest(lines, number, text, duration, token) {
  const match = /^(\d+):([0-5]\d)(?:\.(\d{1,2}))?$/.exec(text.trim());
  if (!match) throw new Error("02:36.07처럼 분:초.백분초로 입력하세요.");
  const time = Number(match[1]) * 60 + Number(match[2]) + Number((match[3] || "").padEnd(2, "0")) / 100;
  if (!Number.isFinite(time) || (Number.isFinite(duration) && time > duration)) throw new Error("음원 범위 안의 시간을 입력하세요.");
  const index = lines.findIndex(line => line.line === number);
  if (index < 0) throw new Error("수정할 가사를 찾을 수 없습니다.");
  const before = lines.slice(0, index).filter(line => line.start !== null).at(-1);
  const after = lines.slice(index + 1).find(line => line.start !== null);
  if ((before && time <= before.start) || (after && time >= after.start)) {
    throw new Error(`${before ? clockText(before.start) : "처음"} 이후, ${after ? clockText(after.start) : "곡 끝"} 이전으로 입력하세요.`);
  }
  return { kind: "line_edit", token, line: number, time };
}

// A draft only edits pending rows, addressed by line number (never repeated text).
export class TapDraft {
  constructor(lines, duration) {
    this.lines = lines;
    this.duration = duration;
    this.pending = lines.filter(line => line.start === null && !line.excluded);
    this.entries = new Map();
    this.history = [];
    this.selected = this.pending[0]?.line ?? null;
  }
  target() { return this.pending.find(line => line.line === this.selected); }
  select(number) {
    if (!this.pending.some(line => line.line === number)) throw new Error("미확정 가사만 선택할 수 있습니다.");
    this.selected = number;
  }
  timeline() {
    return this.lines.map(line => ({ ...line, start: this.entries.get(line.line) ?? line.start }))
      .filter(line => line.start !== null);
  }
  record(time) {
    const target = this.target();
    if (!target) throw new Error("기록할 미확정 가사가 없습니다.");
    if (typeof time !== "number" || !Number.isFinite(time) || time < 0 ||
        (Number.isFinite(this.duration) && time > this.duration)) throw new Error("음원 범위 안에서 기록하세요.");
    const rounded = Math.round((time + Number.EPSILON) * 100) / 100;
    const index = this.lines.findIndex(line => line.line === target.line);
    const known = this.lines.map(line => this.entries.get(line.line) ?? line.start);
    const before = known.slice(0, index).filter(value => value !== null).at(-1);
    const after = known.slice(index + 1).find(value => value !== null);
    if ((before !== undefined && rounded <= before) || (after !== undefined && rounded >= after)) {
      throw new Error(`가사 순서에 맞지 않습니다. ${before === undefined ? "처음" : clockText(before)} 이후, ${after === undefined ? "곡 끝" : clockText(after)} 이전에 기록하세요.`);
    }
    if (Number.isFinite(this.duration) && rounded > this.duration) throw new Error("음원 끝을 벗어난 기록입니다.");
    this.history.push({ line: target.line, time: rounded, previous: this.entries.get(target.line) ?? null });
    this.entries.set(target.line, rounded);
    this.selected = this.pending.find(line => line.line > target.line && !this.entries.has(line.line))?.line
      ?? this.pending.find(line => !this.entries.has(line.line))?.line ?? null;
    return target;
  }
  undo() {
    const last = this.history.pop();
    if (!last) return null;
    if (last.previous === null) this.entries.delete(last.line);
    else this.entries.set(last.line, last.previous);
    this.selected = last.line;
    return last;
  }
  skip() {
    const choices = this.pending.filter(line => !this.entries.has(line.line) && line.line !== this.selected);
    this.selected = choices.find(line => line.line > this.selected)?.line ?? choices[0]?.line ?? this.selected;
  }
  batch(token) {
    return { token, entries: this.pending.filter(line => this.entries.has(line.line))
      .map(line => ({ line: line.line, time: this.entries.get(line.line) })) };
  }
  restore(history, selected) {
    if (!Array.isArray(history) || history.length > 10000) throw new Error("임시 기록 형식이 올바르지 않습니다.");
    for (const entry of history) { this.select(entry.line); this.record(entry.time); }
    if (selected !== null && selected !== undefined) this.select(selected);
  }
}

export function tapShortcut(event, enabled) {
  if (!enabled || event.repeat || event.ctrlKey || event.altKey || event.metaKey || event.isComposing) return null;
  const path = event.composedPath?.() ?? [event.target];
  if (path.some(node => /^(INPUT|TEXTAREA|SELECT|BUTTON)$/.test(node?.tagName) || node?.isContentEditable)) return null;
  if (event.code === "Space" || event.key === " ") return "record";
  if (event.key === "Backspace") return "undo";
  if (event.key === "Escape") return "pause";
  return null;
}

// Streamlit calls the renderer again for data updates; cleanup runs on unmount.
// Keep the DOM, audio, listeners and unsaved edits in one controller per root.
const players = new WeakMap();
let requestSequence = 0;

export default function (args) {
  const root = args.parentElement.querySelector(".sync-player");
  let player = players.get(root);
  if (player && player.recordId !== args.data.record_id) {
    player.destroy();
    players.delete(root);
    player = null;
  }
  if (player) player.receive(args.data, args.setTriggerValue);
  else {
    player = createPlayer(args);
    players.set(root, player);
  }
  return () => {
    if (players.get(root) !== player) return;
    player.destroy();
    players.delete(root);
  };
}

function createPlayer({ data, parentElement, setTriggerValue }) {
  const root = parentElement.querySelector(".sync-player");
  const get = (selector) => root.querySelector(selector);
  const audio = get("audio"), list = get(".lyric-list");
  let allLines = data.lines;
  let timed = allLines.filter(line => line.start !== null);
  let draft = new TapDraft(allLines, data.duration);
  let tapPanelVisible = Boolean(draft.pending.length);
  let tapMode = false, sending = false, resumeTime = null;
  let editing = null, restoredEdit = null, savedLine = null;
  let pendingRequest = null, destroyed = false;
  const retiredTokens = new Set();
  const storageKey = `lrc-tap:${data.record_id}`;
  const toggle = get(".toggle"), previous = get(".previous"), next = get(".next");
  const replay = get(".replay"), follow = get(".follow"), error = get(".player-error");
  const controller = new AbortController();
  const listen = (target, event, handler) => target.addEventListener(event, handler, { signal: controller.signal });
  listen(window, "message", event => {
    if (event.source === window.parent && event.data?.type === "radio:pause-editor") audio.pause();
  });
  let animation = 0, lastIndex = -2, lastEnded = false;
  const message = get(".tap-message");
  function tell(text, isError = false) {
    message.textContent = text;
    message.dataset.error = String(isError);
  }
  try {
    const stored = JSON.parse(sessionStorage.getItem(storageKey) || "null");
    if (stored?.token === data.token) {
      draft.restore(stored.history, stored.selected);
      tapMode = Boolean(stored.mode);
      resumeTime = stored.position;
      restoredEdit = stored.edit;
    } else if (stored?.token && stored.token === data.saved_token) {
      resumeTime = stored.position;
      savedLine = stored.edit?.line;
      sessionStorage.removeItem(storageKey);
      tell(savedLine ? `${savedLine}행 수정을 저장했습니다.` : "기록을 저장했습니다. 라디오에서 곡을 다시 선택하면 반영됩니다.");
    } else if (stored?.history?.length) {
      tell("저장된 가사가 바뀌어 이전 임시 기록을 적용하지 않았습니다.", true);
    }
  } catch {
    draft = new TapDraft(allLines, data.duration);
    tell("임시 기록을 불러오지 못했습니다. 저장된 가사는 그대로 유지됩니다.", true);
  }
  if (draft.entries.size) tell(`저장하지 않은 ${draft.entries.size}줄의 기록을 복원했습니다.`);
  function stash() {
    try {
      sessionStorage.setItem(storageKey, JSON.stringify({ token: data.token, history: draft.history,
        selected: draft.selected, position: audio.currentTime, mode: tapMode,
        edit: editing ? { line: editing.line.line, value: editing.input.value } : null }));
    } catch { tell("임시 보관을 사용할 수 없습니다. 이 탭을 닫기 전에 일괄 저장하세요.", true); }
  }
  // State stays local: playing/seeking must never rerun Python or stop the track.
  if (audio.getAttribute("src") !== data.audio) audio.src = data.audio;
  get(".line-count").textContent = `전체 ${allLines.length}줄 · 시간 확정 ${timed.length}줄`;
  list.replaceChildren();
  const buttons = new Map();
  const editButtons = new Map(), items = new Map();
  function syncRows() {
    const numbers = new Set(allLines.map(line => line.line));
    for (const [number, item] of items) {
      if (numbers.has(number)) continue;
      item.remove(); items.delete(number); buttons.delete(number); editButtons.delete(number);
    }
    for (const line of allLines) {
      if (items.has(line.line)) {
        const button = buttons.get(line.line);
        button.disabled = Boolean(line.excluded) && line.start === null;
        button.querySelector(".row-text").textContent = line.text;
        editButtons.get(line.line).setAttribute("aria-label", `${line.line}행 ${line.text} 수정`);
        continue;
      }
      const item = document.createElement("div"), main = document.createElement("div");
      item.className = "lyric-item"; main.className = "lyric-item-main";
      const button = document.createElement("button");
      button.type = "button";
      button.className = "lyric-row";
      button.dataset.line = String(line.line);
      button.disabled = Boolean(line.excluded) && line.start === null;
      button.setAttribute("aria-label", `${line.line}행 ${line.timestamp} ${line.text}`);
      for (const [className, text] of [["row-number", line.line], ["row-time", line.timestamp], ["row-text", line.text]]) {
        const span = document.createElement("span");
        span.className = className;
        span.textContent = String(text); // Lyrics are data, never HTML.
        button.appendChild(span);
      }
      listen(button, "click", () => {
        const currentLine = allLines.find(row => row.line === line.line);
        if (currentLine.start === null && !currentLine.excluded) {
          if (editing || sending) return;
          tapMode = true;
          draft.select(line.line);
          refreshDraft();
          seekTarget();
        } else jump(currentLine.start);
      });
      buttons.set(line.line, button);
      const edit = document.createElement("button");
      edit.type = "button"; edit.className = "line-edit"; edit.textContent = "수정";
      edit.setAttribute("aria-label", `${line.line}행 ${line.text} 수정`);
      edit.setAttribute("aria-expanded", "false");
      listen(edit, "click", () => openInlineEditor(allLines.find(row => row.line === line.line)));
      editButtons.set(line.line, edit); items.set(line.line, item);
      main.append(button, edit); item.appendChild(main); list.appendChild(item);
    }
    // Existing rows stay attached on timestamp-only saves, including their focus.
    allLines.forEach((line, index) => {
      const item = items.get(line.line);
      if (list.children[index] !== item) list.insertBefore(item, list.children[index] ?? null);
    });
  }
  syncRows();

  function submit(request) {
    stash();
    pendingRequest = { ...request, request_id: globalThis.crypto?.randomUUID?.()
      ?? `${Date.now()}-${++requestSequence}` };
    sending = true;
    refreshDraft(true);
    try { setTriggerValue("save", pendingRequest); }
    catch (err) { pendingRequest = null; sending = false; refreshDraft(true); throw err; }
  }

  function openInlineEditor(line, restoredValue) {
    if (sending) return;
    if (draft.entries.size) { tell("미저장 일괄 기록을 먼저 저장한 뒤 수정해 주세요.", true); return; }
    if (editing?.line.line === line.line) { editing.input.focus(); return; }
    if (editing && editing.input.value !== editing.initial) {
      editing.status.textContent = "이 줄을 저장하거나 취소한 뒤 다른 가사를 수정하세요."; return;
    }
    closeInlineEditor(false);
    tapMode = false;
    const form = document.createElement("form"), label = document.createElement("label");
    const input = document.createElement("input"), actions = document.createElement("div");
    const status = document.createElement("p");
    form.className = "inline-editor"; actions.className = "inline-actions"; status.className = "inline-status";
    status.setAttribute("role", "status");
    label.textContent = "시작 시간";
    input.type = "text"; input.inputMode = "decimal"; input.placeholder = "02:36.07";
    input.setAttribute("aria-label", `${line.line}행 시작 시간 (분:초.백분초)`);
    input.value = restoredValue ?? (line.start === null ? "" : line.timestamp);
    label.appendChild(input); form.append(label, actions, status);
    editing = { line, form, input, status, initial: line.start === null ? "" : line.timestamp };
    const current = document.createElement("button"), save = document.createElement("button"), cancel = document.createElement("button");
    current.type = cancel.type = "button"; save.type = "submit";
    current.textContent = "현재 재생 시간"; save.textContent = "저장"; cancel.textContent = "취소"; save.className = "primary";
    actions.append(current, save, cancel);
    editing.controls = [input, current, save, cancel]; editing.save = save;
    listen(current, "click", () => { input.value = clockText(Math.round(audio.currentTime * 100) / 100); status.textContent = ""; stash(); });
    listen(cancel, "click", () => closeInlineEditor());
    listen(input, "input", () => { status.textContent = ""; stash(); });
    listen(input, "keydown", event => { if (event.key === "Escape") { event.preventDefault(); closeInlineEditor(); } });
    listen(form, "submit", event => {
      event.preventDefault(); if (sending) return;
      try {
        const request = lineEditRequest(allLines, line.line, input.value, data.duration, data.token);
        submit(request);
      } catch (err) {
        sending = false; refreshDraft(true);
        for (const control of [input, current, save, cancel]) control.disabled = false;
        save.textContent = "저장"; status.textContent = err.message;
      }
    });
    items.get(line.line).appendChild(form);
    editButtons.get(line.line).setAttribute("aria-expanded", "true");
    refreshDraft();
    if (restoredValue === undefined) input.focus({ preventScroll: true });
    if (data.save_error) status.textContent = data.save_error;
    showInList(form);
    stash();
  }

  function closeInlineEditor(focus = true) {
    if (!editing || sending) return;
    const button = editButtons.get(editing.line.line);
    editing.form.remove(); editing = null;
    button.setAttribute("aria-expanded", "false");
    if (focus) button.focus({ preventScroll: true });
    refreshDraft(); stash();
  }

  function showInList(element) {
    if (!element) return;
    const viewport = list.getBoundingClientRect(), target = element.getBoundingClientRect();
    const top = viewport.top + list.clientTop + 12;
    const bottom = viewport.top + list.clientTop + list.clientHeight - 12;
    // Only move this list. scrollIntoView also moves the page and its sticky player.
    if (target.top < top) list.scrollTop += target.top - top;
    else if (target.bottom > bottom) list.scrollTop += Math.min(target.bottom - bottom, target.top - top);
  }

  function keepVisible(button, force = false) {
    if (!button || !follow.checked || editing || (audio.paused && !force)) return;
    showInList(items.get(Number(button.dataset.line)));
  }

  function update(allowScroll = true) {
    const index = activeIndex(timed, audio.currentTime);
    get(".clock").textContent = `${clockText(audio.currentTime)} / ${clockText(audio.duration)}`;
    toggle.textContent = audio.paused ? "재생" : "일시정지";
    previous.disabled = index < 0;
    next.disabled = index >= timed.length - 1;
    replay.disabled = index < 0;
    get(".tap-record").textContent = audio.paused ? "재생 후 기록 · Space" : "시작점 기록 · Space";
    if (index !== lastIndex || audio.ended !== lastEnded) {
      for (const button of buttons.values()) button.removeAttribute("aria-current");
      const line = timed[index];
      const current = get(".current-text");
      current.dataset.line = line && !audio.ended ? String(line.line) : "";
      get(".line-position").textContent = audio.ended ? "재생 완료" : line ? `${line.line} / ${allLines.length}행 · ${line.timestamp}` : "전주";
      get(".previous-text").textContent = timed[index - 1]?.text || "";
      current.textContent = audio.ended ? "재생이 끝났습니다" : line?.text || (timed.length ? "전주 · 가사를 기다리는 중" : "확정된 시작 시간이 없습니다");
      get(".next-text").textContent = audio.ended ? "" : timed[index + 1] ? `다음 · ${timed[index + 1].text}` : "마지막 가사";
      if (tapMode) {
        const target = draft.target();
        const targetIndex = allLines.findIndex(row => row.line === target?.line);
        current.dataset.line = target ? String(target.line) : "";
        get(".line-position").textContent = target ? `시작점을 기록할 가사 · ${target.line} / ${allLines.length}행` : "미확정 가사 기록 완료";
        get(".previous-text").textContent = allLines[targetIndex - 1]?.text || "";
        current.textContent = target?.text || "기록 일괄 저장을 눌러 반영하세요";
        get(".next-text").textContent = target ? `다음 가사 · ${allLines[targetIndex + 1]?.text || "곡 끝"}` : "";
      }
      if (line && !audio.ended) {
        const button = buttons.get(line.line);
        button.setAttribute("aria-current", "true");
        if (!tapMode && allowScroll) keepVisible(button);
      }
      lastIndex = index;
      lastEnded = audio.ended;
    }
  }

  function tick() {
    update();
    if (!audio.paused && !audio.ended) animation = requestAnimationFrame(tick);
  }

  async function play() {
    error.hidden = true;
    try { await audio.play(); }
    catch { error.hidden = false; error.textContent = "재생을 시작할 수 없습니다. 재생 버튼을 다시 누르세요."; }
  }

  function jump(seconds) {
    if (!Number.isFinite(seconds)) return;
    const duration = Number.isFinite(audio.duration) ? audio.duration : Infinity;
    audio.currentTime = Math.min(duration, Math.max(0, seconds));
    update();
    keepVisible(buttons.get(timed[activeIndex(timed, audio.currentTime)]?.line), true);
    void play();
  }

  function refreshDraft(preserveScroll = false) {
    timed = draft.timeline();
    root.dataset.recording = String(tapMode);
    tapPanelVisible ||= Boolean(draft.pending.length);
    get(".tap-mode").textContent = !draft.pending.length && tapPanelVisible ? "일괄 기록 완료" : tapMode ? "기록 모드 끝내기" : "일괄 기록 시작";
    // Finishing the last pending row must not collapse the panel above the list.
    get(".tap-panel").hidden = !tapPanelVisible;
    get(".tap-mode").disabled = !draft.pending.length || sending || Boolean(editing);
    for (const button of editButtons.values()) button.disabled = sending;
    if (editing) {
      for (const control of editing.controls) control.disabled = sending;
      editing.save.textContent = sending ? "저장 중…" : "저장";
    }
    get(".tap-record").disabled = !tapMode || !draft.target() || sending;
    get(".tap-undo").disabled = !draft.history.length || sending;
    get(".tap-seek").disabled = !tapMode || !draft.target() || sending;
    get(".tap-skip").disabled = !tapMode || !draft.target() || sending;
    get(".tap-save").disabled = !draft.entries.size || sending;
    get(".tap-save").textContent = sending ? "저장 중…" : `기록 ${draft.entries.size}줄 일괄 저장`;
    get(".tap-progress").textContent = !draft.pending.length && tapPanelVisible
      ? "미확정 가사 기록을 모두 저장했습니다."
      : `이번 기록 ${draft.entries.size}줄 · 남은 미확정 ${draft.pending.length - draft.entries.size}줄`;
    get(".line-count").textContent = `전체 ${allLines.length}줄 · 저장된 확정 ${allLines.filter(line => line.start !== null).length}줄 · 미저장 ${draft.entries.size}줄`;
    for (const line of allLines) {
      const button = buttons.get(line.line), time = draft.entries.get(line.line);
      button.dataset.tapTarget = String(tapMode && draft.selected === line.line);
      button.dataset.draft = String(time !== undefined);
      button.querySelector(".row-time").textContent = time === undefined ? line.timestamp : `${clockText(time)} · 기록`;
      button.setAttribute("aria-label", `${line.line}행 ${time === undefined ? line.timestamp : clockText(time) + " 미저장"} ${line.text}`);
    }
    lastIndex = -2;
    update(!preserveScroll);
    if (tapMode && !preserveScroll) keepVisible(buttons.get(draft.selected));
  }
  function seekTarget() {
    const target = draft.target();
    if (!target) return;
    const ownTime = draft.entries.get(target.line);
    const before = draft.timeline().filter(line => line.line < target.line).at(-1);
    // Candidates can point at another refrain. Use a confirmed neighbor instead.
    jump(Math.max(0, (ownTime ?? before?.start ?? 1.5) - 1.5));
    root.focus({ preventScroll: true });
    stash();
  }
  function record() {
    if (!tapMode || !draft.target() || sending) return;
    if (audio.paused || audio.ended) { void play(); root.focus({ preventScroll: true }); return; }
    try {
      const target = draft.record(audio.currentTime);
      tell(`${target.line}행 · ${clockText(draft.entries.get(target.line))} 기록됨`);
      refreshDraft();
      stash();
    } catch (err) { tell(err.message, true); }
    root.focus({ preventScroll: true });
  }
  function undo() {
    if (sending) return;
    const last = draft.undo();
    if (!last) return;
    tapMode = true;
    audio.pause();
    audio.currentTime = Math.max(0, last.time - 2);
    tell(`${last.line}행 입력을 취소했습니다. Space로 재생한 뒤 다시 기록하세요.`);
    refreshDraft();
    stash();
    root.focus({ preventScroll: true });
  }
  listen(get(".tap-mode"), "click", () => {
    tapMode = !tapMode;
    refreshDraft();
    if (tapMode) seekTarget();
    else { audio.pause(); stash(); }
    root.focus({ preventScroll: true });
  });
  listen(get(".tap-record"), "click", record);
  listen(get(".tap-undo"), "click", undo);
  listen(get(".tap-seek"), "click", seekTarget);
  listen(get(".tap-skip"), "click", () => {
    draft.skip(); refreshDraft(); stash();
    tell("선택한 줄은 미확정으로 남깁니다. 목록에서 다시 선택할 수 있습니다.");
    root.focus({ preventScroll: true });
  });
  listen(get(".tap-save"), "click", () => {
    if (!draft.entries.size || sending) return;
    try { submit(draft.batch(data.token)); }
    catch { tell("저장 요청에 실패했습니다. 기록을 보관 중이니 다시 저장하세요.", true); }
  });
  listen(root, "keydown", event => {
    const action = tapShortcut(event, tapMode && !sending);
    if (!action) return;
    event.preventDefault(); event.stopPropagation();
    if (action === "record") record();
    else if (action === "undo") undo();
    else { audio.pause(); stash(); }
  });
  listen(audio, "loadedmetadata", () => {
    if (typeof resumeTime === "number" && Number.isFinite(resumeTime)) {
      audio.currentTime = Math.max(0, Math.min(audio.duration, resumeTime));
      resumeTime = null;
    }
  });
  listen(window, "beforeunload", event => {
    stash();
    if ((draft.entries.size || (editing && editing.input.value !== editing.initial)) && !sending) { event.preventDefault(); event.returnValue = ""; }
  });

  listen(toggle, "click", () => audio.paused ? void play() : audio.pause());
  listen(previous, "click", () => jump(timed[Math.max(0, activeIndex(timed, audio.currentTime) - 1)]?.start));
  listen(next, "click", () => jump(timed[activeIndex(timed, audio.currentTime) + 1]?.start));
  listen(replay, "click", () => jump((timed[activeIndex(timed, audio.currentTime)]?.start ?? 1) - 1));
  listen(get(".speed"), "change", event => { audio.playbackRate = Number(event.target.value); });
  listen(follow, "change", () => keepVisible(buttons.get(timed[activeIndex(timed, audio.currentTime)]?.line), true));
  // Manual navigation takes priority over following playback, including outside
  // this component. Re-enable the checkbox to follow the current lyric again.
  listen(window, "wheel", event => { if (event.deltaY) follow.checked = false; });
  listen(window, "touchmove", () => { follow.checked = false; });
  listen(audio, "play", () => { cancelAnimationFrame(animation); tick(); });
  listen(audio, "pause", () => { cancelAnimationFrame(animation); update(); });
  for (const event of ["loadedmetadata", "timeupdate", "seeking", "seeked", "ended"]) listen(audio, event, update);
  listen(audio, "error", () => { error.hidden = false; error.textContent = "음원을 읽지 못했습니다. 저장 결과를 다시 불러오세요."; });
  refreshDraft();
  if (restoredEdit) {
    const line = allLines.find(line => line.line === restoredEdit.line);
    if (line && typeof restoredEdit.value === "string") openInlineEditor(line, restoredEdit.value);
  }
  if (savedLine) showInList(items.get(savedLine));
  if (!audio.paused) tick();
  function receive(nextData, nextTrigger) {
    setTriggerValue = nextTrigger;
    const response = nextData.save_response;
    const acknowledged = pendingRequest && response?.request_id === pendingRequest.request_id;
    if (pendingRequest && !acknowledged) return;
    if (!acknowledged && retiredTokens.has(nextData.token)) return;
    if (acknowledged && !response.ok) {
      pendingRequest = null; sending = false;
      refreshDraft(true);
      const text = response.error || "저장하지 못했습니다. 입력을 확인하고 다시 저장하세요.";
      if (editing) editing.status.textContent = text;
      else tell(text, true);
      return;
    }
    if (!acknowledged && nextData.token === data.token) return;
    const scrollTop = list.scrollTop;
    const editedLine = acknowledged ? pendingRequest.line : null;
    const savedEdit = editing && editedLine === editing.line.line
      ? nextData.lines.find(line => line.line === editedLine) : null;
    const hadDraft = draft.entries.size || Boolean(editing);
    pendingRequest = null; sending = false;
    if (savedEdit) {
      // Keep the form's height and focus in place, even at the bottom of the list.
      editing.line = savedEdit;
      editing.initial = savedEdit.timestamp;
      editing.input.value = savedEdit.timestamp;
      editing.status.textContent = "저장했습니다.";
    } else if (editing) {
      editButtons.get(editing.line.line)?.setAttribute("aria-expanded", "false");
      editing.form.remove(); editing = null;
    }
    if (nextData.token !== data.token) retiredTokens.add(data.token);
    data = nextData; allLines = data.lines;
    draft = new TapDraft(allLines, data.duration);
    tapMode = tapMode && Boolean(draft.pending.length);
    syncRows();
    refreshDraft(true);
    list.scrollTop = scrollTop;
    if (acknowledged) {
      tell(editedLine ? `${editedLine}행 수정을 저장했습니다.` : "기록을 저장했습니다. 라디오에서 곡을 다시 선택하면 반영됩니다.");
    } else if (hadDraft) {
      tell("저장된 가사가 바뀌어 이전 임시 기록을 적용하지 않았습니다.", true);
    }
    stash();
  }
  function destroy() {
    if (destroyed) return;
    destroyed = true;
    stash();
    cancelAnimationFrame(animation);
    controller.abort();
    audio.pause();
  }
  return { recordId: data.record_id, receive, destroy };
}
