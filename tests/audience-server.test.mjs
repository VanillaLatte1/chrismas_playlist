import test from 'node:test';
import assert from 'node:assert/strict';
import { createServer, request as httpRequest } from 'node:http';
import { EventEmitter, once } from 'node:events';
import { randomUUID } from 'node:crypto';
import { setTimeout as delay } from 'node:timers/promises';
import { createAudienceBridge, findAudienceBrowser } from '../audience-server.mjs';
import { createRadioServer } from '../serve.mjs';

const browser = 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
async function fixture(t, options = {}) {
  const launches = [];
  const bridge = createAudienceBridge({ platform: 'win32', findBrowser: async () => browser,
    spawnBrowser: (...args) => {
      launches.push(args);
      const child = new EventEmitter(); child.unref = () => {};
      queueMicrotask(() => child.emit('spawn'));
      return child;
    }, ...options });
  const server = createServer(async (request, response) => {
    if (!await bridge(request, response)) { response.writeHead(404); response.end(); }
  });
  server.listen(0, '127.0.0.1'); await once(server, 'listening');
  const origin = `http://127.0.0.1:${server.address().port}`;
  t.after(async () => { bridge.close(); server.closeAllConnections(); await new Promise(resolve => server.close(resolve)); });
  const get = path => fetch(origin + path, { headers: { 'Sec-Fetch-Site': 'same-origin' } });
  const post = (path, body = {}, headers = {}) => fetch(origin + path, { method: 'POST',
    headers: { Origin: origin, 'Sec-Fetch-Site': 'same-origin', 'X-Radio-Audience': '1', 'Content-Type': 'application/json', ...headers },
    body: typeof body === 'string' ? body : JSON.stringify(body) });
  async function stream(path) {
    const controller = new AbortController();
    const response = await fetch(origin + path, { headers: { 'Sec-Fetch-Site': 'same-origin' }, signal: controller.signal });
    assert.equal(response.status, 200);
    const reader = response.body.getReader();
    t.after(() => { controller.abort(); });
    let buffer = '';
    return { close: () => controller.abort(), async next() {
      const timeout = setTimeout(() => controller.abort(), 2000);
      try {
        while (true) {
          const split = buffer.indexOf('\n\n');
          if (split !== -1) {
            const frame = buffer.slice(0, split); buffer = buffer.slice(split + 2);
            const line = frame.split('\n').find(line => line.startsWith('data: '));
            if (line) return JSON.parse(line.slice(6));
            continue;
          }
          const chunk = await reader.read();
          if (chunk.done) return null;
          buffer += new TextDecoder().decode(chunk.value);
        }
      } finally { clearTimeout(timeout); }
    } };
  }
  return { bridge, server, origin, launches, get, post, stream };
}

test('browser discovery prefers installed Chrome then Edge and ignores relative roots and PATH', async () => {
  const paths = [];
  const env = { ProgramFiles: 'C:\\Program Files', LOCALAPPDATA: 'C:\\Users\\test\\AppData\\Local', PATH: 'C:\\untrusted', ProgramW6432: '.\\untrusted' };
  const found = await findAudienceBrowser({ env, statFile: async path => {
    paths.push(path); if (path.includes('Microsoft\\Edge')) return { isFile: () => true };
    throw new Error('Missing');
  } });
  assert.equal(found, 'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe');
  assert.equal(paths.length, 3);
  assert.ok(paths.every(path => !path.includes('untrusted')));
  assert.equal(await findAudienceBrowser({ env: { PATH: 'C:\\bad' }, statFile: () => assert.fail('PATH must not be searched') }), null);
});

test('availability is Windows-only and reflects installed browser availability', async t => {
  const supported = await fixture(t);
  assert.deepEqual(await (await supported.get('/__audience')).json(), { available: true });
  const missing = await fixture(t, { findBrowser: async () => null });
  assert.deepEqual(await (await missing.get('/__audience')).json(), { available: false });
  assert.equal((await missing.post(`/__audience/${randomUUID()}/open`)).status, 503);
  const unsupported = await fixture(t, { platform: 'linux' });
  assert.equal((await unsupported.get('/__audience')).status, 404);
});

test('rejects foreign origins, forged Host/port, missing headers, invalid UUID, and invalid methods', async t => {
  const { origin, post, get, launches } = await fixture(t);
  const path = `/__audience/${randomUUID()}/open`;
  for (const headers of [{ Origin: 'https://outside.example' }, { Origin: '' }, { 'X-Radio-Audience': '' }, { 'Sec-Fetch-Site': 'same-site' }]) {
    assert.equal((await post(path, {}, headers)).status, 403);
  }
  for (const host of ['evil.example', '127.0.0.1:1', '127.0.0.2:' + new URL(origin).port]) {
    const status = await new Promise((resolve, reject) => {
      const request = httpRequest(origin + '/__audience', { headers: { Host: host, 'Sec-Fetch-Site': 'same-origin' } }, response => { response.resume(); resolve(response.statusCode); });
      request.on('error', reject); request.end();
    });
    assert.equal(status, 403);
  }
  assert.equal((await fetch(origin + '/__audience')).status, 403);
  assert.equal((await fetch(origin + `/__audience/${randomUUID()}/display`, { headers: { 'Sec-Fetch-Site': 'cross-site' } })).status, 403);
  assert.equal((await post('/__audience/not-a-uuid/open')).status, 404);
  assert.equal((await get(path)).status, 405);
  assert.equal((await post(path, {}, { 'Content-Type': 'text/plain' })).status, 415);
  assert.equal(launches.length, 0);
});

