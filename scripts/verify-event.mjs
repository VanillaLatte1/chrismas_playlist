import {readFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {resolve,join} from 'node:path';
import {loadCatalog} from '../catalog.mjs';
const directory=resolve(process.argv[2]);
const {catalog,files}=loadCatalog(directory,{required:true});
const hashes=JSON.parse(await readFile(join(directory,'checksums.json'),'utf8'));
for(const [route,[path]] of files){
 const hash=createHash('sha256').update(await readFile(path)).digest('hex');
 if(hashes[route]!==hash)throw Error(`Event asset checksum mismatch: ${route}`);
}
let cues=0;
for(const track of catalog.tracks){
 const lrc=await readFile(files.get(track.lrc.slice(1))[0],'utf8');
 const count=[...lrc.matchAll(/^\[\d+:\d+(?:\.\d+)?\]/gm)].length;
 if(!count)throw Error('Empty event lyrics');cues+=count;
 if(track.review){
  const review=JSON.parse(await readFile(files.get(track.review.slice(1))[0],'utf8'));
  if(review.pending!==0||review.confirmed!==count||review.source!==`https://www.youtube.com/watch?v=${track.videoId}`)throw Error('Unresolved or mismatched event review');
 }
}
console.log(`Verified ${catalog.tracks.length} tracks, ${cues} cues and ${files.size} asset hashes`);
