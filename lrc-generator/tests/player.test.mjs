import { readFile } from "node:fs/promises";
import test from "node:test";
import assert from "node:assert/strict";

const source = await readFile(new URL("../modules/player_assets/player.js", import.meta.url), "utf8");
const { activeIndex, clockText, TapDraft, tapShortcut, lineEditRequest } = await import(`data:text/javascript;base64,${Buffer.from(source).toString("base64")}`);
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
