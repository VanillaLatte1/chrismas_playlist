import { readFile } from "node:fs/promises";
import test from "node:test";
import assert from "node:assert/strict";

const source = await readFile(new URL("../modules/player_assets/player.js", import.meta.url), "utf8");
const { default: renderPlayer, activeIndex, clockText, TapDraft, tapShortcut, lineEditRequest } = await import(`data:text/javascript;base64,${Buffer.from(source).toString("base64")}`);
const lines = [
  { line: 1, start: 8.86, text: "첫 가사" },
  { line: 5, start: 25.91, text: "영광을 높이계신 주께" },
  { line: 13, start: 76.47, text: "영광을 높이계신 주께" },
  { line: 24, start: 156.45, text: "경배드리자" },
];

test("intro and exact lyric boundaries", () => {
  assert.equal(activeIndex(lines, 0), -1);
  assert.equal(activeIndex(lines, 8.859), -1);
  assert.equal(activeIndex(lines, 8.86), 0);
  assert.equal(activeIndex(lines, 25.909), 0);
  assert.equal(activeIndex(lines, 25.91), 1);
});

test("repeated lyrics and backward seeks use time, never text matching", () => {
  for (const [time, expected] of [[76.47, 2], [26, 1], [157, 3], [9, 0], [0, -1]]) {
    assert.equal(activeIndex(lines, time), expected);
  }
});

test("empty timeline and final line", () => {
  assert.equal(activeIndex([], 30), -1);
  assert.equal(activeIndex(lines, 175.80), 3);
});

test("inline edits address the exact row and accept LRC timestamps without changing other rows",()=>{
  const before=structuredClone(lines);
  assert.deepEqual(lineEditRequest(lines,24,'02:37.25',180,'revision'),
    {kind:'line_edit',token:'revision',line:24,time:157.25});
  assert.equal(lineEditRequest(lines,13,'01:18.5',180,'revision').time,78.5);
  assert.deepEqual(lines,before);
});

test("inline edits reject malformed timestamps, missing rows and reversed neighbors",()=>{
  for(const text of ['', '156.07', '-02:36.07','02:60.00','02:36.999','99:00.00','00:01.00']){
    assert.throws(()=>lineEditRequest(lines,24,text,180,'revision'));
  }
  assert.throws(()=>lineEditRequest(lines,5,'01:16.47',180,'revision'));
  assert.throws(()=>lineEditRequest(lines,99,'02:37.25',180,'revision'));
  assert.equal(lineEditRequest(lines,1,'00:00.00',180,'revision').time,0);
});

test("playback clock handles minutes, centiseconds, missing duration", () => {
  assert.equal(clockText(59.999), "00:59.99");
  assert.equal(clockText(60.01), "01:00.01");
  assert.equal(clockText(156.45), "02:36.45");
  assert.equal(clockText(NaN), "--:--");
});

const tapLines = [
  { line: 1, start: 10, text: "확정 가사" },
  { line: 2, start: null, text: "반복" },
  { line: 3, start: null, text: "반복" },
  { line: 4, start: 30, text: "다음 확정" },
  { line: 5, start: null, excluded: true, text: "검토 후 제외" },
  { line: 6, start: null, text: "마지막" },
];

test("one playback pass records pending rows by identity and preserves confirmed/excluded rows", () => {
  const original = structuredClone(tapLines), draft = new TapDraft(tapLines, 50);
  for (const time of [15.235, 20, 40]) draft.record(time);
  assert.equal(draft.target(), undefined);
  assert.deepEqual(draft.batch("song"), { token: "song", entries: [
    { line: 2, time: 15.24 }, { line: 3, time: 20 }, { line: 6, time: 40 },
  ] });
  assert.deepEqual(tapLines, original);
  assert.throws(() => draft.select(1));
  assert.throws(() => draft.select(5));
});

test("undo and editing one recorded row keep other taps and restore the previous value", () => {
  const draft = new TapDraft(tapLines, 50);
  draft.record(15); draft.record(20);
  draft.select(2); draft.record(16);
  assert.equal(draft.undo().time, 16);
  assert.equal(draft.entries.get(2), 15);
  assert.equal(draft.entries.get(3), 20);
  assert.equal(draft.target().line, 2);
  draft.undo();
  assert.equal(draft.entries.has(3), false);
});

