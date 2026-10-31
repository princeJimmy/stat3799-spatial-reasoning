"""Offline audit summary. No network, no VLM calls; safe torch deserialization only."""
from pathlib import Path
from datetime import datetime, timezone
import hashlib, json, torch
SRC = Path(__file__).resolve().parent
OUT = SRC.parent

def read(name): return json.loads((SRC/name).read_text())
def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
attr_path = SRC/'GPT4Scene-Val-Annotation_scannet_mask3d_val_attributes.pt'
expected = '158c45db828ad3d047eedb07a7f25957a1bfd02c0d97e2e19391f0796ce92a71'
assert sha(attr_path) == expected
attrs = torch.load(attr_path, map_location='cpu', weights_only=True)
author = next(x for x in read('GPT4Scene-Val-Annotation_tree.json') if x['path'] == 'scannet_mask3d_val_attributes.pt')
upstream = next(x for x in read('chat_scene_tree.json') if x['path'] == 'annotations/scannet_mask3d_val_attributes.pt')
assert author['lfs']['oid'] == upstream['lfs']['oid'] == expected
scene_checks=[]
for sid, ids in [('scene0353_00',[2,26,59]),('scene0011_00',[23])]:
    v=attrs[sid]
    assert list(v['locs'].shape) == [100,6]
    assert len(v['objects']) >= v['locs'].shape[0]
    assert torch.isfinite(v['locs']).all()
    scene_checks.append({'scene_id':sid,'checked_indices':ids,'locs_shape':[100,6], 'objects_length':len(v['objects']), 'finite_locs':True})
repo='https://github.com/Qi-Zhangyang/GPT4Scene-and-VLN-R1'
commit='988e7f345f24197f61948752542fdc1f9fadc1b5'
upcommit=read('chat_scene_commit.json')['sha']; opcommit=read('openscene_commit.json')['sha']
revision=read('author_hf_revision.json')['sha']
source_urls={
 'paper_marker_method':'https://arxiv.org/html/2501.01428v2#S4.SS1',
 'author_repo':repo,
 'author_evaluator':f'{repo}/blob/{commit}/evaluate/utils/eval.py#L14-L61',
 'author_config':f'{repo}/blob/{commit}/evaluate/configs/eval_configs.py#L4-L19',
 'author_download':f'{repo}/blob/{commit}/download.py#L5-L35',
 'author_attributes':f'https://huggingface.co/datasets/alexzyqi/GPT4Scene-Val-Annotation/blob/{revision}/scannet_mask3d_val_attributes.pt',
 'author_annotation_tree':'https://huggingface.co/datasets/alexzyqi/GPT4Scene-Val-Annotation/tree/main',
 'author_images_tree':'https://huggingface.co/datasets/alexzyqi/GPT4Scene-All/tree/main',
 'author_issue19':f'{repo}/issues/19#issuecomment-2796253703',
 'author_reconstruction':f'{repo}/issues/6#issuecomment-2786564167',
 'upstream_prepare_masks':f'https://github.com/ZzZZCHS/Chat-Scene/blob/{upcommit}/preprocess/prepare_mask3d_data.py#L22-L45',
 'upstream_prepare_attributes':f'https://github.com/ZzZZCHS/Chat-Scene/blob/{upcommit}/preprocess/prepare_scannet_mask3d_attributes.py#L36-L52',
 'upstream_projection':f'https://github.com/ZzZZCHS/openscene/blob/{opcommit}/scripts/feature_fusion/scannet_videofeat.py#L101-L139',
 'upstream_depth_filter':f'https://github.com/ZzZZCHS/openscene/blob/{opcommit}/scripts/feature_fusion/fusion_util.py#L102-L137',
 'upstream_preprocess':'https://github.com/ZzZZCHS/Chat-Scene/tree/dev/preprocess',
 'upstream_masks':'https://huggingface.co/datasets/ZzZZCHS/Chat-Scene/blob/main/data/mask3d_inst_seg.tar.gz',
 'upstream_rgb_depth_pose':'https://huggingface.co/datasets/ZzZZCHS/processed_scannet/blob/main/scannet_2d.tar.gz',
 'upstream_geometry':'https://huggingface.co/datasets/ZzZZCHS/processed_scannet/blob/main/scans.tar.gz',
}
remote_files=[]
for f in sorted(SRC.iterdir()):
 if f.name in ['build_metadata_audit.py','range_transfer_ledger.json'] or f.name.endswith('_zip_members.json') or f.name.endswith('_directory_audit.json'): continue
 remote_files.append({'path':str(f.relative_to(OUT)),'bytes':f.stat().st_size,'sha256':sha(f)})
