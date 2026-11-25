import fs from 'node:fs/promises';
import path from 'node:path';
import {FileBlob, PresentationFile} from '@oai/artifact-tool';
const root='/Users/wtf/Documents/ChatGPT/STAT3799 毕业设计';
const build=path.join(root,'work/progress_slides_20261022');
const p=await PresentationFile.importPptx(await FileBlob.load(path.join(root,'outputs/STAT3799_Progress_Update_2026-10-17_Final.pptx')));
const result=await p.inspect({select:'$.slides[*]',include:['id','index','title','elements.id','elements.kind','elements.text','elements.position','elements.style','notes.text']});
await fs.writeFile(path.join(build,'source-inspection.json'),JSON.stringify(result.records,null,2));
for(const [i,s]of p.slides.items.entries()){
 const b=await p.export({slide:s,format:'png',scale:1});
 await fs.writeFile(path.join(build,'source_preview',`slide-${String(i+1).padStart(2,'0')}.png`),new Uint8Array(await b.arrayBuffer()));
}
console.log(JSON.stringify({slides:p.slides.items.length,slideIds:result.records.map(r=>r.id),masters:p.masters.items.length}));
