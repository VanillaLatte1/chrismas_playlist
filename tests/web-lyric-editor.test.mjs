import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {readFile} from 'node:fs/promises';

const script = await readFile(new URL('../web-lyric-editor.js', import.meta.url), 'utf8');
const lyricScript = await readFile(new URL('../browser-lyrics.js', import.meta.url), 'utf8');
const original = '[ti:테스트]\n[00:10.00]첫 가사\n[00:15.00]\n[00:20.00]둘째 가사';
const flush = () => new Promise(resolve => setImmediate(resolve));
function harness(options = {}) {
  const elements = [], windowListeners = {}, documentListeners = {}, saves = [], downloads = [];
  let observer, pauses = 0, resets = 0;
  const document = {hidden: false, activeElement: null,
    addEventListener: (type, fn) => { documentListeners[type] = fn; },
    querySelectorAll: () => elements.filter(element => element.tagName === 'dialog' && element.open),
  };
  function createElement(tagName) {
    const attributes = {}, classes = new Set(), listeners = {};
    const element = {tagName, children: [], textContent: '', value: '', hidden: false, disabled: false, inert: false, open: false, currentTime: 0, paused: true, duration: 60,
      classList: {add: name => classes.add(name), contains: name => classes.has(name), toggle(name, value) { if (value) classes.add(name); else classes.delete(name); }},
      append(...children) { this.children.push(...children); for (const child of children) child.parent = this; },
      replaceChildren(...children) { this.children = []; this.append(...children); },
      contains(target) { return target === this || this.children.some(child => child.contains(target)); },
      setAttribute(name, value) { attributes[name] = String(value); },
      getAttribute(name) { return name === 'src' ? this.src || null : attributes[name] ?? null; },
      removeAttribute(name) { delete attributes[name]; if (name === 'src') this.src = ''; },
      addEventListener(type, fn) { listeners[type] = fn; },
      emit(type, event = {}) { return listeners[type]?.(event); },
      focus() { document.activeElement = this; this.emit('focus'); },
      showModal() { this.open = true; },
      close() { this.open = false; this.emit('close'); },
      pause() { this.paused = true; },
      play() { this.paused = false; this.emit('play'); return Promise.resolve(); },
      load() { this.currentTime = 0; this.paused = true; },
      click() { if (tagName === 'a') downloads.push({href: this.href, name: this.download}); if (!this.disabled) return this.emit('click'); },
      remove() { if (this.parent) this.parent.children = this.parent.children.filter(child => child !== this); },
    };
    elements.push(element); return element;
  }
  document.createElement = createElement; document.body = createElement('body');
  const makeSnapshot = (videoId = 'song') => ({videoId, title: '<img src=x onerror=alert(1)>', artist: '테스트', audio: './audio/test.wav', duration: 60, lrcText: original, sourceText: original, hasOverride: false, lyricLeadSeconds: 0.5, ...options.snapshot});
  const window = {addEventListener: (type, fn) => { windowListeners[type] = fn; }, RadioPlayer: {
    pause() { pauses++; },
    lyricsForEditing: options.load || (async id => makeSnapshot(id)),
    async saveEditedLyrics(...args) { saves.push(args); if (options.save) await options.save(...args); },
    async resetEditedLyrics(id) { resets++; return options.reset ? options.reset(id) : makeSnapshot(id); },
  }};
  const blobs = [];
  const context = {window, document, TextEncoder, Blob, setTimeout: fn => fn(), localStorage: {getItem: () => null},
    URL: {createObjectURL(blob) { blobs.push(blob); return 'blob:test'; }, revokeObjectURL() {}},
    MutationObserver: class { constructor(fn) { observer = fn; } observe() {} },
  };
  vm.runInNewContext(lyricScript, context); vm.runInNewContext(script, context);
  const element = id => elements.find(item => item.id === `webLyricEditor${id}` && document.body.contains(item));
  return {window, document, element, saves, downloads, blobs, windowListeners, documentListeners, makeSnapshot, observe: () => observer(), pauses: () => pauses, resets: () => resets,
    open: id => window.RadioLyricEditor.open(id || 'song'),
    input(index, value) { const input = element(`Time${index}`); input.focus(); input.value = value; input.emit('input'); return input; },
    click: id => element(id).click(),
  };
}

