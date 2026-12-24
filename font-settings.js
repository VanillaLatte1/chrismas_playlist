(()=>{
  const fonts=[
    {id:'pretendard',name:'프리텐다드',family:'Pretendard'},
    {id:'levelup',name:'레벨업',family:'Radio LevelUp',faces:[
      {file:'./fonts/levelup/LevelUp-Regular.ttf',weight:'400'},
      {file:'./fonts/levelup/LevelUp-SemiBold.ttf',weight:'600'},
      {file:'./fonts/levelup/LevelUp-Bold.ttf',weight:'700'}]},
    {id:'heejoy',name:'히조이',family:'Radio HEEJOY',faces:[
      {file:'./fonts/heejoy/HEEJOY-Regular.ttf',weight:'400'},
      {file:'./fonts/heejoy/HEEJOY-SemiBold.ttf',weight:'600'},
      {file:'./fonts/heejoy/HEEJOY-Bold.ttf',weight:'700'}]},
    {id:'busan',name:'부산단디고딕',family:'Radio Busan Dandi',faces:[
      {file:'./fonts/busan-dandi/BusanDandiGothic-Medium.ttf',weight:'400 500'},
      {file:'./fonts/busan-dandi/BusanDandiGothic-Bold.ttf',weight:'600 900'}]},
  ];
  const $=id=>document.getElementById(id),dialog=$('fontDialog'),brand=$('brandButton');
  if(!dialog){
    // The audience window loads only the faces used by its active theme.
    for(const font of fonts)for(const {file,weight} of font.faces||[]){
      document.fonts.add(new FontFace(font.family,'url("'+file+'") format("truetype")',{weight}));
    }
    return;
  }
  const inputs=[...dialog.querySelectorAll('input[name="radioFont"]')];
  const available=new Map([['pretendard',true]]),loading=new Map();
  const storageKey=window.radioStorageKey?.('christmas-radio-font')||'christmas-radio-font';
  let active='pretendard',selected=active,revision=0,keyPresses=0,lastKeyPress=0;
  let previewText='따뜻한 밤, 함께 듣는 음악';

  function renderOptions(){
    for(const font of fonts){
      const ready=available.get(font.id),preview=$(`fontPreview-${font.id}`);
      $(`fontAvailability-${font.id}`).textContent=ready===true?'사용 가능':ready===false?'불러오기 실패':'확인 중…';
      preview.hidden=ready!==true;
      if(ready){preview.style.fontFamily=`"${font.family}", sans-serif`;preview.textContent=previewText}
    }
    const ready=available.get(selected),font=fonts.find(item=>item.id===selected);
    $('fontApply').disabled=ready!==true;
    const message=ready===false?`${font.name} 서체를 불러오지 못했습니다. 모달을 다시 열어 재시도해 주세요.`:ready===undefined?'서체를 확인하는 중입니다.':'';
    $('fontDialogStatus').textContent=message;$('fontDialogStatus').hidden=!message;
  }

  async function ensureFont(font){
    if(available.get(font.id)===true)return true;
    if(loading.has(font.id))return loading.get(font.id);
    available.delete(font.id);
    const task=(async()=>{
      try{
        const faces=await Promise.all(font.faces.map(async variant=>{
          const source=`url(${JSON.stringify(variant.file)}) format("truetype")`;
          const face=new FontFace(font.family,source,{weight:variant.weight,style:'normal'});
          return await face.load();
        }));
        faces.forEach(face=>document.fonts.add(face));available.set(font.id,true);
        return true;
      }catch{available.set(font.id,false);return false}
      finally{renderOptions()}
    })();
    loading.set(font.id,task);
    try{return await task}finally{loading.delete(font.id)}
  }

  function activate(id){
    active=id;document.documentElement.dataset.font=id;
  }
  function openDialog(){
    if(dialog.open)return;
    selected=active;
    previewText=$('lyricCurrent').textContent||'따뜻한 밤, 함께 듣는 음악';
    inputs.forEach(input=>{input.checked=input.value===selected});
    renderOptions();dialog.showModal();dialog.dispatchEvent(new Event('radio-admin-open'));
    $('generalSettingsTab').focus();
    fonts.filter(font=>font.faces).forEach(font=>{ensureFont(font)});
  }
  // The browser recognizes one triple-click gesture, including its timing and position.
  brand.addEventListener('click',event=>{
    keyPresses=0;
    if(event.detail===3)openDialog();
  });
  brand.addEventListener('keydown',event=>{
    if(event.key!=='Enter'&&event.key!==' '){keyPresses=0;return}
    event.preventDefault();
    if(event.repeat)return;
    const now=performance.now();
    keyPresses=now-lastKeyPress<=500?keyPresses+1:1;lastKeyPress=now;
    if(keyPresses===3){keyPresses=0;openDialog()}
  });
  brand.addEventListener('blur',()=>{keyPresses=0});
  inputs.forEach(input=>input.addEventListener('change',()=>{selected=input.value;renderOptions()}));
  $('fontApply').addEventListener('click',()=>{
    if(available.get(selected)!==true)return;
    revision++;activate(selected);
    try{localStorage.setItem(storageKey,selected)}catch{}
    dialog.close();
  });
  $('fontDialogClose').addEventListener('click',()=>dialog.close());
  $('fontCancel').addEventListener('click',()=>dialog.close());
  dialog.addEventListener('click',event=>{
    if(event.target!==dialog)return;
    const bounds=dialog.getBoundingClientRect();
    if(event.clientX<bounds.left||event.clientX>bounds.right||event.clientY<bounds.top||event.clientY>bounds.bottom)dialog.close();
  });
  dialog.addEventListener('close',()=>{keyPresses=0;brand.focus()});
  let saved=window.RadioCatalog?.settings?.font||null;
  try{saved=localStorage.getItem(storageKey)||saved}catch{}
  const stored=fonts.find(font=>font.id===saved);
  if(stored&&stored.faces){
    ensureFont(stored).then(ready=>{if(ready&&revision===0&&!dialog.open)activate(stored.id)});
  }
})();
