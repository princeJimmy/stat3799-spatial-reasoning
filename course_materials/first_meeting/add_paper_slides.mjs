import fs from 'node:fs/promises';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { pathToFileURL } from 'node:url';
import { FileBlob, PresentationFile } from '@oai/artifact-tool';

const workspaceDir = '/Users/wtf/Documents/ChatGPT/STAT3799 毕业设计';
const buildDir = path.join(workspaceDir, 'work/stat3799_first_meeting');
const skillDir = '/Users/wtf/.codex/plugins/cache/openai-primary-runtime/presentations/26.921.10847/skills/presentations';
const python = '/Users/wtf/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3';
const sourcePath = path.join(workspaceDir, 'outputs/STAT3799_First_Meeting_WANG_ZIJIE_Reading_Updated.pptx');
const finalPath = path.join(workspaceDir, 'outputs/STAT3799_First_Meeting_WANG_ZIJIE_Three_Papers.pptx');
const sourceSha256 = createHash('sha256').update(await fs.readFile(sourcePath)).digest('hex');
const { finalizePresentation } = await import(pathToFileURL(path.join(skillDir, 'container_tools/artifact_tool_utils.mjs')).href);
const p = await PresentationFile.importPptx(await FileBlob.load(sourcePath));
const snapshot = await p.inspect({ kind: 'slide,textbox,layout', maxChars: 100000 });
const records = snapshot.ndjson.split('\n').filter(Boolean).map(line => JSON.parse(line));
const oldSlideRecords = records.filter(r => r.kind === 'slide');
const oldSlides = oldSlideRecords.map(r => p.resolve(r.id));
const sourceLayout = p.layouts.items.find(l => l.id === '/ppt/slideLayouts/slideLayout1.xml');
const C = { paper: '#FAFAF7', navy: '#112E3B', ink: '#18343E', teal: '#126B6B', muted: '#53676D' };
const font = 'Helvetica Neue';
const previewDir = path.join(buildDir, 'previews_three_papers');
await fs.mkdir(previewDir, { recursive: true });
await fs.writeFile(path.join(buildDir, 'three_papers_before.ndjson'), snapshot.ndjson);
await fs.writeFile(path.join(buildDir, 'three_papers_before_slide6.layout.json'), await (await oldSlides[5].export({ format: 'layout' })).text());

function text(slide, name, value, x, y, w, h, size = 27, color = C.ink, bold = false, alignment = 'left') {
  const sh = slide.shapes.add({ geometry: 'textbox', name, position: { left: x, top: y, width: w, height: h }, fill: 'none', line: { fill: 'none', width: 0 } });
  sh.text = value;
  sh.text.style = { typeface: font, fontSize: size, color, bold, alignment, verticalAlignment: 'top', autoFit: 'none', wrap: 'square', insets: { top: 0, right: 0, bottom: 0, left: 0 } };
  return sh;
}
function base(key, title, author, index) {
  const s = p.slides.add();
  if (sourceLayout) s.setLayout(sourceLayout);
  s.background.fill = C.paper;
  text(s, `paper-title-${key}`, title, 64, 48, 1152, 74, 44, C.navy, true);
  text(s, `paper-author-${key}`, author, 64, 120, 1152, 36, 23, C.muted);
  text(s, `paper-folio-${key}`, String(index + 1), 1160, 672, 52, 26, 20, C.muted, false, 'right');
  s.moveTo(index);
  return s;
}
async function figure(slide, file, alt, frame) {
  slide.images.add({ blob: new Uint8Array(await fs.readFile(path.join(buildDir, 'assets', file))), contentType: 'image/png', alt, fit: 'contain', position: frame });
}

