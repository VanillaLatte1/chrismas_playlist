import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import { readFile } from 'node:fs/promises';

const html=await readFile(new URL('../index.html',import.meta.url),'utf8');
const controller=html.match(/<script id="playlistOrderController">([\s\S]*?)<\/script>/)[1];
const key='christmas-radio-playlist-order-v1';
function model({saved=null,blocked=false,defaults,storage=new Map(saved===null?[]:[[key,saved]])}={}){
  const context={window:{RadioCatalog:{settings:{playlistOrder:defaults}}},localStorage:{
    getItem(name){if(blocked)throw new Error('blocked');return storage.get(name)??null},
    setItem(name,value){if(blocked)throw new Error('blocked');storage.set(name,value)},
  }};
  vm.runInNewContext(controller,context);
  return {order:context.window.RadioPlaylist.createOrder(defaults||['a','b','c','d']),storage};
}

test('published default changes replace older personal orders without changing other preferences',()=>{
  const storage=new Map([[key,'["d","c","b","a"]'],['lyric-leads','{"a":1.2}'],['browser-lyrics','saved timing'],['theme','forest']]);
  const untouched=[...storage].filter(([name])=>name!==key);
  const first=model({defaults:['a','b','c','d'],storage});
  assert.deepEqual([...first.order.ids],['a','b','c','d']);
  first.order.move('d',0);
  assert.deepEqual([...model({defaults:['a','b','c','d'],storage}).order.ids],['d','a','b','c']);
  const updated=model({defaults:['c','a','b'],storage});
  assert.deepEqual([...updated.order.ids],['c','a','b']);
  updated.order.move('b',0);
  assert.deepEqual([...model({defaults:['c','a','b'],storage}).order.ids],['b','c','a']);
  assert.deepEqual([...storage].filter(([name])=>name!==key),untouched);
});

test('moves in both directions persist stable IDs and report only actual changes',()=>{
  const {order,storage}=model(),changes=[];order.subscribe(change=>changes.push(change));
  assert.ok(order.move('a',2));assert.deepEqual([...order.ids],['b','c','a','d']);
  assert.ok(order.move('d',0));assert.deepEqual([...order.ids],['d','b','c','a']);
  assert.deepEqual(JSON.parse(storage.get(key)),['d','b','c','a']);
  assert.equal(changes.length,2);assert.equal(changes[1].id,'d');assert.equal(changes[1].saved,true);
  assert.equal(order.move('d',0),false);assert.equal(changes.length,2);
  assert.deepEqual([...model({saved:storage.get(key)}).order.ids],['d','b','c','a']);
});

test('restored orders discard unknown and duplicate IDs, and append newly available songs',()=>{
  const {order}=model({saved:'["c","obsolete","c","a",null,17]'});
  assert.deepEqual([...order.ids],['c','a','b','d']);
  const copy=order.ids;copy.pop();assert.equal(order.ids.length,4);
});

test('malformed saved orders use the default playlist',()=>{
  for(const saved of ['not JSON','null','{}','"a"','42']){
    assert.deepEqual([...model({saved}).order.ids],['a','b','c','d']);
  }
});

test('invalid moves leave the list and storage untouched',()=>{
  const {order,storage}=model();
  for(const [id,to] of [['missing',0],['a',-1],['a',4],['a',1.5],['a','1']])assert.equal(order.move(id,to),false);
  assert.deepEqual([...order.ids],['a','b','c','d']);assert.equal(storage.size,0);
});

test('blocked storage permits in-memory reordering and reports that it was not saved',()=>{
  const {order}=model({blocked:true});let result;order.subscribe(change=>{result=change});
  assert.ok(order.move('c',0));assert.deepEqual([...order.ids],['c','a','b','d']);
  assert.equal(result.saved,false);
});
