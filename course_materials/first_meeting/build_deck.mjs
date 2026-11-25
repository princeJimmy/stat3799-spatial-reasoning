import fs from 'node:fs/promises';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { Presentation, PresentationFile, FileBlob } from '@oai/artifact-tool';

const workspaceDir = '/Users/wtf/Documents/ChatGPT/STAT3799 毕业设计';
const TMP_DIR = path.join(workspaceDir, 'work/stat3799_first_meeting');
const SKILL_DIR = '/Users/wtf/.codex/plugins/cache/openai-primary-runtime/presentations/26.921.10847/skills/presentations';
const RUNTIME_PYTHON = '/Users/wtf/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3';
const FINAL_PPTX = path.join(workspaceDir, 'outputs/STAT3799_First_Meeting_WANG_ZIJIE_CV_Updated.pptx');
const imageManifest = JSON.parse(await fs.readFile(path.join(TMP_DIR, 'assets/imagegen_manifest.json'), 'utf8'));
const { resolvePresentationFont, makeNativeBulletParagraphs, finalizePresentation } =
  await import(pathToFileURL(path.join(SKILL_DIR, 'container_tools/artifact_tool_utils.mjs')).href);
const font = resolvePresentationFont();
const C = {
  paper: '#FAFAF7', navy: '#112E3B', ink: '#18343E', teal: '#126B6B',
  muted: '#53676D', pale: '#EAF2EF', line: '#CCD9D6', white: '#FFFFFF',
};
const presentation = Presentation.create({ slideSize: { width: 1280, height: 720 } });
presentation.theme.colorScheme = {
  name: 'Spatial AI Academic',
  themeColors: {
    accent1: C.teal, accent2: C.navy, accent3: '#708D83', accent4: '#AA7758',
    accent5: '#6D83A4', accent6: '#697985', bg1: C.paper, bg2: C.pale,
    tx1: C.ink, tx2: C.muted, dk1: '#000000', dk2: C.navy,
    lt1: C.white, lt2: C.pale, hlink: C.teal, folHlink: '#486C83',
  },
};
function txt(slide, name, content, x, y, w, h, size = 28, color = C.ink, bold = false, extra = {}) {
  const shape = slide.shapes.add({
    geometry: 'textbox', name, position: { left: x, top: y, width: w, height: h },
    fill: 'none', line: { fill: 'none', width: 0 },
  });
  shape.text = content;
  shape.text.style = {
    typeface: font, fontSize: size, color, bold, autoFit: 'none', wrap: 'square',
    verticalAlignment: 'top', alignment: 'left',
    insets: { top: 0, right: 0, bottom: 0, left: 0 }, ...extra,
  };
  return shape;
}
function bullets(slide, name, items, x, y, w, h, size = 28, gap = 16) {
  return txt(slide, name, makeNativeBulletParagraphs(items, {
    marginLeftPoints: 19, hangingPoints: 10, spaceAfterPoints: gap,
  }), x, y, w, h, size);
}
function base(title, number) {
  const slide = presentation.slides.add();
  slide.background.fill = C.paper;
  txt(slide, `title-${number}`, title, 64, 48, 1152, 74, 44, C.navy, true);
  txt(slide, `folio-${number}`, String(number), 1160, 672, 52, 26, 20, C.muted, false, { alignment: 'right' });
  return slide;
}
function notes(slide, script, source = '') {
  slide.speakerNotes.textFrame.setText(`${script}${source ? '\n\nSources and scope:\n' + source : ''}`);
}
const projectSource = 'HKU SAAS Project 14 description supplied by the student in this conversation: Spatial AI: Open-world Multi-modal Scene Understanding with LLMs. Project examples include language-queryable 3D representations, unseen-category discovery, and improving spatial reasoning. The selected direction in this deck is a proposal for discussion, not an approved project scope.';
const backgroundSource = 'Sources: student-supplied Resume___Computer_Science.pdf and Resume___Quant.pdf, both in /Users/wtf/Desktop/实习/2027 暑假/x简历/英文/模版/. The relevant sections are Education, ICBC (Asia) professional experience, and HKU Young Scientist Scheme research experience. Prior conversation supplies deep learning study and the limited computer vision background. The CV states that a paper was submitted to ASTIN Bulletin, not accepted or published. No PyTorch proficiency is assumed.';

