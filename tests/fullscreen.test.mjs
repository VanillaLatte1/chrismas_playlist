import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import { readFile } from 'node:fs/promises';

const html=await readFile(new URL('../index.html',import.meta.url),'utf8');
const browserLyrics=await readFile(new URL('../browser-lyrics.js',import.meta.url),'utf8');
const playback=html.match(/<script>([\s\S]*?)<\/script>/)[1];
const playlistController=html.match(/<script id="playlistOrderController">([\s\S]*?)<\/script>/)[1];
const fullscreen=html.match(/<script id="fullscreenController">([\s\S]*?)<\/script>/)[1];
const flush=()=>new Promise(resolve=>setImmediate(resolve));

async function harness(mode='native',trackIndex=0){
  const elements=new Map([...html.matchAll(/\bid="([^"]+)"/g)].map(([,id])=>[id,{
    textContent:'',value:'0',attributes:{},listeners:{},hidden:false,
    children:[],append(child){this.children=this.children.filter(item=>item!==child);this.children.push(child)},
    style:{setProperty(name,value){this[name]=value}},
    setAttribute(name,value){this.attributes[name]=value},
    addEventListener(event,fn){this.listeners[event]=fn},
    emit(event,data={}){return this.listeners[event]?.(data)},
    focus(){this.focused=true},
  }]));
  const audio=elements.get('audio');
  Object.assign(audio,{currentTime:0,paused:true,loads:0,
    load(){this.currentTime=0;this.paused=true;this.loads++},
    play(){this.paused=false;this.emit('play');return Promise.resolve()},
    pause(){this.paused=true;this.emit('pause')},
  });
  const classes=new Set(),listeners={};
  const root={classList:{toggle(name,on){on?classes.add(name):classes.delete(name)}}};
  const document={documentElement:root,fullscreenEnabled:mode!=='disabled',fullscreenElement:null,
    createElement:()=>({children:[],attributes:{},listeners:{},append(...children){for(const child of children){this.children.push(child);if(child.id)elements.set(child.id,child)}},setAttribute(n,v){this.attributes[n]=v},addEventListener(n,f){this.listeners[n]=f},emit(n,e={}){return this.listeners[n]?.(e)}}),
    getElementById:id=>elements.get(id),addEventListener:(event,fn)=>{listeners[event]=fn}};
  const window={RadioCatalog:{tracks:Array.from({length:8},(_,i)=>({videoId:`test-${i}`,title:'샘플',artist:'테스트',audio:'./sample.wav',lrc:'./sample.lrc',cover:'./covers/placeholder.svg',duration:60,lyricLeadSeconds:[5,7].includes(i)?1:.5}))},scrollY:160,scrollTo(x,y){this.scrollY=y},matchMedia:()=>({matches:false,addEventListener(){}}),
    requestAnimationFrame(){return 1},cancelAnimationFrame(){},addEventListener(){}};
  let completeRequest;
  const enterNative=()=>{document.fullscreenElement=root;listeners.fullscreenchange()};
  if(mode!=='missing')root.requestFullscreen=async()=>{
    if(mode==='rejected')throw new Error('fullscreen denied');
    if(mode==='delayed')await new Promise(resolve=>{completeRequest=resolve});
    enterNative();
  };
  document.exitFullscreen=async()=>{document.fullscreenElement=null;listeners.fullscreenchange()};
  const context=vm.createContext({document,window,console,structuredClone,TextEncoder,AbortSignal,setInterval(){},
    fetch:async url=>({ok:true,text:async()=>'[00:10.00]첫 번째 가사\n[00:40.00]두 번째 가사\n[00:50.00]세 번째 가사'})});
  vm.runInContext(browserLyrics,context);vm.runInContext(playlistController,context);window.RadioPlaylist.attachControls=()=>{};
  vm.runInContext(playback,context);vm.runInContext(fullscreen,context);await flush();
  if(trackIndex){elements.get(`track${trackIndex}`).emit('click');await flush()}
  audio.currentTime=43;await audio.play();audio.emit('timeupdate');
  return {audio,document,window,root,classes,button:elements.get('fullscreenButton'),
    element:id=>elements.get(id),event:(type,data={})=>listeners[type](data),
    completeRequest:()=>completeRequest()};
}

test('fullscreen opens and Escape closes without restarting audio or losing lyrics',async()=>{
  const h=await harness();await h.button.emit('click');
  assert.equal(h.document.fullscreenElement,h.root);assert.ok(h.classes.has('singing-mode'));
  assert.equal(h.button.attributes['aria-pressed'],'true');assert.equal(h.button.attributes['aria-label'],'전체화면 닫기');
  assert.equal(h.element('lyricCurrent').textContent,'두 번째 가사');
  assert.ok(h.element('playerPanel').focused);
  h.window.scrollY=0;h.event('keydown',{key:'Escape'});await flush();
  assert.equal(h.document.fullscreenElement,null);assert.ok(!h.classes.has('singing-mode'));
  assert.equal(h.button.attributes['aria-pressed'],'false');assert.ok(h.button.focused);assert.equal(h.window.scrollY,160);
  assert.equal(h.audio.loads,1);assert.equal(h.audio.currentTime,43);assert.equal(h.audio.paused,false);
});

