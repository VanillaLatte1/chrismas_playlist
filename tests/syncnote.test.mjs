import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtemp,mkdir,writeFile,readFile,readdir,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,resolve,dirname} from 'node:path';
import {once} from 'node:events';
import {randomUUID} from 'node:crypto';
import {createRadioServer} from '../serve.mjs';

async function fixture(t){
  const root=await mkdtemp(join(tmpdir(),'radio-syncnote-test-'));
  assert.equal(dirname(root),resolve(tmpdir()));
  t.after(()=>rm(root,{recursive:true,force:true,maxRetries:20,retryDelay:100}));
  const generator=join(root,'generator'),library=join(root,'library');
  await mkdir(generator);await mkdir(library);
  await writeFile(join(root,'index.html'),'const tracks=[{"videoId":"sample-recording","lrc":"./sample.lrc","audio":"./audio/song.wav"}];');
  await mkdir(join(root,'audio'));await mkdir(join(root,'editable-results'));
  await writeFile(join(root,'audio/song.wav'),'RIFF0000WAVE');await writeFile(join(root,'sample.lrc'),'[00:01.00]샘플');
  await writeFile(join(root,'cover.svg'),'<svg/>');await writeFile(join(root,'editable-results/sample.json'),'{}');
  await writeFile(join(root,'event.json'),JSON.stringify({version:1,id:'test',revision:'1',tracks:[{videoId:'sample-recording',title:'샘플',artist:'테스트',duration:10,audio:'./audio/song.wav',lrc:'./sample.lrc',cover:'./cover.svg',editableResult:'./editable-results/sample.json'}]}));
  await writeFile(join(generator,'app.py'),'# test app');
  await writeFile(join(generator,'radio_runner.py'),await readFile(new URL('../lrc-generator/radio_runner.py',import.meta.url)));
  const server=createRadioServer(root,{songDirectory:library,syncnoteOptions:{generator,python:process.env.SYNCNOTE_TEST_PYTHON}});
  server.listen(0,'127.0.0.1');await once(server,'listening');
  t.after(async()=>{server.closeAllConnections();if(server.listening)await new Promise(resolve=>server.close(resolve))});
  const url=`http://127.0.0.1:${server.address().port}`;
  const post=(data={},headers={})=>fetch(url+'/__syncnote/open',{method:'POST',headers:{'Content-Type':'application/json','X-Radio-Syncnote':'1',...headers},body:JSON.stringify(data)});
  return {root,generator,library,server,url,post};
}

test('syncnote routes reject cross-origin and malformed requests before starting Python',async t=>{
  const h=await fixture(t);
  assert.deepEqual(await(await fetch(h.url+'/__syncnote')).json(),{available:true});
  assert.equal((await h.post({}, {Origin:'https://elsewhere.example'})).status,403);
  assert.equal((await h.post({}, {'X-Radio-Syncnote':'0'})).status,415);
  assert.equal((await h.post({videoId:'../escape'})).status,400);
  assert.equal((await h.post({videoId:'missing'})).status,400);
  assert.equal((await fetch(h.url+'/generator/app.py')).status,404);
  assert.ok(!(await readdir(h.generator)).includes('.radio'));
});

test('concurrent opens share one owned editor; nonces bind server paths; shutdown stops it',
  {skip:!process.env.SYNCNOTE_TEST_PYTHON},async t=>{
  const h=await fixture(t);
  // An in-flight first publication must not break lookup/listing.
  await mkdir(join(h.library,randomUUID()));
  const responses=await Promise.all([h.post(),h.post({videoId:'sample-recording'})]);
  const values=await Promise.all(responses.map(async r=>{assert.equal(r.status,200);return r.json()}));
  assert.equal(new URL(values[0].url).origin,new URL(values[1].url).origin);
  const requests=await readdir(join(h.generator,'.radio/requests'));assert.equal(requests.length,2);
  for(const value of values){
    const token=new URL(value.url).searchParams.get('radio_session');assert.match(token,/^[a-f0-9]{64}$/);
    const ctx=JSON.parse(await readFile(join(h.generator,'.radio/requests',token+'.json')));
    assert.equal(ctx.library,h.library);assert.equal(ctx.videoId,value.videoId);
    if(ctx.recordId)assert.equal(ctx.recordId,'sample');
  }
  assert.equal((await(await fetch(h.url+'/__songs')).json()).songs.length,0);
  h.server.closeAllConnections();await new Promise(resolve=>h.server.close(resolve));
  let stopped=false;
  for(let i=0;i<50;i++){
    try{await fetch(values[0].url,{signal:AbortSignal.timeout(200)})}catch{stopped=true;break}
    await new Promise(resolve=>setTimeout(resolve,100));
  }
  assert.ok(stopped,'Owned editor must stop with radio');
});
