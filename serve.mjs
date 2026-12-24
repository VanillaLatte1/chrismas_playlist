import {loadCatalog,catalogScript} from './catalog.mjs';
import { createServer } from 'node:http';
import { createReadStream } from 'node:fs';
import { stat, readFile } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createSongLibrary } from './song-library-server.mjs';
import { createSyncnoteBridge } from './syncnote-server.mjs';
import { createAudienceBridge } from './audience-server.mjs';

const root = fileURLToPath(new URL('.', import.meta.url));
const baseFiles = new Map([
  ['/audience.html', ['audience.html', 'text/html; charset=utf-8']],
  ['/audience.js', ['audience.js', 'text/javascript; charset=utf-8']],
  ['/meditation.js', ['meditation.js', 'text/javascript; charset=utf-8']],
  ['/snow.js', ['snow.js', 'text/javascript; charset=utf-8']],
  ['/browser-lyrics.js', ['browser-lyrics.js', 'text/javascript; charset=utf-8']],
  ['/web-lyric-editor.js', ['web-lyric-editor.js', 'text/javascript; charset=utf-8']],
  ['/web-lyric-editor.css', ['web-lyric-editor.css', 'text/css; charset=utf-8']],
  [
    "/fonts/levelup/LevelUp-Regular.ttf",
    [
      "fonts/levelup/LevelUp-Regular.ttf",
      "font/ttf"
    ]
  ],
  [
    "/fonts/heejoy/HEEJOY-Regular.ttf",
    [
      "fonts/heejoy/HEEJOY-Regular.ttf",
      "font/ttf"
    ]
  ],
  [
    "/fonts/levelup/LevelUp-SemiBold.ttf",
    [
      "fonts/levelup/LevelUp-SemiBold.ttf",
      "font/ttf"
    ]
  ],
  [
    "/fonts/heejoy/HEEJOY-SemiBold.ttf",
    [
      "fonts/heejoy/HEEJOY-SemiBold.ttf",
      "font/ttf"
    ]
  ],
  [
    "/fonts/levelup/LevelUp-Bold.ttf",
    [
      "fonts/levelup/LevelUp-Bold.ttf",
      "font/ttf"
    ]
  ],
  [
    "/fonts/heejoy/HEEJOY-Bold.ttf",
    [
      "fonts/heejoy/HEEJOY-Bold.ttf",
      "font/ttf"
    ]
  ],
  [
    "/fonts/busan-dandi/BusanDandiGothic-Medium.ttf",
    [
      "fonts/busan-dandi/BusanDandiGothic-Medium.ttf",
      "font/ttf"
    ]
  ],
  [
    "/fonts/busan-dandi/BusanDandiGothic-Bold.ttf",
    [
      "fonts/busan-dandi/BusanDandiGothic-Bold.ttf",
      "font/ttf"
    ]
  ],
  [
    "/font-settings.js",
    [
      "font-settings.js",
      "text/javascript; charset=utf-8"
    ]
  ],
  [
    "/admin-tabs.js",
    [
      "admin-tabs.js",
      "text/javascript; charset=utf-8"
    ]
  ],
  [
    "/song-library.js",
    [
      "song-library.js",
      "text/javascript; charset=utf-8"
    ]
  ],
  [
    "/syncnote.js",
    [
      "syncnote.js",
      "text/javascript; charset=utf-8"
    ]
  ],
  [
    "/fonts/PretendardVariable.woff2",
    [
      "fonts/PretendardVariable.woff2",
      "font/woff2"
    ]
  ],
  [
    "/",
    [
      "index.html",
      "text/html; charset=utf-8"
    ]
  ],
  [
    "/index.html",
    [
      "index.html",
      "text/html; charset=utf-8"
    ]
  ],
  [
    "/covers/placeholder.svg",
    [
      "covers/placeholder.svg",
      "image/svg+xml"
    ]
  ],
  [
    "/playlist-data.js",
    [
      "playlist-data.js",
      "text/javascript; charset=utf-8"
    ]
  ]
]);