for(const mode of ['native','missing']){
  test(`${mode} fullscreen closes with the X button without interrupting playback`,async()=>{
    const h=await harness(mode);await h.button.emit('click');
    assert.ok(h.classes.has('singing-mode'));
    assert.equal(h.button.attributes['aria-label'],'전체화면 닫기');
    await h.button.emit('click');
    assert.equal(h.document.fullscreenElement,null);assert.ok(!h.classes.has('singing-mode'));
    assert.equal(h.button.attributes['aria-label'],'전체화면 가사 보기');
    assert.equal(h.audio.loads,1);assert.equal(h.audio.currentTime,43);assert.equal(h.audio.paused,false);
  });
}

for(const [trackIndex,lead] of [[0,.5],[5,1],[7,1]]){
test(`fullscreen and normal mode share track ${trackIndex+1}'s ${lead} second lyric lead`,async()=>{
  const h=await harness('native',trackIndex),loads=h.audio.loads;
  h.audio.currentTime=40-lead-.001;h.audio.emit('timeupdate');
  assert.equal(h.element('lyricCurrent').textContent,'첫 번째 가사');
  h.audio.currentTime=40-lead;h.audio.emit('timeupdate');
  assert.equal(h.element('lyricCurrent').textContent,'두 번째 가사');
  await h.button.emit('click');
  assert.equal(h.element('lyricCurrent').textContent,'두 번째 가사');
  h.audio.currentTime=50-lead-.001;h.audio.emit('timeupdate');
  assert.equal(h.element('lyricCurrent').textContent,'두 번째 가사');
  h.audio.currentTime=50-lead;h.audio.emit('timeupdate');
  assert.equal(h.element('lyricCurrent').textContent,'세 번째 가사');
  h.event('keydown',{key:'Escape'});await flush();
  assert.equal(h.element('lyricCurrent').textContent,'세 번째 가사');
  assert.equal(h.audio.currentTime,50-lead);assert.equal(h.audio.loads,loads);
});
}

test('browser-initiated fullscreen exit restores normal mode',async()=>{
  const h=await harness();await h.button.emit('click');
  h.document.fullscreenElement=null;h.event('fullscreenchange');
  assert.ok(!h.classes.has('singing-mode'));assert.equal(h.button.attributes['aria-label'],'전체화면 가사 보기');
  assert.equal(h.audio.currentTime,43);assert.equal(h.audio.paused,false);
});

test('a custom admin lead stays in effect across fullscreen without restarting audio',async()=>{
  const h=await harness(),loads=h.audio.loads;
  h.audio.currentTime=38;h.audio.emit('timeupdate');
  assert.equal(h.element('lyricCurrent').textContent,'첫 번째 가사');
  h.element('lyricLeadValue').value='2';h.element('lyricLeadSave').emit('click');
  assert.equal(h.element('lyricCurrent').textContent,'두 번째 가사');
  await h.button.emit('click');assert.equal(h.element('lyricCurrent').textContent,'두 번째 가사');
  h.audio.currentTime=48;h.audio.emit('timeupdate');assert.equal(h.element('lyricCurrent').textContent,'세 번째 가사');
  h.event('keydown',{key:'Escape'});await flush();
  assert.equal(h.element('lyricCurrent').textContent,'세 번째 가사');
  assert.equal(h.audio.currentTime,48);assert.equal(h.audio.loads,loads);assert.equal(h.audio.paused,false);
});

for(const mode of ['missing','disabled','rejected']){
  test(`${mode} native fullscreen falls back to an Escape-dismissable lyric view`,async()=>{
    const h=await harness(mode);await h.button.emit('click');
    assert.equal(h.document.fullscreenElement,null);assert.ok(h.classes.has('singing-mode'));
    h.event('keydown',{key:'Escape'});await flush();
    assert.ok(!h.classes.has('singing-mode'));assert.ok(h.button.focused);
    assert.equal(h.audio.currentTime,43);assert.equal(h.audio.paused,false);
  });
}

test('closing while the native request is pending does not reopen fullscreen',async()=>{
  const h=await harness('delayed');const entering=h.button.emit('click');
  h.event('keydown',{key:'Escape'});assert.ok(!h.classes.has('singing-mode'));
  h.completeRequest();await entering;
  assert.equal(h.document.fullscreenElement,null);assert.ok(!h.classes.has('singing-mode'));
  assert.equal(h.audio.loads,1);assert.equal(h.audio.currentTime,43);
});

test('a rejected exit can be retried with Escape',async()=>{
  const h=await harness();await h.button.emit('click');const exit=h.document.exitFullscreen;
  h.document.exitFullscreen=async()=>{throw new Error('temporarily rejected')};
  h.event('keydown',{key:'Escape'});await flush();assert.ok(h.classes.has('singing-mode'));
  assert.equal(h.button.attributes['aria-label'],'전체화면 닫기');
  h.document.exitFullscreen=exit;h.event('keydown',{key:'Escape'});await flush();
  assert.ok(!h.classes.has('singing-mode'));assert.equal(h.document.fullscreenElement,null);
});
