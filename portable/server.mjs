import { createInterface } from 'node:readline';
import { access, open, readFile } from 'node:fs/promises';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createRadioServer, radioAssetPaths } from './serve.mjs';
import { loadCatalog } from './catalog.mjs';

const root = dirname(fileURLToPath(import.meta.url));

// Fail before opening the browser if a folder was only partially extracted.
try {
  const event=loadCatalog(root);
  const paths=[...radioAssetPaths(),...[...event.files.values()].map(([path])=>path)];
  for (const path of paths) {
    await access(resolve(root, path));
    if (path.endsWith('.wav')) {
      const handle = await open(resolve(root, path));
      try {
        const header = Buffer.alloc(12);
        await handle.read(header, 0, 12, 0);
        if (header.toString('ascii', 0, 4) !== 'RIFF' || header.toString('ascii', 8, 12) !== 'WAVE') {
          throw new Error(`Invalid audio file: ${path}`);
        }
      } finally { await handle.close(); }
    }
  }
  const manifest = JSON.parse(await readFile(join(root, 'package.json'), 'utf8'));
  if (manifest.name !== 'christmas-room-portable') throw new Error('Invalid portable package');
  const listeners = new Set();
  const server = createRadioServer(root, { songDirectory:join(root,'user-songs'), handleRequest(request, response) {
    if (request.url !== '/__portable-events' || request.method !== 'GET') return false;
    response.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-store',
      'X-Content-Type-Options': 'nosniff' });
    response.write('event: ready\ndata: running\n\n');
    listeners.add(response);
    const heartbeat = setInterval(() => response.write(': alive\n\n'), 10000);
    request.on('close', () => { clearInterval(heartbeat); listeners.delete(response); });
    return true;
  } });
  let closing = false;
  function stop() {
    if (closing) return;
    closing = true;
    for (const response of listeners) response.end('event: shutdown\ndata: stopped\n\n');
    server.close(() => process.exit(0));
    setTimeout(() => server.closeAllConnections(), 100).unref();
    setTimeout(() => process.exit(0), 1500).unref();
  }
  // The launcher owns stdin. EOF also shuts down the server if the launcher crashes.
  const input = createInterface({ input: process.stdin });
  input.on('line', line => { if (line === 'stop') stop(); });
  input.on('close', stop);
  process.on('SIGINT', stop);
  process.on('SIGTERM', stop);
  server.on('error', error => { process.stderr.write(`${error.message}\n`); process.exit(1); });
  // A free loopback port avoids both firewall prompts and conflicts with other apps.
  server.listen(0, '127.0.0.1', () => {
    process.stdout.write(`READY http://127.0.0.1:${server.address().port}/\n`);
  });
} catch (error) {
  process.stderr.write(`${error.message}\n`);
  process.exit(1);
}