// Each of the three paper summaries occupies exactly one separate slide.
{
  const s = base('clip', 'CLIP: Image-Language Matching', 'Radford et al., ICML 2021', 3);
  text(s, 'clip-question', 'Which text description best matches an image?', 64, 170, 1152, 46, 30, C.teal, true);
  await figure(s, 'clip_paper_diagram.png', 'Authors’ CLIP diagram showing contrastive image-text pretraining and zero-shot classification', { left: 64, top: 224, width: 1152, height: 352 });
  text(s, 'clip-output', 'Output: image/text embeddings and similarity scores', 64, 584, 1152, 40, 26, C.navy, true);
  text(s, 'clip-project', 'Project role: language matching. Masks and 3D geometry need other modules.', 64, 630, 1080, 60, 25);
  s.speakerNotes.textFrame.setText(
    'CLIP learns two encoders through contrastive training on image-text pairs. It increases similarity for correct pairs relative to mismatched pairs. At inference, text descriptions supply candidate labels and cosine similarity ranks their match to an image. This supports zero-shot classification without training on the target dataset labels. Zero-shot does not mean the concept was absent from pretraining. The original model outputs embeddings and matching scores, rather than masks or 3D coordinates.\n\n' +
    'For this project, I could explore matching object-region features to language. This is a proposed use, and its reliability needs evaluation. My understanding is conceptual so far, rather than a completed reproduction.\n\n' +
    'Sources: student-supplied CLIP learning notes. Full paper title: Learning Transferable Visual Models From Natural Language Supervision. https://proceedings.mlr.press/v139/radford21a.html\n' +
    'Figure: authors’ diagram from the official OpenAI CLIP repository, shown without cropping. https://github.com/openai/CLIP and https://raw.githubusercontent.com/openai/CLIP/main/CLIP.png'
  );
}
{
  const s = base('sam', 'SAM: Promptable Segmentation', 'Kirillov et al., ICCV 2023', 4);
  text(s, 'sam-question', 'Which pixels belong to the target object?', 64, 170, 1152, 46, 30, C.teal, true);
  text(s, 'sam-method', 'Image and prompt encoders feed a mask decoder.', 64, 228, 1152, 46, 28);
  await figure(s, 'sam_paper_diagram.png', 'Original SAM Figure 4 showing the image encoder, prompt encoder, mask decoder and candidate masks', { left: 64, top: 291, width: 1152, height: 225 });
  text(s, 'sam-figure-scope', 'Original Figure 4. Text prompts reflect exploratory experiments.', 64, 525, 1152, 30, 21, C.muted);
  text(s, 'sam-output', 'Output: candidate masks and estimated mask quality', 64, 570, 1152, 42, 26, C.navy, true);
  text(s, 'sam-project', 'Project role: isolate 2D regions for semantic and 3D association.\nObject naming and cross-view correspondence need further work.', 64, 617, 1080, 74, 25);
  s.speakerNotes.textFrame.setText(
    'SAM predicts object masks from prompts. The original public model supports points, boxes and masks. The image encoder runs once per image, so subsequent prompts reuse its embedding. A prompt encoder and lightweight mask decoder then produce candidate masks. Multiple outputs handle ambiguous prompts, with estimated IoU scores to rank mask quality. These scores are not semantic class probabilities.\n\n' +
    'The paper also introduces a model-assisted data engine and SA-1B, with about 11 million images and 1.1 billion masks. For my project, masks could provide object regions for semantic matching and association across views. Naming objects and identifying the same instance in 3D require additional methods. I have not reported experimental results.\n\n' +
    'Sources: student-supplied SAM notes. Segment Anything, Kirillov et al., ICCV 2023. https://arxiv.org/html/2304.02643v1\n' +
    'Figure: original Figure 4, shown in full. The figure includes a text prompt branch. The slide qualification distinguishes this exploratory experiment from the standard original public model interface. https://arxiv.org/html/2304.02643v1/model_diagram.png\n' +
    'Official implementation: https://github.com/facebookresearch/segment-anything'
  );
}
{
  const s = base('3dgs', '3D Gaussian Splatting (3DGS)', 'Kerbl et al., SIGGRAPH 2023', 5);
  text(s, '3dgs-question', 'How can we render a scene quickly from new viewpoints?', 64, 170, 1152, 46, 30, C.teal, true);
  text(s, '3dgs-method', 'Optimize position, covariance, opacity and view-dependent colour.\nClone, split and prune Gaussians while fitting multi-view images.', 64, 228, 1152, 78, 27);
  await figure(s, '3dgs_paper_overview.png', 'Original 3DGS Figure 2 showing SfM initialization, Gaussian optimization, projection and differentiable rendering', { left: 64, top: 322, width: 1152, height: 214 });
  text(s, '3dgs-output', 'Output: a Gaussian scene and images from new viewpoints', 64, 556, 1152, 43, 26, C.navy, true);
  text(s, '3dgs-project', 'Project role: 3D representation and visualization.\nObject semantics, metric scale and geometry accuracy need validation.', 64, 613, 1080, 78, 25);
  s.speakerNotes.textFrame.setText(
    '3DGS starts from calibrated multi-view images and a sparse SfM point cloud. It optimizes Gaussian centres, covariance, opacity and spherical-harmonic colour coefficients for each scene. Anisotropic covariance controls shape and direction. Adaptive density control clones or splits Gaussians and prunes unsuitable ones. A differentiable tile-based renderer projects and blends splats in visibility order. Training minimizes differences between rendered images and photographs.\n\n' +
    'For Spatial AI, this supplies a candidate scene representation. Original 3DGS does not automatically assign semantic object identities. Reliable distance queries need object association, a distance definition and scale calibration. Rendering quality alone does not establish geometric accuracy. These are possible extensions, not completed experiments.\n\n' +
    'Sources: student-supplied 3DGS notes. Full paper title: 3D Gaussian Splatting for Real-Time Radiance Field Rendering. https://arxiv.org/html/2308.04079v1 and https://repo-sam.inria.fr/fungraph/3d-gaussian-splatting/\n' +
    'Figure: original Figure 2, shown without cropping. https://arxiv.org/html/2308.04079v1/overview_01.png\n' +
    'Scale and alignment: https://colmap.github.io/faq.html#geo-registration and https://www.tanksandtemples.org/tutorial/'
  );
}

