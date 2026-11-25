import fs from 'node:fs/promises';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import {FileBlob,PresentationFile} from '@oai/artifact-tool';
const ROOT='/Users/wtf/Documents/ChatGPT/STAT3799 毕业设计';
const BUILD=path.join(ROOT,'work/progress_slides_20261017');
const SKILL='/Users/wtf/.codex/plugins/cache/openai-primary-runtime/presentations/26.1013.11914/skills/presentations';
const RUNTIME='/Users/wtf/.cache/codex-runtimes/codex-primary-runtime/dependencies';
process.env.RUNTIME_NODE_MODULES=path.join(RUNTIME,'node/node_modules');
const {finalizePresentation}=await import(pathToFileURL(path.join(SKILL,'container_tools/artifact_tool_utils.mjs')).href);
const tables=[4,5,6,7,8,9,10];
const result=await finalizePresentation({workspaceDir:ROOT,candidatePath:path.join(BUILD,'draft.pptx'),finalPath:path.join(ROOT,'outputs/STAT3799_Progress_Update_2026-10-17_Final.pptx'),pythonExecutable:path.join(RUNTIME,'python/bin/python3'),integrityValidatorPath:path.join(SKILL,'container_tools/inspect_presentation_package_integrity.py'),layoutValidatorPath:path.join(SKILL,'container_tools/inspect_presentation_layout_geometry.py'),layoutArgs:['--expected-slide-size-emu','12192000,6858000','--validate-heading-fit',...tables.flatMap(n=>['--require-native-table-slide',String(n)])],requiredNativeTableOwnerSlides:tables,requiredNativeChartOwnerSlides:[4],materializeLiteralChartWorkbooks:true,fontPolicy:{basis:'design',families:['Arial']},verifyArtifactToolImport:true,receiptPath:path.join(BUILD,'validation-final.json')});
const p=await PresentationFile.importPptx(await FileBlob.load(result.finalPath));
await fs.mkdir(path.join(BUILD,'final_previews'),{recursive:true});
for(const [i,s]of p.slides.items.entries()){
  const b=await p.export({slide:s,format:'png',scale:1});
  await fs.writeFile(path.join(BUILD,'final_previews',`slide-${String(i+1).padStart(2,'0')}.png`),new Uint8Array(await b.arrayBuffer()));
}
console.log(JSON.stringify({file:result.finalPath,slides:p.slides.items.length,warnings:result.presentationLayout.warnings}));
