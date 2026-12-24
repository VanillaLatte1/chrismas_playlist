import { spawn } from 'node:child_process';
import { stat } from 'node:fs/promises';
import { win32 } from 'node:path';

const MAX_BODY = 128 * 1024;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const json = (response, status, value) => {
  response.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff' });
  response.end(JSON.stringify(value));
};

// Never resolve executables from PATH, a request parameter, or the working folder.
export async function findAudienceBrowser({ env = process.env, statFile = stat } = {}) {
  const roots = [env.ProgramW6432, env.ProgramFiles, env['ProgramFiles(x86)'], env.LOCALAPPDATA]
    .filter(value => typeof value === 'string' && /^[a-z]:\\/i.test(value) && win32.isAbsolute(value));
  for (const suffix of ['Google/Chrome/Application/chrome.exe', 'Microsoft/Edge/Application/msedge.exe']) {
    for (const root of new Set(roots)) {
      const path = win32.join(root, suffix);
      try { if ((await statFile(path)).isFile()) return path; } catch {}
    }
  }
  return null;
}

function localRequest(request) {
  const { localPort, localAddress, remoteAddress } = request.socket;
  const loopback = ['127.0.0.1', '::1', '::ffff:127.0.0.1'];
  const host = request.headers.host;
  return loopback.includes(localAddress) && loopback.includes(remoteAddress)
    && [`127.0.0.1:${localPort}`, `localhost:${localPort}`, `[::1]:${localPort}`].includes(host)
    && (!request.headers.origin || request.headers.origin === `http://${host}`)
    && (request.method === 'GET' ? request.headers['sec-fetch-site'] === 'same-origin'
      : request.headers.origin === `http://${host}` && (!request.headers['sec-fetch-site'] || request.headers['sec-fetch-site'] === 'same-origin'));
}

function readJson(request) {
  return new Promise((resolve, reject) => {
    let bytes = 0, chunks = [], settled = false;
    const fail = (status, message) => {
      if (settled) return;
      settled = true; chunks = []; reject(Object.assign(new Error(message), { status }));
    };
    request.on('data', chunk => {
      if (settled) return;
      bytes += chunk.length;
      if (bytes > MAX_BODY) { fail(413, '요청이 너무 큽니다.'); return; }
      chunks.push(chunk);
    });
    request.once('end', () => {
      if (settled) return;
      try { const value = JSON.parse(Buffer.concat(chunks).toString('utf8')); settled = true; resolve(value); }
      catch { fail(400, '올바른 JSON 요청이 필요합니다.'); }
    });
    request.once('error', () => fail(400, '요청을 읽지 못했습니다.'));
    request.once('aborted', () => fail(400, '요청이 중단되었습니다.'));
  });
}

