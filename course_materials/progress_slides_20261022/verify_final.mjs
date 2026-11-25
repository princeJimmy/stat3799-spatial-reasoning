import fs from 'node:fs/promises';
import path from 'node:path';
import {FileBlob,PresentationFile} from '@oai/artifact-tool';
const root='/Users/wtf/Documents/ChatGPT/STAT3799 毕业设计';
const build=path.join(root,'work/progress_slides_20261022');
const file=path.join(root,'outputs/STAT3799_Progress_Update_2026-10-22_Updated.pptx');
const p=await PresentationFile.importPptx(await FileBlob.load(file));
await fs.mkdir(path.join(build,'final_previews'),{recursive:true});
for(const [i,s]of p.slides.items.entries()){
 const b=await p.export({slide:s,format:'png',scale:1});
 await fs.writeFile(path.join(build,'final_previews',`slide-${String(i+1).padStart(2,'0')}.png`),new Uint8Array(await b.arrayBuffer()));
}
const inspect=await p.inspect({select:'$.slides[*]',include:['id','index','title','elements.kind','elements.text','notes.text']});
await fs.writeFile(path.join(build,'final-content.json'),JSON.stringify(inspect.records,null,2));
const manifest=JSON.parse(await fs.readFile(path.join(build,'edit_manifest.json'),'utf8'));
manifest.finalSlideCount=p.slides.items.length;
manifest.finalPptxReimportedAndRendered=true;
await fs.writeFile(path.join(build,'edit_manifest.json'),JSON.stringify(manifest,null,2));
console.log(JSON.stringify({slides:p.slides.items.length,file}));