// 1. Cover. The foreground title stays editable.
{
  const slide = presentation.slides.add();
  slide.background.fill = C.navy;
  slide.images.add({
    blob: new Uint8Array(await fs.readFile(path.join(TMP_DIR, 'assets/cover_concept.png'))),
    contentType: 'image/png', alt: 'Conceptual point-cloud illustration of a room', fit: 'cover',
    position: { left: 0, top: 0, width: 1280, height: 720 },
  });
  txt(slide, 'cover-title', 'Spatial AI', 68, 175, 550, 90, 72, C.white, true);
  txt(slide, 'cover-project-subtitle', 'Open-world Multi-modal\nScene Understanding\nwith LLMs', 72, 285, 550, 190, 39, '#E6F0F0');
  txt(slide, 'cover-meeting-type', 'Initial Project Discussion', 72, 530, 640, 42, 27, '#A7D5D1');
  txt(slide, 'cover-presenter', 'WANG ZIJIE\nSTAT3799', 72, 602, 620, 76, 25, '#E6F0F0');
  notes(slide,
    'Thank you for meeting with me, Xiaohu. I would like to briefly introduce my background, explain how I understand the Spatial AI project, and discuss a possible starting point. The research question and experiment plan are preliminary. I hope we can use this meeting to agree on the scope, the most useful materials to study, and a concrete first milestone.',
    projectSource + '\nCover visual: AI-generated conceptual illustration using the built-in imagegen tool. It does not depict a measured reconstruction or an experimental result.\nAsset: ' + path.join(TMP_DIR, imageManifest.cover.workspaceAsset) + '\nGeneration prompt: ' + imageManifest.cover.prompt);
}

// 2. Concrete research and engineering experience from the supplied CVs.
{
  const slide = base('Research and Engineering Background', 2);
  txt(slide, 'background-major', 'HKU Decision Analytics major', 64, 142, 1140, 36, 25, C.muted);
  txt(slide, 'background-foundation', 'Python, machine learning and deep learning', 64, 184, 1140, 36, 25);
  txt(slide, 'background-research-heading', 'HKU Young Scientist Scheme', 64, 251, 552, 46, 29, C.teal, true);
  txt(slide, 'background-research-date', 'Research Assistant, Jan–Jun 2026', 64, 310, 548, 38, 23, C.muted);
  txt(slide, 'background-research-project', 'Competitive insurance pricing\nin a stochastic duopoly', 64, 361, 548, 83, 28, C.navy, true);
  bullets(slide, 'background-research-details', [
    'Stochastic game modelling',
    'Python numerical optimisation',
    'Reproducible code for a paper\nsubmitted to ASTIN Bulletin',
  ], 64, 462, 548, 176, 25, 12);
  txt(slide, 'background-internship-heading', 'ICBC (Asia) FinTech internship', 668, 251, 548, 46, 29, C.teal, true);
  txt(slide, 'background-internship-date', 'Financial Technology, Jul–Aug 2026', 668, 310, 548, 38, 23, C.muted);
  txt(slide, 'background-harness', 'Harness for locally\ndeployed LLM agents', 668, 361, 548, 83, 28, C.navy, true);
  bullets(slide, 'background-harness-details', [
    'Python and Java SDK components',
    'ReAct agents with MCP / tool integration',
    'Timeouts, retries and recovery',
  ], 668, 462, 548, 176, 25, 12);
  txt(slide, 'background-learning', 'Learning focus: computer vision and 3D geometry', 64, 650, 1070, 44, 25, C.teal);
  notes(slide,
    'I am a Decision Analytics student at HKU, with a foundation in Python, machine learning and deep learning. From January to June 2026, I worked as a research assistant through the HKU Young Scientist Scheme on competitive insurance pricing in a multi-period stochastic duopoly. I developed the stochastic game model and implemented numerical optimisation in Python. I checked gradients, convergence and pricing constraints, and contributed reproducible code for a paper submitted to ASTIN Bulletin. This gave me experience in translating a research question into a model and testing the implementation. During my summer internship at ICBC Asia, I developed Python and Java SDK components for an internal LLM agent platform. My work included ReAct execution, MCP and tool interfaces, and reliability controls such as timeouts, retries and recovery snapshots. I would like to bring that research and engineering experience to this project while building a stronger foundation in computer vision and 3D geometry.',
    backgroundSource);
}

