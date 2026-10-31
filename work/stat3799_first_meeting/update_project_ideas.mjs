import fs from 'node:fs/promises';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { pathToFileURL } from 'node:url';
import { FileBlob, PresentationFile } from '@oai/artifact-tool';

const workspaceDir = '/Users/wtf/Documents/ChatGPT/STAT3799 毕业设计';
const buildDir = path.join(workspaceDir, 'work/stat3799_first_meeting');
const skillDir = '/Users/wtf/.codex/plugins/cache/openai-primary-runtime/presentations/26.921.10847/skills/presentations';
const python = '/Users/wtf/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3';
const sourcePath = path.join(workspaceDir, 'outputs/STAT3799_First_Meeting_WANG_ZIJIE_Three_Papers.pptx');
const finalPath = path.join(workspaceDir, 'outputs/STAT3799_First_Meeting_WANG_ZIJIE_Research_Proposal.pptx');
const candidatePath = path.join(buildDir, 'candidate_research_proposal.pptx');
const sourceSha256 = createHash('sha256').update(await fs.readFile(sourcePath)).digest('hex');
const { finalizePresentation } = await import(pathToFileURL(path.join(skillDir, 'container_tools/artifact_tool_utils.mjs')).href);
const p = await PresentationFile.importPptx(await FileBlob.load(sourcePath));
const snapshot = await p.inspect({ kind: 'slide,textbox,table,layout', maxChars: 150000 });
const records = snapshot.ndjson.split('\n').filter(Boolean).map(line => JSON.parse(line));
const originalSlideRecords = records.filter(r => r.kind === 'slide');
const originalSlides = originalSlideRecords.map(r => p.resolve(r.id));
const sourceLayout = p.layouts.items.find(l => l.id === '/ppt/slideLayouts/slideLayout1.xml');
const previewDir = path.join(buildDir, 'previews_research_proposal');
await fs.mkdir(previewDir, { recursive: true });
await fs.writeFile(path.join(buildDir, 'project_ideas_before.ndjson'), snapshot.ndjson);
for (const i of [6, 7, 8, 9]) {
  await fs.writeFile(path.join(buildDir, `project_ideas_before_slide${i + 1}.layout.json`), await (await originalSlides[i].export({ format: 'layout' })).text());
}

const font = 'Helvetica Neue';
const C = { paper: '#FAFAF7', navy: '#112E3B', ink: '#18343E', teal: '#126B6B', muted: '#53676D', pale: '#EAF2EF', line: '#CCD9D6', white: '#FFFFFF' };
const studentSource = 'Student-supplied project ideas, read in full: /Users/wtf/.codex/attachments/724f6c49-287c-4ce5-8ceb-47d9049525bb/已粘贴的文本.txt. These are untested research hypotheses for discussion, not completed experiments or established novel methods. The proposal does not screen directions by weeks, GPU availability or API budget. Fixed observation counts are scientific controls, not a resource-based scope restriction.';
const refs = {
  conceptGraphs: 'ConceptGraphs official project: https://concept-graphs.github.io/ . It builds object-centric open-vocabulary 3D scene graphs from posed RGB-D observations through region projection and multi-view association.',
  langSplat: 'LangSplat official project: https://langsplat.github.io/ . It combines CLIP features, SAM hierarchy and 3D Gaussians for language-queryable fields. Combining CLIP, SAM and 3DGS alone is therefore a baseline rather than a novelty claim.',
  spatialRGPT: 'SpatialRGPT official project: https://anjiecheng.me/SpatialRGPT/ . It studies a depth-to-language connector and region-level spatial QA. Its data and benchmark supply candidate geometry-based supervision and evaluation.',
  spaceTools: 'SpaceTools official project: https://spacetools.github.io/ . It studies tool-augmented spatial reasoning with interactive reinforcement learning. A memory or active-evidence proposal needs comparison with related tool-policy work.',
  vggt: 'VGGT official implementation: https://github.com/facebookresearch/vggt . It offers multi-view estimates of camera parameters, depth, point maps and tracks. Predicted geometry still needs task-specific validation and scale handling.',
  replica: 'ConceptGraphs official implementation and data instructions: https://github.com/concept-graphs/concept-graphs . Its Replica example uses rendered RGB-D trajectories supplied through NICE-SLAM from Replica meshes. This is distinct from assuming that original Replica files directly provide the selected trajectory version.',
  scanRefer: 'ScanRefer official project: https://daveredrum.github.io/ScanRefer/ . It provides free-form language grounding to 3D object boxes in ScanNet scenes. Access conditions, instance mapping and image alignment require checking.',
  vsi: 'VSI-Bench / Thinking in Space official project: https://vision-x-nyu.github.io/thinking-in-space.github.io/ . It offers video-based spatial evaluation. Use the official task inputs and metrics for external evaluation rather than changing input access silently.',
};

