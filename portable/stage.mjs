import {copyFile,mkdir,readFile,readdir,writeFile} from 'node:fs/promises';
import {dirname,join,relative,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {createHash} from 'node:crypto';
import {exportRadioSite} from '../scripts/export-site.mjs';
import {loadCatalog} from '../catalog.mjs';
const root=resolve(dirname(fileURLToPath(import.meta.url)),'..');
const destination=resolve(process.argv[2]);
if(!relative(join(root,'dist'),destination)||relative(join(root,'dist'),destination).startsWith('..'))throw Error('Staging requires a fresh subdirectory of dist');
const app=join(destination,'app'),eventAssets=process.env.RADIO_EVENT_ASSETS||root;
await exportRadioSite(app,{source:root,eventAssets});
const lifecycle=`<script>
(()=>{
 const connection=new EventSource('./__portable-events');
 const stopped=()=>{connection.close();const audio=document.getElementById('audio');audio.pause();const status=document.getElementById('lyricsStatus');status.hidden=false;status.textContent='라디오가 종료되었습니다. 실행 파일을 다시 여세요.';};
 connection.addEventListener('shutdown',stopped);connection.onerror=stopped;
})();
</script>`;

await writeFile(join(app,'index.html'),(await readFile(join(app,'index.html'),'utf8')).replace('</body>',lifecycle+'\n</body>'));
const event=loadCatalog(eventAssets);
if(event.catalog.tracks.length){
 const manifest=JSON.parse(await readFile(join(eventAssets,'event.json'),'utf8'));
 for(const track of manifest.tracks){
   if(!track.editableResult)continue;
   const input=JSON.parse(await readFile(join(eventAssets,track.editableResult),'utf8'));
   const target=join(app,track.editableResult);await mkdir(dirname(target),{recursive:true});
   const keys=['line','text','start','candidate_start','end','confidence','status','issues','accepted','reviewed_exclusion','review_decision','review_reason'];
   await writeFile(target,JSON.stringify({metadata:input.metadata,duration:input.duration,export:input.export,source:{source:input.source.source,audio_sha256:input.source.audio_sha256},lines:input.lines.map(row=>Object.fromEntries(keys.filter(k=>row[k]!==undefined).map(k=>[k,row[k]])))},null,2));
 }
 await writeFile(join(app,'event.json'),JSON.stringify(manifest,null,2));
}
for(const path of ['serve.mjs','catalog.mjs','song-library-server.mjs','syncnote-server.mjs'])await copyFile(join(root,path),join(app,path));
// Ship source/UI only. Models and Python dependencies are installed separately.
async function copySyncnote(directory=''){
  for(const entry of await readdir(join(root,'lrc-generator',directory),{withFileTypes:true})){
    const path=join(directory,entry.name);
    if(entry.isDirectory()){
      if(['modules','player_assets','static','fonts','.streamlit'].includes(entry.name))await copySyncnote(path);
    }else if(/\.(py|js|css|html|toml|ttf|png|txt|md)$/.test(entry.name)&&entry.name!=='AGENTS.md'){
      const bytes=await readFile(join(root,'lrc-generator',path)),target=join(app,'syncnote',path);
      await mkdir(dirname(target),{recursive:true});await writeFile(target,bytes);

    }
  }
}
await copySyncnote();

await copyFile(join(root,'portable/server.mjs'),join(app,'server.mjs'));
await copyFile(join(root,'portable/사용방법.txt'),join(destination,'사용방법.txt'));
await writeFile(join(app,'package.json'),JSON.stringify({name:'christmas-room-portable',private:true,type:'module'}));
const manifest=[];
async function collect(directory=''){
 for(const entry of await readdir(join(app,directory),{withFileTypes:true})){
  const path=join(directory,entry.name);if(entry.isDirectory())await collect(path);
  else{const bytes=await readFile(join(app,path));manifest.push({path:path.replaceAll('\\','/'),bytes:bytes.length,sha256:createHash('sha256').update(bytes).digest('hex')});}
 }
}
await collect();await writeFile(join(destination,'files.json'),JSON.stringify(manifest,null,2));
console.log(`Staged ${manifest.length} files and ${event.catalog.tracks.length} tracks`);