// 3. Project interpretation with an explicitly illustrative scene.
{
  const slide = base('My Understanding of the Project', 3);
  txt(slide, 'project-open-world-title', 'Open-world perception', 64, 178, 400, 56, 30, C.teal, true);
  txt(slide, 'project-open-world-body', 'Recognize objects beyond a\nfixed category list and\nhandle unfamiliar objects.', 64, 247, 430, 137, 28);
  txt(slide, 'project-spatial-title', 'Spatial reasoning', 64, 421, 420, 52, 30, C.teal, true);
  txt(slide, 'project-spatial-body', 'Ground language in layout,\ndistance, occlusion and\n3D structure.', 64, 489, 430, 133, 28);
  slide.images.add({
    blob: new Uint8Array(await fs.readFile(path.join(TMP_DIR, 'assets/scene_example.png'))),
    contentType: 'image/png', alt: 'Fictional room with a cup on a table, a chair and a cabinet',
    fit: 'contain', position: { left: 550, top: 170, width: 666, height: 444 },
  });
  txt(slide, 'project-query-example', 'Example: Is the cup closer than the chair?', 550, 624, 658, 40, 26, C.navy, true);
  txt(slide, 'project-image-disclosure', 'Illustrative scene, not experimental data', 550, 670, 625, 26, 20, C.muted);
  notes(slide,
    'I understand the project as combining perception, a representation of 3D structure, and language-based reasoning. The brief highlights two challenges. First, real scenes can contain unfamiliar objects outside a predefined category list. Second, a multimodal model may identify the objects but still struggle with their spatial relationships. In this illustrative room, a question could ask whether the cup is closer to the camera than the chair. A reliable answer should have geometric evidence. The project description also mentions layout, occlusion and metric scale. I would like to choose a manageable part of that overall problem with your guidance.',
    projectSource + '\nScene visual: fictional, AI-generated illustration using the built-in imagegen tool. The illustration supports an example question only. No metric distance or model performance is inferred from it.\nAsset: ' + path.join(TMP_DIR, imageManifest.scene.workspaceAsset) + '\nGeneration prompt: ' + imageManifest.scene.prompt);
}

// 4. The research question is visibly tentative.
{
  const slide = base('A Possible Research Question', 4);
  txt(slide, 'rq-tentative-label', 'Preliminary direction for discussion', 64, 151, 1152, 42, 26, C.teal);
  txt(slide, 'rq-main', 'Can structured 3D information\nimprove spatial question answering\nin a multimodal model?', 64, 223, 1152, 209, 49, C.navy, true);
  txt(slide, 'rq-position-title', 'Relative position', 64, 477, 520, 48, 29, C.teal, true);
  txt(slide, 'rq-position-example', 'Left / right and above / below\nwith a defined reference frame', 64, 533, 542, 88, 27);
  txt(slide, 'rq-distance-title', 'Distance comparison', 668, 477, 548, 48, 29, C.teal, true);
  txt(slide, 'rq-distance-example', 'Which object is closer\nto the camera?', 668, 533, 548, 88, 27);
  txt(slide, 'rq-scope-note', 'Scope to agree: begin with spatial reasoning, then consider open-world extensions.', 64, 651, 1060, 43, 23, C.muted);
  notes(slide,
    'One possible question is whether explicit 3D information can improve spatial question answering. This is a hypothesis to test, rather than a finding. To keep the first experiment manageable, I suggest relative position and distance comparison. We would define the reference frame clearly, since left and right depend on the viewpoint. Structured information could be object coordinates or a small set of spatial relations. I am not assuming that we need a full scene graph or a reconstruction pipeline at the outset. I would like your advice on whether this direction matches the project, and how we should connect it to the open-world objective.',
    projectSource + '\nThe selected question, limited task scope and proposed sequence are new hypotheses for mentor discussion. They do not claim novelty or prior experimental evidence.');
}

