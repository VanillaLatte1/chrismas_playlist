(()=>{
  const maxBytes=2*1024*1024,maxRows=10000;
  function boundedText(text){
    if(typeof text!=='string'||new TextEncoder().encode(text).length>maxBytes)throw new Error('가사는 2 MB 이하의 LRC여야 합니다.');
    return text.replace(/^\uFEFF/,'');
  }
  function parseTime(value){
    const match=/^(\d+):([0-5]\d)(?:\.(\d{1,3}))?$/.exec(String(value).trim());
    if(!match)throw new Error('시간은 00:12.34 형식으로 입력해 주세요.');
    const time=Number(match[1])*60+Number(match[2])+Number((match[3]||'').padEnd(3,'0'))/1000;
    if(!Number.isFinite(time))throw new Error('올바른 시작 시간을 입력해 주세요.');
    return time;
  }
  function formatTime(time){
    if(!Number.isFinite(time)||time<0)throw new Error('시작 시간은 0초 이상이어야 합니다.');
    const centiseconds=Math.round(time*100);
    return `${String(Math.floor(centiseconds/6000)).padStart(2,'0')}:${String(Math.floor(centiseconds/100)%60).padStart(2,'0')}.${String(centiseconds%100).padStart(2,'0')}`;
  }
  function validate(rows,duration){
    if(!Number.isFinite(duration)||duration<=0)throw new Error('음원의 재생 시간을 확인하지 못했습니다.');
    if(!Array.isArray(rows)||!rows.length||rows.length>maxRows||!rows.some(row=>row.text?.trim()))throw new Error('시간이 표시된 가사를 찾지 못했습니다.');
    let previous=-1;
    rows.forEach((row,index)=>{
      if(typeof row.text!=='string'||/[\r\n]/.test(row.text))throw new Error(`${index+1}행의 가사는 한 줄이어야 합니다.`);
      if(!Number.isFinite(row.time)||row.time<0||row.time>duration+.005)throw new Error(`${index+1}행의 시간은 0초부터 곡 길이 사이여야 합니다.`);
      if(row.time<previous)throw new Error(`${index+1}행의 시간은 앞 행보다 빠를 수 없습니다.`);
      previous=row.time;
    });
  }
  function parse(text,duration){
    const rows=[],metadata=[];let offset=0,expandedBytes=0;
    for(const raw of boundedText(text).split(/\r?\n/)){
      const line=raw.trim();if(!line)continue;
      const shift=/^\[offset:([+-]?\d+)\]$/i.exec(line);
      if(shift){offset=Number(shift[1])/1000;if(!Number.isFinite(offset))throw new Error('가사 오프셋이 올바르지 않습니다.');continue}
      if(/^\[(?:ar|al|ti|au|by|re|ve|length):[^\]\r\n]*\]$/i.test(line)){metadata.push(line);continue}
      const match=/^((?:\[\d+:[0-5]\d(?:\.\d{1,3})?\])+)(.*)$/.exec(line);
      if(!match)throw new Error('시간이 없는 가사 줄이 있습니다. LRC 파일을 확인해 주세요.');
      const bytes=new TextEncoder().encode(match[2]).length+32;
      for(const timestamp of match[1].matchAll(/\[([^\]]+)\]/g)){
        expandedBytes+=bytes;
        if(rows.length>=maxRows||expandedBytes>maxBytes)throw new Error('펼친 가사 데이터가 너무 큽니다.');
        rows.push({time:parseTime(timestamp[1]),text:match[2].trim()});
      }
    }
    for(const row of rows)row.time+=offset;
    rows.sort((a,b)=>a.time-b.time);validate(rows,duration);
    return {rows,metadata};
  }
  function serialize(rows,metadata=[],duration){
    validate(rows,duration);
    if(!Array.isArray(metadata)||metadata.some(line=>!/^\[(?:ar|al|ti|au|by|re|ve|length):[^\]\r\n]*\]$/i.test(line)))throw new Error('가사 파일 정보가 올바르지 않습니다.');
    return boundedText([...metadata,...rows.map(row=>`[${formatTime(row.time)}]${row.text.trim()}`)].join('\n'));
  }
  function withInterludes(text,markers,duration){
    const parsed=parse(text,duration);
    for(const marker of markers||[]){
      const at=parsed.rows.findIndex(row=>row.text===marker.text&&Math.abs(row.time-marker.after)<.02);
      const next=parsed.rows[at+1];
      if(at<0||!next||next.text!==marker.next||Math.abs(next.time-marker.before)>=.02)continue;
      if(marker.start>parsed.rows[at].time&&marker.start<next.time)parsed.rows.splice(at+1,0,{time:marker.start,text:''});
    }
    return serialize(parsed.rows,parsed.metadata,duration);
  }
  const keyFor=track=>window.radioStorageKey?.(`browser-lyrics-v1:${track.videoId}`)||`browser-lyrics-v1:${track.videoId}`;
  const identity=track=>JSON.stringify([track.videoId,track.audio?.startsWith('blob:')?track.videoId:track.audio,track.duration]);
  function read(track,sourceText){
    try{
      const value=JSON.parse(localStorage.getItem(keyFor(track))||'null');
      if(value?.version!==1||value.identity!==identity(track)||value.sourceText!==sourceText)return null;
      parse(value.lrcText,track.duration);return value.lrcText;
    }catch{return null}
  }
  function save(track,lrcText,sourceText){
    const parsed=parse(lrcText,track.duration),normalized=serialize(parsed.rows,parsed.metadata,track.duration);
    try{localStorage.setItem(keyFor(track),JSON.stringify({version:1,identity:identity(track),sourceText:boundedText(sourceText),lrcText:normalized}))}
    catch{throw new Error('브라우저에 저장하지 못했습니다. 저장 공간과 권한을 확인하거나 LRC로 내려받아 주세요.')}
    return normalized;
  }
  function remove(track){
    try{localStorage.removeItem(keyFor(track))}
    catch{throw new Error('저장한 가사를 삭제하지 못했습니다. 브라우저 저장 권한을 확인해 주세요.')}
  }
  window.RadioLyrics={parse,serialize,parseTime,formatTime,withInterludes,keyFor,read,save,remove};
})();
