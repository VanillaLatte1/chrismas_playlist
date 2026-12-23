import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {readFile} from 'node:fs/promises';

const script=await readFile(new URL('../syncnote.js',import.meta.url),'utf8');
const flush=()=>new Promise(resolve=>setImmediate(resolve));
const response=(data,status=200)=>({ok:status>=200&&status<300,status,json:async()=>data});
function harness({hostname='127.0.0.1',videoId='sample',fetch=async()=>response({available:true})}={}){
  const elements=new Map(),calls=[],editorCalls=[];let paused=0,observer;
  function element(id){
    if(!elements.has(id))elements.set(id,{value:'',hidden:false,disabled:false,textContent:'',attributes:{},listeners:{},
      addEventListener(type,handler){this.listeners[type]=handler},
      emit(type){return this.listeners[type]?.()},
      getAttribute(name){return this[name]??this.attributes[name]??null},
      showModal(){this.open=true},close(){this.open=false;this.emit('close')},
    });
    return elements.get(id);
  }
  element('lyricLeadTrack').value=videoId||'';
  const context={document:{getElementById:element},location:{hostname},URL,AbortSignal,Event,
    MutationObserver:class {constructor(fn){observer=fn}observe(){}},
    window:{RadioPlayer:{pause(){paused++},current:()=>videoId?{videoId}:null},RadioLyricEditor:{open:id=>editorCalls.push(id)},dispatchEvent(){}},
    fetch:async(...args)=>{calls.push(args);return fetch(...args)},
  };
  vm.runInNewContext(script,context);
  return {element,calls,editorCalls,changed:()=>observer(),paused:()=>paused};
}

test('hosted site enables selected-song timing editing without calling the local analysis bridge',async()=>{
  const h=harness({hostname:'example.github.io'});await flush();
  assert.equal(h.element('syncnoteNew').disabled,true);
  assert.equal(h.element('syncnoteEdit').disabled,false);
  await h.element('syncnoteNew').emit('click');
  h.element('lyricLeadTrack').value='chosen';
  await h.element('syncnoteEdit').emit('click');
  assert.deepEqual(h.editorCalls,['chosen']);
  assert.match(h.element('syncnoteStatus').textContent,/새 음원 분석은 로컬/);
  assert.match(h.element('lyricEditHint').textContent,/이 브라우저에 저장/);
  assert.equal(h.calls.length,0);assert.equal(h.paused(),0);
  h.changed();assert.equal(h.element('syncnoteEdit').disabled,false);
});

test('local static server without analysis bridge falls back to web timing editor',async()=>{
  const h=harness({fetch:async()=>response(null,404)});await flush();
  assert.equal(h.element('syncnoteNew').disabled,true);
  assert.equal(h.element('syncnoteEdit').disabled,false);
  await h.element('syncnoteEdit').emit('click');assert.deepEqual(h.editorCalls,['sample']);
  assert.match(h.element('syncnoteStatus').textContent,/로컬 라디오 실행 파일/);
  assert.equal(h.element('syncnoteDialog').open,undefined);
});

test('missing generator exposes the server explanation without enabling controls',async()=>{
  const h=harness({fetch:async()=>response({available:false,error:'통합 버전의 전체 폴더를 사용해 주세요.'})});await flush();
  assert.equal(h.element('syncnoteNew').disabled,true);
  assert.equal(h.element('syncnoteStatus').textContent,'통합 버전의 전체 폴더를 사용해 주세요.');
});

test('connection failure can recover when admin is reopened',async()=>{
  let failed=true;
  const h=harness({fetch:async()=>{if(failed)throw new Error('offline');return response({available:true})}});await flush();
  assert.equal(h.element('syncnoteNew').disabled,true);
  assert.match(h.element('syncnoteStatus').textContent,/연결을 확인하지 못/);
  failed=false;await h.element('fontDialog').emit('radio-admin-open');
  assert.equal(h.element('syncnoteNew').disabled,false);
  assert.equal(h.element('syncnoteEdit').disabled,false);
});

test('empty catalog permits new analysis and enables editing only after a song is added',async()=>{
  const h=harness({videoId:null});await flush();
  assert.equal(h.element('syncnoteNew').disabled,false);
  assert.equal(h.element('syncnoteEdit').disabled,true);
  await h.element('syncnoteEdit').emit('click');assert.equal(h.calls.length,1);
  h.element('lyricLeadTrack').value='imported';h.changed();
  assert.equal(h.element('syncnoteEdit').disabled,false);
});

test('new analysis and selected-song editing open the correct sessions, blocking duplicate clicks',async()=>{
  for(const [id,body] of [['syncnoteNew',{}],['syncnoteEdit',{videoId:'selected'}]]){
    let finish;
    const h=harness({fetch:async url=>url==='./__syncnote'?response({available:true}):new Promise(resolve=>{finish=resolve})});await flush();
    h.element('lyricLeadTrack').value='selected';
    const opening=h.element(id).emit('click');
    assert.equal(h.element('syncnoteDialog').open,true);
    assert.equal(h.element('syncnoteNew').disabled,true);
    assert.equal(h.element('syncnoteEdit').disabled,true);
    await h.element(id).emit('click');assert.equal(h.calls.length,2);
    assert.deepEqual(JSON.parse(h.calls[1][1].body),body);
    finish(response({url:'http://127.0.0.1:8501/?embed=true',videoId:'selected'}));await opening;
    assert.equal(h.element('syncnoteFrame').hidden,false);
    assert.equal(h.element('syncnoteFrame').src,'http://127.0.0.1:8501/?embed=true');
    assert.equal(h.element('syncnoteLoading').hidden,true);
    assert.equal(h.element('syncnoteNew').disabled,false);
    assert.equal(h.paused(),1);
  }
});

test('editor startup errors remain visible and controls are available for retry',async()=>{
  const h=harness({fetch:async url=>url==='./__syncnote'?response({available:true}):response({error:'분석 환경이 설치되어 있지 않습니다.'},400)});await flush();
  await h.element('syncnoteNew').emit('click');
  assert.equal(h.element('syncnoteLoading').textContent,'분석 환경이 설치되어 있지 않습니다.');
  assert.equal(h.element('syncnoteFrame').hidden,true);
  assert.equal(h.element('syncnoteNew').disabled,false);
});
