# STAT3799 毕业设计：Spatial AI 与多视角空间问答

Zero-shot 3D spatial question answering with vision-language models accessed through APIs: which 3D priors (cross-frame object markers, a bird's-eye view, Mask3D object boxes) help, and under what conditions. The final method, a question-type router that computes metric candidates from 3D boxes and lets the model choose among them, improved accuracy on metric questions (MRA) by 9 to 19 points on two held-out sets for four models (Qwen3-VL-Plus, Qwen3.6-Plus, Kimi K2.5, GPT-4o); all eight pre-registered primary tests passed. Every request, raw response and score is archived under work/gpt4scene_smoke/results/.

## 当前状态（2026-11-25，实验已全部完成）

研究问题：不微调、只通过 API 调用视觉语言模型时，GPT4Scene 这类 3D 先验（跨帧编号、BEV、Mask3D 物体框）对 3D 空间问答有没有用，在什么条件下有用。

最终方法是按题型使用 3D 信息的路由器 v1。题型由题目模板判断，不看答案；规则和系数只在 570 道开发题上制定，然后冻结。

| 题型 | 做法 |
| --- | --- |
| 绝对距离 | Mask3D 给出多个候选距离时，在对数尺度上选与模型看图估计最接近的那个 |
| 房间面积 | 模型答案乘以校正系数，再与物体框凸包面积取几何平均 |
| 物体尺寸 | 看图时附上 3D 物体清单（是否启用由开发集校准决定） |
| 其余题型 | 沿用看图答案 |

确证结果（度量题 MRA，路由器减看图基线；每批内做 Holm 校正；第二批来自 40 个此前未用过的场景）：

| 模型 | 第一批（184 题） | 第二批（202 题） | 两批合并 [95% CI] | 结果目录 |
| --- | --- | --- | --- | --- |
| qwen3-vl-plus | +11.1 | +8.9 | +9.8 [6.5, 13.0] | routed_confirm_q3_v1 |
| qwen3.6-plus | +12.9 | +11.5 | +12.2 [8.7, 15.8] | routed_confirm_v1 |
| Kimi K2.5 | +15.3 | +14.2 | +14.7 [10.7, 18.7] | routed_confirm_kimi_v1 |
| GPT-4o | +16.0 | +18.7 | +17.4 [13.1, 21.7] | gpt4o_vsi_v1 |

八项主检验的 Holm p 均 ≤ 0.0008。

其他主要结论：
1. ScanQA 测不出 3D 先验的作用：模型的 EM 已与人类标注者之间的一致率持平；编号、BEV、物体清单、稀疏编号、同模型复核都没有显著作用，只有帧数有影响。另外，上游评分代码对数字答案的 EM@1 恒为 0。
2. 帧数是影响最大的输入因素：4 帧比 32 帧，ScanQA 低 3.7，VSI 低 11.3。BEV 没有帮助；思考模式、均匀抽帧和 64 帧在开发集上都没有带来提升。
3. 跨帧编号是否有用取决于模型：qwen3-vl-plus +5.5（p = 0.001，已排除去编号修图的影响）；qwen3.6-plus −2.1、GPT-4o −2.0，均不显著。GPT-4o 比 qwen3-vl-plus 弱，却没有受益，"弱模型才受益"的解释不成立。
4. 原样加入完整的物体清单整体有害（−3.7 / −3.0）：尺寸题受益，计数题被 Mask3D 的过分割拖累。
5. 在路由器之后尝试的两个扩展（相对距离工具、尺寸题选实例）在留出数据上未获确证，没有采用；方法冻结在 v1。

限制：
- 只在 ScanNet 场景上验证，并依赖 Mask3D 的预测框。
- 距离和面积的答案有一部分由程序算出，属于工具增强的流程。
- 两批留出题已用于四个模型的评估。规则从未在留出题上调整，各结果目录的 DISCLOSURE.md 逐项说明了此前的使用情况。
- Kimi 和 GPT-4o 的数值题提示多了一句格式要求，它们的原始分数不能与千问直接比较，但路由器带来的增益可以比较。
- 不同阶段的题目、输入和评分不同，分数不能跨阶段直接比较。

## 仓库地图

```text
.gitignore                    本地文件、环境与缓存的忽略规则
README.md                     研究问题、结论和阅读入口
REFERENCES.md                 起始九篇论文和对应的代码来源
THIRD_PARTY_SOURCES.json      第三方来源、快照与归属记录
requirements-experiments.txt  实验代码的 Python 环境依赖
docs/                         实验代号、研究过程和仓库维护记录
work/                         本项目实现和第三方参考代码
├── gpt4scene_smoke/           按实验分组的代码地图、脚本和测试
│   ├── data/                  已归档标注、帧清单和部分输入图像
│   └── results/               实验总索引、原始记录和结果报告
└── literature_code/          起始文献对应的第三方源码快照
course_materials/             首次会议、两次进度汇报、讲稿和成品
├── first_meeting/            首次会议与研究提案的工作材料
├── progress_slides_20261017/ 10 月 17 日汇报的构建文件与预览
├── progress_slides_20261022/ 10 月 22 日汇报的编辑记录与预览
├── speech/                   双语讲稿的检查文件与预览
└── deliverables/             已交付的幻灯片、讲稿和源文件
admin/                        历史备份清单、仓库快照导出工具
```

## 阅读路径

先读上面的结论，再从[实验总索引](work/gpt4scene_smoke/results/README.md)进入单项实验的报告、预注册和逐题记录。六个研究阶段依次为同模型复核、ScanQA 基线与评分上限、ScanQA 改进与组件分析、VSI-Bench 组件分析、度量工具与路由器、跨模型重复与 GPT-4o。索引还收录了最早的单题冒烟测试。

- 查实现和测试，见[代码地图](work/gpt4scene_smoke/README.md)。读表前可查[模型、条件代号与评分口径](docs/experiment_conventions.md)。
- 查选题如何演变，见[研究过程](docs/project_history.md)与[文献和源码索引](REFERENCES.md)。
- 查课程交付或旧路径，见[课程材料](course_materials/README.md)、[备份与工具](admin/README.md)和[整理记录](docs/repo_maintenance.md)。

## 离线查看、测试与回放

静态检查了本项目顶层可直接运行的 Python 脚本。有 **137 个入口**在至少一种子命令或运行方式下会默认向现有的 33 个档案目录之一写文件，其中 1 个写测试日志。例如，`run.py prepare` 省略 `--output` 会写入 `results/scanqa_scene0011_00_q0/`；`modification_acceptance.py` 省略 `--out` 会写入 `results/modification_acceptance/`。查阅用已有记录即可。回放时必须显式指定新的输出目录；输出路径写死的脚本请勿在保存档案的工作树重跑。若误写已跟踪的档案文件，先在仓库根目录用 `git status --short` 确认具体路径，确认只需丢弃该文件的误改后，执行 `git restore -- <该文件路径>`。

阅读现有 `FINDINGS.txt`、`paired_results.txt`、`comparison.json`、`ledger.json` 和审计记录不需要 API 凭据。历史记录中的绝对路径用于溯源，换电脑后可能失效；代码运行时应使用当前仓库路径并把新输出写到新目录。

接受规则回放与相应数量评分测试仅依赖 Python 标准库，不需要安装或运行第三方模型代码。从仓库根目录进入：

```bash
cd work/gpt4scene_smoke
python3 -m unittest -v test_count_scoring_v2 test_modification_acceptance
```

在新目录回放已保存的 A/C/D 输出，避免覆盖历史结果。`development_history.json` 是该回放必需的已保存历史输入，因此先复制它：

```bash
# 从仓库根目录执行
(
  set -e
  root_dir="$(git rev-parse --show-toplevel)"
  cd "$root_dir/work/gpt4scene_smoke"
  out="$root_dir/local_runs/acceptance_replay"
  mkdir -p "$root_dir/local_runs"
  mkdir "$out"
  cp results/modification_acceptance/development_history.json "$out/"
  python3 modification_acceptance.py --source results/evidence_integration20 --out "$out"
)
```

该流程读取已有 manifest、ledger 和评分记录，先保存选择决定，再联接标签；不发模型请求。新目录包含 `decisions.json`、`evaluation_labels.json`、`replay_results.json` 与 `paired_acceptance.txt` 等。候选规则与代码哈希被冻结，修改候选或源码后应使用新的开发版本/输出目录。历史记录保存的接受规则单元测试摘要是 27 项通过；这只是已有记录，本次备份不会把它重标为新运行结果。

人工复核入口为 `results/protocol_revision_v2/human_review/human_review.html`，原图已内嵌，可直接离线打开，具体填写与校验见同目录的 `instructions.txt`。标注者已知旧结果的状态应如实保留；字段校验不等于视觉真值。

如需图像准备和其他本项目测试，Python 环境还需 Pillow 与 requests。依赖安装需要网络时，可先在联网环境准备安装包；离线回放本身不要求安装全部第三方仓库依赖。以下只从已有样例生成新输入，不调用 API：

```bash
# 从仓库根目录执行
(
  set -e
  root_dir="$(git rev-parse --show-toplevel)"
  cd "$root_dir/work/gpt4scene_smoke"
  out="$root_dir/local_runs/smoke"
  mkdir -p "$root_dir/local_runs"
  mkdir "$out"
  python3 run.py prepare --output "$out"
)
```

构建幻灯片的脚本包含原电脑的 runtime 路径，重新构建前需按本机环境调整。已有 PPTX 与预览可以直接查看；仓库不会因保存这些脚本而自动具备原机器的完整构建环境。

## API 配置与凭据

真实 `.env`、`.env.local`、`.env.mainland`、API 密钥及其他凭据不随备份上传。需要真实推理时，在本机新建 `work/gpt4scene_smoke/.env.local`，只把实际值保存在本机，例如：

```dotenv
VLM_MODEL=YOUR_MODEL_ID
VLM_API_URL=https://YOUR_PROVIDER_HOST/YOUR_API_PATH
DASHSCOPE_API_KEY=YOUR_LOCAL_KEY
```

代码也支持 `OPENAI_API_KEY`、`GEMINI_API_KEY` 与统一覆盖项 `VLM_API_KEY`；应只配置所选服务需要的键，地址和模型按实际服务账户填写。这里全部是占位符。`run.py` 的环境变量优先于配置文件，可用 `--env-file` 显式选择本机文件。真实 `infer` 会发送请求；`--dry-run` 只准备请求信息。备份与上述离线回放不需要真实凭据。

## 第三方资料与归属

第三方代码、图像、模型、数据及论文保留各自原始归属和许可。没有统一替第三方内容重新授权。许可文件和 README 的许可段落、原仓 URL、读取到的快照提交见 [REFERENCES.md](REFERENCES.md) 与 `THIRD_PARTY_SOURCES.json`。文献链接不等于 PDF 已收录；未找到的独立源码和未重新核验的文献版本均在索引中明确标注。

全部实验结果对应标签 `experiments-complete-2026-11-22`。
