import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { join, resolve, relative } from 'node:path';
import { createHash } from 'node:crypto';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { tmpdir } from 'node:os';

const directory = resolve(process.argv[2]);
const app = join(directory, 'app');
const files = JSON.parse(await readFile(join(directory, 'files.json'), 'utf8'));
for (const entry of files) {
  const path = resolve(app, entry.path);
  assert.ok(!relative(app, path).startsWith('..'));
  const bytes = await readFile(path);
  assert.equal(bytes.length, entry.bytes, entry.path);
  assert.equal(createHash('sha256').update(bytes).digest('hex'), entry.sha256, entry.path);
}
const env = { ...process.env, PATH: '' };
delete env.NODE_OPTIONS; delete env.NODE_PATH;
const reportPath = join(directory, 'launcher-smoke.txt');
const launcher = spawn(join(directory, 'Christmas Radio.exe'), ['--smoke-test', reportPath], {
  cwd: tmpdir(), env, windowsHide: true, stdio: 'ignore',
});
assert.equal((await once(launcher, 'exit'))[0], 0, 'Packaged EXE startup and shutdown');
const closedUrl = (await readFile(reportPath, 'utf8')).replace(/^\uFEFF/, '');
assert.match(closedUrl, /^http:\/\/127\.0\.0\.1:\d+\/$/);
await assert.rejects(fetch(closedUrl), 'Launcher must stop its server');

const child = spawn(join(app, 'runtime/node.exe'), ['server.mjs'], {
  cwd: app, env, windowsHide: true, stdio: ['pipe', 'pipe', 'pipe'],
});
const exited = once(child, 'exit');
let errors = '';
child.stderr.on('data', data => errors += data);
try {
  const url = await new Promise((resolveReady, reject) => {
    let output = '';
    const timer = setTimeout(() => reject(new Error('Startup timeout: ' + errors)), 15000);
    child.stdout.on('data', data => {
      output += data;
      const match = output.match(/READY (http:\/\/127\.0\.0\.1:\d+\/)\r?\n/);
      if (match) { clearTimeout(timer); resolveReady(match[1]); }
    });
    child.once('exit', code => { clearTimeout(timer); reject(new Error(`Server exited ${code}: ${errors}`)); });
  });
  const html = await (await fetch(url)).text();
  assert.match(html, /new EventSource\('\.\/__portable-events'\)/);
  assert.match(html, /id="songSettingsTab"/);
  for(const script of ['admin-tabs.js','song-library.js','syncnote.js'])assert.equal((await fetch(new URL(script,url))).status,200);
  assert.equal((await(await fetch(new URL('__syncnote',url))).json()).available,true);
  const library=await (await fetch(new URL('__songs',url))).json();
  assert.equal(library.storage,'local-folder');assert.deepEqual(library.songs,[]);
  const {loadCatalog}=await import('../catalog.mjs');
  const tracks=loadCatalog(app).catalog.tracks;
  let cues = 0, pending = 0, excluded = 0;
  for (const track of tracks) {
    const audio = await fetch(new URL(track.audio, url), { headers: { Range: 'bytes=0-11' } });
    assert.equal(audio.status, 206, track.title);
    assert.equal((await audio.text()).slice(0, 4), 'RIFF');
    const lrcResponse = await fetch(new URL(track.lrc, url));
    assert.equal(lrcResponse.status, 200);
    const lrc = await lrcResponse.text();
    const count = [...lrc.matchAll(/^\[\d+:\d+\.\d+\]/gm)].length;
    assert.ok(count > 0); cues += count;
    if (track.review) {
      const review = await (await fetch(new URL(track.review, url))).json();
      assert.equal(review.source, 'https://www.youtube.com/watch?v=' + track.videoId);
      assert.equal(review.confirmed, count);
      pending += review.pending; excluded += review.excluded;
    }
  }
  assert.equal(pending,0,'All event lyric reviews must be resolved');
  for (const denied of ['server.mjs', 'song-library-server.mjs', 'syncnote-server.mjs', 'syncnote/app.py', 'runtime/node.exe', 'package.json']) {
    assert.equal((await fetch(new URL(denied, url))).status, 404);
  }
  let editorUrl;
  if(process.env.SYNCNOTE_TEST_PYTHON){
    const opened=await fetch(new URL('__syncnote/open',url),{method:'POST',
      headers:{'Content-Type':'application/json','X-Radio-Syncnote':'1'},body:JSON.stringify({videoId:tracks.at(-1).videoId})});
    const session=await opened.json();assert.equal(opened.status,200,session.error);
    editorUrl=new URL(session.url).origin;
    assert.equal((await fetch(editorUrl+'/_stcore/health')).status,200);
  }
  child.stdin.write('stop\n');
  assert.equal((await exited)[0], 0);
  await assert.rejects(fetch(url));
  if(editorUrl){
    let stopped=false;
    for(let i=0;i<30;i++){
      try{await fetch(editorUrl+'/_stcore/health',{signal:AbortSignal.timeout(200)})}catch{stopped=true;break}
      await new Promise(resolve=>setTimeout(resolve,100));
    }
    assert.ok(stopped,'Portable shutdown must stop its own Syncnote editor');
  }
  process.stdout.write(JSON.stringify({ verified: true, package: directory, files: files.length,
    tracks: tracks.length, cues, pending, excluded, installedNodeRequired: false,
    launcherStartupAndShutdown: true, audioRanges: true, movedFolder: true,
    syncnoteStartupAndShutdown:!!editorUrl }, null, 2) + '\n');
} finally {
  if (child.exitCode === null) { child.kill(); await exited; }
}
