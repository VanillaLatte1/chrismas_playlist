(()=>{
  const root=document.documentElement;
  const control=document.getElementById('snowEnabled');
  const label=document.getElementById('snowLabel');
  const hint=document.getElementById('snowPreferenceHint');
  const intensityControl=document.getElementById('snowIntensity');
  const intensityLabel=document.getElementById('snowIntensityLabel');
  const blizzardControl=document.getElementById('snowBlizzard');
  const layers=[document.getElementById('snowBackdrop')];
  const reducedMotion=window.matchMedia('(prefers-reduced-motion: reduce)');
  const compact=window.matchMedia('(max-width: 600px)');
  const storageKey=(window.radioStorageKey?.('christmas-radio-snow')||'christmas-radio-snow');
  const intensityStorageKey=storageKey+'-intensity';
  const blizzardStorageKey=storageKey+'-blizzard';
  const levels=[
    {name:'아주 약하게',amount:.35,speed:1.3,mobile:12},
    {name:'약하게',amount:.9,speed:1.05,mobile:26,size:1.1,drift:1.1,flutter:.08},
    {name:'보통',amount:1.6,speed:.8,mobile:46,size:1.25,drift:1.25,flutter:.16},
    {name:'강하게',amount:2.5,speed:.6,mobile:68,size:1.45,drift:1.45,flutter:.23},
    {name:'아주 강하게',amount:3.4,speed:.45,mobile:92,size:1.6,drift:1.6,flutter:.3}
  ];
  const blizzardLevel={amount:10.2,speed:.33,mobile:240,size:1.9,drift:0,wind:.18};
  let enabled=window.RadioCatalog?.settings?.snow??true,intensity=3,blizzard=false,builtIntensity=0,builtBlizzard=null,builtCompact=null;
  let surfaces=[],sprite=null,frameId=null,lastFrame=null,nextFrame=0,running=false;
  if(control)try{const saved=localStorage.getItem(storageKey);if(saved!==null)enabled=saved!=='off'}catch{}
  if(control)try{
    const saved=Number(localStorage.getItem(intensityStorageKey)),savedBlizzard=localStorage.getItem(blizzardStorageKey);
    if(Number.isInteger(saved)&&saved>=1&&saved<=levels.length)intensity=saved;
    blizzard=savedBlizzard===null?saved===6:savedBlizzard==='on';
    if(saved===6){localStorage.setItem(intensityStorageKey,String(intensity));localStorage.setItem(blizzardStorageKey,blizzard?'on':'off')}
  }catch{}
  function buildSnow(){
    if(!sprite){
      sprite=document.createElement('canvas');sprite.width=sprite.height=32;
      const context=sprite.getContext('2d');
      if(!context){sprite=null;return}
      // Rasterize the soft edge once, instead of filtering every moving flake.
      const glow=context.createRadialGradient(16,16,0,16,16,16);
      glow.addColorStop(0,'#fff');glow.addColorStop(.55,'#ffffffe6');glow.addColorStop(1,'#ffffff00');
      context.fillStyle=glow;context.fillRect(0,0,32,32);
      surfaces=layers.map(layer=>{
        const canvas=document.createElement('canvas');canvas.className='snow-canvas';
        layer.replaceChildren(canvas);
        return {layer,canvas,context:canvas.getContext('2d'),width:0,height:0,particles:[]};
      });
    }
    const level=blizzard?blizzardLevel:levels[intensity-1];
    surfaces.forEach(surface=>{
      const count=compact.matches?level.mobile*2:Math.round(170*level.amount);
      surface.particles=[];
      for(let i=0;i<count;i++){
        const depth=Math.random();
        surface.particles.push({x:(i+.15+Math.random()*.7)/count,y:Math.random(),size:(1.7+depth*4.3)*(level.size??1),
          aspect:.75+Math.random()*.3,alpha:.25+depth*.4,drift:(8+depth*10+Math.random()*8)*(level.drift??1),
          flutter:level.flutter??0,flutterPhase:Math.random()*Math.PI*2,flutterSpeed:1+Math.random()*1.2,
          windResponse:.6+depth*.8,
          phase:Math.random()*Math.PI*2,sway:Math.PI/(6+Math.random()*6),duration:(44-depth*23+Math.random()*6)*level.speed});
      }
    });
    builtIntensity=intensity;builtBlizzard=blizzard;builtCompact=compact.matches;
  }
  function resizeSnow(){
    for(const surface of surfaces){
      const width=surface.layer.clientWidth,height=surface.layer.clientHeight;
      if(!width||!height||!surface.context)continue;
      // Bound bitmap cost on large screens without limiting the particle density.
      const ratio=Math.min(window.devicePixelRatio||1,1.5,Math.sqrt(1500000/(width*height)));
      const pixelsWide=Math.max(1,Math.round(width*ratio)),pixelsHigh=Math.max(1,Math.round(height*ratio));
      if(surface.canvas.width!==pixelsWide||surface.canvas.height!==pixelsHigh){
        surface.canvas.width=pixelsWide;surface.canvas.height=pixelsHigh;
        surface.context.setTransform(pixelsWide/width,0,0,pixelsHigh/height,0,0);
      }
      surface.width=width;surface.height=height;
    }
  }
  function drawSnow(delta){
    for(const surface of surfaces){
      const {context,width,height,particles}=surface;
      if(!context||!width||!height)continue;
      context.clearRect(0,0,width,height);
      for(const particle of particles){
        if(blizzard){
          // A steady rightward wind carries every flake diagonally down and out of view.
          particle.x+=delta*blizzardLevel.wind*particle.windResponse;
          particle.y+=delta/particle.duration;
          // Recycle only beyond the visible edge; never wrap a flake across the screen.
          const margin=particle.size+particle.drift*(1+particle.flutter)+16;
          if(particle.y*height>height+margin){
            particle.x=Math.random();particle.y=-margin/height;
          }else if(particle.x*width>width+margin){
            particle.x=-margin/width;
            particle.y=Math.random();
          }
        }else{
          particle.y=(particle.y+delta/particle.duration)%1;
          particle.phase=(particle.phase+delta*particle.sway)%(Math.PI*2);
          if(particle.flutter)particle.flutterPhase=(particle.flutterPhase+delta*particle.flutterSpeed)%(Math.PI*2);
        }
        const sway=blizzard?0:Math.sin(particle.phase)+Math.sin(particle.flutterPhase)*particle.flutter;
        const x=particle.x*width+sway*particle.drift,y=particle.y*(height+16)-8;
        context.globalAlpha=particle.alpha;
        context.drawImage(sprite,x,y,particle.size,particle.size*particle.aspect);
      }
    }
  }
  function animate(time){
    frameId=null;
    if(!running)return;
    if(lastFrame===null||time>=nextFrame-.5){
      const delta=lastFrame===null?0:Math.min((time-lastFrame)/1000,.05);
      const interval=1000/60;
      nextFrame=lastFrame===null?time+interval:nextFrame+Math.max(1,Math.floor((time-nextFrame)/interval)+1)*interval;
      lastFrame=time;drawSnow(delta);
    }
    frameId=window.requestAnimationFrame(animate);
  }
  function updateAnimation(visible){
    running=visible&&!document.hidden&&surfaces.some(surface=>surface.context);
    if(running&&frameId===null){lastFrame=null;frameId=window.requestAnimationFrame(animate)}
    if(!running&&frameId!==null){window.cancelAnimationFrame(frameId);frameId=null;lastFrame=null}
  }
  function render(){
    const christmas=!root.dataset.atmosphere||root.dataset.atmosphere==='christmas';
    const visible=christmas&&enabled&&!reducedMotion.matches;
    layers.forEach(layer=>{layer.hidden=!visible});
    if(visible){
      if(builtIntensity!==intensity||builtBlizzard!==blizzard||builtCompact!==compact.matches)buildSnow();
      resizeSnow();drawSnow(0);
    }
    updateAnimation(visible);
    root.dataset.snowPaused=String(document.hidden||!visible);
    if(!control)return;
    window.radioSnow={enabled,intensity,blizzard};
    document.dispatchEvent(new Event('radio-snow-change'));
    control.disabled=reducedMotion.matches;
    control.checked=visible;
    hint.textContent=reducedMotion.matches?'기기의 동작 줄이기 설정에 따라 꺼져 있어요.':'변경하면 바로 적용되고 저장돼요.';
    label.textContent=visible?'켬':'끔';
    blizzardControl.disabled=!visible;
    blizzardControl.checked=blizzard;
    intensityControl.disabled=!visible||blizzard;
    intensityControl.value=String(intensity);
    intensityLabel.textContent=`${intensity}단계 · ${levels[intensity-1].name}`;
    intensityControl.setAttribute('aria-valuetext',intensityLabel.textContent);
  }
  // Audience windows follow the operator's live preferences, including unsaved ones.
  if(!control){
    enabled=false;
    window.applySnow=settings=>{
      if(!settings)return;
      ({enabled,intensity,blizzard}=settings);
      render();
    };
  }
  control?.addEventListener('change',()=>{
    enabled=control.checked;
    try{localStorage.setItem(storageKey,enabled?'on':'off')}catch{}
    render();
  });
  intensityControl?.addEventListener('input',()=>{
    const value=Number(intensityControl.value);
    if(intensityControl.disabled||!Number.isInteger(value)||value<1||value>levels.length){render();return}
    intensity=value;
    try{localStorage.setItem(intensityStorageKey,String(intensity))}catch{}
    render();
  });
  blizzardControl?.addEventListener('change',()=>{
    if(blizzardControl.disabled){render();return}
    blizzard=blizzardControl.checked;
    try{localStorage.setItem(blizzardStorageKey,blizzard?'on':'off')}catch{}
    render();
  });
  reducedMotion.addEventListener('change',render);
  compact.addEventListener('change',render);
  if(typeof ResizeObserver!=='undefined'){
    const observer=new ResizeObserver(()=>{if(running){resizeSnow();drawSnow(0)}});
    layers.forEach(layer=>observer.observe(layer));
  }else{window.addEventListener('resize',render)}
  document.addEventListener('radio-theme-change',render);
  document.addEventListener('visibilitychange',render);
  render();
})();