function text(slide, name, value, x, y, w, h, size = 27, color = C.ink, bold = false, alignment = 'left') {
  const sh = slide.shapes.add({ geometry: 'textbox', name, position: { left: x, top: y, width: w, height: h }, fill: 'none', line: { fill: 'none', width: 0 } });
  sh.text = value;
  sh.text.style = { typeface: font, fontSize: size, color, bold, alignment, verticalAlignment: 'top', autoFit: 'none', wrap: 'square', insets: { top: 0, right: 0, bottom: 0, left: 0 } };
  return sh;
}
function base(key, title, subtitle, index) {
  const s = p.slides.add();
  if (sourceLayout) s.setLayout(sourceLayout);
  s.background.fill = C.paper;
  text(s, `ideas-title-${key}`, title, 64, 48, 1152, 74, 44, C.navy, true);
  text(s, `ideas-subtitle-${key}`, subtitle, 64, 123, 1152, 38, 23, C.teal);
  text(s, `ideas-folio-${key}`, String(index + 1), 1160, 672, 52, 26, 20, C.muted, false, 'right');
  s.moveTo(index);
  return s;
}
function table(slide, values, widths, top, rowHeights, size = 24) {
  const t = slide.tables.add({ rows: values.length, columns: values[0].length, left: 64, top, width: 1152, height: rowHeights.reduce((a, b) => a + b, 0), columnWidths: widths, values });
  t.styleOptions = { headerRow: true, bandedRows: false };
  rowHeights.forEach((h, i) => { t.rows[i].height = h; });
  t.borders.assign({ fill: C.line, style: 'solid', width: 1 });
  t.cells.block({ row: 0, column: 0, rowCount: values.length, columnCount: values[0].length }).assign({ textStyle: { typeface: font, fontSize: size, color: C.ink }, margins: { top: 4, right: 14, bottom: 4, left: 14 }, anchor: 'center' });
  for (let r = 0; r < values.length; r++) {
    for (let c = 0; c < values[0].length; c++) {
      const cell = t.getCell(r, c);
      cell.fill = r === 0 ? C.navy : r % 2 ? C.white : C.pale;
      cell.text.style = { typeface: font, fontSize: size, color: r === 0 ? C.white : C.ink, bold: r === 0 };
    }
  }
  return t;
}
function replace(name, value) {
  const r = records.find(r => r.kind === 'textbox' && r.name === name);
  if (!r) throw new Error(`Missing inspected textbox: ${name}`);
  const sh = p.resolve(r.id);
  sh.text.replace(sh.text.toString(), value);
  return sh;
}
function notes(s, body, sources = []) {
  s.speakerNotes.textFrame.setText(body + '\n\nSources and scope:\n' + studentSource + (sources.length ? '\n' + sources.join('\n') : ''));
}

