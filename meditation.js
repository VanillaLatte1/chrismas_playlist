// Only the operator controls playback. The audience receives presentation state.
window.createMeditation = function createMeditation(song, settings = {}) {
  const { meditationTrackIds: targets = [], meditationAudio } = settings;
  if (!targets.length && !meditationAudio) return null;
  const byId = id => document.getElementById(id);
  const panel = byId('remotePanel'), toggle = byId('remoteToggle'), grip = byId('remoteGrip');
  const fold = byId('remoteFold'), body = byId('remoteBody'), auto = byId('meditationAuto');
  let drag = null;
  function position(x, y) {
    panel.style.left = Math.max(12, Math.min(x, innerWidth - panel.offsetWidth - 12)) + 'px';
    panel.style.top = Math.max(12, Math.min(y, innerHeight - panel.offsetHeight - 12)) + 'px';
    panel.style.right = panel.style.bottom = 'auto';
  }
  function fit() {
    if (!panel.hidden && panel.style.left) position(panel.offsetLeft, panel.offsetTop);
  }
  function collapse(value) {
    body.hidden = value;
    fold.setAttribute('aria-expanded', String(!value));
    fold.setAttribute('aria-label', value ? '리모컨 펼치기' : '리모컨 접기');
    fit();
  }
  function show(open) {
    panel.hidden = !open;
    toggle.setAttribute('aria-expanded', String(open));
    if (open) collapse(false);
    else toggle.focus({preventScroll:true});
  }
  toggle.hidden = false;
  toggle.addEventListener('click', () => show(panel.hidden));
  byId('remoteClose').addEventListener('click', () => show(false));
  fold.addEventListener('click', () => collapse(!body.hidden));
  grip.addEventListener('pointerdown', event => {
    if (!event.isPrimary || event.button !== 0) return;
    grip.setPointerCapture(event.pointerId);
    drag = {id:event.pointerId, x:event.clientX - panel.offsetLeft, y:event.clientY - panel.offsetTop};
  });
  grip.addEventListener('pointermove', event => {
    if (drag?.id === event.pointerId) position(event.clientX - drag.x, event.clientY - drag.y);
  });
  grip.addEventListener('lostpointercapture', () => { drag = null });
  window.addEventListener('resize', fit);
  new ResizeObserver(fit).observe(panel);
  const button = byId('meditationButton'), file = byId('meditationFile');
  const choose = byId('meditationChoose');
  const volume = byId('meditationVolume'), level = byId('meditationLevel');
  const name = byId('meditationFileName'), message = byId('meditationMessage');
  const stage = byId('lyricStage'), seek = byId('seek');
  const key = window.radioStorageKey('meditation');
  const fadeSeconds = 5;
  let autoTarget = false, loading = true, failed = false;
  let music = null, session = null, gain = 0;
  byId('meditationSettings').hidden = Boolean(meditationAudio);
  auto.closest('label').hidden = !targets.length;
  try { auto.checked = localStorage.getItem(key + ':auto') !== 'off' } catch {}
  auto.addEventListener('change', () => {
    try { localStorage.setItem(key + ':auto', auto.checked ? 'on' : 'off') } catch {}
    checkTime();
  });

  function render() {
    button.disabled = loading || !!session?.starting || !!session?.ending;
    byId('meditationAction').textContent = session ? '묵상음악 종료' : music ? '묵상음악 전환'
      : loading ? '음원 준비 중' : meditationAudio ? '음원 다시 불러오기' : '묵상 음원 선택';
    button.dataset.active = String(!!session);
    choose.textContent = music ? '묵상 음원 변경' : '묵상 음원 등록';
    choose.disabled = file.disabled = loading || !!session;
    seek.disabled = !!session;
  }

  function report(text = '') {
    message.textContent = text;
    message.hidden = !text;
  }

  function setGain(value) {
    gain = value;
    level.textContent = volume.value + '%';
    if (music) music.volume = value * volume.valueAsNumber / 100;
  }
  try {
    const saved = localStorage.getItem(key);
    if (saved !== null && Number(saved) >= 0 && Number(saved) <= 100) volume.value = saved;
  } catch {}
  setGain(0);
  volume.addEventListener('input', () => {
    setGain(gain);
    try { localStorage.setItem(key, volume.value) }
    catch { name.textContent = '음량을 저장하지 못했습니다. 현재 창에서만 적용됩니다.' }
  });

  function storedFile(value) {
    return new Promise((resolve, reject) => {
      const open = indexedDB.open('radio-meditation', 1);
      open.onupgradeneeded = () => open.result.createObjectStore('files');
      open.onerror = open.onblocked = () => reject(new Error('storage unavailable'));
      open.onsuccess = () => {
        const db = open.result;
        const tx = db.transaction('files', value ? 'readwrite' : 'readonly');
        const store = tx.objectStore('files');
        const request = value ? store.put(value, key) : store.get(key);
        tx.oncomplete = () => resolve(request.result);
        tx.onabort = () => reject(tx.error);
        db.close();
      };
    });
  }

  async function load(selected) {
    loading = true;
    render();
    try {
      // Packaged music takes precedence over any earlier browser-only selection.
      const source = meditationAudio || selected || await storedFile();
      if (!source) { name.textContent = ''; return }
      // Validate replacements separately so an invalid file cannot displace a working one.
      const candidate = new Audio();
      candidate.loop = true;
      candidate.volume = 0;
      candidate.preload = 'auto';
      const url = meditationAudio || URL.createObjectURL(source);
      const valid = await new Promise(resolve => {
        const timer = setTimeout(() => resolve(false), 15000);
        candidate.oncanplay = () => { clearTimeout(timer); resolve(Number.isFinite(candidate.duration) && candidate.duration > 0) };
        candidate.onerror = () => { clearTimeout(timer); resolve(false) };
        candidate.src = url;
      });
      candidate.oncanplay = candidate.onerror = null;
      if (!valid) {
        if (!meditationAudio) URL.revokeObjectURL(url);
        throw new Error('invalid audio');
      }
      if (music?.src.startsWith('blob:')) URL.revokeObjectURL(music.src);
      music = candidate;
      music.onerror = () => { if (music === candidate && session) fail(session) };
      name.textContent = source.name || '';
      failed = false;
      report();
      if (selected) {
        try { await storedFile(selected) }
        catch { name.textContent += ' (저장하지 못해 현재 창에서만 사용합니다.)' }
      }
    } catch {
      const error = meditationAudio ? '행사 묵상 음원을 불러오지 못했습니다.' : '묵상 음원을 불러오지 못했습니다. MP3 또는 WAV 파일을 선택해 주세요.';
      name.textContent = error + (music ? ' 기존 음원을 유지합니다.' : '');
      report(error);
    } finally {
      loading = false;
      render();
      checkTime();
    }
  }
  choose.addEventListener('click', () => file.click());
  file.addEventListener('change', () => {
    const source = file.files[0];
    file.value = '';
    if (source && !session && !loading) load(source);
  });

  function reset(keepBackground = false) {
    if (session) {
      clearInterval(session.timer);
      music.pause();
      setGain(0);
      song.volume = session.original;
      session = null;
    }
    if (!keepBackground) delete stage.dataset.meditation;
    render();
  }

  function fail(run) {
    if (session !== run) return;
    failed = true;
    reset();
    report('묵상 음원을 재생하지 못했습니다. 전환 버튼을 다시 눌러 주세요.');
  }

  function fade(run, seconds, update, done) {
    clearInterval(run.timer);
    const start = performance.now();
    run.timer = setInterval(() => {
      const fraction = Math.min(1, (performance.now() - start) / (seconds * 1000));
      update(fraction);
      if (fraction === 1) { clearInterval(run.timer); done() }
    }, 30);
  }

  function stopSong() {
    song.pause();
    song.currentTime = 0;
    song.volume = session.original;
  }

  async function start() {
    if (!music || session || loading) return;
    const run = session = { original: song.volume, starting: true };
    report();
    render();
    try {
      music.currentTime = 0;
      setGain(0);
      await music.play();
    } catch { fail(run); return }
    if (session !== run) return;
    run.starting = false;
    stage.dataset.meditation = 'true';
    render();
    fade(run, fadeSeconds, t => {
      song.volume = run.original * (1 - t);
      setGain(t);
    }, stopSong);
  }

  function finish() {
    const run = session, from = gain, songLevel = song.volume;
    run.ending = true;
    render();
    fade(run, 3, t => {
      if (!song.paused) song.volume = songLevel * (1 - t);
      setGain(from * (1 - t));
    }, () => { stopSong(); reset(true) });
  }

  function checkTime() {
    if (!auto.checked || !autoTarget || !music || session || failed || loading || song.paused || song.seeking) return;
    if (song.duration - song.currentTime <= fadeSeconds) start();
  }
  button.addEventListener('click', () => {
    if (!music && meditationAudio) load();
    else if (!music) file.click();
    else if (session) finish();
    else start();
  });
  load();
  return {
    select(id) {
      autoTarget = targets.includes(id);
      failed = false;
      reset();
      if (music) report();
    },
    resume() { failed = false; render() },
    reset, checkTime,
    handleEnd() {
      if (session) return true;
      if (!auto.checked || !autoTarget || !music) return false;
      // A background tab may miss the final timeupdate. Never advance over a transition.
      if (!session && !failed) start();
      return true;
    }
  };
};
