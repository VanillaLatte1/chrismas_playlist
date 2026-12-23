import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile,readdir,writeFile,rm} from 'node:fs/promises';
import {join} from 'node:path';
import {exportRadioSite} from '../scripts/export-site.mjs';
import {loadCatalog,catalogScript} from '../catalog.mjs';
import {fixture} from './event-fixture.mjs';
test('published catalog changes receive a fresh script URL while identical catalogs keep it',async t=>{
 const h=await fixture(t);
 await writeFile(join(h.source,'index.html'),'<script src="./playlist-data.js"></script>');
 const scriptUrl=async output=>(await readFile(join(output,'index.html'),'utf8')).match(/src="([^"]+)"/)[1];
 await exportRadioSite(h.output,{source:h.source,eventAssets:h.assets});
 const first=await scriptUrl(h.output);assert.match(first,/^\.\/playlist-data\.js\?v=[a-f0-9]{16}$/);
 const repeat=join(h.root,'repeat');await exportRadioSite(repeat,{source:h.source,eventAssets:h.assets});
 assert.equal(await scriptUrl(repeat),first);
 h.manifest.tracks[0].title='Updated playlist';await writeFile(join(h.assets,'event.json'),JSON.stringify(h.manifest));
 const changed=join(h.root,'changed');await exportRadioSite(changed,{source:h.source,eventAssets:h.assets});
 assert.notEqual(await scriptUrl(changed),first);
 assert.match(await readFile(join(changed,'playlist-data.js'),'utf8'),/Updated playlist/);
});
test('empty public export and event export expose only playback assets',async t=>{
 const h=await fixture(t);await exportRadioSite(h.output,{source:h.source});assert.match(await readFile(join(h.output,'playlist-data.js'),'utf8'),/"tracks":\[\]/);assert.ok(!(await readdir(h.output)).includes('audio'));
 const output=join(h.root,'event-site');await exportRadioSite(output,{source:h.source,eventAssets:h.assets});assert.equal(await readFile(join(output,'sample-0.lrc'),'utf8'),'[00:10.00]테스트 가사');
 const data=await readFile(join(output,'playlist-data.js'),'utf8');assert.match(data,/"playbackMode":"single"/);assert.doesNotMatch(data,/editableResult|PRIVATE/);
 for(const path of ['editable-results','.env','event.json','serve.mjs'])assert.ok(!(await readdir(output)).includes(path));
});
test('export fails on missing assets, unresolved LFS audio and existing output directories',async t=>{
 const h=await fixture(t);await writeFile(join(h.assets,'audio/sample-0.wav'),'version https://git-lfs.github.com/spec/v1\n');await assert.rejects(exportRadioSite(h.output,{source:h.source,eventAssets:h.assets}),/git lfs pull/);await assert.rejects(exportRadioSite(h.output,{source:h.source,eventAssets:h.assets}),{code:'EEXIST'});await rm(join(h.assets,'sample-0.lrc'));assert.throws(()=>loadCatalog(h.assets),/ENOENT/);
});
test('manifest validation rejects traversal, duplicate IDs, bad order and invalid lead',async t=>{
 const h=await fixture(t);for(const change of [m=>m.tracks[0].audio='../secret.wav',m=>m.tracks.push(m.tracks[0]),m=>m.settings.playlistOrder=['missing'],m=>m.tracks[0].lyricLeadSeconds=9]){const m=structuredClone(h.manifest);change(m);await writeFile(join(h.assets,'event.json'),JSON.stringify(m));assert.throws(()=>loadCatalog(h.assets));}
 assert.doesNotMatch(catalogScript({tracks:[{title:'</script><script>alert(1)</script>'}]}),/<\/script>/);
});