// 5. Editable native table for the planned comparison.
{
  const slide = base('Initial Experiment Plan', 5);
  txt(slide, 'experiment-label', 'Proposed comparison', 64, 143, 1152, 40, 26, C.teal);
  const values = [
    ['Setting', 'Input', 'Purpose'],
    ['Baseline', 'Image and question', 'Measure the model\'s initial performance'],
    ['Geometry-assisted', 'Same image and question,\nplus annotated coordinates\nor spatial relations', 'Test the effect of\nexplicit geometry'],
  ];
  const table = slide.tables.add({
    rows: 3, columns: 3, left: 64, top: 203, width: 1152, height: 272,
    columnWidths: [280, 505, 367], values,
  });
  table.styleOptions = { headerRow: true, bandedRows: false };
  table.rows[0].height = 58;
  table.rows[1].height = 98;
  table.rows[2].height = 116;
  table.borders.assign({ fill: C.line, style: 'solid', width: 1 });
  table.cells.block({ row: 0, column: 0, rowCount: 3, columnCount: 3 }).assign({
    textStyle: { typeface: font, fontSize: 25, color: C.ink },
    margins: { top: 13, right: 16, bottom: 13, left: 16 }, anchor: 'center',
  });
  for (let c = 0; c < 3; c++) {
    table.getCell(0, c).fill = C.navy;
    table.getCell(0, c).text.style = { typeface: font, fontSize: 25, bold: true, color: C.white };
    table.getCell(1, c).fill = '#FFFFFF';
    table.getCell(2, c).fill = C.pale;
  }
  txt(slide, 'experiment-controls-label', 'Controls', 64, 518, 520, 45, 28, C.teal, true);
  txt(slide, 'experiment-controls', 'Same model and question set\nConsistent prompts and evaluation', 64, 575, 540, 82, 26);
  txt(slide, 'experiment-evaluation-label', 'Evaluation', 668, 518, 548, 45, 28, C.teal, true);
  txt(slide, 'experiment-evaluation', 'Accuracy by relation type\nCase-based error analysis', 668, 575, 548, 82, 26);
  notes(slide,
    'I propose comparing two settings using the same multimodal model. The baseline receives the scene image and a question. The second setting receives the same inputs plus annotated coordinates or spatial relations. We should keep the question set, the general prompt structure and the evaluation procedure consistent, while accounting for the additional input information. I would measure accuracy separately for each relation type and inspect failure cases. The first stage would use existing geometry annotations, if available, to separate errors in reasoning from errors in perception. If the idea is useful, a later stage could investigate automatic extraction of the geometry. The dataset and model still need to be selected with your guidance.',
    projectSource + '\nAll methods, controls and evaluation choices on this slide describe a proposed experiment. No experiment has been represented as completed. The table contains no empirical measurements.');
}

// 6. Reading is explicitly planned, not claimed as completed.
{
  const slide = base('Preparation and Next Steps', 6);
  txt(slide, 'preparation-status-label', 'Starting point', 64, 169, 512, 48, 29, C.teal, true);
  txt(slide, 'preparation-status', 'Project brief reviewed\nResearch scope to agree with mentor', 64, 231, 532, 91, 27);
  txt(slide, 'preparation-reading-label', 'Planned reading', 64, 361, 532, 48, 29, C.teal, true);
  txt(slide, 'preparation-reading', 'CLIP (Radford et al., 2021)\nSegment Anything (Kirillov et al., 2023)\n3D Gaussian Splatting (Kerbl et al., 2023)', 64, 424, 548, 164, 25);
  txt(slide, 'next-week1-label', 'Week 1', 668, 169, 548, 48, 29, C.teal, true);
  txt(slide, 'next-week1', 'Agree on scope and priority papers\nChoose data, model and compute\nRun a small baseline', 668, 231, 548, 135, 27);
  txt(slide, 'next-week2-label', 'Week 2', 668, 404, 548, 48, 29, C.teal, true);
  txt(slide, 'next-week2', 'Compare inputs with geometry\nInspect failures and collect examples\nReview progress with Xiaohu', 668, 466, 548, 135, 27);
  txt(slide, 'next-plan-qualification', 'Tentative sequence. Reading priorities and timing to confirm with the mentor.', 64, 643, 1080, 46, 23, C.muted);
  notes(slide,
    'I have reviewed the project brief and identified a possible starting question. The brief lists CLIP, Segment Anything and 3D Gaussian Splatting as references. I have included them as planned reading, rather than claiming to have completed a literature review. I would appreciate your recommendation on which papers are essential for our chosen direction. My tentative first week would focus on agreeing the scope, selecting the data and model, checking the available compute, and running a small baseline. In the second week, I would try the additional geometric inputs and collect examples of successes and failures. Please let me know if this sequence or timing should change.',
    projectSource + '\nReferences listed in the supplied brief: Radford et al., Learning Transferable Visual Models From Natural Language Supervision, ICML 2021; Kirillov et al., Segment Anything, ICCV 2023; Kerbl et al., 3D Gaussian Splatting for Real-Time Radiance Field Rendering, SIGGRAPH 2023. Their contents are not summarized or presented as read. The schedule is a tentative proposal.');
}