// Preserve the existing research proposal and plans, avoiding a repeated paper list.
function originalText(name, value) {
  const r = records.find(r => r.kind === 'textbox' && r.name === name);
  if (!r) throw new Error(`Missing inspected element ${name}`);
  const sh = p.resolve(r.id);
  sh.text.replace(sh.text.toString(), value);
}
originalText('title-6', 'Next Steps');
originalText('preparation-status-label', 'Research focus');
originalText('preparation-status', 'Link object semantics to geometry\nDefine spatial relations and scale\nEvaluate answers against geometry');
originalText('preparation-reading-label', 'Current stage');
originalText('preparation-reading', 'Initial conceptual understanding\nImplementation and evaluation ahead');
originalText('next-plan-qualification', 'Tentative plan. Scope, resources and timing to confirm with the mentor.');
oldSlides[5].speakerNotes.textFrame.setText(
  'I have developed an initial conceptual understanding of the three reference papers. I would like to discuss how object semantics and 3D geometry could support reliable spatial question answering. The project focus remains tentative. A manageable first experiment could use existing object-level geometry annotations to separate reasoning errors from perception errors. If spatial relations already encode the target answer, we should treat those inputs separately from raw coordinates.\n\n' +
  'In week one I propose defining the task and reference frame, selecting data and a model, checking available compute and running a small baseline. In week two I would compare geometric inputs, inspect failures and review progress with Xiaohu. The timing remains to agree. No reproduction or experiment is represented as completed.\n\n' +
  'Sources: student-supplied project description and learning notes. The experimental idea and schedule are proposals for discussion.'
);
for (let i = 0; i < p.slides.items.length; i++) {
  const slide = p.slides.items[i];
  const oldRecord = oldSlideRecords.find(r => p.resolve(r.id) === slide);
  if (!oldRecord) continue;
  const folio = records.find(r => r.kind === 'textbox' && r.slideIndex === oldRecord.slideIndex && r.name?.startsWith('folio-'));
  if (folio) {
    const sh = p.resolve(folio.id);
    sh.text.replace(sh.text.toString(), String(i + 1));
  }
}
if (p.slides.items.length !== 10) throw new Error('Expected the seven source slides plus three paper slides');

const candidatePath = path.join(buildDir, 'candidate_three_papers.pptx');
await (await PresentationFile.exportPptx(p)).save(candidatePath);
console.log(JSON.stringify({ stage: 'draft-exported', candidatePath }));
await finalizePresentation({
  workspaceDir, candidatePath, finalPath,
  pythonExecutable: python,
  integrityValidatorPath: path.join(skillDir, 'container_tools/inspect_presentation_package_integrity.py'),
  layoutValidatorPath: path.join(skillDir, 'container_tools/inspect_presentation_layout_geometry.py'),
  explicitTotalSlideCount: 10,
  requiredNativeTableOwnerSlides: [8], requiredNativeChartOwnerSlides: [],
  layoutArgs: ['--expected-slide-size-emu', '12192000,6858000', '--validate-bullet-geometry', '--validate-heading-fit', '--validate-heading-punctuation', '--require-native-table-slide', '8'],
  fontPolicy: { basis: 'reference', families: [font], referencePath: sourcePath, referenceSha256: sourceSha256 },
  verifyArtifactToolImport: true,
  receiptPath: path.join(buildDir, 'validation_three_papers.json'),
});
console.log(JSON.stringify({ stage: 'finalized', finalPath }));
const finalPresentation = await PresentationFile.importPptx(await FileBlob.load(finalPath));
for (let i = 0; i < finalPresentation.slides.items.length; i++) {
  const slide = finalPresentation.slides.items[i];
  const preview = await finalPresentation.export({ slide, format: 'png', scale: 1.25 });
  await fs.writeFile(path.join(previewDir, `slide-${i + 1}.png`), new Uint8Array(await preview.arrayBuffer()));
  console.log(JSON.stringify({ stage: 'rendered', slide: i + 1 }));
}
const finalInspection = await finalPresentation.inspect({ kind: 'slide,textbox,image,table,notes', maxChars: 200000 });
await fs.writeFile(path.join(buildDir, 'inspection_three_papers.ndjson'), finalInspection.ndjson);
console.log(JSON.stringify({ stage: 'complete', finalPath }));