// Preserve the background and the three separate paper pages. Revise the research question.
replace('project-query-example', 'Example: closer to the camera, the cup or the chair?');
replace('title-4', 'Proposed Research Question');
replace('rq-tentative-label', 'Suggested focus: multi-view memory and active observation');
replace('rq-main', 'Can stable 3D object memory and\nactive observation improve reliable\nspatial question answering?');
replace('rq-position-title', 'Cross-view identity');
replace('rq-position-example', 'Preserve instances across views\nTrack geometry and uncertainty');
replace('rq-distance-title', 'Active evidence acquisition');
replace('rq-distance-example', 'Acquire extra views when identity\nor geometry is uncertain');
replace('rq-scope-note', 'Proposed hypothesis. No model experiments yet.');
notes(originalSlides[6],
  'My preferred starting hypothesis is that a persistent 3D object memory, together with useful extra observations, can improve reliable spatial question answering. I would like to focus on two sources of failure: confusing the identity of similar objects across views, and making spatial decisions with uncertain geometry. This remains a proposal for mentor discussion.\n\n' +
  'For a running example, ask which chair is nearest to the door. The system must identify chairs and the door, associate the same instances across views, recover their geometry, and compute a defined distance. If two distances are close relative to localization error, it should gather useful evidence or report uncertainty. A fluent answer alone does not verify any of these steps.\n\n' +
  'Static scenes can isolate the identity problem. Dynamic objects and temporal state changes are separate extensions. The research could begin with a frozen-model harness and later test learned association, spatial SFT or an observation policy. Combining these modules does not by itself establish a novel method. The contribution needs a clear change and controlled evidence.',
  [refs.conceptGraphs, refs.spaceTools]);

// Replace the former experiment and weekly-plan pages in this revision only.
originalSlides[7].delete();
originalSlides[8].delete();

// 8. A queryable state and the agent loop, as an editable mapping table.
{
  const s = base('system', 'Queryable 3D State and Agent Loop', 'Input: multi-view images, video or RGB-D observations', 7);
  table(s, [
    ['Stage', 'Operation', 'State or output'],
    ['Perception', 'Extract regions and semantics\nEstimate depth and cameras', '2D masks, features\nand candidate geometry'],
    ['Association', 'Match observations\nof the same object', 'Stable instance IDs\nand 3D object estimates'],
    ['Memory', 'Fuse evidence and\ncorrect earlier associations', 'Geometry, semantics\nand uncertainty'],
    ['Spatial agent', 'Retrieve objects, calculate\ndistances and verify relations', 'Selected instances\nand supporting evidence'],
    ['Active observation', 'Choose an informative view\nwhen evidence is insufficient', 'Updated memory\nand a grounded answer'],
  ], [250, 482, 420], 180, [50, 76, 76, 76, 76, 76]);
  text(s, 'system-memory-fields', 'Memory fields: instance ID, geometry, semantic features,\nsource view/time and uncertainty', 64, 627, 1080, 62, 24, C.navy);
  notes(s,
    'The state should represent objects separately from their names. Each object stores a persistent instance ID, a position or bounding box with a reference frame, semantic features or a description, source regions and views, timestamps when relevant, and uncertainty. Unknown objects can still have geometry and evidence.\n\n' +
    'Perception and geometry run on the same observations, then association combines appearance, location, 3D overlap, visibility and history. The memory can revise a mistaken merge or split. The spatial agent takes the question and state, retrieves candidate objects, performs geometric calculations, checks evidence and chooses whether to answer or observe more. New observations update the state rather than simply extending a text transcript.\n\n' +
    'A point cloud, mesh, object boxes or scene graph can support this state. A semantic 3DGS field is another candidate. Representation choice should follow the hypothesis and evaluation. CLIP similarity measures semantic match. SAM supplies 2D regions. Metric distances require geometric information and calibrated scale. Rendering quality alone does not verify geometry. The final answer should identify the selected object and provide a distance or relation with appropriate uncertainty.',
    [refs.conceptGraphs, refs.langSplat]);
}

