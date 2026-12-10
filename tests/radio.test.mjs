import test from 'node:test';
import assert from 'node:assert/strict';
import {harness,sampleTracks,sampleLrc} from './playback-harness.mjs';
test('empty tool accepts its first imported song without autoplay',()=>{
 const h=harness({tracks:[]});assert.equal(h.context.window.RadioPlayer.current(),null);assert.equal(h.element('playButton').disabled,true);assert.equal(h.pending.length,0);
 h.context.window.RadioPlayer.addTracks([{...sampleTracks[0],custom:true,lrcText:sampleLrc}]);
 assert.equal(h.element('playButton').disabled,false);assert.equal(h.context.window.RadioPlayer.current().videoId,'sample-0');assert.equal(h.audio.src,sampleTracks[0].audio);assert.equal(h.audio.paused,true);
});
test('prepared tracks preserve lead timing and three-line instrumental transitions',async()=>{
 const h=harness();await h.resolve(0,sampleLrc);assert.equal(h.audio.paused,true);
 h.audio.currentTime=9.49;h.tick();assert.equal(h.element('lyricCurrent').textContent,'♪ 전주 ♪');
 h.audio.currentTime=9.5;h.tick();assert.equal(h.element('lyricCurrent').textContent,'첫 번째 줄');
 h.audio.currentTime=15;h.tick();assert.equal(h.element('lyricPrev').textContent,'첫 번째 줄');assert.equal(h.element('lyricCurrent').textContent,'♪ 간주 ♪');assert.equal(h.element('lyricNext').textContent,'두 번째 줄');
 h.audio.currentTime=19.5;h.tick();assert.equal(h.element('lyricCurrent').textContent,'두 번째 줄');
 h.element('track1').emit('click');await h.resolve(1,sampleLrc);h.audio.currentTime=19;h.tick();assert.equal(h.element('lyricCurrent').textContent,'두 번째 줄');
});
test('single mode stops and all mode follows reordered tracks',async()=>{
 const h=harness({settings:{playbackMode:'single'}});await h.resolve(0,sampleLrc);h.audio.emit('ended');assert.equal(h.audio.src,sampleTracks[0].audio);
 h.order.move('sample-2',1);h.element('playbackModeAll').emit('change');h.audio.emit('ended');assert.equal(h.audio.src,sampleTracks[2].audio);
 h.element('previousTrack').emit('click');assert.equal(h.audio.src,sampleTracks[0].audio);
});
test('stale lyric requests cannot overwrite selected lyrics',async()=>{
 const h=harness();h.element('nextTrack').emit('click');await h.resolve(1,sampleLrc);await h.resolve(0,'[00:00.00]오래된 응답');h.audio.currentTime=19;h.tick();assert.equal(h.element('lyricCurrent').textContent,'두 번째 줄');
});
test('lead edits update cues while preserving audio time and reject invalid values',async()=>{
 const h=harness();await h.resolve(0,sampleLrc);h.audio.currentTime=8;h.tick();h.element('lyricLeadValue').value='2';h.element('lyricLeadSave').emit('click');assert.equal(h.audio.currentTime,8);assert.equal(h.element('lyricCurrent').textContent,'첫 번째 줄');
 h.element('lyricLeadValue').value='99';h.element('lyricLeadSave').emit('click');assert.equal(h.element('lyricLeadValue').attributes['aria-invalid'],'true');
});
test('live lyric revisions preserve audio and duplicate IDs are ignored',async()=>{
 const h=harness();await h.resolve(0,sampleLrc);h.audio.currentTime=10;await h.audio.play();h.context.window.RadioPlayer.syncTracks([{...sampleTracks[0],custom:false,syncnote:true,revision:'2',lrcText:'[00:01.00]수정한 줄',reviewStatus:{pending:0}}]);assert.equal(h.audio.currentTime,10);assert.equal(h.audio.paused,false);assert.equal(h.element('lyricCurrent').textContent,'수정한 줄');
 h.context.window.RadioPlayer.addTracks([{...sampleTracks[0],custom:true}]);assert.equal(h.order.ids.length,3);
});
