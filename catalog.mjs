import { existsSync, readFileSync, realpathSync } from 'node:fs';
import { resolve, relative, sep } from 'node:path';

export const emptyCatalog={version:1,id:'music-room',revision:'1',settings:{appearance:{family:'minimal'},playbackMode:'all',font:'pretendard',snow:false},tracks:[]};
const types={'.wav':'audio/wav','.mp3':'audio/mpeg','.m4a':'audio/mp4','.ogg':'audio/ogg','.flac':'audio/flac','.aac':'audio/aac','.webm':'audio/webm','.lrc':'text/plain; charset=utf-8','.svg':'image/svg+xml','.jpg':'image/jpeg','.jpeg':'image/jpeg','.png':'image/png','.json':'application/json; charset=utf-8'};
const audioTypes=Object.keys(types).filter(ext=>types[ext].startsWith('audio/'));
export function assetPath(directory,path){
  if(typeof path!=='string'||!/^\.\/[A-Za-z0-9_./-]+$/.test(path)||path.split('/').some(part=>part==='..'||part===''))throw Error('Invalid event asset path');
  const base=realpathSync(directory),target=realpathSync(resolve(base,path));
  const child=relative(base,target);
  if(!child||child==='..'||child.startsWith('..'+sep)||resolve(base,child)!==target)throw Error('Event asset outside directory');
  return target;
}
export function loadCatalog(directory,{required=false}={}){
  const path=resolve(directory,'event.json');
  if(!existsSync(path)){if(required)throw Error('Missing event.json');return {catalog:structuredClone(emptyCatalog),files:new Map(),results:new Map()};}
  const input=JSON.parse(readFileSync(path,'utf8'));
  if(input.version!==1||!Array.isArray(input.tracks)||!input.tracks.length||input.tracks.length>200||typeof input.id!=='string'||typeof input.revision!=='string'||!/^[-\w]{1,80}$/.test(input.id)||!/^[-\w]{1,80}$/.test(input.revision))throw Error('Invalid event manifest');
  const files=new Map(),results=new Map(),ids=new Set();
  function add(path,extensions){
    const extension=path?.slice(path.lastIndexOf('.')).toLowerCase();
    if(!extensions.includes(extension))throw Error('Unsupported event asset type');
    const local=assetPath(directory,path);
    files.set('/'+path.slice(2),[local,types[extension]]);return path;
  }
  const tracks=input.tracks.map(track=>{
    if(typeof track.videoId!=='string'||!/^[-\w]{1,80}$/.test(track.videoId)||ids.has(track.videoId)||typeof track.title!=='string'||!track.title.trim()||typeof track.artist!=='string'||!Number.isFinite(track.duration)||track.duration<=0)throw Error('Invalid or duplicate event track');
    ids.add(track.videoId);
    const lead=track.lyricLeadSeconds??.5;
    if(!Number.isFinite(lead)||lead< -3||lead>3||Math.abs(lead*10-Math.round(lead*10))>1e-7)throw Error('Invalid lyric lead');
    const out={videoId:track.videoId,title:track.title,artist:track.artist,duration:track.duration,lyricLeadSeconds:lead,
      audio:add(track.audio,audioTypes),lrc:add(track.lrc,['.lrc']),cover:add(track.cover,['.svg','.jpg','.jpeg','.png']),coverAlt:track.coverAlt||track.title};
    if(track.review)out.review=add(track.review,['.json']);
    if(track.editableResult)results.set('/'+track.lrc.slice(2),assetPath(directory,track.editableResult));
    out.interludes=(track.interludes||[]).map(item=>{
      if(![item.after,item.before,item.start].every(Number.isFinite)||item.start<=item.after||item.start>=item.before||typeof item.text!=='string'||typeof item.next!=='string')throw Error('Invalid interlude');
      return {after:item.after,before:item.before,start:item.start,text:item.text,next:item.next};
    });return out;
  });
  for(const path of input.extraAssets||[])add(path,['.svg','.jpg','.jpeg','.png']);
  const settings=input.settings||{};
  if(typeof settings!=='object'||Array.isArray(settings))throw Error('Invalid event settings');
  if(settings.playbackMode!==undefined&&!['single','all'].includes(settings.playbackMode))throw Error('Invalid playback mode');
  const targets=settings.meditationTrackIds;
  if(settings.meditationAudio!==undefined)add(settings.meditationAudio,audioTypes);
  if(targets!==undefined&&(!Array.isArray(targets)||new Set(targets).size!==targets.length||targets.some(id=>!ids.has(id))))throw Error('Invalid meditation tracks');
  if(settings.font!==undefined&&!['pretendard','busan','levelup','heejoy'].includes(settings.font))throw Error('Invalid event font');
  if(settings.snow!==undefined&&typeof settings.snow!=='boolean')throw Error('Invalid snow preference');
  if(settings.appearance!==undefined&&(!settings.appearance||typeof settings.appearance!=='object'||!['christmas','cafe','night','forest','minimal'].includes(settings.appearance.family)))throw Error('Invalid event atmosphere');
  if(settings.playlistOrder){
    if(!Array.isArray(settings.playlistOrder)||settings.playlistOrder.length!==ids.size||new Set(settings.playlistOrder).size!==ids.size||settings.playlistOrder.some(id=>!ids.has(id)))throw Error('Invalid playlist order');
    tracks.sort((a,b)=>settings.playlistOrder.indexOf(a.videoId)-settings.playlistOrder.indexOf(b.videoId));
  }
  return {catalog:{version:1,id:input.id,revision:input.revision,settings,tracks},files,results};
}
export function catalogScript(catalog){
  return 'window.RadioCatalog = '+JSON.stringify(catalog).replaceAll('<','\\u003c')+';\n'+
    'window.radioStorageKey = key => `radio:${window.RadioCatalog.id}:${window.RadioCatalog.revision}:${key}`;\n';
}