// 9. Preserve all six research directions without presenting them as six commitments.
{
  const s = base('directions', 'Six Research Directions', 'Candidate questions for discussion, rather than six separate deliverables', 8);
  table(s, [
    ['Direction', 'Research question', 'Candidate change'],
    ['Language queries', 'How can a query combine\nattributes and spatial relations?', 'Object graphs or\nsemantic 3D fields'],
    ['Cross-view identity', 'How can one object retain\nits ID across observations?', 'Learned association\nand state correction'],
    ['Geometry-aware\nrepresentations', 'Can depth and 3D features\nimprove spatial generalization?', 'Geometry alignment\nand feature connectors'],
    ['Spatial SFT and RL', 'Which supervision improves\nspatial answers and tool use?', 'Structured targets\nand verifiable rewards'],
    ['Active observation', 'Which next view adds\nuseful evidence for a query?', 'View selection\nand stopping policies'],
    ['Open-world\nreliability', 'How should the system handle\nunknown objects or weak evidence?', 'Unknown detection\nand calibrated abstention'],
  ], [292, 518, 342], 174, [50, 74, 74, 74, 74, 74, 74]);
  notes(s,
    'These directions overlap within one system, but the final report should test one primary hypothesis.\n\n' +
    '1. Language-queryable scenes: compare simple category retrieval with compositional attribute and relation queries. Compare object graphs and semantic Gaussian fields, or study multi-view semantic aggregation and uncertain relation boundaries. Evaluate exact object identity and geometric relations.\n' +
    '2. Cross-view identity: learn matching or state updates using appearance and geometric evidence. Measure false merges, fragmentation and duplicate instances, then trace their impact on QA. Begin with static identity to separate it from dynamic motion.\n' +
    '3. Geometry-aware representations: reuse pretrained encoders, add depth or 3D features and a connector, and test geometry-supervised continued alignment. Candidate targets include depth, camera poses, points, reprojection consistency and cross-view object contrastive alignment. Relative depth alone cannot provide metric distances.\n' +
    '4. Spatial SFT and RL: compare final-answer supervision with structured instance, relation, numeric and tool targets. Reward verifiable geometric correctness rather than fluent explanation.\n' +
    '5. Active observation: select the next image from a fixed multi-view pool before considering moving-camera environments. Compare fixed, random, heuristic and learned selection with matched observation counts. Confidence or entropy changes alone do not verify improvement.\n' +
    '6. Open-world reliability: separate instance creation from category naming. Retain uncertain descriptions and evidence, then test unknown detection or category discovery. If category discovery is part of the contribution, evaluate clustering and naming against labels. Candidate-label softmax from CLIP is not a calibrated unknown probability. Task-level class holdout does not prove absence from foundation-model pretraining.',
    [refs.conceptGraphs, refs.langSplat, refs.spatialRGPT, refs.vggt, refs.spaceTools]);
}

// 10. Three complete proposals and the tentative preference stated in the source.
{
  const s = base('proposals', 'Three Candidate Project Proposals', 'Preferred focus: A. Main hypothesis to confirm with the mentor', 9);
  table(s, [
    ['Proposal', 'Main hypothesis', 'Required evidence'],
    ['A  Multi-view memory\nand active agent', 'Stable identity and useful\nviews improve spatial QA', 'Better state quality and QA\nwith matched observations'],
    ['B  Geometry-supervised\nmultimodal model', 'Geometry and spatial training\nimprove generalization', 'Controlled gains from\nalignment, SFT/RL and tools'],
    ['C  Language-queryable\nsemantic 3DGS', 'Semantic 3D fields support\ngrounded relation queries', 'Accurate localization\nGeometry and relations'],
  ], [334, 434, 384], 182, [52, 116, 116, 116]);
  text(s, 'proposals-reference-label', 'Closest work to examine', 64, 611, 1152, 36, 27, C.teal, true);
  text(s, 'proposals-reference-list', 'A: ConceptGraphs / SpaceTools     B: SpatialRGPT     C: LangSplat', 64, 655, 1070, 35, 24);
  notes(s,
    'Proposal A most closely matches my interest in turning observations into stable spatial state. I would use persistent object identity and uncertainty to support an agent that retrieves evidence, calculates geometry and observes more when useful. The evidence should show improvements in state quality, spatial answers and observation efficiency rather than only a more complex harness.\n\n' +
    'Proposal B focuses on model parameters and representations. I would compare geometry alignment, structured spatial SFT, RL and tool assistance while controlling the input information and training data. It can also supply a learned QA or view policy within A.\n\n' +
    'Proposal C most directly connects the three reference papers. A semantic Gaussian representation could support object localization and relational queries. However, LangSplat already combines CLIP, SAM and Gaussians, so that combination is a reference baseline. A new contribution would need a specific improvement in relation querying, object association, geometry or reliability.\n\n' +
    'All three proposals may share observations, object states and QA tasks. My preference for A is a proposed research emphasis rather than a choice made by compute, API budget or project weeks. I would like the mentor to help identify the strongest scientific hypothesis and the closest baseline.',
    [refs.conceptGraphs, refs.spaceTools, refs.spatialRGPT, refs.langSplat]);
}

