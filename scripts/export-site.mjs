import { createWriteStream, constants } from 'node:fs';
import { copyFile, mkdir, open, readFile, readdir, stat, writeFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { Readable } from 'node:stream';
import { pipeline } from 'node:stream/promises';
import { createRadioServer, radioPublicPaths } from '../serve.mjs';
import { loadCatalog } from '../catalog.mjs';

const root = fileURLToPath(new URL('../', import.meta.url));

export async function exportRadioSite(destination, { source = root, eventAssets = source } = {}) {
  if(resolve(eventAssets)!==resolve(source))loadCatalog(eventAssets,{required:true});
  const output = resolve(destination);
  await mkdir(dirname(output), { recursive: true });
  // Require a fresh directory so removed files cannot leak into a later deployment.
  await mkdir(output);
  const server = createRadioServer(source,{eventAssets});
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolve);
  });
  let count = 0, bytes = 0;
  try {
    const origin = `http://127.0.0.1:${server.address().port}`;
    for (const route of radioPublicPaths(source,eventAssets)) {
      const response = await fetch(`${origin}${route}`);
      if (!response.ok) throw new Error(`Cannot export ${route}: HTTP ${response.status}`);
      const target = join(output, route.slice(1));
      await mkdir(dirname(target), { recursive: true });
      await pipeline(Readable.fromWeb(response.body), createWriteStream(target, { flags: 'wx' }));
      if (route.endsWith('.wav')) {
        const file = await open(target);
        try {
          const header = Buffer.alloc(12);
          await file.read(header, 0, header.length, 0);
          if (header.toString('ascii', 0, 4) !== 'RIFF' || header.toString('ascii', 8, 12) !== 'WAVE') {
            throw new Error(`Invalid audio at ${route}; run git lfs pull before exporting`);
          }
        } finally { await file.close(); }
      }
      bytes += (await stat(target)).size;
      count++;
    }
    // Pages caches static files; a changed catalog must use a new script URL.
    const catalogVersion = createHash('sha256').update(await readFile(join(output, 'playlist-data.js'))).digest('hex').slice(0, 16);
    const indexPath = join(output, 'index.html');
    const html = await readFile(indexPath, 'utf8');
    const versionedHtml = html.replace('src="./playlist-data.js"', `src="./playlist-data.js?v=${catalogVersion}"`);
    await writeFile(indexPath, versionedHtml);
    bytes += Buffer.byteLength(versionedHtml) - Buffer.byteLength(html);
    for (const directory of ['fonts', 'fonts/levelup', 'fonts/heejoy', 'fonts/busan-dandi']) {
      for (const entry of await readdir(join(source, directory), { withFileTypes: true })) {
        if (!entry.isFile() || !/license|ofl/i.test(entry.name)) continue;
        const target = join(output, directory, entry.name);
        await copyFile(join(source, directory, entry.name), target, constants.COPYFILE_EXCL);
        bytes += (await stat(target)).size;
        count++;
      }
    }
    return { files: count, bytes };
  } finally {
    server.closeAllConnections();
    await new Promise(resolve => server.close(resolve));
  }
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const result = await exportRadioSite(process.argv[2] ?? join(root, 'dist/site'),{eventAssets:process.argv[3]||process.env.RADIO_EVENT_ASSETS||root});
  process.stdout.write(`Exported ${result.files} files (${(result.bytes / 1024 ** 2).toFixed(1)} MiB)\n`);
}