test("out-of-order, rounded duplicate and invalid taps leave drafts unchanged", () => {
  const draft = new TapDraft(tapLines, 50);
  for (const invalid of [NaN, Infinity, -1, true, "15", 10, 30, 100]) {
    assert.throws(() => draft.record(invalid));
    assert.equal(draft.history.length, 0);
  }
  draft.record(15);
  assert.throws(() => draft.record(15.004));
  assert.equal(draft.entries.size, 1);
});

test("skips remain pending and a restored draft retains undo history", () => {
  const draft = new TapDraft(tapLines, 50);
  draft.skip(); draft.record(20); draft.record(40);
  assert.equal(draft.target().line, 2);
  const restored = new TapDraft(tapLines, 50);
  restored.restore(JSON.parse(JSON.stringify(draft.history)), draft.selected);
  assert.deepEqual(restored.batch("a"), draft.batch("a"));
  assert.equal(restored.undo().line, 6);
  assert.equal(restored.entries.size, 1);
});

test("recording shortcuts ignore repeats, editable controls, native buttons and other modes", () => {
  const event = { key: " ", code: "Space", target: { tagName: "SECTION" } };
  assert.equal(tapShortcut(event, true), "record");
  assert.equal(tapShortcut({ ...event, key: "Backspace", code: "Backspace" }, true), "undo");
  assert.equal(tapShortcut({ ...event, key: "Escape", code: "Escape" }, true), "pause");
  assert.equal(tapShortcut(event, false), null);
  for (const patch of [{ repeat: true }, { ctrlKey: true }, { isComposing: true },
    ...["INPUT", "TEXTAREA", "SELECT", "BUTTON"].map(tagName => ({ target: { tagName } })),
    { target: { isContentEditable: true } }]) {
    assert.equal(tapShortcut({ ...event, ...patch }, true), null);
  }
});

// A small DOM/audio boundary double executes the actual renderer and event handlers.
// It deliberately tracks source writes, pause calls and focus/scroll side effects.
class Element {
  constructor(tagName = "div") {
    this.tagName = tagName.toUpperCase(); this.children = []; this.parentNode = null;
    this.className = ""; this.dataset = {}; this.attributes = new Map(); this.listeners = [];
    this.scrollTop = 0; this.clientTop = 0; this.clientHeight = 300;
    this.currentTime = 0; this.duration = 180; this.playbackRate = 1;
    this.paused = true; this.ended = false; this.pauseCalls = 0; this.sourceWrites = 0;
  }
  append(...nodes) { for (const node of nodes) this.appendChild(node); }
  appendChild(node) { node.remove(); node.parentNode = this; this.children.push(node); return node; }
  insertBefore(node, before) {
    node.remove(); node.parentNode = this;
    const index = this.children.indexOf(before);
    this.children.splice(index < 0 ? this.children.length : index, 0, node);
  }
  remove() {
    if (this.parentNode) this.parentNode.children.splice(this.parentNode.children.indexOf(this), 1);
    this.parentNode = null;
  }
  replaceChildren(...nodes) { for (const child of [...this.children]) child.remove(); this.append(...nodes); }
  querySelector(selector) {
    for (const child of this.children) {
      if (selector.startsWith(".") ? child.className.split(" ").includes(selector.slice(1)) : child.tagName === selector.toUpperCase()) return child;
      const found = child.querySelector(selector); if (found) return found;
    }
    return null;
  }
  setAttribute(name, value) { this.attributes.set(name, String(value)); }
  getAttribute(name) { return this.attributes.get(name) ?? null; }
  removeAttribute(name) { this.attributes.delete(name); }
  addEventListener(type, callback, options = {}) { this.listeners.push({ type, callback, signal: options.signal }); }
  dispatch(type, detail = {}) {
    const event = { target: this, preventDefault() {}, stopPropagation() {}, ...detail };
    for (const listener of this.listeners) if (listener.type === type && !listener.signal?.aborted) listener.callback(event);
  }
  getBoundingClientRect() { return { top: 0, bottom: 40 }; }
  focus(options) { this.focusOptions = options; globalThis.document.activeElement = this; }
  set src(value) { this.sourceWrites++; this.setAttribute("src", value); this.currentTime = 0; this.paused = true; }
  pause() { this.pauseCalls++; this.paused = true; this.dispatch("pause"); }
  async play() { this.paused = false; this.dispatch("play"); }
}

