import {readFile,writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {resolve,join} from 'node:path';
import {loadCatalog} from '../catalog.mjs';
const directory=resolve(process.argv[2]);
const {files}=loadCatalog(directory,{required:true}),hashes={};
for(const [route,[path]] of files)hashes[route]=createHash('sha256').update(await readFile(path)).digest('hex');
await writeFile(join(directory,'checksums.json'),JSON.stringify(hashes,null,2)+'\n');
console.log(`Recorded ${files.size} playback asset hashes`);
