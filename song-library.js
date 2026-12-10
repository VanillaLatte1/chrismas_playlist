(()=>{
  const $=id=>document.getElementById(id),form=$('addSongForm'),submit=$('addSongSubmit');
  const maxAudio=200*1024*1024,maxLyrics=2*1024*1024;
  const formats={mp3:'audio/mpeg',wav:'audio/wav',m4a:'audio/mp4',ogg:'audio/ogg',flac:'audio/flac',aac:'audio/aac',webm:'audio/webm'};
  const cover='data:image/svg+xml,'+encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 200"><rect width="200" height="200" rx="16" fill="#183b30"/><rect x="14" y="14" width="172" height="172" rx="10" fill="none" stroke="#d9bb7b"/><text x="100" y="132" text-anchor="middle" font-size="100" fill="#fbf6e9">♪</text></svg>');
  const message=text=>{$('addSongStatus').textContent=text;$('addSongStatus').hidden=!text};
  const urls=new Set();
  function asTrack(song){
    const audio=song.audioBlob?URL.createObjectURL(song.audioBlob):song.audio;
    if(song.audioBlob)urls.add(audio);
    return {...song,custom:song.custom!==false,audio,lyricLeadSeconds:song.lyricLeadSeconds??0,
      ...(song.custom!==false?{cover,coverAlt:'추가한 곡 표지'}:{})};
  }
  // Handles standard repeated timestamp tags and UTF-8/UTF-16 LRC files.
  function normalizeLyrics(text,duration){
    const rows=[];let offset=0,expandedBytes=0;
    for(const raw of text.replace(/^\uFEFF/,'').split(/\r?\n/)){
      const line=raw.trim();if(!line)continue;
      const shift=/^\[offset:([+-]?\d+)\]$/i.exec(line);
      if(shift){offset=Number(shift[1]);if(!Number.isSafeInteger(offset))throw new Error('가사 오프셋이 올바르지 않습니다.');continue}
      if(/^\[(?:ar|al|ti|au|by|re|ve|length):[^\]]*\]$/i.test(line))continue;
      const prefix=/^((?:\[\d+:\d{2}(?:\.\d{1,3})?\])+)(.*)$/.exec(line);
      if(!prefix)throw new Error('가사 파일에 시간이 없는 줄이 있습니다. [00:12.34] 형식의 LRC 파일을 선택해 주세요.');
      const lineBytes=new TextEncoder().encode(prefix[2]).length+32;
      for(const match of prefix[1].matchAll(/\[(\d+):(\d{2})(?:\.(\d{1,3}))?\]/g)){
        expandedBytes+=lineBytes;if(expandedBytes>maxLyrics)throw new Error('반복 시간을 펼친 가사가 2 MB를 넘습니다. 파일을 나눠 주세요.');
        if(Number(match[2])>=60)throw new Error('가사의 초 표시는 00~59여야 합니다.');
        const time=Number(match[1])*60+Number(match[2])+Number((match[3]||'').padEnd(3,'0'))/1000;
        rows.push({time,text:prefix[2].trim()});
      }
    }
    if(!rows.some(row=>row.text))throw new Error('시간이 표시된 가사를 찾지 못했습니다. LRC 파일을 확인해 주세요.');
    if(rows.some(row=>row.time+offset/1000>duration+1))throw new Error('가사 시간이 음원 길이를 넘습니다. 이 음원에 맞는 LRC 파일을 선택해 주세요.');
    return rows.sort((a,b)=>a.time-b.time).map(row=>{
      const ms=Math.round(Math.max(0,row.time+offset/1000)*1000);
      return `[${String(Math.floor(ms/60000)).padStart(2,'0')}:${String(Math.floor(ms/1000)%60).padStart(2,'0')}.${String(ms%1000).padStart(3,'0')}]${row.text}`;
    }).join('\n');
  }
  function metadata(file){
    return new Promise((resolve,reject)=>{
      const audio=document.createElement('audio'),url=URL.createObjectURL(file);
      const finish=error=>{
        clearTimeout(timer);audio.onloadedmetadata=null;audio.onerror=null;
        const duration=audio.duration;audio.removeAttribute('src');audio.load();URL.revokeObjectURL(url);
        if(error)reject(error);else resolve(duration);
      };
      const timer=setTimeout(()=>finish(new Error('음원 길이를 확인하지 못했습니다. 다른 파일로 다시 시도해 주세요.')),15000);
      audio.preload='metadata';
      audio.onloadedmetadata=()=>finish(Number.isFinite(audio.duration)&&audio.duration>0?null:new Error('재생 시간이 유효한 음원 파일을 선택해 주세요.'));
      audio.onerror=()=>finish(new Error('이 브라우저에서 재생할 수 없는 음원입니다. MP3 또는 WAV 파일로 시도해 주세요.'));
      audio.src=url;
    });
  }
  async function browserStore(){
    const db=await new Promise((resolve,reject)=>{
      const request=indexedDB.open('christmas-radio-songs',1);
      request.onupgradeneeded=()=>request.result.createObjectStore('songs',{keyPath:'videoId'});
      request.onerror=()=>reject(request.error);
      request.onblocked=()=>reject(new Error('다른 라디오 창을 닫고 다시 시도해 주세요.'));
      request.onsuccess=()=>resolve(request.result);
    });
    db.onversionchange=()=>db.close();
    function transaction(mode,run){
      return new Promise((resolve,reject)=>{
        const tx=db.transaction('songs',mode),request=run(tx.objectStore('songs'));
        tx.oncomplete=()=>resolve(request.result);
        tx.onabort=()=>reject(tx.error||new Error('브라우저에 저장하지 못했습니다.'));
        tx.onerror=()=>{};
      });
    }
    return {kind:'browser',list:()=>transaction('readonly',store=>store.getAll()),
      add:song=>transaction('readwrite',store=>store.add(song)).then(()=>song)};
  }
  async function storage(){
    if(['127.0.0.1','localhost','[::1]'].includes(location.hostname)){
      const response=await fetch('./__songs',{cache:'no-store',signal:AbortSignal.timeout(10000)});
      if(response.ok){
        const value=await response.json();
        if(value.storage!=='local-folder'||!Array.isArray(value.songs))throw new Error('곡 저장소 응답을 확인할 수 없습니다.');
        $('songStorageHint').textContent='추가한 곡은 이 라디오의 user-songs 폴더에 저장돼요. 실행 폴더를 옮길 때 함께 옮겨 주세요.';
        return {kind:'folder',async list(){
          const response=await fetch('./__songs',{cache:'no-store',signal:AbortSignal.timeout(10000)});
          if(!response.ok)throw new Error('곡 목록을 새로 읽지 못했습니다.');
          return (await response.json()).songs;
        },async add(song){
          const meta=new TextEncoder().encode(JSON.stringify({title:song.title,artist:song.artist,type:song.type,duration:song.duration,audioBytes:song.audioBlob.size,lrcText:song.lrcText}));
          const header=new ArrayBuffer(4);new DataView(header).setUint32(0,meta.byteLength);
          const response=await fetch('./__songs',{method:'POST',headers:{'Content-Type':'application/octet-stream','X-Radio-Library':'1'},body:new Blob([header,meta,song.audioBlob])});
          const value=await response.json();if(!response.ok)throw new Error(value.error||'곡을 저장하지 못했습니다.');
          return value.song;
        }};
      }
      // Older/local static servers may not have a file-backed song library.
      if(response.status!==404)throw new Error('곡 저장소를 열지 못했습니다. 라디오를 다시 실행해 주세요.');
    }
    return browserStore();
  }
  let store=null,busy=false;
  $('newSongAudio').addEventListener('change',()=>{
    const file=$('newSongAudio').files[0];
    if(file&&!$('newSongTitle').value.trim())$('newSongTitle').value=file.name.replace(/\.[^.]+$/,'').slice(0,120);
  });
  form.addEventListener('submit',async event=>{
    event.preventDefault();if(busy||!store)return;
    if(!form.reportValidity())return;
    busy=true;submit.disabled=true;form.setAttribute('aria-busy','true');
    const fields=[...form.querySelectorAll('input')];fields.forEach(input=>{input.disabled=true});
    try{
      const title=$('newSongTitle').value.trim(),artist=$('newSongArtist').value.trim();
      if(!title||!artist)throw new Error('곡 제목과 가수를 입력해 주세요.');
      const audio=$('newSongAudio').files[0],lyrics=$('newSongLyrics').files[0];
      if(!audio||!audio.size||audio.size>maxAudio)throw new Error('음원은 0 MB보다 크고 200 MB 이하인 파일을 선택해 주세요.');
      const type=formats[audio.name.split('.').pop().toLowerCase()];
      if(!type)throw new Error('MP3, WAV, M4A, OGG, FLAC, AAC, WEBM 파일을 선택해 주세요.');
      if(lyrics&&(!/\.lrc$/i.test(lyrics.name)||!lyrics.size||lyrics.size>maxLyrics))throw new Error('가사는 2 MB 이하의 LRC 파일을 선택해 주세요.');
      message('음원과 가사 파일을 확인하는 중…');
      const duration=await metadata(audio);let lrcText='';
      if(lyrics){
        const bytes=new Uint8Array(await lyrics.arrayBuffer());
        const encoding=bytes[0]===255&&bytes[1]===254?'utf-16le':bytes[0]===254&&bytes[1]===255?'utf-16be':'utf-8';
        let text;try{text=new TextDecoder(encoding,{fatal:true}).decode(bytes)}catch{throw new Error('가사를 읽지 못했습니다. UTF-8 형식의 LRC 파일로 저장해 주세요.')}
        lrcText=normalizeLyrics(text,duration);
      }
      message('곡을 저장하는 중…');
      const song=await store.add({videoId:`local-${crypto.randomUUID()}`,title,artist,type,duration,lrcText,audioBlob:audio,addedAt:Date.now()});
      window.RadioPlayer.addTracks([asTrack(song)]);
      form.reset();message(`${title} · 곡을 추가하고 저장했어요.${lrcText?'':' 싱크 가사는 등록하지 않았어요.'}`);
    }catch(error){
      message(error.name==='QuotaExceededError'?'저장 공간이 부족해 곡을 추가하지 못했습니다. 여유 공간을 확보한 뒤 다시 시도해 주세요.':error.message||'곡을 저장하지 못했습니다. 브라우저 저장 권한을 확인해 주세요.');
    }finally{busy=false;submit.disabled=false;fields.forEach(input=>{input.disabled=false});form.setAttribute('aria-busy','false')}
  });
  storage().then(async result=>{
    const songs=(await result.list()).sort((a,b)=>(a.addedAt||0)-(b.addedAt||0)||a.videoId.localeCompare(b.videoId));
    window.RadioPlayer.syncTracks(songs.map(asTrack),{restore:true});
    store=result;submit.disabled=false;message('');
  }).catch(error=>{
    message(`곡 저장소를 열지 못했습니다. ${error.message||'브라우저 저장 권한을 확인한 뒤 새로고침해 주세요.'}`);
  });
  let refreshing=false;
  async function refresh(){
    if(!store||store.kind!=='folder'||refreshing||document.hidden)return;
    refreshing=true;
    try{window.RadioPlayer.syncTracks((await store.list()).map(asTrack));}
    catch(error){console.warn('Radio library refresh failed',error.message)}
    finally{refreshing=false}
  }
  const poll=setInterval(refresh,1500);
  window.addEventListener('focus',refresh);window.addEventListener('radio-syncnote-closed',refresh);
  window.addEventListener('pagehide',()=>clearInterval(poll),{once:true});
  // Browser-owned object URLs are also released automatically on page unload.
  window.addEventListener('pagehide',event=>{if(!event.persisted){urls.forEach(url=>URL.revokeObjectURL(url));urls.clear()}});
})();
