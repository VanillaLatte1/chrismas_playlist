(()=>{
  const $=id=>document.getElementById(id),dialog=$('syncnoteDialog'),frame=$('syncnoteFrame');
  let busy=false,lastTarget=undefined,sessionVideoId=null,editorOrigin=null;
  function close(){
    if(editorOrigin)frame.contentWindow?.postMessage({type:'radio:pause-editor'},editorOrigin);
    $('fontDialog').close();
    window.dispatchEvent(new Event('radio-syncnote-closed'));
  }
  $('syncnoteClose').addEventListener('click',()=>dialog.close());
  dialog.addEventListener('close',close);
  async function open(videoId){
    if(busy)return;
    if(!['127.0.0.1','localhost','[::1]'].includes(location.hostname)){
      $('syncnoteStatus').hidden=false;$('syncnoteStatus').textContent='음원 분석은 이 PC의 라디오 실행 파일에서 사용할 수 있어요.';return;
    }
    window.RadioPlayer.pause();dialog.showModal();
    // Keep an editing session and its unsaved work when returning to the same song.
    busy=true;
    try{
      if(lastTarget===videoId&&frame.getAttribute('src')){
        if(videoId)return;
        const saved=await fetch('./__songs',{cache:'no-store',signal:AbortSignal.timeout(10000)});
        if(!saved.ok)throw new Error('저장한 곡을 확인하지 못했습니다. 잠시 후 다시 열어 주세요.');
        if(!(await saved.json()).songs.some(song=>song.videoId===sessionVideoId))return;
      }
      $('syncnoteLoading').hidden=false;$('syncnoteLoading').textContent='싱크노트를 준비하는 중…';frame.hidden=true;$('syncnoteExternal').hidden=true;
      const response=await fetch('./__syncnote/open',{method:'POST',headers:{'Content-Type':'application/json','X-Radio-Syncnote':'1'},
        body:JSON.stringify(videoId?{videoId}:{}),signal:AbortSignal.timeout(90000)});
      const result=await response.json();if(!response.ok)throw new Error(result.error||'싱크노트를 열지 못했습니다.');
      const url=new URL(result.url);if(url.protocol!=='http:'||url.hostname!=='127.0.0.1')throw new Error('싱크노트 연결 주소가 올바르지 않습니다.');
      editorOrigin=url.origin;lastTarget=videoId;sessionVideoId=result.videoId;frame.src=url.href;frame.hidden=false;
      $('syncnoteExternal').href=url.href;$('syncnoteExternal').hidden=false;$('syncnoteLoading').hidden=true;
    }catch(error){$('syncnoteLoading').hidden=false;$('syncnoteLoading').textContent=error.name==='TimeoutError'?'싱크노트를 여는 데 시간이 걸리고 있습니다. 잠시 후 다시 시도해 주세요.':error.message}
    finally{busy=false}
  }
  $('syncnoteNew').addEventListener('click',()=>open());
  $('syncnoteEdit').addEventListener('click',()=>open($('lyricLeadTrack').value||window.RadioPlayer.current().videoId));
})();
