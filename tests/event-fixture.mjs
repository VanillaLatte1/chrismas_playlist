import {mkdtemp,mkdir,writeFile,rm} from 'node:fs/promises';
import {join,dirname} from 'node:path';
import {tmpdir} from 'node:os';
import {radioAssetPaths} from '../serve.mjs';
import {sampleTracks} from './playback-harness.mjs';
export async function fixture(t){
 const root=await mkdtemp(join(tmpdir(),'playlist-event-'));t.after(()=>rm(root,{recursive:true,force:true}));
 const source=join(root,'source'),assets=join(root,'assets'),output=join(root,'site');
 for(const path of radioAssetPaths()){await mkdir(dirname(join(source,path)),{recursive:true});await writeFile(join(source,path),'fixture');}
 await writeFile(join(source,'fonts/levelup/LICENSE.txt'),'license');
 const manifest={version:1,id:'fixture',revision:'1',settings:{playbackMode:'single'},tracks:[{...sampleTracks[0],editableResult:'./editable-results/sample.json'}]};
 for(const [path,content] of [['audio/sample-0.wav','RIFF0000WAVEfixture'],['sample-0.lrc','[00:10.00]테스트 가사'],['covers/placeholder.svg','<svg/>'],['editable-results/sample.json','{"private":"PRIVATE"}'],['.env','PRIVATE']]){await mkdir(dirname(join(assets,path)),{recursive:true});await writeFile(join(assets,path),content);}
 await writeFile(join(assets,'event.json'),JSON.stringify(manifest));return {root,source,assets,output,manifest};
}