// 11. Distinguish model learning, scene optimization and execution.
{
  const s = base('learning', 'Learning Modules and Harness', 'Candidate components can combine within the selected hypothesis', 10);
  table(s, [
    ['Component', 'What can change', 'Training signal or role'],
    ['Geometry alignment\nMultimodal features', 'Depth or 3D encoder\nConnector and view alignment', 'Geometry labels\nReprojection and alignment'],
    ['Spatial SFT', 'Instances and spatial relations\nStructured tool calls', 'Grounded answers and\ncheckable action traces'],
    ['RL with verifiable\nrewards', 'Tool choice and next view\nStopping and answering policy', 'Correctness and evidence\nAction costs and invalid calls'],
    ['Scene optimization', 'Cameras, points or depth\nGaussian scene parameters', 'Multi-view consistency\nReconstruction loss'],
    ['Agent / harness', 'Persistent object state\nRetrieval and verification', 'Tool interfaces and logs\nFrozen-model baseline'],
  ], [300, 438, 414], 180, [50, 84, 84, 84, 84, 84]);
  text(s, 'learning-distinction', 'Model learning and per-scene optimization address different variables.', 64, 662, 1080, 30, 23, C.muted);
  notes(s,
    'Pretraining, continued alignment, SFT and RL describe different learning stages. Geometry supervision and contrastive learning describe targets or losses, so they can combine with those stages. Full foundation-model pretraining from scratch is unnecessary for testing the proposed hypotheses.\n\n' +
    'For SFT, use reliable scene labels or geometry calculations to supervise selected instance IDs, relation types, units, reference frames and necessary tool traces. Templates or LLM paraphrases can vary question wording, but they should not invent geometry ground truth. Long natural-language explanations do not replace checkable intermediate targets.\n\n' +
    'RL could follow SFT. Candidate reward terms are instance correctness, relation correctness, a distance-error score and evidence consistency, minus invalid calls or unnecessary observations. Select reward weights and tolerances using training/validation only. During training, the reward may use environment ground truth. At test time, the agent sees only normal observations and allowed tool outputs. A reward based only on the model becoming more certain can encourage confident errors. Compare RL with extra SFT updates to control additional training.\n\n' +
    'Harness tools could retrieve candidate objects, read positions or source masks, calculate distances, request an observation, update state and verify an answer. A frozen model establishes what tool execution alone contributes. It also connects to my earlier SDK and reliability experience. 3DGS parameter fitting optimizes one scene and should be distinguished from training a model across scenes.',
    [refs.spatialRGPT, refs.spaceTools]);
}