// 7. Concrete decisions for the first meeting.
{
  const slide = base('Questions for Discussion', 7);
  bullets(slide, 'discussion-questions', [
    'Which research direction and scope should I prioritize?',
    'Which papers and existing lab resources should I start with?',
    'Which dataset, model and compute setup should I use?',
    'What should I deliver for our next meeting?',
    'How should we schedule progress updates and key milestones?',
  ], 64, 173, 1140, 375, 30, 22);
  txt(slide, 'discussion-outcome', 'Meeting goal: an agreed task and a concrete first milestone.', 64, 594, 1110, 82, 31, C.teal, true);
  notes(slide,
    'These are the decisions I hope we can make today. I would especially like to agree on the research scope, the first papers to read, and whether there is an existing dataset or codebase I can build on. I also need to understand the available compute and the expected result for our next meeting. Professor Han mentioned preparing materials ahead of key milestones, so it would be useful to confirm those milestones and the routine for progress updates. I am happy to revise the initial idea based on your recommendations. My main goal is to leave with a specific first task that I can carry out and report back on.',
    'Meeting context: user-supplied chat screenshot. Professor Kai Han introduced Xiaohu Huang as the day-to-day mentor and requested materials ahead of key milestones. Xiaohu requested slides for the initial online meeting. No meeting cadence or resource availability has yet been assumed.');
}

await fs.mkdir(path.join(TMP_DIR, 'previews_cv_updated'), { recursive: true });
await fs.mkdir(path.dirname(FINAL_PPTX), { recursive: true });
const candidatePath = path.join(TMP_DIR, 'candidate_cv_updated.pptx');
await (await PresentationFile.exportPptx(presentation)).save(candidatePath);
console.log(JSON.stringify({ stage: 'draft-exported', font, candidatePath }));

const result = await finalizePresentation({
  workspaceDir, candidatePath, finalPath: FINAL_PPTX,
  pythonExecutable: RUNTIME_PYTHON,
  integrityValidatorPath: path.join(SKILL_DIR, 'container_tools/inspect_presentation_package_integrity.py'),
  layoutValidatorPath: path.join(SKILL_DIR, 'container_tools/inspect_presentation_layout_geometry.py'),
  explicitTotalSlideCount: 7,
  requiredNativeTableOwnerSlides: [5], requiredNativeChartOwnerSlides: [],
  layoutArgs: ['--expected-slide-size-emu', '12192000,6858000', '--validate-bullet-geometry', '--validate-heading-fit', '--validate-heading-punctuation', '--require-native-table-slide', '5'],
  fontPolicy: { basis: 'design', families: [font] },
  verifyArtifactToolImport: true,
  receiptPath: path.join(TMP_DIR, 'validation_cv_updated.json'),
});
console.log(JSON.stringify({ stage: 'finalized', finalPath: FINAL_PPTX, result }));

const finalPresentation = await PresentationFile.importPptx(await FileBlob.load(FINAL_PPTX));
for (let i = 0; i < finalPresentation.slides.items.length; i++) {
  const slide = finalPresentation.slides.items[i];
  const preview = await finalPresentation.export({ slide, format: 'png', scale: 1.25 });
  await fs.writeFile(path.join(TMP_DIR, `previews_cv_updated/slide-${i + 1}.png`), new Uint8Array(await preview.arrayBuffer()));
  console.log(JSON.stringify({ stage: 'rendered', slide: i + 1 }));
}
const inspection = await finalPresentation.inspect({ kind: 'slide,textbox,image,table,notes', maxChars: 150000 });
await fs.writeFile(path.join(TMP_DIR, 'inspection_cv_updated.ndjson'), inspection.ndjson);
console.log(JSON.stringify({ stage: 'complete', finalPath: FINAL_PPTX }));
