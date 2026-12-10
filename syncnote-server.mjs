import { access, mkdir, readFile, writeFile } from 'node:fs/promises';
import { join, resolve, basename } from 'node:path';
import { randomBytes, randomUUID } from 'node:crypto';
import { createServer } from 'node:net';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { createWriteStream } from 'node:fs';

const exists=path=>access(path).then(()=>true,()=>false);
const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const json=(response,status,value)=>{response.writeHead(status,{'Content-Type':'application/json; charset=utf-8','Cache-Control':'no-store','X-Content-Type-Options':'nosniff'});response.end(JSON.stringify(value))};
export function localRequest(request){
  const port=request.socket.localPort,host=request.headers.host;
  return ['127.0.0.1','::1','::ffff:127.0.0.1'].includes(request.socket.remoteAddress)&&
    ['127.0.0.1:'+port,'localhost:'+port,'[::1]:'+port].includes(host)&&
    (!request.headers.origin||request.headers.origin===`http://${host}`)&&request.headers['sec-fetch-site']!=='cross-site';
}

export function createSyncnoteBridge(root,library,{generator,python,eventAssets=root}={}){
  let child=null,starting=null,editorUrl=null,closed=false;
  async function home(){
    const choices=[generator,process.env.SYNCNOTE_HOME,join(root,'lrc-generator'),resolve(root,'../../../lrc-generator'),join(root,'syncnote')].filter(Boolean);
    for(const directory of choices)if(await exists(join(directory,'app.py'))&&await exists(join(directory,'radio_runner.py')))return resolve(directory);
    throw new Error('싱크노트를 찾지 못했습니다. 통합 버전의 전체 폴더를 사용해 주세요.');
  }
  async function executable(directory){
    const venv=process.platform==='win32'?['Scripts','python.exe']:['bin','python'];
    const choices=[python,process.env.SYNCNOTE_PYTHON,process.env.LRC_PYTHON,join(directory,'.venv',...venv),
      resolve(directory,'../../lrc-python-url-lrc-1-python/work/.venv',...venv),
      'python3.12','python3.11','python'].filter(Boolean);
    for(const candidate of choices){
      const ok=await new Promise(resolveCheck=>{
        const check=spawn(candidate,['-c','import streamlit, pandas'],{windowsHide:true,stdio:'ignore'});
        const timer=setTimeout(()=>{check.kill();resolveCheck(false)},10000);
        check.once('error',()=>{clearTimeout(timer);resolveCheck(false)});
        check.once('exit',code=>{clearTimeout(timer);resolveCheck(code===0)});
      });
      if(ok)return candidate;
    }
    throw new Error('싱크노트 분석 환경이 설치되어 있지 않습니다. 동봉된 싱크노트 설치 안내를 따라 설치한 뒤 다시 열어 주세요.');
  }
  async function start(directory){
    if(closed)throw new Error('라디오가 종료되었습니다.');
    if(editorUrl&&child?.exitCode===null)return editorUrl;
    if(starting)return starting;
    starting=(async()=>{
      const command=await executable(directory);
      if(closed)throw new Error('라디오가 종료되었습니다.');
      const probe=createServer();probe.listen(0,'127.0.0.1');await once(probe,'listening');
      const port=probe.address().port;await new Promise(resolveClose=>probe.close(resolveClose));
      const url=`http://127.0.0.1:${port}/`;
      const env={...process.env,PYTHONUTF8:'1'};
      if(!env.WHISPERX_PYTHON){
        const venv=process.platform==='win32'?['Scripts','python.exe']:['bin','python'];
        for(const candidate of [join(directory,'.venv-whisperx',...venv),resolve(directory,'../../lrc-python-url-lrc-1-python/work/.venv-whisperx',...venv)]){
          if(await exists(candidate)){env.WHISPERX_PYTHON=candidate;break}
        }
      }
      await mkdir(join(directory,'.radio','logs'),{recursive:true});
      const log=createWriteStream(join(directory,'.radio','logs','editor.log'),{flags:'a'});
      log.on('error',()=>{});
      const owned=spawn(command,['-X','utf8',join(directory,'radio_runner.py'),String(port)],{
        cwd:directory,windowsHide:true,stdio:['pipe','pipe','pipe'],env,
      });
      child=owned;let output='',failure=null;
      owned.stdout.on('data',data=>{output=(output+data).slice(-12000)});
      owned.stderr.on('data',data=>{output=(output+data).slice(-12000)});
      owned.stdout.pipe(log,{end:false});owned.stderr.pipe(log,{end:false});
      owned.on('error',error=>{failure=error});owned.stdin.on('error',()=>{});
      owned.once('exit',()=>{log.end();if(child===owned){child=null;editorUrl=null}});
      for(let i=0;i<150;i++){
        if(closed){owned.stdin.end('stop\n');throw new Error('라디오가 종료되었습니다.')}
        if(failure||owned.exitCode!==null)break;
        if(output.includes(`127.0.0.1:${port}`)){
          try{if((await fetch(url+'_stcore/health',{signal:AbortSignal.timeout(1000)})).ok){editorUrl=url;return url}}catch{}
        }
        await pause(200);
      }
      owned.stdin.end('stop\n');
      throw new Error('싱크노트를 시작하지 못했습니다. 분석 환경과 설치 폴더를 확인한 뒤 다시 시도해 주세요.');
    })();
    try{return await starting}finally{starting=null}
  }
  async function body(request){
    let size=0,text='';for await(const chunk of request){size+=chunk.length;if(size>2048)throw new Error('요청이 너무 큽니다.');text+=chunk}
    return JSON.parse(text||'{}');
  }
  async function handle(request,response){
    const pathname=new URL(request.url,'http://localhost').pathname;
    if(!pathname.startsWith('/__syncnote'))return false;
    if(!localRequest(request)){json(response,403,{error:'이 PC의 라디오에서만 싱크노트를 열 수 있습니다.'});return true}
    if(pathname==='/__syncnote'&&request.method==='GET'){
      try{await home();json(response,200,{available:true})}catch(error){json(response,200,{available:false,error:error.message})}
      return true;
    }
    if(pathname!=='/__syncnote/open'||request.method!=='POST'){json(response,404,{error:'지원하지 않는 요청입니다.'});return true}
    if(request.headers['x-radio-syncnote']!=='1'||request.headers['content-type']!=='application/json'){
      json(response,415,{error:'지원하지 않는 요청 형식입니다.'});return true;
    }
    try{
      const input=await body(request),directory=await home();
      const context={version:1,id:randomUUID(),library:resolve(library),videoId:null};
      context.videoId=`local-${context.id}`;
      if(input.videoId!==undefined){
        if(typeof input.videoId!=='string'||!/^[A-Za-z0-9_-]{1,80}$/.test(input.videoId))throw new Error('곡 식별자가 올바르지 않습니다.');
        const {loadCatalog}=await import('./catalog.mjs');
        const index=loadCatalog(eventAssets).catalog.tracks;
        const builtin=index.find(track=>track.videoId===input.videoId);
        // Find registered overrides before falling back to the bundled recording.
        const {readdir}=await import('node:fs/promises');
        let registered=null;
        for(const entry of await readdir(library,{withFileTypes:true}).catch(error=>error.code==='ENOENT'?[]:Promise.reject(error))){
          if(!entry.isDirectory()||!/^\w{8}-(?:\w{4}-){3}\w{12}$/.test(entry.name))continue;
          let text;
          try{text=await readFile(join(library,entry.name,'song.json'),'utf8')}catch(error){if(error.code==='ENOENT')continue;throw error}
          const meta=JSON.parse(text);
          if((meta.videoId||`local-${entry.name}`)===input.videoId&&meta.recordId){registered={id:entry.name,meta};break}
        }
        if(registered){
          const {id,meta}=registered;
          if(!/^audio-[a-f0-9]{64}\.wav$/.test(meta.audioFile)||!/^review-[a-f0-9]{64}\.json$/.test(meta.reviewFile)||!/^[A-Za-z0-9_-]{1,100}$/.test(meta.recordId))throw new Error('곡 연결 정보를 확인할 수 없습니다.');
          Object.assign(context,{id,videoId:input.videoId,recordId:meta.recordId,resultPath:join(library,id,meta.reviewFile),audioPath:join(library,id,meta.audioFile)});
        }else if(builtin){
          const {lyricResultPaths}=await import('./serve.mjs');
          const resultPath=lyricResultPaths(root,eventAssets).get(new URL(builtin.lrc,'http://localhost').pathname);
          if(!resultPath)throw new Error('이 곡의 분석 결과가 없습니다.');
          Object.assign(context,{videoId:builtin.videoId,recordId:basename(resultPath,'.json'),resultPath,audioPath:join(eventAssets,builtin.audio)});
        }else throw new Error('이 곡은 분석 결과가 없습니다. 싱크노트로 곡 추가에서 먼저 분석해 주세요.');
      }
      const url=await start(directory),id=randomBytes(32).toString('hex');
      const requests=join(directory,'.radio','requests');await mkdir(requests,{recursive:true});
      await writeFile(join(requests,id+'.json'),JSON.stringify(context),{flag:'wx',mode:0o600});
      json(response,200,{url:`${url}?embed=true&radio_session=${id}`,videoId:context.videoId});
    }catch(error){json(response,400,{error:error.code?'곡 연결 정보를 읽지 못했습니다. 전체 실행 폴더를 확인해 주세요.':error.message})}
    return true;
  }
  handle.close=()=>{closed=true;if(child){const owned=child;owned.stdin.end('stop\n');setTimeout(()=>{if(owned.exitCode===null)owned.kill()},3000).unref()}};
  return handle;
}
