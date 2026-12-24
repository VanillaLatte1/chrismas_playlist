// The operator owns playback. Only presentation fields cross into the second window.
(()=>{
  const $=id=>document.getElementById(id);
  const button=$('audienceButton'),closeButton=$('audienceClose'),status=$('audienceStatus');
  const size=$('audienceSize'),root=document.documentElement;
  const sizeKey=window.radioStorageKey?.('christmas-radio-audience-size')||'christmas-radio-audience-size';
  const sessionKey='radio-audience-window';
  const lines=['lyricPrev','lyricCurrent','lyricNext'];
  const colors=['--radio-page-background','--radio-player-background','--radio-player-color','--radio-lyric-color'];
  let popup=null,view=null,timer=null,app=null,localAvailable=false;

  function setStatus(message,connected=false){
    status.textContent=message;
    status.hidden=!message;
    closeButton.hidden=!connected;
    button.dataset.connected=String(connected);
    $('audienceLabel').textContent=connected?'관객 화면 보기':'관객 화면 열기';
  }
  function screenStatus(fullscreen){
    setStatus(fullscreen?'관객 화면을 전체화면으로 표시 중입니다.':'관객 창을 다른 화면으로 옮긴 뒤 더블클릭하면 전체화면이 됩니다.',true);
  }
  function disconnect(message='',remember=false){
    observer.disconnect();
    clearInterval(timer);
    if(app){
      app.events.close();
      if(!remember)try{sessionStorage.removeItem(sessionKey)}catch{}
    }
    popup=view=timer=app=null;
    setStatus(message);
  }
  function presentation(){
    const stage=$('lyricStage'),state=stage.dataset.state;
    const hasSong=!$('playButton').disabled;
    const showLyrics=hasSong&&['ready','intro','interlude','none'].includes(state);
    const {font,theme,atmosphere}=root.dataset;
    return {
      type:'render',hasSong,meditation:stage.dataset.meditation==='true',font,theme,atmosphere,snow:window.radioSnow,size:size.valueAsNumber,
      colors:Object.fromEntries(colors.map(key=>[key,root.style.getPropertyValue(key)])),
      title:hasSong?$('lyricsTitle').textContent:'',artist:hasSong?$('videoArtist').textContent:'',
      cover:hasSong?$('albumCover').src:'',alt:hasSong?$('albumCover').alt:'',
      state:showLyrics?state:'',
      lines:lines.map(id=>({text:showLyrics?$(id).textContent:'',instrumental:$(id).dataset.instrumental==='true'}))
    };
  }
  function sync(initial=false){
    const frame=presentation();
    if(initial)frame.styles=$('radioStyles').textContent;
    if(app?.ready)send(app,frame);
    else if(view&&popup&&!popup.closed){
      try{if(view===popup.document)popup.renderAudience(frame)}catch{disconnect()}
    }
  }
  const observer=new MutationObserver(()=>sync());
  function observe(){
    observer.disconnect();
    for(const id of ['lyricsTitle','videoArtist','lyricStage','albumCover']){
      observer.observe($(id),{childList:true,characterData:true,subtree:true,attributes:true});
    }
    observer.observe(root,{attributes:true,attributeFilter:['data-font','data-theme','data-atmosphere','style']});
    observer.observe($('playButton'),{attributes:true,attributeFilter:['disabled']});
    sync(true);
  }
  document.addEventListener('radio-snow-change',()=>{if(view||app?.ready)sync()});

  // A window launched by the local server has no opener and may use another browser profile.
  async function post(url,data){
    const response=await fetch(url,{method:'POST',headers:{'X-Radio-Audience':'1','Content-Type':'application/json'},
      body:JSON.stringify(data),signal:AbortSignal.timeout(5000)});
    if(!response.ok)throw Error('Audience window unavailable');
  }
  function send(connection,data){
    // Keep rapid seeks in order, coalescing stale renders while a request is in flight.
    if(data.type==='render')connection.latest=data;
    connection.queue=connection.queue.then(async()=>{
      if(data.type==='render'&&data!==connection.latest&&!data.styles)return;
      await post(connection.path+'/operator',data);
    }).catch(()=>{
      // Navigating away cancels in-flight frames. Keep the session for a reload.
      if(app===connection)disconnect('관객 창과의 연결이 끊겼습니다. 다시 열어 주세요.',true);
    });
  }
  function connectApp(id,launch){
    const path='/__audience/'+id;
    const events=new EventSource(path+'/operator');
    const connection=app={path,events,queue:Promise.resolve(),ready:false};
    try{sessionStorage.setItem(sessionKey,id)}catch{}
    setStatus('관객 창을 연결하는 중입니다.');
    function expire(delay,message=''){
      clearTimeout(timer);
      timer=setTimeout(()=>{if(app===connection)disconnect(message)},delay);
    }
    expire(launch?12000:3500,launch?'관객 창을 불러오지 못했습니다. 다시 열어 주세요.':'');
    events.onmessage=event=>{
      if(app!==connection)return;
      const data=JSON.parse(event.data);
      if(data.type==='connected'){
        clearTimeout(timer);
        connection.ready=true;
        observe();
        screenStatus(false);
      }else if(data.type==='disconnected'){
        connection.ready=false;
        expire(1200);
      }else if(data.type==='screen')screenStatus(data.fullscreen);
    };
    events.onerror=()=>{
      if(connection.ready){
        connection.ready=false;
        expire(6000,'관객 창과의 연결이 끊겼습니다. 다시 열어 주세요.');
      }
    };
    if(launch)post(path+'/open',{}).catch(()=>{
      if(app===connection)disconnect('관객 앱을 열지 못했습니다. Chrome 또는 Edge 설치 상태를 확인해 주세요.');
    });
  }
  if(['127.0.0.1','localhost'].includes(location.hostname)&&window.EventSource&&crypto.randomUUID){
    button.disabled=true;
    fetch('/__audience',{cache:'no-store',signal:AbortSignal.timeout(3000)}).then(response=>response.ok?response.json():null).then(info=>{
      localAvailable=info?.available===true;
      if(!localAvailable||popup||app)return;
      let saved;
      try{saved=sessionStorage.getItem(sessionKey)}catch{}
      if(saved&&/^[a-f0-9-]{36}$/.test(saved))connectApp(saved,false);
    }).catch(()=>{}).finally(()=>{button.disabled=false});
    window.addEventListener('pagehide',()=>{if(app)disconnect('',true)});
  }

  // Static hosting and systems without a local launcher retain the normal popup.
  window.connectAudience=child=>{
    if(app||child.opener!==window||child.location.href!==new URL('./audience.html',location.href).href)return;
    if(popup&&!popup.closed&&child!==popup)return;
    popup=child;
    view=child.document;
    observe();
    view.onfullscreenchange=()=>screenStatus(Boolean(child.document.fullscreenElement));
    screenStatus(Boolean(view.fullscreenElement));
    clearInterval(timer);
    timer=setInterval(()=>{
      try{if(popup.closed||popup.document!==view)disconnect()}catch{disconnect()}
    },500);
  };
  button.addEventListener('click',()=>{
    if(app?.ready){send(app,{type:'focus'});return}
    if(app)return;
    if(popup&&!popup.closed){popup.focus();return}
    disconnect();
    if(localAvailable){connectApp(crypto.randomUUID(),true);return}
    popup=window.open('./audience.html','_blank','popup,width=1120,height=700');
    if(!popup)return setStatus('팝업이 차단됐습니다. 이 사이트의 팝업을 허용한 뒤 다시 눌러 주세요.');
    setStatus('관객 창을 여는 중입니다.');
    timer=setTimeout(()=>disconnect('관객 창을 불러오지 못했습니다. 다시 열어 주세요.'),10000);
  });
  closeButton.addEventListener('click',()=>{
    if(app)send(app,{type:'close'});
    popup?.close();
    disconnect();
    button.focus();
  });
  try{
    const value=Number(localStorage.getItem(sizeKey));
    if(value>=70&&value<=130)size.value=String(value);
  }catch{}
  function displaySize(){$('audienceSizeValue').textContent=size.value+'%'}
  displaySize();
  size.addEventListener('input',()=>{displaySize();sync()});
  size.addEventListener('change',()=>{try{localStorage.setItem(sizeKey,size.value)}catch{}});
})();
