import fs from 'node:fs/promises';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { pathToFileURL } from 'node:url';
import { FileBlob, PresentationFile } from '@oai/artifact-tool';

const workspaceDir = '/Users/wtf/Documents/ChatGPT/STAT3799 毕业设计';
const buildDir = path.join(workspaceDir, 'work/stat3799_first_meeting');
const skillDir = '/Users/wtf/.codex/plugins/cache/openai-primary-runtime/presentations/26.921.10847/skills/presentations';
const python = '/Users/wtf/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3';
const sourcePath = path.join(workspaceDir, 'outputs/STAT3799_First_Meeting_WANG_ZIJIE_CV_Updated.pptx');
const finalPath = path.join(workspaceDir, 'outputs/STAT3799_First_Meeting_WANG_ZIJIE_Reading_Updated.pptx');
const sourceSha256 = createHash('sha256').update(await fs.readFile(sourcePath)).digest('hex');
const { finalizePresentation } = await import(pathToFileURL(path.join(skillDir, 'container_tools/artifact_tool_utils.mjs')).href);
const presentation = await PresentationFile.importPptx(await FileBlob.load(sourcePath));
const before = await presentation.inspect({ kind: 'slide,textbox', maxChars: 100000 });
const records = before.ndjson.split('\n').filter(Boolean).map(line => JSON.parse(line));
function shape(name) {
  const record = records.find(item => item.kind === 'textbox' && item.slideIndex === 5 && item.name === name);
  if (!record) throw new Error(`Missing inspected text box ${name}`);
  return presentation.resolve(record.id);
}
function edit(name, text, position, size) {
  const target = shape(name);
  target.text.replace(target.text.toString(), text);
  if (position) target.position = position;
  if (size) target.text.fontSize = size;
}

edit('title-6', 'Initial Reading and Next Steps');
edit('preparation-status-label', 'Three foundation papers');
edit('preparation-status',
  'CLIP: image-text matching\nSAM: promptable object masks\n3DGS: 3D scene representation',
  { left: 64, top: 231, width: 552, height: 135 }, 27);
edit('preparation-reading-label', 'Connection to the project',
  { left: 64, top: 404, width: 548, height: 48 });
edit('preparation-reading',
  'Link object semantics to 3D instances\nDefine spatial relations and scale\nEvaluate answers against geometry',
  { left: 64, top: 466, width: 548, height: 135 }, 27);
edit('next-week1', 'Define task and reference frame\nChoose data, model and compute\nRun a small baseline');
edit('next-plan-qualification',
  'Initial conceptual understanding. Implementation and evaluation remain to do.');

presentation.slides.items[5].speakerNotes.textFrame.setText(
  'I have developed an initial conceptual understanding of the three reference papers. CLIP learns image and text representations using contrastive learning, which supports language-based matching and zero-shot classification with text candidates. Original CLIP does not directly provide object masks or 3D coordinates. SAM predicts masks from prompts such as points, boxes and existing masks. These masks identify image regions, but do not automatically supply semantic object names. Original SAM text-to-mask experiments are exploratory, rather than the standard prompt interface in its public checkpoints. 3D Gaussian Splatting optimizes an explicit 3D Gaussian representation from calibrated multi-view images and sparse SfM points for fast novel-view rendering. Its rendering objective does not automatically assign object identities or establish reliable spatial relations.\n\n' +
  'My main question is how to connect object semantics to 3D instances and obtain spatial evidence that a language model can use. One possible extension is to associate image masks across views, attach semantic features to 3D objects, and build a scene graph with explicitly defined spatial relations. This is a proposed research connection, not an end-to-end system already established by the three original papers. Geometry quality, scale and the reference frame would need careful validation. Monocular SfM does not on its own guarantee metric scale. A reconstruction that renders well also does not automatically guarantee accurate object distances.\n\n' +
  'For a manageable initial experiment, we could use existing object-level geometry annotations to compare image-only spatial question answering with answers supported by coordinates. If relations are supplied directly, we should distinguish that condition from supplying coordinates, because relation inputs may already encode the target answer. We do not necessarily need all three methods in the first baseline or need to train them from scratch. The scope and implementation choices remain to agree with Xiaohu. In week one I propose defining the task and reference frame, choosing the data, model and compute setup, and running a small baseline. In week two I would compare geometry inputs, inspect failure cases and review progress. These timings are tentative. I have not claimed reproduction results or completed experiments.\n\n' +
  'Sources:\n' +
  'Student-supplied learning notes in this conversation.\n' +
  'Radford et al., Learning Transferable Visual Models From Natural Language Supervision, ICML 2021: https://proceedings.mlr.press/v139/radford21a.html and https://proceedings.mlr.press/v139/radford21a/radford21a.pdf\n' +
  'Kirillov et al., Segment Anything, ICCV 2023: https://arxiv.org/html/2304.02643v1 and original official code https://github.com/facebookresearch/segment-anything\n' +
  'Kerbl et al., 3D Gaussian Splatting for Real-Time Radiance Field Rendering, SIGGRAPH 2023: https://arxiv.org/html/2308.04079v1 and https://repo-sam.inria.fr/fungraph/3d-gaussian-splatting/\n' +
  'SfM scale and alignment: official Tanks and Temples benchmark tutorial https://www.tanksandtemples.org/tutorial/\n' +
  'Project scope: HKU SAAS Project 14 description supplied by the student. Spatial reasoning is a tentative focus for discussion.'
);

await fs.mkdir(path.join(buildDir, 'previews_reading_updated'), { recursive: true });
const candidatePath = path.join(buildDir, 'candidate_reading_updated.pptx');
await (await PresentationFile.exportPptx(presentation)).save(candidatePath);
console.log(JSON.stringify({ stage: 'draft-exported', candidatePath }));
await finalizePresentation({
  workspaceDir, candidatePath, finalPath,
  pythonExecutable: python,
  integrityValidatorPath: path.join(skillDir, 'container_tools/inspect_presentation_package_integrity.py'),
  layoutValidatorPath: path.join(skillDir, 'container_tools/inspect_presentation_layout_geometry.py'),
  explicitTotalSlideCount: 7,
  requiredNativeTableOwnerSlides: [5], requiredNativeChartOwnerSlides: [],
  layoutArgs: ['--expected-slide-size-emu', '12192000,6858000', '--validate-bullet-geometry', '--validate-heading-fit', '--validate-heading-punctuation', '--require-native-table-slide', '5'],
  fontPolicy: { basis: 'reference', families: ['Helvetica Neue'], referencePath: sourcePath, referenceSha256: sourceSha256 },
  verifyArtifactToolImport: true,
  receiptPath: path.join(buildDir, 'validation_reading_updated.json'),
});
console.log(JSON.stringify({ stage: 'finalized', finalPath }));
const finalPresentation = await PresentationFile.importPptx(await FileBlob.load(finalPath));
for (let i = 0; i < finalPresentation.slides.items.length; i++) {
  const slide = finalPresentation.slides.items[i];
  const preview = await finalPresentation.export({ slide, format: 'png', scale: 1.25 });
  await fs.writeFile(path.join(buildDir, `previews_reading_updated/slide-${i + 1}.png`), new Uint8Array(await preview.arrayBuffer()));
  console.log(JSON.stringify({ stage: 'rendered', slide: i + 1 }));
}
const inspection = await finalPresentation.inspect({ kind: 'slide,textbox,image,table,notes', maxChars: 160000 });
await fs.writeFile(path.join(buildDir, 'inspection_reading_updated.ndjson'), inspection.ndjson);
console.log(JSON.stringify({ stage: 'complete', finalPath }));