ledger=read('range_transfer_ledger.json')
audit={
 'checked_date':'2026-10-20','created_at_utc':datetime.now(timezone.utc).isoformat(),
 'status':'partial_metadata_available_region_chain_incomplete',
 'paid_vlm_api_calls':0,'large_archives_downloaded':False,'ground_truth_labels_downloaded':False,
 'target_prediction_indices':scene_checks,
 'source_revisions':{'author_git':commit,'author_hf_annotations':revision,'upstream_chat_scene_git':upcommit,'upstream_projection_git':opcommit},
 'prediction_attribute_validation':{'file':str(attr_path.relative_to(OUT)),'bytes':attr_path.stat().st_size,'sha256':expected,'hf_lfs_hash_verified':True,'upstream_lfs_hash_identical':True,'scene_count':len(attrs),'schema':['objects: predicted class names (150 entries in checked scenes)','locs: N x 6 float tensor, center xyz + size xyz (N=100 in checked scenes)'],'schema_caveat':'objects and locs lengths differ: upstream truncates locs to max_inst_num but retains all class labels; only indices < locs.shape[0] can be paired with a box','load':{'library':'torch','version':torch.__version__,'map_location':'cpu','weights_only':True,'added_safe_globals':[]},'category_values_location':'author_prediction_sidecar_NOT_BLIND.json','category_values_are_ground_truth':False},
 'id_chain':{
  'confirmed':'Official evaluator converts <OBJddd> to int then indexes prediction locs directly; zero-based prediction index. Upstream code preserves detector result-file line order; attribute code iterates the same instance list. No category sort/reindex in these stages.',
  'not_confirmed':'GPT4Scene rendering program was not found. The equality between every rendered JPEG number and a particular prediction index has not been reconstructed from masks and rendering code. Any original detector ordering before the result text file also remains outside the checked chain.',
  'paper_marker_definition':'Project each predicted instance point mask into the 2D frame, then use the center of its projected 2D bounding box. This is not generally equivalent to projecting a 3D bounding-box center.',
  'not_sufficient':'A label drawn over a foreground object or a projected box center does not establish visible-pixel ownership under occlusion.'},
 'code_release_search':{'current_tree_complete':not read('github_tree.json')['truncated'],'current_entries':len(read('github_tree.json')['tree']),'branches':[x['name'] for x in read('github_branches.json')],'historical_trees_checked':['5ecce451393f80f37475a1e2de34d32b014dadd7','673b4f2ccc4793739bed72516d93acfec01aedb1','ac34d5f07fd5e6c3cef0930f53319a28d4fa1e2b'],'found_gpt4scene_marker_generation_code':False,'scope_limit':'Checked current full tree, branch inventory and three historical trees; this is not a proof about unpublished files or every deleted revision. VLN-Ego-making generates navigation data, not these ScanNet markers.'},
 'archive_directory_checks':[read('images_2D_directory_audit.json'),read('images_3D_directory_audit.json')],
 'available_low_cost':[{'item':'Predicted 3D instance classes/centers/sizes','verified_bytes':1248362,'ready':True},{'item':'Selected marked-image filenames, 143 scenes','verified_bytes':365321,'ready':True,'not_region_coordinates':True},{'item':'Original marked JPEG frames and BEV via Range','ready':True,'not_masks':True}],
 'region_missing_dependencies':['Exact predicted point-index mask for the target instance, matched to author prediction order','Matching vertex coordinates and point order of the original reconstructed mesh','Per-frame camera pose and intrinsics with original image coordinates/resizing conventions','Scene axis-alignment transform if geometry and pose use different coordinates','Per-frame depth/visibility handling to exclude occluded projected points','Verified marker placement and 2D mask/bbox for the same original frame'],
 'upstream_large_candidates':[{'repo':'ZzZZCHS/Chat-Scene','path':'data/mask3d_inst_seg.tar.gz','bytes':576414811,'downloaded':False,'contains_by_documentation':'Per-scene predicted labels and vertex indices','per_scene_paths_in_public_hf_tree':False},{'repo':'ZzZZCHS/processed_scannet','path':'scannet_2d.tar.gz','bytes':19268986834,'downloaded':False,'contains_by_documentation':'Processed RGB/depth/pose/intrinsics input to projection','per_scene_paths_in_public_hf_tree':False},{'repo':'ZzZZCHS/processed_scannet','path':'scans.tar.gz','bytes':6146885071,'downloaded':False,'contains_by_code':'Processed vertex coordinates used by projection','per_scene_paths_in_public_hf_tree':False}],
 'tar_gz_limit':'Unlike ZIP, these are gzip-compressed tar archives with no published seek index or unbundled scene paths in the inspected repository inventories. HTTP Range alone does not expose a target tar member because decompression state and archive entry offsets are unknown. No attempt was made to download/decompress the large archives; target per-scene bytes remain unverified.',
 'access_checks':[{'resource':'Legacy GPT4Scene-Val-Dataset HF API','http_status':401,'interpretation':'Not publicly readable via tested unauthenticated API; not proof of deletion.'},{'resource':'Chat-Scene old GDrive folder 1iwVFUkvveehvwGcAnJK3EwLxBt5ggR2c','http_status':404,'interpretation':'Legacy folder not readable through this request. Current upstream README supplies HF replacements.'},{'resource':'Upstream prepare_2d_scannet.py guessed raw path','http_status':404,'interpretation':'Not used as evidence; current README points to other preprocessing instructions.'}],
 'ground_truth_boundary':{'author_gt_file':'scannet_val_attributes.pt','downloaded':False,'usage':'Evaluator compares predicted boxes to this separate GT file. GT semantic labels, object IDs, instance masks and answer-bearing captions must not be introduced as automatic inference inputs.','geometry_note':'Author issue says official BundleFusion reconstruction is used; geometry calibration/poses are distinct from GT semantic instance labels, but provenance must be disclosed.'},
 'download_summary':{'http_range_payload_bytes':ledger['received_bytes'],'saved_http_response_bytes_excluding_generated_files':sum(x['bytes'] for x in remote_files),'measured_successful_payload_bytes':ledger['received_bytes']+sum(x['bytes'] for x in remote_files),'failed_initial_small_text_transfer_upper_bound_bytes':368540,'budget_bytes':20*1024*1024,'notes':'Totals count successful local HTTP bodies plus ZIP ranges. Failed gzip-encoded tiny text reads are bounded separately. Web-tool retrieval bandwidth is not measured here. Full ZIP SHA256 was not recomputed; central directory hashes verified against prior fetch.'},
 'feasibility_decision':{'region_comparison_ready':False,'recommended_scope':'Single-frame object evidence on clearly localizable physical candidates; keep uncertain label-to-object binding unresolved.','allow_next_region_experiment_only_if':'Obtain small per-scene masks/geometry/calibration/depth bundle; reproduce several known marker positions and establish occlusion-aware pixel support; keep independent human blind annotation separate.','do_not':'Do not substitute a predicted class label or 3D box-center projection for a reliable object region; do not use GT labels to fill the missing chain; do not claim author metadata proves the target object category or visible-pixel ownership.'},
 'sources':source_urls,'downloaded_source_manifest':remote_files,
}
assert audit['download_summary']['measured_successful_payload_bytes']+audit['download_summary']['failed_initial_small_text_transfer_upper_bound_bytes'] < 20*1024*1024
(OUT/'metadata_audit.json').write_text(json.dumps(audit,ensure_ascii=False,indent=2))
text='''GPT4Scene 对象区域元数据可行性核查（2026-10-20）

结论：低成本取得了预测实例的3D属性，但尚未取得能直接给原图提供可靠对象区域的完整对应链。现在可以继续单帧、可明确定位对象的证据核验；原图＋可靠区域对照暂不具备运行条件。没有进行付费VLM调用，没有下载大数据包，也没有用GT类别补充输入。

1. 已实际下载并安全解析
scannet_mask3d_val_attributes.pt 为1,248,362字节，含312个场景；两个目标场景均有150条预测类别，但只保留前100个实例的100×6中心/尺寸数据（两字段长度不同，不能直接全量zip或把超出100的类别当成有框对象）。用 torch.load(weights_only=True, map_location='cpu') 成功读取，未添加pickle白名单。
本地 SHA256 与作者HF及上游Chat-Scene的LFS哈希三者相同：158c45db828ad3d047eedb07a7f25957a1bfd02c0d97e2e19391f0796ce92a71。
关键条目的类别和坐标只保存在 author_prediction_sidecar_NOT_BLIND.json，不应提供给人工复核界面。预测类别不是人工真值。
另外下载了365,321字节的选帧清单：它提供图片文件名，没有对象区域坐标。

2. ID可追溯到哪一层
作者官方评估器将 <OBJddd> 转成整数直接索引预测locs，使用从0开始的实例下标。哈希一致的上游代码按预测结果文本的行序保存实例，类别列表和点索引列表顺序一致，属性生成没有按类别重新排序，但locs截断到max_inst_num而类别列表不截断。扫描场景名称的sort不改变场景内实例顺序。
但缺少GPT4Scene实际渲染标记帧的代码，不能仅凭评估器证明每张JPEG上的数字与对应预测mask的完整映射。也不能从已下载属性反推出原始像素归属。
论文4.1的精确定义是：把实例mask投影到2D帧，再以投影包围盒中心放编号。它一般不等于直接投影3D框中心。编号覆盖在某个前景表面上，不能证明编号属于该前景对象。

3. 已查作者当前及历史发布
主分支commit为988e7f345f24197f61948752542fdc1f9fadc1b5，公开分支仅main；完整树654项。还核查了初始发布、2025-03训练发布和2025-04修订三个历史树，没有找到GPT4Scene标号/BEV生成程序。当前VLN-Ego-making属于导航数据生成，不能替代本实验的ScanNet预处理。
作者issue19说明预处理部分未完整发布，issue6说明实际使用官方BundleFusion重建。此核查范围不包括未公开代码，也不宣称穷尽每个删除过的历史版本。

4. 已实际检查图片ZIP内部，不只是文件名猜测
用HTTP Range读取完整ZIP中心目录，共7,013,652字节，未下载完整压缩包。
images_2D.zip：45,248个JPG；images_3D.zip：707个JPG。除目录外均为JPG，没有mask、pose、depth、intrinsics或投影坐标旁车。目录哈希与此前下载记录一致。

5. 上游确有mask，但尚不满足本轮低成本直接取用
Chat-Scene公布的mask3d_inst_seg.tar.gz为576,414,811字节，文档称包含逐场景预测标签和点索引；processed_scannet的scannet_2d.tar.gz为19,268,986,834字节，scans.tar.gz为6,146,885,071字节。当前HF树只见合并tar.gz，没有单场景文件或可寻址索引。
tar.gz没有ZIP中心目录；普通HTTP Range不能在未知gzip解压状态下直接取任意场景。本轮没有下载这些包，不能声称目标场景mask已经验证。旧GDrive文件夹请求返回404；旧GPT4Scene-Val-Dataset匿名API返回401，不能据此断言资源已删除。

6. 要形成可检查区域，仍需最小依赖
同一预测顺序的目标实例点mask；对应顶点坐标和点顺序；同一原始帧的内外参与尺寸映射；必要的axisAlignment变换；深度或其他遮挡处理；以及至少数个标号位置的回放一致性检查。仅有3D框、编号OCR或附近裁剪不够。
作者另提供scannet_val_attributes.pt作为GT评估对象，本轮没有下载。GT语义类别、实例掩码和答案描述不得填补推理输入的缺口；重建几何/标定数据须另行记录来源。

有限范围的开发决策
协议与人工复核可以立即开展。使用者已看过此前结果，本轮不能称为完全盲核。自动模块暂以“可定位物理候选＋可检查的绑定依据”为验收范围，不能把未决ID合并成可靠跨帧计数。只有取得上述小量场景数据并验证投影对应后，才启动原图＋对象区域对照。即使取得预测区域，也需分别检查错误绑定减少和清楚对象保留，不能把作者预测类别当成标准答案。

证据链接与文件
'''
for k,v in source_urls.items(): text+=f'{k}: {v}\n'
text+='\n完整大小、哈希、HTTP状态、源文件清单与数据获取范围见 metadata_audit.json。可离线重建摘要：python3 results/protocol_revision_v2/metadata_sources/build_metadata_audit.py\n'
(OUT/'metadata_findings.txt').write_text(text)
print(json.dumps({'status':audit['status'],'scene_checks':scene_checks,'download_summary':audit['download_summary']},ensure_ascii=False,indent=2))