test('open launches one fixed app command on the real port, deduplicates concurrent opens and focuses a connected display', async t => {
  const { post, launches, origin, stream } = await fixture(t, { findBrowser: async () => { await delay(10); return browser; } });
  const id = randomUUID(), path = `/__audience/${id}`;
  const results = await Promise.all([post(path + '/open'), post(path + '/open'), post(path + '/open')]);
  assert.ok(results.every(response => response.status === 200));
  assert.equal(launches.length, 1);
  assert.deepEqual(launches[0], [browser, [`--app=${origin}/audience.html#${id}`, '--window-size=1120,700'],
    { shell: false, windowsHide: false, detached: true, stdio: 'ignore' }]);
  await post(path + '/open'); assert.equal(launches.length, 1);
  const display = await stream(path + '/display');
  assert.equal((await (await post(path + '/open')).json()).status, 'focused');
  assert.deepEqual(await display.next(), { type: 'focus' });
  assert.equal(launches.length, 1);
});

test('SSE relays JSON both ways, reports disconnect/reconnect, and replaces an older stream', async t => {
  const { post, stream } = await fixture(t);
  const path = `/__audience/${randomUUID()}`;
  const operator = await stream(path + '/operator');
  const display = await stream(path + '/display');
  assert.deepEqual(await operator.next(), { type: 'connected' });
  assert.deepEqual(await display.next(), { type: 'connected' });
  const frame = { type: 'state', lyric: '테스트\n다음 줄', time: 14.2, nested: { active: true } };
  assert.equal((await post(path + '/operator', frame)).status, 200);
  assert.deepEqual(await display.next(), frame);
  await post(path + '/display', { type: 'ready' });
  assert.deepEqual(await operator.next(), { type: 'ready' });
  display.close();
  assert.deepEqual(await operator.next(), { type: 'disconnected' });
  const reconnected = await stream(path + '/display');
  assert.deepEqual(await operator.next(), { type: 'connected' });
  assert.deepEqual(await reconnected.next(), { type: 'connected' });
  const replacement = await stream(path + '/display');
  assert.deepEqual(await operator.next(), { type: 'disconnected' });
  assert.deepEqual(await operator.next(), { type: 'connected' });
  assert.deepEqual(await replacement.next(), { type: 'connected' });
  await post(path + '/operator', { type: 'close' });
  assert.deepEqual(await replacement.next(), { type: 'close' });
});

test('JSON messages are limited by UTF-8 byte count and malformed requests do not launch a browser', async t => {
  const { post, launches } = await fixture(t);
  const path = `/__audience/${randomUUID()}`;
  assert.equal((await post(path + '/open', '{broken')).status, 400);
  assert.equal((await post(path + '/operator', { text: '가'.repeat(45000) })).status, 413);
  assert.equal((await post(path + '/operator', '"' + 'a'.repeat(128 * 1024 - 2) + '"')).status, 200);
  assert.equal((await post(path + '/operator', '"' + 'a'.repeat(128 * 1024 - 1) + '"')).status, 413);
  assert.equal(launches.length, 0);
});

test('failed spawn is retryable and stale launch reservation expires', async t => {
  let attempts = 0;
  const { post } = await fixture(t, { launchMs: 5, spawnBrowser: () => {
    attempts++;
    const child = new EventEmitter(); child.unref = () => {};
    queueMicrotask(() => attempts === 1 ? child.emit('error', new Error('spawn failed')) : child.emit('spawn'));
    return child;
  } });
  const path = `/__audience/${randomUUID()}/open`;
  assert.equal((await post(path)).status, 503);
  assert.equal((await post(path)).status, 200);
  await delay(15);
  assert.equal((await post(path)).status, 200);
  assert.equal(attempts, 3);
});

test('inactive session reservations expire and shutdown sends close and ends streams', async t => {
  const { post, stream, bridge, launches } = await fixture(t, { idleMs: 10 });
  const path = `/__audience/${randomUUID()}`;
  await post(path + '/open');
  await delay(25);
  await post(path + '/open');
  assert.equal(launches.length, 2);
  const display = await stream(path + '/display');
  bridge.close();
  assert.deepEqual(await display.next(), { type: 'close' });
  assert.equal(await display.next(), null);
});

test('radio integration leaves static mode unchanged and server.close ends active audience SSE', async t => {
  for (const songDirectory of [undefined, new URL('.', import.meta.url).pathname]) {
    const server = createRadioServer(undefined, { songDirectory });
    server.listen(0, '127.0.0.1'); await once(server, 'listening');
    t.after(() => { server.closeAllConnections(); server.close(); });
    const origin = `http://127.0.0.1:${server.address().port}`;
    if (!songDirectory || process.platform !== 'win32') {
      const response = await fetch(origin + '/__audience', { headers: { 'Sec-Fetch-Site': 'same-origin' } });
      assert.equal(response.status, 404);
    } else {
      const response = await fetch(origin + `/__audience/${randomUUID()}/operator`, { headers: { 'Sec-Fetch-Site': 'same-origin' } });
      assert.equal(response.status, 200);
      const reader = response.body.getReader(); await reader.read();
      const stopped = new Promise(resolve => server.close(resolve));
      assert.equal((await reader.read()).done, true);
      await stopped;
    }
    await new Promise(resolve => server.close(resolve));
  }
});
