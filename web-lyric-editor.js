(() => {
  'use strict';
  let ui, snapshot = null, rows = [], metadata = [], baseline = [], selected = -1;
  let busy = false, generation = 0, confirmPending = null, previousFocus = null;
  let openDialogs = new Set(), coveredDialogs = new Set();
  const lyrics = () => window.RadioLyrics;
  const dirty = () => rows.some((row, index) => row.input.value !== baseline[index]);
  const node = (tag, className, text) => {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined) element.textContent = text;
    return element;
  };
  function button(id, text, handler, className = '') {
    const element = node('button', className, text);
    element.id = id; element.type = 'button';
    element.addEventListener('click', handler);
    return element;
  }
  function status(message, error = false) {
    ui.status.textContent = message;
    ui.status.classList.toggle('is-error', error);
  }
  function setBusy(value) {
    busy = value;
    ui.dialog.setAttribute('aria-busy', String(value));
    updateControls();
  }
  function updateControls() {
    const empty = !rows.length;
    for (const control of [ui.save, ui.download]) control.disabled = busy || empty;
    for (const control of [ui.earlier, ui.later, ui.stamp]) control.disabled = busy || selected < 0;
    ui.stamp.disabled ||= !ui.audio.getAttribute('src');
    ui.audition.disabled = busy || selected < 0 || !ui.audio.getAttribute('src');
    ui.reset.disabled = busy || !snapshot || (!snapshot.hasOverride && !dirty());
    for (const row of rows) { row.input.disabled = busy; row.select.disabled = busy; }
  }
  function createUI() {
    if (ui) return;
    const dialog = node('dialog', 'web-lyric-editor'); dialog.id = 'webLyricEditor';
    dialog.setAttribute('aria-labelledby', 'webLyricEditorTitle');
    const header = node('header', 'wle-header');
    const headingGroup = node('div');
    const title = node('h2', '', '가사 싱크 편집'); title.id = 'webLyricEditorTitle';
    const song = node('p', 'wle-song'); song.id = 'webLyricEditorSong';
    headingGroup.append(title, song);
    const close = button('webLyricEditorClose', '닫기', requestClose);
    header.append(headingGroup, close);
    const body = node('div', 'wle-body');
    const player = node('section', 'wle-player'); player.setAttribute('aria-label', '가사 시간 미리 듣기');
    const hint = node('p', 'wle-hint', '수정한 싱크는 이 브라우저에만 저장돼요. 공개 원본은 바뀌지 않으며, LRC 파일로 내려받을 수 있어요.');
    const audio = node('audio'); audio.id = 'webLyricEditorAudio'; audio.controls = true; audio.preload = 'metadata';
    audio.setAttribute('aria-label', '편집할 곡 재생');
    const lead = node('p', 'wle-hint');
    const preview = node('p', 'wle-preview', '재생하면 현재 가사를 확인할 수 있어요.');
    preview.setAttribute('aria-label', '현재 재생 위치의 가사');
    const selection = node('p', 'wle-selection', '조절할 가사를 선택하세요.'); selection.id = 'webLyricEditorSelection';
    const toolbar = node('div', 'wle-toolbar'); toolbar.setAttribute('role', 'group'); toolbar.setAttribute('aria-labelledby', selection.id);
    const earlier = button('webLyricEditorEarlier', '−0.1초', () => adjust(-0.1));
    const later = button('webLyricEditorLater', '+0.1초', () => adjust(0.1));
    const stamp = button('webLyricEditorStamp', '현재 재생 시간', () => setTime(ui.audio.currentTime));
    const audition = button('webLyricEditorAudition', '2초 전부터 듣기', auditionSelected);
    toolbar.append(earlier, later, stamp, audition);
    const guide = node('p', 'wle-hint', '가사를 누르면 해당 시간으로 이동해요. 시작 시간은 분:초.소수 두 자리로 입력하세요.');
    const statusElement = node('p', 'wle-status'); statusElement.id = 'webLyricEditorStatus'; statusElement.setAttribute('role', 'status'); statusElement.setAttribute('aria-live', 'polite');
    player.append(hint, audio, lead, preview, selection, toolbar, guide, statusElement);
    const list = node('ol', 'wle-rows'); list.setAttribute('aria-label', '가사별 시작 시간');
    const empty = node('p', 'wle-empty'); empty.hidden = true;
    body.append(player, empty, list);
    const footer = node('footer', 'wle-footer');
    const reset = button('webLyricEditorReset', '원본으로 복원', restore);
    const download = button('webLyricEditorDownload', 'LRC 내려받기', downloadLrc);
    const save = button('webLyricEditorSave', '이 브라우저에 저장', saveDraft, 'wle-primary');
    footer.append(reset, download, save);
    const confirmation = node('section', 'wle-confirm'); confirmation.hidden = true;
    confirmation.setAttribute('role', 'alertdialog'); confirmation.setAttribute('aria-modal', 'true'); confirmation.setAttribute('aria-labelledby', 'webLyricEditorConfirmText');
    const confirmText = node('p'); confirmText.id = 'webLyricEditorConfirmText';
    const confirmActions = node('div', 'wle-confirm-actions');
    const cancel = button('webLyricEditorConfirmCancel', '계속 편집', () => resolveConfirmation(false));
    const discard = button('webLyricEditorConfirmDiscard', '변경 버리기', () => resolveConfirmation(true));
    confirmActions.append(cancel, discard); confirmation.append(confirmText, confirmActions);
    dialog.append(header, body, footer, confirmation); document.body.append(dialog);
    ui = {dialog, header, body, footer, song, close, audio, lead, preview, selection, toolbar, earlier, later, stamp, audition, status: statusElement, list, empty, reset, download, save, confirmation, confirmText, cancel, discard};
    dialog.addEventListener('cancel', event => { event.preventDefault(); if (confirmPending) resolveConfirmation(false); else requestClose(); });
    dialog.addEventListener('close', () => {
      generation++; audio.pause(); setBusy(false);
      audio.removeAttribute('src'); audio.load();
      if (confirmPending) resolveConfirmation(false);
      previousFocus?.focus();
    });
    audio.addEventListener('timeupdate', updatePreview);
    audio.addEventListener('loadedmetadata', () => {
      if (!snapshot) return;
      if (!(Number.isFinite(snapshot.duration) && snapshot.duration > 0) && Number.isFinite(audio.duration) && audio.duration > 0) {
        snapshot.duration = audio.duration;
        validate(false);
      }
    });
    audio.addEventListener('error', () => {
      if (dialog.open && snapshot && audio.getAttribute('src')) status('음원을 재생하지 못했어요. 시간 입력과 LRC 내려받기는 계속 사용할 수 있어요.', true);
    });
    audio.addEventListener('play', () => {
      if (!dialog.open || confirmPending || coveredDialogs.size) { audio.pause(); return; }
      window.RadioPlayer.pause();
    });
    document.addEventListener('visibilitychange', () => { if (document.hidden) audio.pause(); });
    document.addEventListener('focusin', event => { if (dialog.open && !dialog.contains(event.target)) audio.pause(); });
    new MutationObserver(() => {
      const next = new Set(document.querySelectorAll('dialog[open]'));
      for (const other of next) {
        if (other !== dialog && !openDialogs.has(other) && dialog.open) { coveredDialogs.add(other); audio.pause(); }
      }
      for (const other of coveredDialogs) if (!next.has(other)) coveredDialogs.delete(other);
      openDialogs = next;
    }).observe(document.body, {subtree: true, attributes: true, attributeFilter: ['open'], childList: true});
    window.addEventListener('beforeunload', event => {
      if (dialog.open && dirty()) { event.preventDefault(); event.returnValue = ''; }
    });
  }
  function askDiscard(message, action = '변경 버리기') {
    if (confirmPending) return Promise.resolve(false);
    ui.audio.pause();
    const focus = document.activeElement;
    ui.confirmText.textContent = message; ui.discard.textContent = action;
    ui.header.inert = ui.body.inert = ui.footer.inert = true;
    ui.confirmation.hidden = false; ui.cancel.focus();
    return new Promise(resolve => { confirmPending = {resolve, focus}; });
  }
  function resolveConfirmation(accepted) {
    if (!confirmPending) return;
    const pending = confirmPending; confirmPending = null;
    ui.confirmation.hidden = true;
    ui.header.inert = ui.body.inert = ui.footer.inert = false;
    pending.focus?.focus(); pending.resolve(accepted);
  }
  async function requestClose() {
    if (busy && snapshot) { status('진행 중인 작업이 끝난 뒤 닫아 주세요.'); return; }
    if (dirty() && !await askDiscard('저장하지 않은 시간 변경을 버리고 닫을까요?')) return;
    ui.dialog.close();
  }
  function validate(announce = true) {
    const result = []; let firstError = null;
    rows.forEach((row, index) => {
      let error = '';
      try {
        const time = lyrics().parseTime(row.input.value.trim());
        if (!Number.isFinite(time) || time < 0) throw new Error('0초 이상으로 입력하세요.');
        if (Number.isFinite(snapshot?.duration) && snapshot.duration > 0 && time > snapshot.duration) throw new Error('곡 길이보다 늦은 시간이에요.');
        if (index && result[index - 1] && time < result[index - 1].time) throw new Error('앞 가사보다 이른 시간이에요.');
        result[index] = {time, text: row.text};
      } catch (cause) { error = cause.message || '분:초.소수 형식으로 입력하세요.'; }
      row.input.setAttribute('aria-invalid', String(Boolean(error)));
      row.error.textContent = error; row.error.hidden = !error;
      if (error && !firstError) firstError = {row, message: `${index + 1}행: ${error}`};
    });
    if (firstError) {
      if (announce) { status(firstError.message, true); firstError.row.input.focus(); }
      return null;
    }
    try {
      const text = lyrics().serialize(result, metadata, snapshot.duration);
      rows.forEach((row, index) => { row.time = result[index].time; });
      return text;
    } catch (error) { if (announce) status(error.message, true); return null; }
  }
  function editChanged() {
    validate(false); updateControls(); updatePreview();
    status(dirty() ? '저장하지 않은 변경이 있어요.' : '저장한 시간과 같아요.');
  }
  function selectRow(index, seek = false) {
    selected = index;
    rows.forEach((row, current) => { row.element.classList.toggle('is-selected', current === index); row.select.setAttribute('aria-pressed', String(current === index)); });
    ui.selection.textContent = `${index + 1}행 선택 · ${rows[index].text || '연주 구간'}`;
    updateControls();
    if (seek) seekToInput(index, 0, false);
  }
  function setTime(time) {
    if (busy || selected < 0) return;
    if (!Number.isFinite(time) || time < 0 || (snapshot.duration > 0 && time > snapshot.duration)) { status('시작 시간은 0초부터 곡이 끝나는 시간 안에서 입력하세요.', true); return; }
    const previous = rows[selected].input.value;
    rows[selected].input.value = lyrics().formatTime(Math.round(time * 100) / 100);
    if (validate(false) === null) {
      rows[selected].input.value = previous; validate(false);
      status('앞뒤 가사의 시간 순서와 곡 길이를 확인해 주세요. 시간을 직접 입력해 수정할 수 있어요.', true);
      return;
    }
    editChanged();
  }
  function adjust(amount) {
    if (busy || selected < 0) return;
    try { setTime(lyrics().parseTime(rows[selected].input.value.trim()) + amount); }
    catch (error) { status(error.message, true); rows[selected].input.focus(); }
  }
  async function seekToInput(index, before, play) {
    if (busy || !ui.audio.getAttribute('src')) return;
    try {
      const time = lyrics().parseTime(rows[index].input.value.trim());
      if (!Number.isFinite(time) || time < 0 || (snapshot.duration > 0 && time > snapshot.duration)) throw new Error('유효한 시작 시간을 입력한 뒤 들어 주세요.');
      ui.audio.currentTime = Math.max(0, time - before);
      updatePreview();
      if (play) await ui.audio.play();
    } catch (error) { status(error.message || '음원을 재생하지 못했어요.', true); }
  }
  function auditionSelected() { if (selected >= 0) return seekToInput(selected, 2, true); }
  function updatePreview() {
    const time = ui.audio.currentTime || 0;
    let current = -1;
    rows.forEach((row, index) => { if (row.time <= time) current = index; });
    rows.forEach((row, index) => {
      row.element.classList.toggle('is-playing', index === current);
      if (index === current) row.element.setAttribute('aria-current', 'true'); else row.element.removeAttribute('aria-current');
    });
    ui.preview.textContent = current >= 0 ? rows[current].text || '연주 구간' : '첫 가사 전';
  }
  function applySnapshot(value) {
    const parsed = lyrics().parse(value.lrcText, value.duration);
    snapshot = {...value}; metadata = parsed.metadata || []; rows = []; baseline = []; selected = -1;
    ui.list.replaceChildren();
    ui.song.textContent = [value.title || '제목 없는 곡', value.artist].filter(Boolean).join(' · ');
    ui.lead.textContent = `여기서는 LRC 시간 그대로 미리 들어요. 라디오의 별도 가사 리드 설정(${Number(value.lyricLeadSeconds || 0).toFixed(1)}초)은 저장 후에도 유지돼요.`;
    for (const [index, cue] of parsed.rows.entries()) {
      const element = node('li', 'wle-row');
      const select = button(`webLyricEditorRow${index}`, cue.text || '연주 구간', () => selectRow(index, true), 'wle-row-select');
      select.setAttribute('aria-label', `${index + 1}행 선택 및 이동: ${cue.text || '연주 구간'}`);
      if (!cue.text) select.classList.add('is-instrumental');
      const number = node('span', 'wle-row-number', String(index + 1)); number.setAttribute('aria-hidden', 'true');
      const field = node('div', 'wle-time-field');
      const label = node('label', 'wle-time-label', '시작 시간');
      const input = node('input'); input.type = 'text'; input.id = `webLyricEditorTime${index}`; input.value = lyrics().formatTime(cue.time);
      input.autocomplete = 'off'; input.spellcheck = false; input.setAttribute('aria-label', `${index + 1}행 시작 시간 (분:초.소수)`);
      label.htmlFor = input.id;
      const error = node('span', 'wle-field-error'); error.id = `${input.id}Error`; error.hidden = true;
      input.setAttribute('aria-describedby', error.id);
      input.addEventListener('focus', () => selectRow(index)); input.addEventListener('input', editChanged);
      input.addEventListener('change', () => validate(false));
      field.append(label, input, error); element.append(number, select, field); ui.list.append(element);
      rows.push({element, select, input, error, text: cue.text, time: cue.time}); baseline.push(input.value);
    }
    ui.empty.hidden = rows.length > 0;
    ui.empty.textContent = '시간 정보가 있는 가사가 없어요. 기존 LRC 파일이 있는 곡을 선택해 주세요.';
    ui.audio.pause();
    if (value.audio) ui.audio.src = value.audio; else ui.audio.removeAttribute('src');
    ui.audio.load();
    if (rows.length) selectRow(0); else ui.selection.textContent = '조절할 가사가 없어요.';
    updatePreview(); updateControls();
    status(rows.length ? (value.hasOverride ? '이 브라우저에 저장한 싱크를 불러왔어요.' : '가사를 선택해 시작 시간을 조절하세요.') : '시간 정보가 없어 저장과 내려받기를 사용할 수 없어요.');
  }
  async function saveDraft() {
    if (busy || !rows.length) return;
    const text = validate(); if (text === null) return;
    setBusy(true); status('변경한 싱크를 저장하는 중…');
    try {
      await window.RadioPlayer.saveEditedLyrics(snapshot.videoId, text, snapshot.sourceText);
      snapshot.lrcText = text; snapshot.hasOverride = true;
      baseline = rows.map(row => row.input.value);
      status('이 브라우저에 저장했어요. 라디오 재생에도 적용됐어요.');
    } catch (error) { status(error.message || '저장하지 못했어요. 변경 내용은 그대로 남아 있어요.', true); }
    finally { setBusy(false); }
  }
  function downloadLrc() {
    if (busy || !rows.length) return;
    const text = validate(); if (text === null) return;
    const link = node('a'); let url;
    try {
      url = URL.createObjectURL(new Blob([text], {type: 'text/plain;charset=utf-8'}));
      link.href = url; link.download = `${String(snapshot.title || snapshot.videoId).replace(/[<>:"/\\|?*\u0000-\u001f]/g, '_').slice(0, 120) || 'lyrics'}.lrc`;
      document.body.append(link); link.click();
      status('LRC 파일 내려받기를 시작했어요. 브라우저 저장은 저장 버튼을 눌러 주세요.');
    } catch (error) { status(error.message || '파일을 내려받지 못했어요.', true); }
    finally { link.remove(); if (url) setTimeout(() => URL.revokeObjectURL(url), 1000); }
  }
  async function restore() {
    if (busy || !snapshot) return;
    if (!await askDiscard('이 브라우저에 저장한 싱크와 현재 변경을 지우고 원본 가사 시간으로 복원할까요?', '원본으로 복원')) return;
    setBusy(true); status('원본 가사를 복원하는 중…');
    try { applySnapshot(await window.RadioPlayer.resetEditedLyrics(snapshot.videoId)); status('원본 가사 시간으로 복원했어요.'); }
    catch (error) { status(error.message || '복원하지 못했어요. 현재 변경 내용은 그대로 남아 있어요.', true); }
    finally { setBusy(false); }
  }
  async function open(videoId) {
    createUI();
    if (busy || confirmPending) return false;
    if (ui.dialog.open && snapshot?.videoId === videoId) return true;
    if (ui.dialog.open && dirty() && !await askDiscard('저장하지 않은 변경을 버리고 다른 곡을 열까요?')) return false;
    window.RadioPlayer.pause(); ui.audio.pause();
    if (!ui.dialog.open) {
      previousFocus = document.activeElement;
      openDialogs = new Set(document.querySelectorAll('dialog[open]')); coveredDialogs.clear();
      ui.dialog.showModal();
    }
    snapshot = null; rows = []; baseline = []; selected = -1;
    ui.list.replaceChildren(); ui.empty.hidden = true; ui.song.textContent = '곡을 불러오는 중…';
    ui.selection.textContent = '조절할 가사를 선택하세요.'; ui.preview.textContent = ''; ui.lead.textContent = '';
    ui.audio.removeAttribute('src'); ui.audio.load();
    const token = ++generation; setBusy(true); status('가사와 음원을 준비하는 중…');
    try {
      const value = await window.RadioPlayer.lyricsForEditing(videoId);
      if (token !== generation || !ui.dialog.open) return false;
      applySnapshot(value); return true;
    } catch (error) {
      if (token === generation && ui.dialog.open) { ui.song.textContent = '가사를 열지 못했어요.'; status(error.message || '잠시 후 다시 열어 주세요.', true); }
      return false;
    } finally { if (token === generation) setBusy(false); }
  }
  window.RadioLyricEditor = {open};
})();