export function createAudienceBridge({ platform = process.platform, findBrowser = findAudienceBrowser,
  spawnBrowser = spawn, idleMs = 60000, launchMs = 15000, heartbeatMs = 15000 } = {}) {
  const sessions = new Map();
  let closed = false;
  function send(response, value) {
    if (!response || response.destroyed || response.writableEnded) return false;
    // A stalled display must not accumulate an unbounded queue of lyric frames.
    if (response.writableLength > MAX_BODY * 2) { response.destroy(); return false; }
    response.write(`data: ${JSON.stringify(value)}\n\n`);
    return true;
  }
  function expire(id, session) {
    clearTimeout(session.cleanup);
    if (!closed && !session.operator && !session.display) {
      session.cleanup = setTimeout(() => {
        if (sessions.get(id) === session) sessions.delete(id);
      }, idleMs);
      session.cleanup.unref();
    }
  }
  function sessionFor(id) {
    let session = sessions.get(id);
    if (!session) {
      if (sessions.size >= 32) throw Object.assign(new Error('관객 창 연결이 너무 많습니다.'), { status: 429 });
      session = { operator: null, display: null, opening: null, launchUntil: 0, cleanup: null };
      sessions.set(id, session);
      expire(id, session);
    }
    return session;
  }
  function connect(id, session, side, request, response) {
    const peer = side === 'operator' ? 'display' : 'operator';
    if (session[side]) { session[side].end(); send(session[peer], { type: 'disconnected' }); }
    session[side] = response;
    clearTimeout(session.cleanup);
    if (side === 'display') session.launchUntil = 0;
    response.writeHead(200, { 'Content-Type': 'text/event-stream; charset=utf-8', 'Cache-Control': 'no-store', Connection: 'keep-alive', 'X-Content-Type-Options': 'nosniff' });
    response.write('retry: 1000\n: connected\n\n');
    send(session[peer], { type: 'connected' });
    if (session[peer]) send(response, { type: 'connected' });
    const heartbeat = setInterval(() => {
      if (response.writableLength > MAX_BODY * 2) response.destroy();
      else response.write(': heartbeat\n\n');
    }, heartbeatMs);
    heartbeat.unref();
    response.once('close', () => {
      clearInterval(heartbeat);
      if (session[side] !== response) return;
      session[side] = null;
      send(session[peer], { type: 'disconnected' });
      expire(id, session);
    });
  }
  async function open(session, port) {
    if (send(session.display, { type: 'focus' })) return 'focused';
    if (session.opening) return session.opening;
    if (session.launchUntil > Date.now()) return 'opening';
    session.opening = (async () => {
      const executable = await findBrowser();
      if (!executable) throw Object.assign(new Error('Chrome 또는 Edge를 찾지 못했습니다.'), { status: 503 });
      if (closed) throw Object.assign(new Error('라디오가 종료되었습니다.'), { status: 503 });
      await new Promise((resolve, reject) => {
        const child = spawnBrowser(executable, [`--app=http://127.0.0.1:${port}/audience.html#${session.id}`, '--window-size=1120,700'],
          { shell: false, windowsHide: false, detached: true, stdio: 'ignore' });
        child.once('error', reject);
        child.once('spawn', () => { child.unref(); resolve(); });
      });
      session.launchUntil = Date.now() + launchMs;
      return 'opening';
    })();
    try { return await session.opening; } finally { session.opening = null; }
  }
  async function handle(request, response) {
    let pathname;
    try { pathname = new URL(request.url, 'http://localhost').pathname; } catch { return false; }
    if (pathname !== '/__audience' && !pathname.startsWith('/__audience/')) return false;
    if (platform !== 'win32' || closed) { json(response, 404, { available: false }); return true; }
    if (!localRequest(request)) { json(response, 403, { error: '이 PC의 라디오에서만 관객 창을 사용할 수 있습니다.' }); return true; }
    if (request.method === 'GET' && pathname === '/__audience') {
      let available = false;
      try { available = Boolean(await findBrowser()); } catch {}
      json(response, 200, { available }); return true;
    }
    const match = /^\/__audience\/([^/]+)\/(open|operator|display)$/.exec(pathname);
    if (!match || !UUID.test(match[1])) { json(response, 404, { error: '지원하지 않는 관객 창 주소입니다.' }); return true; }
    const [, rawId, side] = match, id = rawId.toLowerCase();
    if (request.method !== 'POST' && !(request.method === 'GET' && side !== 'open')) {
      json(response, 405, { error: '지원하지 않는 요청입니다.' }); return true;
    }
    try {
      if (request.method === 'POST') {
        if (request.headers['x-radio-audience'] !== '1') { json(response, 403, { error: '요청 확인 헤더가 필요합니다.' }); return true; }
        if (!/^application\/json(?:\s*;|$)/i.test(request.headers['content-type'] || '')) { json(response, 415, { error: 'JSON 요청이 필요합니다.' }); return true; }
        const body = await readJson(request);
        if (closed) { json(response, 503, { error: '라디오가 종료되었습니다.' }); return true; }
        const session = sessionFor(id); session.id = id;
        if (side === 'open') json(response, 200, { status: await open(session, request.socket.localPort) });
        else {
          send(session[side === 'operator' ? 'display' : 'operator'], body);
          json(response, 200, { ok: true });
        }
        expire(id, session);
      } else connect(id, sessionFor(id), side, request, response);
    } catch (error) {
      if (!response.destroyed && !response.headersSent) json(response, error.status || 503, { error: error.status ? error.message : '관객 창을 열지 못했습니다.' });
    }
    return true;
  }
  handle.close = () => {
    closed = true;
    for (const session of sessions.values()) {
      clearTimeout(session.cleanup);
      send(session.display, { type: 'close' });
      session.operator?.end(); session.display?.end();
    }
    sessions.clear();
  };
  return handle;
}
