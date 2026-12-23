import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {readFile} from 'node:fs/promises';
const source=await readFile(new URL('../browser-lyrics.js',import.meta.url),'utf8');
function harness({storage=new Map(),blocked=false,scope='event:1'}={}){
  const context={TextEncoder,window:{radioStorageKey:key=>`${scope}:${key}`},localStorage:{
    getItem:key=>storage.get(key)||null,
    setItem(key,value){if(blocked)throw Error('quota');storage.set(key,value)},
    removeItem(key){if(blocked)throw Error('denied');storage.delete(key)},
  }};
  vm.runInNewContext(source,context);return {api:context.window.RadioLyrics,storage};
}
const track={videoId:'song',audio:'./song.wav',duration:60};
const original='[00:10.00]첫 줄\n[00:15.00]\n[00:20.00]다음 줄';
const edit='[00:11.00]첫 줄\n[00:15.00]\n[00:20.00]다음 줄';

test('LRC round trip preserves instrumental markers, metadata and repeated tags with a global offset',()=>{
  const {api}=harness();
  const value=api.parse('[ti:노래]\n[00:10.00][00:30.00]반복\n[00:20.00]\n[offset:500]',60);
  assert.deepEqual(Array.from(value.rows,row=>[row.time,row.text]),[[10.5,'반복'],[20.5,''],[30.5,'반복']]);
  const result=api.serialize(value.rows,value.metadata,60);
  assert.equal(result,'[ti:노래]\n[00:10.50]반복\n[00:20.50]\n[00:30.50]반복');
  assert.equal(api.formatTime(59.999),'01:00.00');
  assert.equal(api.parseTime('01:00.125'),60.125);
});

test('invalid timestamps, row order and multiline content cannot be exported',()=>{
  const {api}=harness();
  for(const text of ['00:60.00','-00:01.00','abc','0.1'])assert.throws(()=>api.parseTime(text));
  for(const rows of [[{time:-.1,text:'가사'}],[{time:61,text:'가사'}],[{time:2,text:'가사'},{time:1,text:'역순'}],[{time:1,text:'두\n줄'}]])assert.throws(()=>api.serialize(rows,[],60));
  assert.throws(()=>api.parse('[00:10.00]가사\n시간 없는 줄',60));
  assert.throws(()=>api.parse('[00:10.00]가사\n[offset:-11000]',60));
});

test('catalog instrumental markers are retained as timed blank rows without duplicating existing markers',()=>{
  const {api}=harness(),markers=[{after:10,before:20,start:15,text:'첫 줄',next:'다음 줄'}];
  assert.equal(api.withInterludes('[00:10.00]첫 줄\n[00:20.00]다음 줄',markers,60),original);
  assert.equal(api.withInterludes(original,markers,60),original);
});

test('saved timing persists while stale sources, different audio and event revisions cannot inherit it',()=>{
  const {api,storage}=harness();api.save(track,edit,original);
  assert.equal(harness({storage}).api.read(track,original),edit);
  assert.equal(api.read(track,original+'\n[00:40.00]새 줄'),null);
  assert.equal(api.read({...track,audio:'./different.wav'},original),null);
  assert.equal(harness({storage,scope:'event:2'}).api.read(track,original),null);
  api.remove(track);assert.equal(api.read(track,original),null);
});

test('custom audio blob URLs may change across reload without losing edits',()=>{
  const {api}=harness();api.save({...track,audio:'blob:first'},edit,original);
  assert.equal(api.read({...track,audio:'blob:reloaded'},original),edit);
});

test('storage failures keep the previously saved edit and malformed saved data is ignored',()=>{
  const {api,storage}=harness();api.save(track,edit,original);
  const blocked=harness({storage,blocked:true}).api;
  assert.throws(()=>blocked.save(track,original,original),/저장하지 못/);
  assert.throws(()=>blocked.remove(track),/삭제하지 못/);
  assert.equal(api.read(track,original),edit);
  storage.set(api.keyFor(track),'broken');assert.equal(api.read(track,original),null);
});