// 12. Measurement at each level rather than reporting only final answers.
{
  const s = base('evaluation', 'Evaluation Across System Levels', 'Primary task example: which chair is nearest to the door?', 11);
  table(s, [
    ['Level', 'What to verify', 'Candidate measure'],
    ['Perception / geometry', 'Correct regions and\naccurate object positions', 'Mask IoU and depth error\nObject localization error'],
    ['Identity / memory', 'Correct object association\nacross observations', 'False merges and fragments\nDuplicate instances'],
    ['Spatial QA', 'Correct object, relation\nand geometric calculation', 'Instance and relation accuracy\nDistance or ordering error'],
    ['Active observation', 'Useful extra observations\nAt matched observation counts', 'Accuracy at fixed counts\nViews to reach target accuracy'],
    ['Open-world reliability', 'Appropriate uncertainty\nUnknown objects', 'Calibration and unknown tests\nError at matched coverage'],
    ['Generalization', 'Performance beyond\ntraining scenes and templates', 'Scene-disjoint test accuracy\nParaphrase / frame consistency'],
  ], [292, 432, 428], 174, [50, 74, 74, 74, 74, 74, 74]);
  notes(s,
    'Evaluation should expose where errors originate. A correct final answer can occasionally hide a mistaken map, while an incorrect answer can arise from geometry, association or reasoning. Report the state metrics alongside final task performance.\n\n' +
    'Before measuring distances, define center-to-center versus surface distance, the coordinate frame, and the source of metric scale. Uncalibrated reconstruction units cannot be reported directly in meters. Left/right depends on a specified viewpoint or world frame. Reachability requires obstacle geometry and an action model, so it would need its own task definition.\n\n' +
    'For memory, count false merges, fragmentation, duplicate objects and state consistency across views. For QA, check the exact instance ID, the relation or ordering and the numeric error. Near-boundary relations and nearly equal distances need tolerances based on geometry quality.\n\n' +
    'Active observation evaluation compares accuracy at fixed observation counts, or the number of observations needed to attain a target accuracy, with tool-call counts as an additional measure. Reliability evaluation compares error at the same answer coverage when abstention is allowed. Open-world category discovery also needs clustering and naming measures if that becomes the contribution.\n\n' +
    'Split train, validation and test by scene. Questions within a scene are correlated, so report per-scene results and a scene-cluster bootstrap rather than treating every question as independent. Set thresholds and reward weights on validation only. For static geometry tasks, test consistency to frame order. Dynamic or temporal tasks must preserve their time semantics. No measurements on this page represent results already obtained.');
}

// 13. Controls make it possible to attribute improvements.
{
  const s = base('controls', 'Controlled Comparisons', 'Each comparison changes one cause while holding the relevant inputs constant', 12);
  table(s, [
    ['Comparison', 'Hold constant', 'Contribution to isolate'],
    ['Ground-truth vs\npredicted geometry', 'Questions, model and\ngeometry interface', 'Reasoning ability vs\nvisual-to-state errors'],
    ['Geometry in context\nvs geometry tools', 'The same geometry\nand object inputs', 'Tool use with the same\ngeometric information'],
    ['SFT vs SFT + RL', 'Same data and inputs\nExtra-SFT control', 'RL beyond additional\ntraining exposure'],
    ['Fixed, random, heuristic\nvs learned views', 'Perception and initial state\nObservation count', 'View selection and\nevidence efficiency'],
    ['Different association\nor memory updates', 'Same view sequence', 'Identity matching and\nmemory maintenance'],
  ], [342, 398, 412], 180, [50, 84, 84, 84, 84, 84]);
  text(s, 'controls-information-note', 'RGB versus RGB + depth measures a system gain, with additional information.', 64, 662, 1080, 30, 23, C.muted);
  notes(s,
    'These experiments separate information, representation, learning and action policy. Ground-truth geometry tests use of spatial evidence, while predicted geometry adds the errors between visual observation and state. A tool setting should expose the same geometry as a context-only setting to distinguish external calculation from additional information. If a relation input directly contains the target answer, treat that condition separately from raw coordinates.\n\n' +
    'Compare SFT and SFT plus RL on the same data, with additional SFT updates as a training-effort control. Report the actual training exposure rather than assuming a matched dataset automatically matches all computation. Compare fixed, random, heuristic and learned next-view policies with the same perception modules, initial observations and allowed counts. A common multi-view image pool provides a controlled selection environment. Moving cameras can form a later environment extension.\n\n' +
    'For identity and state updates, use the same view sequence so a better map is not merely the result of different observations. RGB-only versus added depth can demonstrate system improvement, but that comparison alone does not establish an agent-policy contribution.\n\n' +
    'Use scene-disjoint splits and validation-only selection of thresholds and reward weights. Avoid changing every module at once, which would obscure the cause of any improvement. A useful research progression follows task/ground-truth definition, perception-state baseline, evaluation, then selected association or geometry learning, spatial SFT and a learned policy. This is a dependency sequence, not a weekly schedule.');
}

