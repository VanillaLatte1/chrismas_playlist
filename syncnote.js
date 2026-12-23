(()=>{
  const $=id=>document.getElementById(id),dialog=$('syncnoteDialog'),frame=$('syncnoteFrame');
  const newButton=$('syncnoteNew'),editButton=$('syncnoteEdit'),picker=$('lyricLeadTrack'),status=$('syncnoteStatus');
  const local=['127.0.0.1','localhost','[::1]'].includes(location.hostname);
  let busy=false,available=false,checking=null,lastTarget=undefined,sessionVideoId=null,editorOrigin=null;
  const selectedId=()=>picker.value||window.RadioPlayer.current()?.videoId;
  function updateButtons(){
    newButton.disabled=!available||busy;
    editButton.disabled=busy||!selectedId();
    $('lyricEditHint').textContent=available?'선택한 곡의 분석 결과를 싱크노트에서 편집할 수 있어요.':'웹에서도 가사 타이밍을 편집할 수 있어요. 수정 내용은 이 브라우저에 저장돼요.';
  }
  function message(text){status.hidden=!text;status.textContent=text}
  async function checkAvailability(){
    if(!local){
      message('새 음원 분석은 로컬 라디오 실행 파일에서 사용할 수 있어요. 기존 곡의 싱크 편집과 완성된 파일 추가는 웹에서도 가능해요.');
      updateButtons();return;
    }
    if(checking)return checking;
    available=false;updateButtons();message('싱크노트 연결을 확인하는 중…');
    checking=(async()=>{
      try{
        const response=await fetch('./__syncnote',{cache:'no-store',signal:AbortSignal.timeout(10000)});
        if(response.status===404){message('싱크노트를 연결하려면 로컬 라디오 실행 파일로 열어 주세요. 완성된 파일은 아래에서 바로 추가할 수 있어요.');return}
        if(!response.ok)throw new Error();
        const result=await response.json();
        available=result.available===true;
        message(available?'음원을 분석해 새 곡을 추가하거나, 분석한 곡의 가사 싱크를 편집하세요.':result.error||'싱크노트를 찾지 못했습니다. 통합 버전의 전체 폴더로 실행해 주세요.');
      }catch{
        message('싱크노트 연결을 확인하지 못했어요. 로컬 라디오 실행 상태를 확인한 뒤 관리자 옵션을 다시 열어 주세요.');
      }finally{updateButtons()}
    })();
    try{await checking}finally{checking=null}
  }
  picker.addEventListener('change',updateButtons);
  new MutationObserver(updateButtons).observe(picker,{childList:true});
  $('fontDialog').addEventListener('radio-admin-open',checkAvailability);
  function close(){
    if(editorOrigin)frame.contentWindow?.postMessage({type:'radio:pause-editor'},editorOrigin);
    $('fontDialog').close();
    window.dispatchEvent(new Event('radio-syncnote-closed'));
  }
  $('syncnoteClose').addEventListener('click',()=>dialog.close());
  dialog.addEventListener('close',close);
  async function open(videoId){
    if(busy||!available)return;
    window.RadioPlayer.pause();dialog.showModal();
    // Keep an editing session and its unsaved work when returning to the same song.
    busy=true;updateButtons();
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
    finally{busy=false;updateButtons()}
  }
  newButton.addEventListener('click',()=>open());
  editButton.addEventListener('click',()=>{
    const videoId=selectedId();if(!videoId||busy)return;
    if(available)return open(videoId);
    return window.RadioLyricEditor.open(videoId);
  });
  checkAvailability();
})();
