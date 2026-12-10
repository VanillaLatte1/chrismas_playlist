import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, readdir, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join, dirname, resolve, basename } from 'node:path';
import { once } from 'node:events';
import { request } from 'node:http';
import { createRadioServer } from '../serve.mjs';

const audio=Buffer.from('RIFF0000WAVEtestaudio');
function upload(overrides={}){
  const meta=Buffer.from(JSON.stringify({title:'테스트 <곡>',artist:'가수',duration:10,type:'audio/wav',audioBytes:audio.length,lrcText:'[00:01.000]테스트 가사',...overrides}));
  const prefix=Buffer.alloc(4);prefix.writeUInt32BE(meta.length);
  return Buffer.concat([prefix,meta,audio]);
}
async function fixture(t){
  const directory=await mkdtemp(join(tmpdir(),'radio-song-test-'));
  assert.equal(dirname(resolve(directory)),resolve(tmpdir()));assert.ok(basename(directory).startsWith('radio-song-test-'));
  t.after(()=>rm(directory,{recursive:true,force:true}));
  const servers=[];
  async function start(options={songDirectory:directory}){
    const server=createRadioServer(undefined,options);server.listen(0,'127.0.0.1');await once(server,'listening');servers.push(server);
    return {server,url:`http://127.0.0.1:${server.address().port}`};
  }
  t.after(async()=>{for(const server of servers){server.closeAllConnections();if(server.listening)await new Promise(resolve=>server.close(resolve))}});
  return {directory,start,...await start()};
}
async function add(url,body=upload(),headers={}){
  return fetch(url+'/__songs',{method:'POST',headers:{'Content-Type':'application/octet-stream','X-Radio-Library':'1',Origin:url,...headers},body});
}
test('local songs survive a different server port and stream seek ranges without exposing metadata files',async t=>{
  const h=await fixture(t);
  const response=await add(h.url);assert.equal(response.status,201);
  const {song}=await response.json();assert.equal(song.title,'테스트 <곡>');assert.equal(song.lyricLeadSeconds,0);
  assert.match(song.videoId,/^local-/);assert.equal(song.lrcText,'[00:01.000]테스트 가사');
  const list=await (await fetch(h.url+'/__songs')).json();assert.equal(list.storage,'local-folder');assert.equal(list.songs.length,1);
  const other=await h.start();const restored=await (await fetch(other.url+'/__songs')).json();assert.deepEqual(restored,list);
  const media=new URL(song.audio,other.url+'/');
  const partial=await fetch(media,{headers:{Range:'bytes=4-11'}});assert.equal(partial.status,206);assert.equal(await partial.text(),'0000WAVE');
  const suffix=await fetch(media,{headers:{Range:'bytes=-5'}});assert.equal(await suffix.text(),'audio');
  assert.equal((await fetch(media,{headers:{Range:'bytes=999-'}})).status,416);
  assert.equal((await fetch(String(media).replace('/audio','/song.json'))).status,404);
  assert.deepEqual(await readdir(h.directory),[song.videoId.slice(6)]);
});
test('song library blocks cross-origin writes, DNS rebinding and oversized or incomplete uploads',async t=>{
  const h=await fixture(t);
  assert.equal((await add(h.url,upload(),{Origin:'https://evil.example'})).status,403);
  const rebindingStatus=await new Promise((resolve,reject)=>{
    const call=request(h.url+'/__songs',{headers:{Host:'evil.example'}},response=>{response.resume();resolve(response.statusCode)});
    call.on('error',reject);call.end();
  });
  assert.equal(rebindingStatus,403);
  assert.equal((await add(h.url,upload(),{'X-Radio-Library':'0'})).status,415);
  assert.equal((await add(h.url,upload({audioBytes:200*1024*1024+1}))).status,400);
  assert.equal((await add(h.url,upload({title:'   '}))).status,400);
  assert.equal((await add(h.url,upload({audioBytes:audio.length+1}))).status,400);
  assert.equal((await add(h.url,upload({type:'text/html'}))).status,400);
  assert.deepEqual(await readdir(h.directory),[]);
});
test('public/static server does not enable library writes',async t=>{
  const h=await fixture(t),staticServer=await h.start({});
  assert.equal((await fetch(staticServer.url+'/__songs')).status,404);
  assert.equal((await add(staticServer.url)).status,405);
  assert.deepEqual(await readdir(h.directory),[]);
});
