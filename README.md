# STAT3799 毕业设计：Spatial AI 与多视角空间问答

Zero-shot 3D spatial question answering with vision-language models accessed through APIs: which 3D priors (cross-frame object markers, a bird's-eye view, Mask3D object boxes) help, and under what conditions. The final method, a question-type router that computes metric candidates from 3D boxes and lets the model choose among them, improved accuracy on metric questions (MRA) by 9 to 19 points on two held-out sets for four models (Qwen3-VL-Plus, Qwen3.6-Plus, Kimi K2.5, GPT-4o); all eight pre-registered primary tests passed. Every request, raw response and score is archived under work/gpt4scene_smoke/results/.

## 当前状态（2026-11-25，实验已全部完成）

研究问题：不微调、只通过 API 调用视觉语言模型时，GPT4Scene 这类 3D 先验（跨帧编号、BEV、Mask3D 物体框）对 3D 空间问答有没有用，在什么条件下有用。

最终方法是按题型使用 3D 信息的路由器 v1。题型由题目模板判断，不看答案；规则和系数只在 570 道开发题上制定，然后冻结。

| 题型 | 做法 |
| --- | --- |
| 绝对距离 | Mask3D 给出多个候选距离时，在对数尺度上选与模型看图估计最接近的那个 |
| 房间面积 | 模型答案乘以校正系数，再与物体框凸包面积取几何平均 |
| 物体尺寸 | 看图时附上 3D 物体清单（两个千问固定附上；Kimi 和 GPT-4o 按开发集门槛决定，结果都启用） |
| 其余题型 | 沿用看图答案 |

确证结果（三类度量题的 MRA，路由器减看图基线；每批内做 Holm 校正）。第一批是开发集场景里的新题（42 个场景中 41 个也出现在开发集），第二批来自 40 个此前未用过的场景：

| 模型 | 第一批（184 题） | 第二批（202 题） | 两批合并 [95% CI] | 结果目录 |
| --- | --- | --- | --- | --- |
| qwen3-vl-plus | +11.1 | +8.9 | +9.8 [6.5, 13.0] | routed_confirm_q3_v1 |
| qwen3.6-plus | +12.9 | +11.5 | +12.2 [8.7, 15.8] | routed_confirm_v1 |
| Kimi K2.5 | +15.3 | +14.2 | +14.7 [10.7, 18.7] | routed_confirm_kimi_v1 |
| GPT-4o | +16.0 | +18.7 | +17.4 [13.1, 21.7] | gpt4o_vsi_v1 |

八项主检验的 Holm p 均 ≤ 0.0008。四个模型用的是同一批题，两个千问出自同一家公司，所以这是跨模型的重复，不是互相独立的样本。路由器只改三类度量题；把第一批全部 483 题逐题等权算，涨幅为 4.2–6.1 分。见[范围核对](work/gpt4scene_smoke/results/router_scope_posthoc/POSTHOC_SCOPE.md)。

其他主要结论：

1. ScanQA 上没有测出 3D 先验的作用：编号、BEV、物体清单、稀疏编号、同模型复核都没有显著作用，只有帧数有影响。模型的 EM 已和两位标注者之间的单参考一致率相当，这可能限制了 ScanQA 能分辨的差异；但它和 VSI-Bench 只有 12 个共同场景，帧数、对照图和指标也不同，两边结果不同不能单独归因于评分。另外，上游评分代码对数字答案的 EM@1 恒为 0。
2. 帧数是影响最大的输入因素：4 帧比 32 帧，ScanQA 低 3.7，VSI 低 11.3。BEV 没有帮助；思考模式、均匀抽帧和 64 帧在开发集上都没有带来提升。
3. 跨帧编号是否有用取决于模型：qwen3-vl-plus +5.5（p = 0.001，已排除去编号修图的影响）；qwen3.6-plus −2.1、GPT-4o −2.0，均不显著。GPT-4o 比 qwen3-vl-plus 弱，却没有显示出收益（区间 [−5.2, 1.3]，仍容许小幅正效应），"弱模型才受益"的预测没有得到支持。实验没有做“保留圆点、只打乱跨帧编号”的对照，编号通过跨帧对应起作用这一机制还没有直接验证。
4. 原样加入完整的物体清单整体有害（−3.7 / −3.0）：尺寸题受益，计数题被 Mask3D 的过分割拖累。
5. 在路由器之后尝试的两个扩展（相对距离工具、尺寸题选实例）在留出数据上未获确证，没有采用；方法冻结在 v1。
6. 事后对照（不属于预注册）：面积题只用开发集校准后的凸包、不调用模型，按 VSI-Bench 的参考值两批得 86.7 和 88.3，高于四个模型的路由器（63.7–82.7、66.0–81.0）；凸包相对参考值偏大约 12%，并不偏小。不过 VSI-Bench 的面积和凸包来自同一份扫描。按 ReVSI 的人工复核面积重算，路由器对只看图的提升依然成立（合并 +19 到 +32 分），校准凸包对路由器的优势则在三个模型上缩小到区间含 0。见[面积事后对照](work/gpt4scene_smoke/results/area_posthoc_hull/POSTHOC_AREA.md)和[ReVSI 复核](work/gpt4scene_smoke/results/area_posthoc_revsi/POSTHOC_REVSI.md)。
7. 事后对照：在多候选的距离题上，把模型的看图估计换成开发集中位数 1.9 米，q3、q36、GPT-4o 两批合并分别少 11.5、14.3、8.0 分，Kimi 只少 2.5 分且不显著。程序只按数值挑最近的候选距离，没有核对选中的是哪两个物体。见[距离对照](work/gpt4scene_smoke/results/distance_posthoc_constant/POSTHOC_DISTANCE.md)。

限制：

- 只在 ScanNet 场景上验证，并依赖 Mask3D 的预测框。
- 距离和面积的答案有一部分由程序算出，属于工具增强的流程。
- 大模型本身没有微调，但路由规则和每个模型的两项设置（面积系数、是否附清单）是用带参考答案的开发题定下的。
- 两批留出题已用于四个模型的评估。规则从未在留出题上调整，各结果目录的 DISCLOSURE.md 逐项说明了此前的使用情况。
- Kimi 和 GPT-4o 的数值题提示多了一句格式要求，它们的原始分数不能与千问直接比较，但路由器带来的增益可以比较。
- 不同阶段的题目、输入和评分不同，分数不能跨阶段直接比较。

## 仓库地图

```text
.gitignore                    哪些本地文件不进仓库
README.md                     研究问题、结论和阅读入口
REFERENCES.md                 起始九篇论文及其对应的源码
THIRD_PARTY_SOURCES.json      第三方资料的来源、快照和归属
requirements-experiments.txt  实验代码用到的 Python 包
docs/                         代号约定、研究过程和仓库维护记录
work/                         实验代码和第三方参考代码
├── gpt4scene_smoke/           全部实验脚本和测试，附代码地图
│   ├── data/                  标注、选帧清单和部分输入图像
│   └── results/               每个实验一个目录，附实验总索引
└── literature_code/          起始文献的第三方源码快照
course_materials/             会议、汇报和讲稿材料
├── first_meeting/            首次会议和研究提案
├── progress_slides_20261017/ 10 月 17 日汇报的构建文件和预览
├── progress_slides_20261022/ 10 月 22 日汇报的修改记录和预览
├── speech/                   双语讲稿的检查文件和预览
└── deliverables/             交付过的幻灯片、讲稿和源文件
admin/                        历史备份清单和快照导出工具
```

## 从哪里开始读

先看上面的结论。要核对某个数字，就打开[实验总索引](work/gpt4scene_smoke/results/README.md)：每个实验占一行，写着它回答什么问题、得出什么结论、应该先看哪个文件。研究分六个阶段：同模型复核、ScanQA 基线与评分上限、ScanQA 改进与组件分析、VSI-Bench 组件分析、度量工具与路由器、跨模型重复与 GPT-4o。最早的单题冒烟测试也收在索引里。

- 看代码和测试：[代码地图](work/gpt4scene_smoke/README.md)。表格里的模型简称、条件代号和评分口径，见[实验代号与读表约定](docs/experiment_conventions.md)。
- 了解课题是怎么一步步定下来的：[研究过程](docs/project_history.md)和[文献与源码索引](REFERENCES.md)。
- 找课程材料，或者查某个文件以前放在哪里：[课程材料](course_materials/README.md)、[备份与工具](admin/README.md)和[整理记录](docs/repo_maintenance.md)。

## 离线查看、测试与回放

查看现有记录（`FINDINGS.txt`、`paired_results.txt`、`comparison.json`、`ledger.json` 和各类审计文件）不需要任何 API 凭据。记录里的绝对路径是当时那台电脑上的路径，只用于溯源，换电脑后会失效。

**重跑脚本要小心。** 很多脚本的默认输出目录就是它们自己的档案目录。2026-11-25 核查时，有 **137 个入口**在某种运行方式下会默认写进当时 33 个实验档案目录中的一个，其中 1 个写的是测试日志。例如，`run.py prepare` 不带 `--output` 会写进 `results/scanqa_scene0011_00_q0/`，`modification_acceptance.py` 不带 `--out` 会写进 `results/modification_acceptance/`。能指定输出目录的脚本，回放时一定要指定一个新目录；输出目录写死的脚本，不要在这个工作树里重跑。万一误写了档案文件，先在仓库根目录运行 `git status --short` 找到被改动的文件，确认要丢弃的只是这次误写，再用 `git restore -- <文件路径>` 恢复。

接受规则回放和对应的计数评分测试只依赖 Python 标准库，不需要安装任何第三方模型代码。在仓库根目录运行：

```bash
cd work/gpt4scene_smoke
python3 -m unittest -v test_count_scoring_v2 test_modification_acceptance
```

回放已保存的 A/C/D 输出时，结果要写进新目录，免得覆盖历史记录。回放要用到已保存的 `development_history.json`，所以先把它复制过去：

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

这个流程只读取已有的 manifest、ledger 和评分记录：先保存选择结果，再联接标签，不发任何模型请求。新目录里会生成 `decisions.json`、`evaluation_labels.json`、`replay_results.json` 和 `paired_acceptance.txt` 等文件。候选规则和代码都按哈希冻结；改动候选规则或源码后，请换一个新的开发版本和输出目录。历史记录里的接受规则单元测试结果是 27 项通过，这只是当时留下的记录，不代表这次重新跑过。

人工复核页面在 `results/protocol_revision_v2/human_review/human_review.html`，图片已经嵌在页面里，可以直接离线打开；怎么填写、怎么校验，见同目录的 `instructions.txt`。如果标注者事先看过旧结果，要如实记下；字段校验通过，不等于视觉判断正确。

做图像准备或运行其他测试，还需要 Pillow 和 requests。安装依赖需要联网的话，可以先在有网的环境里准备好安装包；离线回放本身不需要装齐所有第三方仓库的依赖。下面的命令只用已有样例生成新的输入，不调用 API：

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

幻灯片的构建脚本里写着原电脑上的运行时路径，换电脑重建前要先改路径。现成的 PPTX 和预览可以直接打开；仓库里存了这些脚本，并不等于也带上了原电脑的构建环境。

## API 配置与凭据

真实的 `.env`、`.env.local`、`.env.mainland`、API 密钥和其他凭据都不进仓库。需要真正调用模型时，在本机新建 `work/gpt4scene_smoke/.env.local`，实际的值只留在本机，例如：

```dotenv
VLM_MODEL=YOUR_MODEL_ID
VLM_API_URL=https://YOUR_PROVIDER_HOST/YOUR_API_PATH
DASHSCOPE_API_KEY=YOUR_LOCAL_KEY
```

代码也认 `OPENAI_API_KEY`、`GEMINI_API_KEY`，以及可以统一覆盖它们的 `VLM_API_KEY`。只配置所用服务需要的键，地址和模型按自己的账户填写；上面全是占位符。`run.py` 优先读取环境变量，其次读取配置文件，也可以用 `--env-file` 指定本机的某个文件。真正运行 `infer` 会发出请求；`--dry-run` 只准备请求，不发送。查看记录和上面的离线回放都不需要真实凭据。

## 第三方资料与归属

第三方的代码、图像、模型、数据和论文都保留原有的归属和许可，这里没有替它们重新授权。许可文件、README 里的许可段落、原仓库地址和读取时的快照提交，见 [REFERENCES.md](REFERENCES.md) 和 `THIRD_PARTY_SOURCES.json`。列出文献链接不代表收录了 PDF；没有找到独立源码、或者版本没有重新核对过的文献，索引里都单独注明了。

所有预注册实验的结果都在标签 `experiments-complete-2026-11-22` 里；之后补充的只有事后描述性分析和补传的运行记录。
