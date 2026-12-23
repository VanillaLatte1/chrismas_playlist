import test from 'node:test';
import assert from 'node:assert/strict';
import {harness,sampleTracks,sampleLrc} from './playback-harness.mjs';
const flush=()=>new Promise(resolve=>setImmediate(resolve));

test('browser timing save updates playback immediately, preserves audio and lead, and survives reload',async()=>{
  const storage=new Map(),h=harness({storage}),player=h.context.window.RadioPlayer;
  await h.resolve(0,sampleLrc);
  const loading=player.lyricsForEditing('sample-0');await h.resolve(1,sampleLrc);const snapshot=await loading;
  assert.match(snapshot.lrcText,/\[00:15.00\]\n/);assert.equal(snapshot.lyricLeadSeconds,.5);
  h.audio.currentTime=11;await h.audio.play();
  const edited=snapshot.lrcText.replace('[00:10.00]','[00:12.00]');
  const saving=player.saveEditedLyrics('sample-0',edited,snapshot.sourceText);await h.resolve(2,sampleLrc);await saving;
  assert.equal(h.audio.currentTime,11);assert.equal(h.audio.paused,false);assert.equal(h.element('lyricCurrent').textContent,'♪ 전주 ♪');
  h.audio.currentTime=11.5;h.tick();assert.equal(h.element('lyricCurrent').textContent,'첫 번째 줄');
  h.audio.currentTime=15;h.tick();assert.equal(h.element('lyricCurrent').textContent,'♪ 간주 ♪');
  const restored=harness({storage});await restored.resolve(0,sampleLrc);restored.audio.currentTime=11;restored.tick();assert.equal(restored.element('lyricCurrent').textContent,'♪ 전주 ♪');
  restored.audio.currentTime=11.5;restored.tick();assert.equal(restored.element('lyricCurrent').textContent,'첫 번째 줄');
});

test('restore removes only this song override and returns playback to original timings',async()=>{
  const h=harness({tracks:[]}),player=h.context.window.RadioPlayer;
  player.addTracks([{...sampleTracks[0],custom:true,lrcText:sampleLrc},{...sampleTracks[1],custom:true,lrcText:sampleLrc}]);await flush();
  const a=await player.lyricsForEditing('sample-0'),b=await player.lyricsForEditing('sample-1');
  await player.saveEditedLyrics(a.videoId,a.lrcText.replace('[00:10.00]','[00:12.00]'),a.sourceText);
  await player.saveEditedLyrics(b.videoId,b.lrcText.replace('[00:10.00]','[00:13.00]'),b.sourceText);
  h.audio.currentTime=11;const result=await player.resetEditedLyrics(a.videoId);
  assert.equal(result.hasOverride,false);assert.equal(h.audio.currentTime,11);
  assert.equal(h.element('lyricCurrent').textContent,'첫 번째 줄');
  assert.equal((await player.lyricsForEditing(b.videoId)).hasOverride,true);
});

test('saving fails without altering playback when the original source changes during editing',async()=>{
  const storage=new Map(),h=harness({storage}),player=h.context.window.RadioPlayer;await h.resolve(0,sampleLrc);
  const loading=player.lyricsForEditing('sample-0');await h.resolve(1,sampleLrc);const snapshot=await loading;
  const saving=player.saveEditedLyrics('sample-0',snapshot.lrcText,snapshot.sourceText);
  const rejected=assert.rejects(saving,/원본 가사가 바뀌/);
  await h.resolve(2,sampleLrc.replace('첫 번째 줄','바뀐 첫 줄'));await rejected;
  assert.equal([...storage.keys()].some(key=>key.includes('browser-lyrics')),false);
});

test('saving another song does not seek, change selection or overwrite current lyrics',async()=>{
  const h=harness({tracks:[]}),player=h.context.window.RadioPlayer;
  player.addTracks(sampleTracks.slice(0,2).map(track=>({...track,custom:true,lrcText:sampleLrc})));await flush();
  h.audio.currentTime=10;h.tick();const before=h.element('lyricCurrent').textContent;
  const snapshot=await player.lyricsForEditing('sample-1');
  await player.saveEditedLyrics(snapshot.videoId,snapshot.lrcText.replace('[00:10.00]','[00:12.00]'),snapshot.sourceText);
  assert.equal(player.current().videoId,'sample-0');assert.equal(h.audio.currentTime,10);assert.equal(h.element('lyricCurrent').textContent,before);
});

test('songs without lyrics and unfinished analysis cannot be silently edited',async()=>{
  const h=harness({tracks:[]}),player=h.context.window.RadioPlayer;
  player.addTracks([{...sampleTracks[0],custom:true,lrcText:''},{...sampleTracks[1],custom:true,lrcText:sampleLrc,reviewStatus:{pending:1}}]);await flush();
  await assert.rejects(player.lyricsForEditing('sample-0'),/등록된 싱크 가사가 없습니다/);
  await assert.rejects(player.lyricsForEditing('sample-1'),/검토가 끝나지/);
});
