import assert from 'node:assert/strict';
import vm from 'node:vm';
import {readFile} from 'node:fs/promises';
const html=await readFile(new URL('../index.html',import.meta.url),'utf8');
const browserLyrics=await readFile(new URL('../browser-lyrics.js',import.meta.url),'utf8');
const script=html.match(/<script>([\s\S]*?)<\/script>/)[1];
const playlistController=html.match(/<script id="playlistOrderController">([\s\S]*?)<\/script>/)[1];
const flush=()=>new Promise(resolve=>setImmediate(resolve));
export const sampleTracks=Array.from({length:3},(_,i)=>({videoId:`sample-${i}`,title:`샘플 ${i+1}`,artist:'테스트',duration:60,audio:`./audio/sample-${i}.wav`,lrc:`./sample-${i}.lrc`,cover:'./covers/placeholder.svg',lyricLeadSeconds:i===1?1:.5,interludes:i===0?[{after:10,before:20,start:15,text:'첫 번째 줄',next:'두 번째 줄'}]:[]}));
export const sampleLrc='[00:10.00]첫 번째 줄\n[00:20.00]두 번째 줄\n[00:30.00]세 번째 줄';
export function harness({storage=new Map(),storageBlocked=false,tracks=sampleTracks,settings={}}={}){
  const elements=new Map([...html.matchAll(/\bid="([^"]+)"/g)].map(([,id])=>[id,{
    textContent:'',value:'0',attributes:{},listeners:{},hidden:false,animations:[],rect:{top:0,height:48},fontSize:30,opacity:.5,
    children:[],append(child){this.children=this.children.filter(item=>item!==child);this.children.push(child)},
    getBoundingClientRect(){return this.rect},
    animate(frames,options){const animation={frames,options,cancelled:false,cancel(){this.cancelled=true}};this.animations.push(animation);return animation},
    style:{writes:0,setProperty(name,value){this[name]=value;this.writes++}},
    setAttribute(name,value){this.attributes[name]=value},
    addEventListener(event,fn){this.listeners[event]=fn},
    emit(event,data={}){return this.listeners[event]?.(data)},
  }]));
  Object.assign(elements.get('lyricPrev'),{rect:{top:100,height:48}});
  Object.assign(elements.get('lyricCurrent'),{rect:{top:160,height:57.6},fontSize:36,opacity:1});
  Object.assign(elements.get('lyricNext'),{rect:{top:230,height:48}});
  const audio=elements.get('audio');
  Object.assign(audio,{currentTime:0,paused:true,duration:172.55542,src:'',playError:null,
    load(){this.currentTime=0;this.paused=true},
    play(){if(this.playError)return Promise.reject(this.playError);this.paused=false;this.emit('play');return Promise.resolve()},
    pause(){this.paused=true;this.emit('pause')},
  });
  const pending=[],frames=new Map(),documentListeners={},windowListeners={};let frameId=0;
  const frame=()=>{const callbacks=[...frames.values()];frames.clear();callbacks.forEach(fn=>fn())};
  const motion={matches:false,listeners:{},addEventListener(name,fn){this.listeners[name]=fn}};
  const context={structuredClone,TextEncoder,AbortSignal,console:{error(){}},
    localStorage:{
      getItem(key){if(storageBlocked)throw new Error('storage blocked');return storage.get(key)??null},
      setItem(key,value){if(storageBlocked)throw new Error('storage blocked');storage.set(key,value)},
      removeItem(key){if(storageBlocked)throw new Error('storage blocked');storage.delete(key)},
    },
    window:{RadioCatalog:{tracks,settings},matchMedia:()=>motion,getComputedStyle:element=>({fontSize:`${element.fontSize}px`,opacity:String(element.opacity)}),
      requestAnimationFrame(fn){frames.set(++frameId,fn);return frameId},cancelAnimationFrame(id){frames.delete(id)},
      addEventListener:(event,fn)=>{windowListeners[event]=fn}},
    document:{createElement:()=>({children:[],attributes:{},listeners:{},
      append(...children){for(const child of children){this.children.push(child);if(child.id)elements.set(child.id,child)}},
      setAttribute(name,value){this.attributes[name]=value},addEventListener(name,fn){this.listeners[name]=fn},emit(name,event={}){return this.listeners[name]?.(event)},
    }),getElementById:id=>{assert.ok(elements.has(id),id);return elements.get(id)},title:'',hidden:false,
      addEventListener:(event,fn)=>{documentListeners[event]=fn}},
    fetch:url=>new Promise((resolve,reject)=>pending.push({url,resolve,reject})),
  };
  vm.createContext(context);vm.runInContext(browserLyrics,context);vm.runInContext(playlistController,context);
  let order;
  context.window.RadioPlaylist.attachControls=options=>{order=options.order};
  vm.runInContext(script,context);
  return {pending,audio,context,motion,frames,frame,order,documentListeners,windowListeners,element:id=>elements.get(id),
    async resolve(index,text){pending[index].resolve({ok:true,text:async()=>text});await flush()},
    async reject(index){pending[index].reject(new Error('test missing LRC'));await flush()},
    tick(){frame();audio.emit('timeupdate')},
  };
}
