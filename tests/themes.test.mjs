import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import { readFile } from 'node:fs/promises';

const html=await readFile(new URL('../index.html',import.meta.url),'utf8');
const themeScript=html.match(/<script id="themeController">([\s\S]*?)<\/script>/)[1];
const snowScript=html.match(/<script id="snowController">([\s\S]*?)<\/script>/)[1];
const tabScript=await readFile(new URL('../admin-tabs.js',import.meta.url),'utf8');

function harness({storage=new Map(),blocked=false}={}){
  const created=[];
  function node(){
    const item={children:[],attributes:{},listeners:{},dataset:{},hidden:false,textContent:'',
      style:{values:{},setProperty(key,value){this.values[key]=value}},
      append(...children){this.children.push(...children)},appendChild(child){this.children.push(child)},
      setAttribute(key,value){this.attributes[key]=value},getAttribute(key){return this.attributes[key]},
      addEventListener(name,handler){(this.listeners[name]??=[]).push(handler)},
      dispatchEvent(event){for(const handler of this.listeners[event.type]??[])handler(event)},
      focus(){this.focused=true}};
    created.push(item);return item;
  }
  const elements=new Map([...html.matchAll(/\bid="([^"]+)"/g)].map(([,id])=>[id,{...node(),id}]));
  const root=node(),events={},motion={matches:false,addEventListener(name,handler){this[name]=handler}};
  elements.get('lyricsTitle').textContent='현재 곡';
  const tabs=['generalSettingsTab','themeSettingsTab','songSettingsTab'].map(id=>elements.get(id));
  tabs.forEach(tab=>tab.setAttribute('aria-controls',tab.id.replace('Tab','Panel')));
  elements.get('fontDialog').querySelectorAll=()=>tabs;
  const document={documentElement:root,hidden:false,title:'',
    getElementById:id=>{assert.ok(elements.has(id),id);return elements.get(id)},
    createElement:()=>node(),createDocumentFragment:()=>node(),
    addEventListener(name,handler){(events[name]??=[]).push(handler)},
    dispatchEvent(event){for(const handler of events[event.type]??[])handler(event)}};
  const context=vm.createContext({document,window:{matchMedia:()=>motion},Event,Math,localStorage:{
    getItem(key){if(blocked)throw new Error('blocked');return storage.get(key)??null},
    setItem(key,value){if(blocked)throw new Error('blocked');storage.set(key,value)}
  }});
  vm.runInContext(themeScript,context);vm.runInContext(snowScript,context);vm.runInContext(tabScript,context);
  const options=name=>created.filter(item=>item.name===name);
  function choose(name,value){const input=options(name).find(item=>item.value===value);assert.ok(input);assert.ok(!input.disabled);input.checked=true;input.dispatchEvent(new Event('change'))}
  return {root,storage,document,motion,tabs,element:id=>elements.get(id),options,
    family:id=>choose('radioAtmosphere',id),palette:id=>choose('radioPalette',id)};
}

test('legacy Christmas colors migrate and each atmosphere remembers its own palette across reloads',()=>{
  const storage=new Map([['christmas-radio-theme','rose'],['christmas-radio-font','heejoy'],['christmas-radio-playback-mode','single']]);
  const h=harness({storage});assert.equal(h.options('radioAtmosphere').length,5);assert.equal(h.options('radioPalette').length,16);
  assert.equal(h.root.dataset.atmosphere,'christmas');assert.equal(h.root.dataset.theme,'rose');
  h.family('cafe');assert.equal(h.root.dataset.theme,'latte');h.palette('mocha');
  h.family('night');h.palette('violet');h.family('forest');h.palette('olive');h.family('minimal');h.palette('paper');
  h.family('christmas');assert.equal(h.root.dataset.theme,'rose');
  h.family('cafe');assert.equal(h.root.dataset.theme,'mocha');
  const restored=harness({storage});assert.equal(restored.root.dataset.atmosphere,'cafe');assert.equal(restored.root.dataset.theme,'mocha');
  restored.family('night');assert.equal(restored.root.dataset.theme,'violet');
  assert.equal(storage.get('christmas-radio-font'),'heejoy');assert.equal(storage.get('christmas-radio-playback-mode'),'single');
});

test('only the selected family exposes color choices and seasonal copy follows the family',()=>{
  const h=harness();
  for(const [family,count,title] of [['christmas',4,'Christmas Room'],['cafe',3,'Cafe Room'],['night',3,'Night Room'],['forest',3,'Forest Room'],['minimal',3,'Music Room']]){
    h.family(family);
    assert.equal(h.options('radioPalette').filter(input=>!input.disabled).length,count);
    assert.equal(h.options('radioPalette').filter(input=>input.checked).length,1);
    assert.equal(h.options('radioAtmosphere').filter(input=>input.checked).length,1);
    assert.equal(h.document.title,`${title} · 현재 곡`);
    assert.equal(h.element('christmasEffects').hidden,family!=='christmas');
    if(family!=='christmas'){
      assert.doesNotMatch(h.element('brandButton').textContent,/CHRISTMAS/);
      assert.doesNotMatch(h.element('roomDate').textContent,/12월|EVE/);
      assert.doesNotMatch(h.element('roomDescription').textContent,/성탄/);
    }
  }
});

test('snow appears only for Christmas and retains the users snow and reduced-motion preferences',()=>{
  const h=harness();assert.equal(h.element('snowBackdrop').hidden,false);
  h.family('night');assert.equal(h.element('snowBackdrop').hidden,true);assert.equal(h.element('snowPlayer').hidden,true);
  h.family('christmas');assert.equal(h.element('snowBackdrop').hidden,false);
  h.element('snowEnabled').checked=false;h.element('snowEnabled').dispatchEvent(new Event('change'));
  h.family('forest');h.family('christmas');assert.equal(h.element('snowBackdrop').hidden,true);
  h.element('snowEnabled').checked=true;h.element('snowEnabled').dispatchEvent(new Event('change'));
  h.motion.matches=true;h.motion.change();assert.equal(h.element('snowBackdrop').hidden,true);assert.equal(h.element('snowEnabled').disabled,true);
  h.motion.matches=false;h.motion.change();assert.equal(h.element('snowBackdrop').hidden,false);
});

test('invalid saved palettes cannot cross families and storage failure still permits theme selection',()=>{
  for(const saved of ['broken','null','[]',JSON.stringify({family:'unknown',palettes:{christmas:'midnight'}})]){
    const h=harness({storage:new Map([['radio-appearance-v1',saved]])});
    assert.equal(h.root.dataset.atmosphere,'christmas');assert.equal(h.root.dataset.theme,'holly');
  }
  const h=harness({blocked:true});h.family('forest');h.palette('olive');
  assert.equal(h.root.dataset.theme,'olive');assert.equal(h.element('themeStorageStatus').hidden,false);
});

test('three admin tabs support keyboard navigation and show font apply only in general settings',()=>{
  const h=harness(),[general,theme,song]=h.tabs;
  const key=(tab,key)=>tab.dispatchEvent({type:'keydown',key,preventDefault(){}});
  key(general,'ArrowRight');assert.equal(theme.attributes['aria-selected'],'true');assert.equal(h.element('themeSettingsPanel').hidden,false);
  assert.equal(h.element('fontApply').hidden,true);
  key(theme,'End');assert.equal(song.attributes['aria-selected'],'true');
  key(song,'ArrowRight');assert.equal(general.attributes['aria-selected'],'true');assert.equal(h.element('fontApply').hidden,false);
});

test('all palette foregrounds remain readable against both ends of the player gradient',()=>{
  const luminance=hex=>{
    const channels=hex.match(/[\da-f]{2}/gi).map(part=>parseInt(part,16)/255).map(value=>value<=.04045?value/12.92:((value+.055)/1.055)**2.4);
    return channels[0]*.2126+channels[1]*.7152+channels[2]*.0722;
  };
  const contrast=(a,b)=>(Math.max(luminance(a),luminance(b))+.05)/(Math.min(luminance(a),luminance(b))+.05);
  const h=harness();
  for(const family of h.options('radioAtmosphere')){
    h.family(family.value);
    for(const palette of h.options('radioPalette').filter(input=>!input.disabled)){
      h.palette(palette.value);
      const styles=h.root.style.values,colors=styles['--radio-player-background'].match(/#[\da-f]{6}/gi);
      for(const background of colors)assert.ok(contrast(styles['--radio-lyric-color'],background)>=4.5,palette.value);
    }
  }
});