export function lyricResultPaths(directory=root,eventAssets=directory){return loadCatalog(eventAssets).results;}
export function radioAssetPaths(){return [...new Set([...baseFiles.values()].map(([path])=>path))];}
export function radioPublicPaths(directory=root,eventAssets=directory){return [...new Set([...baseFiles.keys(),...loadCatalog(eventAssets).files.keys()])].filter(path=>path!=='/');}
export function createRadioServer(directory=root,{handleRequest,songDirectory,syncnoteOptions,eventAssets=directory}={}){
  const event=loadCatalog(eventAssets);
  const files=new Map([...baseFiles].map(([route,[path,mime]])=>[route,[join(directory,path),mime]]));
  for(const [route,value] of event.files)files.set(route,value);
  const songLibrary=songDirectory?createSongLibrary(resolve(songDirectory)):null;
  const syncnote=songDirectory?createSyncnoteBridge(directory,resolve(songDirectory),{...syncnoteOptions,eventAssets}):null;
  const audience=songDirectory?createAudienceBridge():null;
  const server=createServer(async (request, response) => {
  if (handleRequest?.(request, response)) return;
  if(audience&&await audience(request,response))return;
  if(syncnote&&await syncnote(request,response))return;
  const libraryResult=songLibrary?await songLibrary(request,response):false;
  if(libraryResult===true)return;
  if (request.method !== 'GET' && request.method !== 'HEAD') {
    response.writeHead(405, { Allow: 'GET, HEAD' });
    response.end();
    return;
  }

  let pathname;
  try {
    pathname = new URL(request.url ?? '/', 'http://localhost').pathname;
  } catch {
    response.writeHead(400);
    response.end();
    return;
  }

  if(pathname==='/playlist-data.js'){
    const body=catalogScript(event.catalog);
    response.writeHead(200,{'Content-Type':'text/javascript; charset=utf-8','Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Content-Length':Buffer.byteLength(body)});
    response.end(request.method==='HEAD'?undefined:body);return;
  }
  const file = libraryResult?.file || files.get(pathname);
  if (!file) {
    response.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' });
    response.end('Not found');
    return;
  }

  try {
    const path = file[0];
    const info = await stat(path);
    if (!info.isFile()) throw new Error('Not a file');
    const headers = {
      'Content-Type': file[1],
      'X-Content-Type-Options': 'nosniff',
      'Referrer-Policy': 'strict-origin-when-cross-origin',
      'Cache-Control': 'no-store',
      'Accept-Ranges': 'bytes',
    };
    let start = 0, end = info.size - 1, partial = false;
    // Native audio seeks request byte ranges; never load a whole WAV into RAM.
    if (request.headers.range) {
      const match = /^bytes=(\d*)-(\d*)$/.exec(request.headers.range);
      let valid = Boolean(match && (match[1] || match[2]));
      if (valid) {
        if (!match[1]) {
          const suffix = Number(match[2]);
          valid = Number.isSafeInteger(suffix) && suffix > 0;
          start = Math.max(0, info.size - suffix);
        } else {
          start = Number(match[1]);
          if (match[2]) end = Number(match[2]);
        }
        valid = valid && Number.isSafeInteger(start) && Number.isSafeInteger(end)
          && start >= 0 && start < info.size && end >= start;
      }
      if (!valid) {
        response.writeHead(416, { ...headers, 'Content-Range': `bytes */${info.size}` });
        response.end();
        return;
      }
      end = Math.min(end, info.size - 1);
      partial = true;
      headers['Content-Range'] = `bytes ${start}-${end}/${info.size}`;
    }
    response.writeHead(partial ? 206 : 200, { ...headers, 'Content-Length': Math.max(0, end - start + 1) });
    if (request.method === 'HEAD' || info.size === 0) { response.end(); return; }
    const stream = createReadStream(path, { start, end });
    stream.on('error', () => response.destroy());
    response.on('close', () => stream.destroy());
    stream.pipe(response);
  } catch (error) {
    response.writeHead(error.code === 'ENOENT' ? 404 : 500, { 'Content-Type': 'text/plain; charset=utf-8' });
    response.end('Unable to read the local radio file');
  }
  });
  const close=server.close;
  server.close=function(...args){audience?.close();return close.apply(this,args)};
  server.on('close',()=>{audience?.close();syncnote?.close()});
  return server;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  createRadioServer(root,{songDirectory:join(root,'user-songs'),eventAssets:process.env.RADIO_EVENT_ASSETS||root}).listen(Number(process.env.PORT)||8000, '127.0.0.1', () => {
    process.stdout.write('Christmas Room: http://127.0.0.1:8000\n');
  });
}
