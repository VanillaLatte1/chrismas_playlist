import { mkdir, open, readFile, readdir, rename, rm, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { randomUUID } from 'node:crypto';

const maxAudio=200*1024*1024, maxMetadata=2*1024*1024+4096;
const idPattern=/^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/;
const types=new Set(['audio/mpeg','audio/wav','audio/mp4','audio/ogg','audio/flac','audio/aac','audio/webm']);
function json(response,status,value){
  response.writeHead(status,{'Content-Type':'application/json; charset=utf-8','Cache-Control':'no-store','X-Content-Type-Options':'nosniff'});
  response.end(JSON.stringify(value));
}
function validate(value){
  if(!value||typeof value.title!=='string'||!value.title.trim()||value.title.length>120||
    typeof value.artist!=='string'||!value.artist.trim()||value.artist.length>120||
    !types.has(value.type)||!Number.isFinite(value.duration)||value.duration<=0||
    !Number.isSafeInteger(value.audioBytes)||value.audioBytes<=0||value.audioBytes>maxAudio||
    typeof value.lrcText!=='string'||Buffer.byteLength(value.lrcText)>2*1024*1024)
    throw new Error('곡 정보 또는 파일 크기가 올바르지 않습니다.');
  const meta={title:value.title.trim(),artist:value.artist.trim(),type:value.type,duration:value.duration,audioBytes:value.audioBytes,lrcText:value.lrcText,addedAt:Number.isSafeInteger(value.addedAt)?value.addedAt:0};
  if(value.recordId){
    if(!/^[A-Za-z0-9_-]{1,100}$/.test(value.recordId)||!/^audio-[a-f0-9]{64}\.wav$/.test(value.audioFile)||
      !/^review-[a-f0-9]{64}\.json$/.test(value.reviewFile)||!/^([A-Za-z0-9_-]{11}|local-[a-f0-9-]{36})$/.test(value.videoId)||
      !/^[a-f0-9]{64}$/.test(value.revision))throw new Error('싱크노트 연결 정보가 올바르지 않습니다.');
    const review=value.reviewStatus;
    if(!review||['total','confirmed','pending','excluded'].some(key=>!Number.isSafeInteger(review[key])||review[key]<0)||
      review.total!==review.confirmed+review.pending+review.excluded)throw new Error('가사 검토 정보가 올바르지 않습니다.');
    Object.assign(meta,{recordId:value.recordId,audioFile:value.audioFile,reviewFile:value.reviewFile,videoId:value.videoId,revision:value.revision,reviewStatus:value.reviewStatus});
  }
  return meta;
}
function track(id,value){
  const videoId=value.videoId||`local-${id}`;
  return {videoId,custom:videoId.startsWith('local-'),title:value.title,artist:value.artist,duration:value.duration,addedAt:value.addedAt,
    audio:`./__songs/${id}/audio`,lrcText:value.lrcText,lyricLeadSeconds:value.recordId?0.5:0,
    ...(value.recordId?{syncnote:true,revision:value.revision,reviewStatus:value.reviewStatus}: {})};
}

// Enabled only by the local launcher/server, never by the public static export.
export function createSongLibrary(directory){
  return async function handle(request,response){
    const pathname=new URL(request.url,'http://localhost').pathname;
    if(!pathname.startsWith('/__songs'))return false;
    const host=request.headers.host,port=request.socket.localPort;
    const local=['127.0.0.1','::1','::ffff:127.0.0.1'].includes(request.socket.remoteAddress);
    if(!local||!['127.0.0.1:'+port,'localhost:'+port,'[::1]:'+port].includes(host)||
      (request.headers.origin&&request.headers.origin!==`http://${host}`)||request.headers['sec-fetch-site']==='cross-site'){
      json(response,403,{error:'이 PC의 라디오에서만 사용할 수 있습니다.'});return true;
    }
    try{
      if(pathname==='/__songs'&&request.method==='GET'){
        let entries=[];
        try{entries=await readdir(directory,{withFileTypes:true})}catch(error){if(error.code!=='ENOENT')throw error}
        const songs=[];
        for(const entry of entries.filter(entry=>entry.isDirectory()&&idPattern.test(entry.name))){
          let text;
          try{text=await readFile(join(directory,entry.name,'song.json'),'utf8')}catch(error){if(error.code==='ENOENT')continue;throw error}
          const meta=validate(JSON.parse(text));
          songs.push(track(entry.name,meta));
        }
        json(response,200,{storage:'local-folder',songs});return true;
      }
      if(pathname==='/__songs'&&request.method==='POST'){
        if(request.headers['x-radio-library']!=='1'||request.headers['content-type']!=='application/octet-stream'){
          json(response,415,{error:'지원하지 않는 저장 요청입니다.'});return true;
        }
        const length=Number(request.headers['content-length']);
        if(!Number.isSafeInteger(length)||length<5||length>maxAudio+maxMetadata+4){
          json(response,413,{error:'음원은 200 MB, 가사는 2 MB까지 추가할 수 있습니다.'});return true;
        }
        const id=randomUUID(),temporary=join(directory,`.pending-${id}`);
        let handle,buffer=Buffer.alloc(0),metaSize=null,meta=null,audioBytes=0,received=0;
        try{
          await mkdir(temporary,{recursive:true});
          handle=await open(join(temporary,'audio'),'wx');
          for await(const chunk of request){
            received+=chunk.length;
            if(received>length)throw new Error('파일 크기가 올바르지 않습니다.');
            let audioChunk=chunk;
            if(!meta){
              buffer=Buffer.concat([buffer,chunk]);
              if(metaSize===null&&buffer.length>=4){metaSize=buffer.readUInt32BE(0);if(metaSize<2||metaSize>maxMetadata)throw new Error('곡 정보가 너무 큽니다.')}
              if(metaSize===null||buffer.length<metaSize+4)continue;
              const incoming=JSON.parse(buffer.subarray(4,metaSize+4).toString('utf8'));
              // Browser uploads cannot impersonate a registered/built-in song.
              if(incoming.recordId)throw new Error('분석한 곡은 싱크노트에서 저장하세요.');
              meta=validate(incoming);
              audioChunk=buffer.subarray(metaSize+4);buffer=Buffer.alloc(0);
            }
            audioBytes+=audioChunk.length;
            if(audioBytes>meta.audioBytes)throw new Error('음원 파일 크기가 다릅니다.');
            await handle.writeFile(audioChunk);
          }
          if(!meta||received!==length||audioBytes!==meta.audioBytes)throw new Error('파일 전송이 완료되지 않았습니다.');
          meta.addedAt=Date.now();
          await handle.close();handle=null;
          await writeFile(join(temporary,'song.json'),JSON.stringify(meta));
          await rename(temporary,join(directory,id));
          json(response,201,{song:track(id,meta)});
        }finally{
          await handle?.close();
          // This path is generated here, never taken from a client filename.
          await rm(temporary,{recursive:true,force:true});
        }
        return true;
      }
      const match=/^\/__songs\/([^/]+)\/audio$/.exec(pathname);
      if(match&&idPattern.test(match[1])&&['GET','HEAD'].includes(request.method)){
        const meta=validate(JSON.parse(await readFile(join(directory,match[1],'song.json'),'utf8')));
        return {file:[join(directory,match[1],meta.audioFile||'audio'),meta.type]};
      }
      json(response,404,{error:'곡을 찾을 수 없습니다.'});
    }catch(error){
      if(!response.headersSent)json(response,error.code==='ENOENT'?404:400,{error:error.code?'곡을 저장하거나 읽지 못했습니다. 폴더 권한과 여유 공간을 확인해 주세요.':error.message});
      else response.destroy();
    }
    return true;
  };
}