test('opens lazily, pauses radio, renders user text safely and preserves instrumental rows', async () => {
  const h = harness(); assert.equal(h.element(''), undefined);
  assert.equal(await h.open(), true); assert.equal(h.pauses(), 1);
  assert.equal(h.element('Song').textContent, '<img src=x onerror=alert(1)> · 테스트');
  assert.equal(h.element('Row1').textContent, '연주 구간');
  assert.equal(h.element('Audio').paused, true);
  await h.click('Save');
  assert.match(h.saves[0][1], /\[00:15.00\]\n/);
  assert.equal(h.saves[0][2], original);
});

test('editing preserves selection, updates selected timestamp, and saves current draft', async () => {
  const h = harness(); await h.open(); h.input(1, '00:15.20');
  await h.click('Later'); assert.equal(h.element('Time1').value, '00:15.30');
  assert.equal(h.element('Row1').getAttribute('aria-pressed'), 'true');
  h.element('Audio').currentTime = 16.25; await h.click('Stamp');
  assert.equal(h.element('Time1').value, '00:16.25');
  await h.click('Save'); assert.match(h.saves[0][1], /\[00:16.25\]\n/);
  await h.click('Close'); assert.equal(h.element('').open, false);
});

test('invalid, negative, out of range and out of order time inputs cannot save or download', async () => {
  for (const value of ['wrong', '-00:01.00', '01:01.00', '00:09.00']) {
    const h = harness(); await h.open(); const input = h.input(1, value);
    await h.click('Save'); await h.click('Download');
    assert.equal(h.saves.length, 0); assert.equal(h.downloads.length, 0);
    assert.equal(input.getAttribute('aria-invalid'), 'true'); assert.equal(input.value, value);
  }
});

test('decrement and stamping reject time order violations without clamping or discarding previous input', async () => {
  const h = harness(); await h.open(); h.input(1, '00:10.00');
  await h.click('Earlier'); assert.equal(h.element('Time1').value, '00:10.00');
  h.element('Audio').currentTime = 61; await h.click('Stamp');
  assert.equal(h.element('Time1').value, '00:10.00');
  assert.match(h.element('Status').textContent, /곡이 끝나는/);
});

test('failed save retains draft and dirty guard; retry succeeds', async () => {
  let fail = true;
  const h = harness({save: async () => { if (fail) throw new Error('저장 공간 부족'); }});
  await h.open(); h.input(0, '00:11.00'); await h.click('Save');
  assert.equal(h.element('Time0').value, '00:11.00'); assert.equal(h.element('Status').textContent, '저장 공간 부족');
  const closing = h.click('Close'); assert.equal(h.element('ConfirmCancel').parent.parent.hidden, false);
  await h.click('ConfirmCancel'); await closing; assert.equal(h.element('').open, true);
  fail = false; await h.click('Save'); await h.click('Close'); assert.equal(h.element('').open, false);
});

test('Escape offers discard, Escape on confirmation cancels, and audio pauses on close', async () => {
  const h = harness(); await h.open(); h.input(0, '00:11.00');
  await h.click('Audition'); assert.equal(h.element('Audio').paused, false);
  let prevented = 0; const event = {preventDefault() { prevented++; }};
  h.element('').emit('cancel', event); assert.equal(h.element('').open, true); assert.equal(h.element('Audio').paused, true);
  h.element('').emit('cancel', event); await flush(); assert.equal(h.element('').open, true);
  h.element('').emit('cancel', event); await h.click('ConfirmDiscard'); await flush();
  assert.equal(h.element('').open, false); assert.equal(h.element('Audio').getAttribute('src'), null); assert.equal(prevented, 3);
});