function playerFixture(t, initialLines = lines) {
  const parent = new Element(), root = new Element("section"); root.className = "sync-player"; parent.append(root);
  const audio = new Element("audio"); root.append(audio);
  for (const selector of new Set([...source.matchAll(/get\("\.([\w-]+)"\)/g)].map(match => match[1]))) {
    const node = new Element(selector === "follow" ? "input" : "div"); node.className = selector; root.append(node);
  }
  root.querySelector(".follow").checked = true;
  const storage = new Map(), frames = new Map(), window = new Element(); window.parent = {};
  const globals = {
    window, document: { createElement: tag => new Element(tag), activeElement: null },
    sessionStorage: { getItem: key => storage.get(key), setItem: (key, value) => storage.set(key, value), removeItem: key => storage.delete(key) },
    requestAnimationFrame: callback => { const id = frames.size + 1; frames.set(id, callback); return id; },
    cancelAnimationFrame: id => frames.delete(id),
  };
  const original = Object.fromEntries(Object.keys(globals).map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]));
  Object.assign(globalThis, globals);
  let cleanup;
  t.after(() => {
    cleanup?.();
    for (const key of Object.keys(globals)) {
      if (original[key]) Object.defineProperty(globalThis, key, original[key]); else delete globalThis[key];
    }
  });
  const requests = [];
  const data = { record_id: "song", token: "v1", audio: "/song.mp3", duration: 180,
    lines: initialLines.map(line => ({ ...line, timestamp: line.start === null ? "미확정" : clockText(line.start) })) };
  const send = (name, request) => requests.push({ name, ...request });
  const render = (next = data, callback = send) => { cleanup = renderPlayer({ data: next, parentElement: parent, setTriggerValue: callback }); return cleanup; };
  render();
  const get = selector => root.querySelector(selector);
  return { parent, root, audio, storage, window, frames, requests, data, render, get,
    row: number => get(".lyric-list").children.find(item => item.querySelector(".lyric-row").dataset.line === String(number)) };
}

test("inline save and acknowledgement keep audio, rows, playback and scroll in place", t => {
  const f = playerFixture(t), row = f.row(24), audio = f.audio;
  assert.equal(f.get(".tap-panel").hidden, true);
  row.querySelector(".line-edit").dispatch("click");
  const form = row.querySelector("form"), input = form.querySelector("input");
  input.value = "02:37.25"; input.dispatch("input");
  audio.currentTime = 159; audio.playbackRate = 1.25; audio.play();
  let listPosition = 975.33;
  // Real scrollTop clamps to the shorter scroll height when the editor closes.
  Object.defineProperty(f.get(".lyric-list"), "scrollTop", {
    get: () => Math.min(listPosition, row.querySelector("form") ? 1000 : 872),
    set: value => { listPosition = Math.min(value, row.querySelector("form") ? 1000 : 872); },
  });
  f.get(".follow").checked = false;
  form.dispatch("submit"); form.dispatch("submit");
  assert.equal(f.requests.length, 1); assert.ok(f.requests[0].request_id);
  assert.equal(input.disabled, true); assert.equal(audio.paused, false); assert.equal(audio.pauseCalls, 0);
  f.render({ ...f.data }); // an unrelated same-revision renderer call
  assert.equal(row.querySelector("form"), form); assert.equal(audio.currentTime, 159);
  const updated = { ...f.data, token: "v2", saved_token: "v1", save_response: { request_id: f.requests[0].request_id, ok: true },
    lines: f.data.lines.map(line => line.line === 24 ? { ...line, start: 157.25, timestamp: "02:37.25" } : line) };
  f.render(updated);
  assert.equal(f.get("audio"), audio); assert.equal(f.row(24), row); assert.equal(row.querySelector("form"), form);
  assert.equal(input.disabled, false); assert.equal(input.value, "02:37.25");
  assert.equal(form.querySelector(".inline-status").textContent, "저장했습니다.");
  assert.equal(row.querySelector(".line-edit").getAttribute("aria-expanded"), "true");
  assert.equal(row.querySelector(".row-time").textContent, "02:37.25");
  assert.equal(audio.currentTime, 159); assert.equal(audio.playbackRate, 1.25); assert.equal(audio.paused, false);
  assert.equal(audio.sourceWrites, 1); assert.equal(audio.pauseCalls, 0);
  assert.equal(f.get(".lyric-list").scrollTop, 975.33); assert.equal(f.get(".follow").checked, false);
  assert.equal(f.get(".current-text").dataset.line, "24");
  f.render(updated); f.render(f.data); // duplicate acknowledgement and stale revision
  assert.equal(row.querySelector(".row-time").textContent, "02:37.25"); assert.equal(f.requests.length, 1);
  row.querySelector(".lyric-row").dispatch("click"); assert.equal(audio.currentTime, 157.25);
  input.value = "02:38.00"; input.dispatch("input"); form.dispatch("submit");
  assert.equal(f.requests.length, 2); assert.equal(f.requests[1].token, "v2");
  assert.equal(f.requests[1].time, 158); assert.notEqual(f.requests[1].request_id, f.requests[0].request_id);
  f.render({ ...updated, token: "v3", save_response: { request_id: f.requests[1].request_id, ok: true },
    lines: updated.lines.map(line => line.line === 24 ? { ...line, start: 158, timestamp: "02:38.00" } : line) });
  assert.equal(row.querySelector("form"), form); assert.equal(input.value, "02:38.00");
  assert.equal(f.get(".lyric-list").scrollTop, 975.33); assert.equal(audio.pauseCalls, 0);
  f.row(13).querySelector(".line-edit").dispatch("click"); // saved value becomes the new pristine initial value
  assert.equal(row.querySelector("form"), null); assert.ok(f.row(13).querySelector("form"));
});