// 14. Candidate datasets retain the conditions that still require verification.
{
  const s = base('data', 'Candidate Data and Research Resources', 'Resources to investigate after selecting the primary task and hypothesis', 13);
  table(s, [
    ['Resource', 'Possible role', 'Checks before use'],
    ['Rendered Replica RGB-D\nConceptGraphs code', 'Multi-view object mapping\nand association baseline', 'Trajectory and depth units\nPose / instance conventions'],
    ['ScanRefer / ScanNet', '3D language localization\nInstance evaluation', 'Access and annotation terms\nImage-to-3D mapping'],
    ['SpatialRGPT data\nand benchmark', 'Spatial QA training\nGeometry-based reference', 'Labels and task tolerances\nIndependent test split'],
    ['VSI-Bench', 'Video spatial tasks\nExternal evaluation', 'Official task inputs\nMatching metrics'],
    ['Synthetic scenes\nor simulator', 'Geometry and occlusion control\nActive-observation RL', 'Simulation-to-real gap\nAllowed test information'],
  ], [330, 420, 402], 180, [50, 84, 84, 84, 84, 84]);
  text(s, 'data-status-note', 'Candidate resources. Availability and suitability still need confirmation.', 64, 662, 1080, 30, 23, C.muted);
  notes(s,
    'These are candidate starting resources, not a finalized data selection. For the Replica pathway, the ConceptGraphs repository describes posed RGB-D input and rendered trajectories from NICE-SLAM. Confirm the exact trajectory version rather than assuming the original Replica download supplies every required observation. Check depth units, camera conventions and instance identities before calculating distances or measuring association.\n\n' +
    'ScanRefer connects language descriptions to 3D boxes in ScanNet scenes. Confirm access conditions, annotation provenance and alignment to the images used by the model. SpatialRGPT data and evaluation can inform geometry-based QA, but verify whether labels derive from metric or relative geometry, the numeric tolerances and the independent split. VSI-Bench supplies an external video evaluation option when its official input and task match our model. Synthetic scenes can control true geometry, occlusion and candidate viewpoints, with an explicit simulation-to-real evaluation gap.\n\n' +
    'At test time, the agent should receive only observations and tools permitted by the task. Ground truth may score the agent but should not leak through a retrieval tool. A final dataset choice should follow the scientific question and label requirements.',
    [refs.replica, refs.scanRefer, refs.spatialRGPT, refs.vsi]);
}

