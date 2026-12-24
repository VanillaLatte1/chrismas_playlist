import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, mkdir, writeFile, copyFile, rm } from 'node:fs/promises';
import { basename, dirname, join, resolve } from 'node:path';
import { tmpdir } from 'node:os';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { createRadioServer, radioAssetPaths } from '../serve.mjs';

async function fixture(t) {
  const root = await mkdtemp(join(tmpdir(), 'radio 한글 space-'));
  assert.equal(dirname(resolve(root)), resolve(tmpdir()));
  assert.ok(basename(root).startsWith('radio 한글 space-'));
  t.after(() => rm(root, { recursive: true, force: true }));
  for (const path of radioAssetPaths()) {
    const target = join(root, path);
    await mkdir(dirname(target), { recursive: true });
    const content = path.endsWith('.wav') ? Buffer.from('RIFF0000WAVE') : path.endsWith('.json')
      ? JSON.stringify({ source: { source: 'fixture' }, lines: [{ accepted: true }] }) : 'fixture';
    await writeFile(target, content);
  }
  await copyFile(new URL('../catalog.mjs', import.meta.url), join(root, 'catalog.mjs'));
  await copyFile(new URL('../serve.mjs', import.meta.url), join(root, 'serve.mjs'));
  await copyFile(new URL('../song-library-server.mjs', import.meta.url), join(root, 'song-library-server.mjs'));
  await copyFile(new URL('../syncnote-server.mjs', import.meta.url), join(root, 'syncnote-server.mjs'));
  await copyFile(new URL('../audience-server.mjs', import.meta.url), join(root, 'audience-server.mjs'));
  await copyFile(new URL('../portable/server.mjs', import.meta.url), join(root, 'server.mjs'));
  await writeFile(join(root, 'package.json'), JSON.stringify({ name: 'christmas-room-portable' }));
  await mkdir(join(root,'audio'));
  await writeFile(join(root,'audio/sample.wav'),'RIFF0000WAVE');
  await writeFile(join(root,'sample.lrc'),'[00:01.00]테스트');
  await writeFile(join(root,'review-sample.json'),JSON.stringify({pending:0}));
  await writeFile(join(root,'event.json'),JSON.stringify({version:1,id:'test',revision:'1',tracks:[{videoId:'sample',title:'샘플',artist:'테스트',duration:20,audio:'./audio/sample.wav',lrc:'./sample.lrc',cover:'./covers/placeholder.svg',review:'./review-sample.json'}]}));
  return root;
}

function launch(t, root) {
  const child = spawn(process.execPath, [join(root, 'server.mjs')], {
    cwd: tmpdir(), windowsHide: true, env: { ...process.env, PATH: '', NODE_OPTIONS: '', NODE_PATH: '' },
    stdio: ['pipe', 'pipe', 'pipe'],
  });
  const exited = once(child, 'exit');
  t.after(async () => { if (child.exitCode === null) { child.kill(); await exited; } });
  return { child, exited };
}

function ready(child) {
  return new Promise((resolve, reject) => {
    let text = '';
    const timer = setTimeout(() => reject(new Error('Portable startup timed out')), 10000);
    child.stdout.on('data', data => {
      text += data;
      const match = text.match(/READY (http:\/\/127\.0\.0\.1:\d+\/)\r?\n/);
      if (match) { clearTimeout(timer); resolve(match[1]); }
    });
    child.once('exit', code => { clearTimeout(timer); reject(new Error(`Exited before ready: ${code}`)); });
  });
}

test('portable server runs in a moved Unicode folder with no PATH and stops on launcher command', async t => {
  const root = await fixture(t);
  const occupied = createRadioServer(root);
  occupied.listen(0, '127.0.0.1'); await once(occupied, 'listening');
  t.after(() => new Promise(resolve => occupied.close(resolve)));
  const { child, exited } = launch(t, root);
  const url = await ready(child);
  assert.notEqual(new URL(url).port, String(occupied.address().port));
  assert.equal(await (await fetch(url)).text(), 'fixture');
  const audio = await fetch(url + 'audio/sample.wav', { headers: { Range: 'bytes=0-3' } });
  assert.equal(audio.status, 206); assert.equal(await audio.text(), 'RIFF');
  const review = await (await fetch(url + 'review-sample.json')).json();
  assert.equal(review.pending, 0);
  assert.equal((await fetch(url + 'server.mjs')).status, 404);
  const events = await fetch(url + '__portable-events');
  const reader = events.body.getReader();
  assert.match(new TextDecoder().decode((await reader.read()).value), /event: ready/);
  child.stdin.write('stop\n');
  assert.match(new TextDecoder().decode((await reader.read()).value), /event: shutdown/);
  assert.equal((await exited)[0], 0);
  await assert.rejects(fetch(url));
});

test('portable server exits when its owning launcher stdin closes', async t => {
  const root = await fixture(t);
  const { child, exited } = launch(t, root);
  await ready(child);
  child.stdin.end();
  assert.equal((await exited)[0], 0);
});

test('portable server rejects missing files and Git LFS pointers before announcing readiness', async t => {
  const root = await fixture(t);
  const audioPath = join(root, 'audio/sample.wav');
  await writeFile(audioPath, 'version https://git-lfs.github.com/spec/v1\n');
  for (const missing of [false, true]) {
    if (missing) await rm(audioPath);
    const { child, exited } = launch(t, root);
    let output = '', errors = '';
    child.stdout.on('data', data => output += data);
    child.stderr.on('data', data => errors += data);
    assert.equal((await exited)[0], 1);
    assert.doesNotMatch(output, /READY/);
    assert.match(errors, missing ? /ENOENT/ : /Invalid audio file/);
  }
});