test("failed inline saves retain input, reject stale responses and retry with a fresh request id", t => {
  const f = playerFixture(t), row = f.row(24);
  row.querySelector(".line-edit").dispatch("click");
  const form = row.querySelector("form"), input = form.querySelector("input"); input.value = "02:37.25";
  f.audio.currentTime = 160; f.get(".lyric-list").scrollTop = 400;
  form.dispatch("submit");
  const first = f.requests[0];
  f.render({ ...f.data, token: "unrelated", save_response: { request_id: "another-request", ok: true } });
  assert.equal(input.disabled, true); assert.equal(row.querySelector("form"), form);
  const failed = { ...f.data, save_response: { request_id: first.request_id, ok: false, error: "쓰기 실패" } };
  f.render(failed);
  assert.equal(input.value, "02:37.25"); assert.equal(input.disabled, false);
  assert.equal(form.querySelector(".inline-status").textContent, "쓰기 실패");
  assert.equal(f.get(".lyric-list").scrollTop, 400); assert.equal(f.audio.paused, true); assert.equal(f.audio.pauseCalls, 0);
  const retried = [];
  f.render(failed, (name, request) => retried.push(request)); form.dispatch("submit");
  assert.equal(retried.length, 1); assert.notEqual(retried[0].request_id, first.request_id); assert.equal(retried[0].token, "v1");
  f.render(failed); assert.equal(input.disabled, true); // stale failure cannot finish the retry
  f.render({ ...f.data, token: "v2", save_response: { request_id: retried[0].request_id, ok: true },
    lines: f.data.lines.map(line => line.line === 24 ? { ...line, start: 157.25, timestamp: "02:37.25" } : line) });
  assert.equal(row.querySelector("form"), form); assert.equal(input.disabled, false); assert.equal(f.audio.currentTime, 160);
});

test("batch acknowledgement preserves playback and manual scroll, failure preserves taps", t => {
  const f = playerFixture(t, tapLines);
  f.get(".tap-mode").dispatch("click"); f.audio.currentTime = 15;
  f.get(".tap-record").dispatch("click"); f.audio.currentTime = 20;
  f.get(".tap-record").dispatch("click");
  f.get(".follow").checked = true; f.get(".lyric-list").scrollTop = 550;
  f.get(".tap-save").dispatch("click"); f.get(".tap-save").dispatch("click");
  assert.equal(f.requests.length, 1); assert.equal(f.audio.paused, false);
  const failure = { ...f.data, save_response: { request_id: f.requests[0].request_id, ok: false, error: "다시 시도" } };
  f.render(failure); assert.equal(f.get(".tap-save").disabled, false);
  assert.equal(f.row(2).querySelector(".row-time").textContent, "00:15.00 · 기록");
  f.get(".tap-save").dispatch("click");
  assert.deepEqual(f.requests[1].entries, [{ line: 2, time: 15 }, { line: 3, time: 20 }]);
  f.render({ ...f.data, token: "v2", save_response: { request_id: f.requests[1].request_id, ok: true },
    lines: f.data.lines.map(line => [2, 3].includes(line.line) ? { ...line, start: line.line === 2 ? 15 : 20, timestamp: clockText(line.line === 2 ? 15 : 20) } : line) });
  assert.equal(f.audio.currentTime, 20); assert.equal(f.audio.paused, false); assert.equal(f.audio.pauseCalls, 0);
  assert.equal(f.get(".lyric-list").scrollTop, 550); assert.equal(f.get(".follow").checked, true);
  assert.equal(f.row(2).querySelector(".lyric-row").dataset.draft, "false");
  assert.equal(f.get(".tap-save").disabled, true);
});

