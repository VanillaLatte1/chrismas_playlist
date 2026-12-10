import test from 'node:test';
import assert from 'node:assert/strict';
import {writeFile} from 'node:fs/promises';
import {join} from 'node:path';
import {once} from 'node:events';
import {createRadioServer} from '../serve.mjs';
import {fixture} from './event-fixture.mjs';
test('event lyric edits are live and audio ranges do not expose private results',async t=>{
 const h=await fixture(t),server=createRadioServer(h.source,{eventAssets:h.assets});server.listen(0,'127.0.0.1');await once(server,'listening');t.after(async()=>{server.closeAllConnections();await new Promise(r=>server.close(r))});const origin=`http://127.0.0.1:${server.address().port}`;
 assert.equal(await(await fetch(origin+'/sample-0.lrc')).text(),'[00:10.00]테스트 가사');await writeFile(join(h.assets,'sample-0.lrc'),'[00:11.00]수정 가사');const edited=await fetch(origin+'/sample-0.lrc');assert.equal(edited.headers.get('cache-control'),'no-store');assert.match(await edited.text(),/11.00/);
 const range=await fetch(origin+'/audio/sample-0.wav',{headers:{Range:'bytes=0-3'}});assert.equal(range.status,206);assert.equal(await range.text(),'RIFF');assert.equal((await fetch(origin+'/audio/sample-0.wav',{headers:{Range:'bytes=999-'}})).status,416);
 for(const path of ['/event.json','/.env','/editable-results/sample.json'])assert.equal((await fetch(origin+path)).status,404);
});