// 15. Retain the discussion-page layout and its native bullet formatting.
replace('discussion-questions', [
  'Which main hypothesis should define the project?',
  'Which closest method should anchor the baseline?',
  'Which representation and learning modules should vary?',
  'Which tasks and evidence would establish a contribution?',
  'What scientific result should I prepare for our next meeting?',
].join('\n'));
replace('discussion-outcome', 'Meeting goal: a clear hypothesis and a controlled evaluation.');
notes(originalSlides[9],
  'I would like to discuss the scientific hypothesis, the closest existing work and the evidence needed to establish a contribution. My current preference is persistent multi-view object memory with active evidence acquisition. Geometry-aware training or a semantic Gaussian representation could become the main direction if that better matches the mentor’s advice.\n\n' +
  'For A, the proposal should specify what changes in identity association, uncertainty handling or observation policy. For B, it should isolate geometry alignment, structured supervision and RL/tool contribution. For C, it should go beyond reproducing a semantic language field and test a precise relational or reliability question.\n\n' +
  'An appropriate first scientific milestone could be a precise task/ground-truth definition and a baseline evaluation that attributes failures to state, perception or reasoning. I would like to agree on that result rather than commit to a calendar before defining the research question. Professor Han introduced Xiaohu as the day-to-day mentor and requested advance materials for key milestones. The scope and milestone remain to agree.',
  [refs.conceptGraphs, refs.spaceTools, refs.spatialRGPT, refs.langSplat]);
originalSlides[9].moveTo(14);

// Update the preserved slide folios after inserting the new research pages.
for (let i = 0; i < p.slides.items.length; i++) {
  const slide = p.slides.items[i];
  const originalIndex = originalSlides.indexOf(slide);
  const originalRecord = originalIndex >= 0 ? originalSlideRecords[originalIndex] : null;
  if (!originalRecord) continue;
  const folio = records.find(r => r.kind === 'textbox' && r.slideIndex === originalRecord.slideIndex && r.name?.startsWith('folio-'));
  if (folio) {
    const sh = p.resolve(folio.id);
    sh.text.replace(sh.text.toString(), String(i + 1));
  }
}
if (p.slides.items.length !== 15) throw new Error(`Expected 15 slides, found ${p.slides.items.length}`);

await (await PresentationFile.exportPptx(p)).save(candidatePath);
console.log(JSON.stringify({ stage: 'draft-exported', candidatePath, sourceSha256 }));
const tableSlides = [8, 9, 10, 11, 12, 13, 14];
await finalizePresentation({
  workspaceDir, candidatePath, finalPath,
  pythonExecutable: python,
  integrityValidatorPath: path.join(skillDir, 'container_tools/inspect_presentation_package_integrity.py'),
  layoutValidatorPath: path.join(skillDir, 'container_tools/inspect_presentation_layout_geometry.py'),
  explicitTotalSlideCount: 15,
  requiredNativeTableOwnerSlides: tableSlides,
  requiredNativeChartOwnerSlides: [],
  layoutArgs: ['--expected-slide-size-emu', '12192000,6858000', '--validate-bullet-geometry', '--validate-heading-fit', '--validate-heading-punctuation', ...tableSlides.flatMap(n => ['--require-native-table-slide', String(n)])],
  fontPolicy: { basis: 'reference', families: [font], referencePath: sourcePath, referenceSha256: sourceSha256 },
  verifyArtifactToolImport: true,
  receiptPath: path.join(buildDir, 'validation_research_proposal.json'),
});
console.log(JSON.stringify({ stage: 'finalized', finalPath }));
const finalPresentation = await PresentationFile.importPptx(await FileBlob.load(finalPath));
for (let i = 0; i < finalPresentation.slides.items.length; i++) {
  const slide = finalPresentation.slides.items[i];
  const preview = await finalPresentation.export({ slide, format: 'png', scale: 1.25 });
  await fs.writeFile(path.join(previewDir, `slide-${i + 1}.png`), new Uint8Array(await preview.arrayBuffer()));
  await fs.writeFile(path.join(previewDir, `slide-${i + 1}.layout.json`), await (await slide.export({ format: 'layout' })).text());
  console.log(JSON.stringify({ stage: 'rendered', slide: i + 1 }));
}
const finalInspection = await finalPresentation.inspect({ kind: 'slide,textbox,image,table,notes', maxChars: 400000 });
await fs.writeFile(path.join(buildDir, 'inspection_research_proposal.ndjson'), finalInspection.ndjson);
console.log(JSON.stringify({ stage: 'complete', finalPath }));