test("new revision discards incompatible draft and unmount cleans playback listeners exactly once", t => {
  const f = playerFixture(t, tapLines);
  f.get(".tap-mode").dispatch("click"); f.audio.currentTime = 15; f.get(".tap-record").dispatch("click");
  const cleanup = f.render({ ...f.data, token: "external-revision" });
  assert.equal(f.row(2).querySelector(".lyric-row").dataset.draft, "false");
  assert.match(f.get(".tap-message").textContent, /이전 임시 기록을 적용하지/);
  cleanup(); cleanup(); assert.equal(f.audio.pauseCalls, 1); assert.equal(f.frames.size, 0);
  assert.equal(f.window.listeners.filter(listener => !listener.signal.aborted).length, 0);
  f.get(".toggle").dispatch("click"); assert.equal(f.audio.paused, true);
});

test("song replacement pauses the old controller without leaving duplicate handlers", t => {
  const f = playerFixture(t), oldCleanup = f.render(); f.audio.play();
  f.render({ ...f.data, record_id: "other-song", audio: "/other.mp3", token: "other-v1" });
  assert.equal(f.audio.pauseCalls, 1); assert.equal(f.audio.sourceWrites, 2);
  oldCleanup(); assert.equal(f.audio.pauseCalls, 1);
  f.get(".toggle").dispatch("click"); assert.equal(f.audio.paused, false);
  assert.equal(f.audio.listeners.filter(listener => listener.type === "play" && !listener.signal.aborted).length, 1);
});

test("a transport exception restores save controls without touching playback or the edit", t => {
  const f = playerFixture(t), row = f.row(24);
  f.render(f.data, () => { throw new Error("연결 실패"); });
  row.querySelector(".line-edit").dispatch("click");
  const form = row.querySelector("form"), input = form.querySelector("input"); input.value = "02:37.25";
  f.audio.currentTime = 160; f.audio.play(); form.dispatch("submit");
  assert.equal(input.disabled, false); assert.equal(input.value, "02:37.25");
  assert.equal(form.querySelector(".inline-status").textContent, "연결 실패");
  assert.equal(f.audio.pauseCalls, 0); assert.equal(f.audio.paused, false); assert.equal(f.audio.currentTime, 160);
  f.render(); form.dispatch("submit"); assert.equal(f.requests.length, 1);
});

test("saving the final pending batch retains its panel and shows disabled completed controls", t => {
  const f = playerFixture(t, tapLines.slice(0, 2)), panel = f.get(".tap-panel");
  assert.equal(panel.hidden, false);
  f.get(".tap-mode").dispatch("click"); f.audio.currentTime = 15; f.get(".tap-record").dispatch("click");
  f.get(".lyric-list").scrollTop = 250; f.get(".tap-save").dispatch("click");
  f.render({ ...f.data, token: "complete", save_response: { request_id: f.requests[0].request_id, ok: true },
    lines: f.data.lines.map(line => line.line === 2 ? { ...line, start: 15, timestamp: "00:15.00" } : line) });
  assert.equal(f.get(".tap-panel"), panel); assert.equal(panel.hidden, false);
  assert.equal(f.get(".tap-progress").textContent, "미확정 가사 기록을 모두 저장했습니다.");
  assert.equal(f.get(".tap-mode").textContent, "일괄 기록 완료");
  for (const name of ["mode", "record", "undo", "seek", "skip", "save"]) assert.equal(f.get(`.tap-${name}`).disabled, true);
  assert.equal(f.get(".lyric-list").scrollTop, 250); assert.equal(f.audio.paused, false); assert.equal(f.audio.pauseCalls, 0);
});