test('switching songs requires explicit discard and duplicate opens are blocked', async () => {
  const h = harness(); await h.open(); h.input(0, '00:11.00');
  const cancelled = h.open('second'); await h.click('ConfirmCancel'); assert.equal(await cancelled, false);
  assert.equal(h.element('Time0').value, '00:11.00');
  const switching = h.open('second'); assert.equal(await h.open('third'), false);
  await h.click('ConfirmDiscard'); assert.equal(await switching, true);
  await h.click('Save'); assert.equal(h.saves[0][0], 'second');
});

test('download exports validated draft including metadata without persisting it', async () => {
  const h = harness(); await h.open(); h.input(0, '00:10.15'); await h.click('Download');
  assert.equal(h.saves.length, 0); assert.equal(h.downloads.length, 1);
  assert.match(await h.blobs[0].text(), /^\[ti:테스트\]\n\[00:10.15\]/);
  assert.doesNotMatch(h.downloads[0].name, /[<>:/\\]/);
});

test('restore confirmation preserves draft on failure and can restore original', async () => {
  let fail = true;
  const h = harness({snapshot: {hasOverride: true}, reset: async id => { if (fail) throw new Error('복원 실패'); return {...h.makeSnapshot(id), hasOverride: false}; }});
  await h.open(); h.input(0, '00:11.00');
  const restoring = h.click('Reset'); await h.click('ConfirmDiscard'); await restoring;
  assert.equal(h.element('Time0').value, '00:11.00'); assert.equal(h.element('Status').textContent, '복원 실패');
  fail = false; const restored = h.click('Reset'); await h.click('ConfirmDiscard'); await restored;
  assert.equal(h.element('Time0').value, '00:10.00'); assert.equal(h.resets(), 2);
});

test('pending load can close and reopen, and old response cannot replace new song', async () => {
  const requests = [];
  const h = harness({load: id => new Promise(resolve => requests.push({id, resolve}))});
  const first = h.open('first'); assert.equal(await h.open('duplicate'), false);
  await h.click('Close'); const second = h.open('second');
  requests[0].resolve(h.makeSnapshot('first')); assert.equal(await first, false);
  assert.equal(h.element('Save').disabled, true);
  requests[1].resolve(h.makeSnapshot('second')); assert.equal(await second, true);
  await h.click('Save'); assert.equal(h.saves[0][0], 'second');
});

test('loading and empty LRC failures remain readable with disabled timing controls', async () => {
  for (const options of [{load: async () => { throw new Error('연결 실패'); }}, {snapshot: {lrcText: ''}}]) {
    const h = harness(options); assert.equal(await h.open(), false);
    assert.equal(h.element('Save').disabled, true); assert.equal(h.element('Download').disabled, true);
    assert.ok(h.element('Status').textContent); await h.click('Close'); assert.equal(h.element('').open, false);
  }
});

test('audition seeks two seconds early, playback highlighting does not change selection, and another dialog pauses audio', async () => {
  const h = harness(); await h.open(); await h.click('Row2');
  assert.equal(h.element('Audio').currentTime, 20); await h.click('Audition'); assert.equal(h.element('Audio').currentTime, 18);
  h.element('Audio').emit('timeupdate'); assert.equal(h.element('Row2').getAttribute('aria-pressed'), 'true');
  assert.equal(h.element('Row1').parent.getAttribute('aria-current'), 'true');
  h.observe(); const other = h.document.createElement('dialog'); other.showModal(); h.observe();
  assert.equal(h.element('Audio').paused, true); await h.element('Audio').play(); assert.equal(h.element('Audio').paused, true);
  other.close(); h.observe(); await h.click('Audition'); assert.equal(h.element('Audio').paused, false);
});

test('save blocks duplicates and closing until persistence completes', async () => {
  let finish;
  const h = harness({save: () => new Promise(resolve => { finish = resolve; })});
  await h.open(); h.input(0, '00:11.00'); const saving = h.click('Save');
  await h.click('Save'); await h.click('Close'); assert.equal(h.saves.length, 1); assert.equal(h.element('').open, true);
  finish(); await saving; await h.click('Close'); assert.equal(h.element('').open, false);
});
