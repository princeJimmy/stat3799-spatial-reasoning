# 仓库整理记录（2026-11-25 至 11-26）

这份记录说明仓库整理时改了什么、没改什么，以及每一步是怎么核对的。整理从远端 `main` 的 `4878f2d67780fc134d3d20cd7c5d6aa8272fee71` 开始，在分支 `reorg/2026-11-25` 上进行；开始前在同一个提交上打了附注标签 `experiments-complete-2026-11-22`，并已推送。当时本地工作副本里还有一个没推送的提交，整理一律以远端的实验快照为准，那个提交后来作为 PR #7 合并。

## 路径对照

| 旧路径 | 整理后的位置 | 文件数与说明 |
| --- | --- | --- |
| `outputs/` | [course_materials/deliverables/](../course_materials/deliverables/) | 10 份成品 |
| `work/stat3799_first_meeting/` | [course_materials/first_meeting/](../course_materials/first_meeting/) | 134 份首次会议材料；[文献索引](../REFERENCES.md)里 CLIP 条目的脚本路径已同步更新 |
| `work/progress_slides_20261017/` | [course_materials/progress_slides_20261017/](../course_materials/progress_slides_20261017/) | 38 份，整个目录迁移 |
| `work/progress_slides_20261022/` | [course_materials/progress_slides_20261022/](../course_materials/progress_slides_20261022/) | 68 份；其中的[编辑清单](../course_materials/progress_slides_20261022/edit_manifest.json)保留了制作当天的绝对路径 |
| `work/stat3799_speech/` | [course_materials/speech/](../course_materials/speech/) | 31 份，整个目录迁移 |
| `output/github_backup_2026-10-31/` | [admin/backups/github_backup_2026-10-31/](../admin/backups/github_backup_2026-10-31/) | 6 份：首次备份的清单、远端文件树和截图 |
| `output/github_sync_2026-11-02/` | [admin/backups/github_sync_2026-11-02/](../admin/backups/github_sync_2026-11-02/) | 1 份：补传清单 |
| `tools/export_project_snapshot.py` | [admin/tools/export_project_snapshot.py](../admin/tools/export_project_snapshot.py) | 1 份：导出脚本 |

其中交付成品、首次会议和 10 月 22 日的材料是 2026-11-26 补移的。这几个目录的编辑清单和构建脚本里写着制作当天那台电脑上的绝对路径，那是历史记录，移动目录并不改变它的含义；实验脚本、结果和冻结记录也都没有引用这些目录，所以可以整体移动。阅读入口已改到[课程材料页](../course_materials/README.md)。本地原 `outputs/` 文件夹里的 3 个未跟踪文件留在原处，由本人处理。

根目录的 `BACKUP_MANIFEST.json` 和 `BACKUP_EXCLUSIONS.json` 与首次备份里的同名文件逐字节相同（用 `cmp` 核对过），所以删掉了根目录的副本。`git diff --name-status -M100%` 会把根目录的那两份显示成“移到了 admin/”，而把旧备份目录里的那两份显示成“删除”：两份内容完全一样，git 只能任选一份来配对，这只是显示上的差别。逐路径核对整理前后的文件树，289 组迁移文件的 blob ID 全部一致，两个根目录副本也都已移除。

## 实验与历史保护

实验区原有的 123,383 个跟踪文件、第三方源码区的 6,765 个跟踪文件，路径、文件模式和 blob ID 都没有变。不动它们的原因是：实验脚本之间互相导入，数据和结果用 `Path(__file__)` 定位，冻结清单和旧报告也引用了原来的路径。实验区里只新增了两个导航 README，代码目录和结果目录各一个。第三方快照、根目录的文献索引、第三方来源清单和实验依赖文件都留在原处。整理全部通过新增提交完成，没有改写任何历史提交。

## 远端分支清理

删除每个分支之前，都先用 `git merge-base --is-ancestor` 确认它已经完全合并进 `main`，删除前后各核对一次远端引用。以下七个已合并的分支已删除：

| 已删除的远端分支 | 原分支提交 |
| --- | --- |
| `analysis-v2` | `767f5ff9ecee354e5a3ed633d7b595a2258c834e` |
| `docs/readme-update-20261116` | `1f4af1015ed0702cb8ef58694bfb6d921170d5dc` |
| `frames-v1` | `b6ec0c4c00873f1cbf6bb8a8c6f51c2b8df04a97` |
| `fresh-validation40` | `ca5810af87f6f11de71a92b9e9c2ad2297a44932` |
| `merge-to-main` | `e44a7c7c21cc14daf11eae6284f276a60da8a831` |
| `objlist-v1-error-analysis` | `429c7cd6181b2a5202e1105b561d10df448412a3` |
| `objlist-v1` | `4dcba96178fca227b6e89d1e2f9720698eb3651e` |

## 工作副本与历史扫描

下表汇总了当时本地工作副本的 `git status --porcelain --ignored -uall`，大小按逐个文件的逻辑字节数计算，只统计了路径信息。

| 顶层位置 | 未跟踪文件 | 字节 | 忽略文件 | 字节 |
| --- | ---: | ---: | ---: | ---: |
| `.chart-data-74rpYi` | 0 | 0 | 2 | 517,132 |
| `.chart-data-FPdxDJ` | 0 | 0 | 2 | 517,132 |
| `.chart-data-I5adMU` | 0 | 0 | 2 | 517,537 |
| `.chart-data-KAtg8h` | 0 | 0 | 2 | 517,524 |
| `outputs` | 3 | 357,938 | 0 | 0 |
| `work` | 46,156 | 2,159,584,634 | 101,514 | 8,366,511,540 |

历史扫描覆盖了删除分支之前所有可达的引用和本地提交：整理前共 277 个提交、119,330 个不重复的 blob。扫描跳过第三方快照目录和所有以 `.env` 开头的文件，检查原始字节，也检查 ZIP、Office、JAR 和 GZIP 里的压缩成员。扫描分两种模式：宽松模式要求密钥前缀后至少有 3 个字符，严格模式至少 20 个。严格模式没有命中；宽松模式命中以下四个路径，这里只记录路径和首次出现的提交。经人工查看，这四处都不是真实密钥：一处是检测密钥用的正则表达式，两处是测试里的假值，一处在第三方 METEOR 的 JAR 包里。

| 路径 | 提交 |
| --- | --- |
| `work/gpt4scene_smoke/objlist_v1_finalize.py` | `5040a18d6a0b482885cfe621ecf06805832c8d0c` |
| `work/gpt4scene_smoke/results/analysis_v2/deps/pycocoevalcap/meteor/meteor-1.5.jar` | `6dc7b19ca99c93d75b4ff110833894e445d5a9d7` |
| `work/gpt4scene_smoke/test_fresh_validation.py` | `01a4de9af6136be15122ae89e256338b40a540fb` |
| `work/gpt4scene_smoke/test_spatial.py` | `15d0e11821363d8d941ae2f24a86c9878e0ac57a` |

## 公开前需要复核的内容

- **个人信息**：首次会议材料和 [CV 课件](../course_materials/deliverables/STAT3799_First_Meeting_WANG_ZIJIE_CV_Updated.pptx)包含个人经历。
- **数据能否公开分发**：[ScanNet 衍生的带编号帧](../work/gpt4scene_smoke/data/images_2D/val/2D_image_mark_val_64imgs/scene0011_00/0.jpg)、[验证集标注](../work/gpt4scene_smoke/data/annotation/scanqa_val.json)和图像归档，要按原许可核对能否公开。
- **第三方许可**：各快照及其子组件分别遵循上游条款，见[文献索引](../REFERENCES.md)、[GPT4Scene 许可](../work/literature_code/GPT4Scene-and-VLN-R1/LICENSE)和 [GroundingDINO 许可](../work/literature_code/SpatialCLI/tool_servers/third_party/GroundingDINO/LICENSE)。
- **绝对路径**：[10 月 22 日的构建脚本](../course_materials/progress_slides_20261022/build.mjs)和编辑清单等文件里，记录了个人电脑的用户名和目录结构。

## 验证

### 11 月 25 日第一轮

| 核查项 | 结果 |
| --- | --- |
| 两个受保护目录 | 实验区原有的 123,383 项、第三方区原有的 6,765 项，路径、模式和 blob ID 完全相同；实验区只新增了两份导航 README。 |
| Git 文件树 | 逐路径核对 77 个迁移文件，模式和 blob ID 与原件完全相同；删除两个根目录副本，新增 7 份 Markdown，修改根 README。重命名检测的配对问题见上文。 |
| 相对链接 | 根 README 和 7 份新文档共 599 个相对链接，目标都能在分支的文件树里找到。 |
| 实验范围 | 模型 API 调用 0 次；禁网测试只回放归档或使用测试替身。 |
| 工作副本 | 整理分支的独立工作树里没有未跟踪或忽略的文件；本地主工作副本当时有 46,159 个未跟踪文件和 101,522 个忽略文件，全部保留。 |

### 禁网对照测试

在标签和整理分支上各建一个临时工作树，找出 109 个跟踪的测试文件（106 个在顶层，3 个在子目录里），逐个文件启动 pytest，并设置 `PYTHONDONTWRITEBYTECODE=1` 和 `-p no:cacheprovider`。两个工作树用同一个解释器、同一批本地评分依赖和官方评分代码。共比较 858 个测试，两边逐项一致：854 项通过、4 项失败、0 项跳过、0 项收集错误。

第一次只用跟踪文件在标签上试跑时，结果是 832 项通过、9 项失败、5 项收集出错，原因是缺少本地评分依赖，以及配置测试的文件访问被拦截。正式对照时，两边补上了同样的本地评分依赖，同时继续禁止读取配置和凭据文件。下面 4 项在两个工作树里都触发了文件访问保护，涉及的都是测试自己创建的临时配置或样例文件。

| 测试文件 | 用例 |
| --- | --- |
| `test_objlist_v1_finalize.py` | `test_candidates_allow_only_new_code_and_results_excluding_sensitive_caches` |
| `test_smoke.py` | `test_config_values_are_literal_and_environment_overrides_file` |
| `test_smoke.py` | `test_default_config_prefers_local_and_falls_back_to_env` |
| `test_smoke.py` | `test_dry_run_uses_default_config_without_network_or_key` |

### 约定文档与归档的核对

[实验代号与读表约定](experiment_conventions.md)里的每一条都注明了定义它的文件。核对时补充或修正了以下细节：ScanQA 的多项实验以严格 EM 为主，同时报告官方 EM@1；q36 的 TH、THL 输出上限是 4,096；GPT-4o 的请求不传思考开关；V_unique 的类别对齐和合并规则来自 metric_tool_check_v2；第一批留出的三类度量题实际涉及 42 个扫描，第二批加入尺寸题后覆盖全部 40 个扫描；部分预注册是在开发集校准之后、留出集请求之前冻结的；最早的单题测试收到真实千问回答的日期，只能从档案推断为不晚于 10 月 17 日。

## 11 月 26 日的后续整理

- **PR #7**：合并了此前只在本地的那个提交，新增 `results/qwen_posthoc_format/`（千问与 GPT-4o 的英文数词对照，属于事后描述性统计），并在实验总索引里给它单独一行。
- **PR #8**：补传 2,187 份运行和审计记录，以及几份只在本地存在的项目文件，包括早期审计快照的生成脚本 `analysis/audit.py`、analysis_v2 的两个操作脚本，以及 11 月 2 日的发布清单和脚本；为本地复现输入和可重建的依赖补充了忽略规则；5 份不适合公开的本地文件按完整路径单独忽略。
- **本地遗留目录**：`work/analysis_v2_operations/`、`work/github_publish_20261102/` 和 `work/objlist_v1_operations/` 三个目录（共 38,289 个文件、929,605,186 字节，其中包括 Codex 的内部快照对象库）已整体移出仓库，移动后逐个文件校验过 SHA-256。
- **备份**：11 月 26 日处理本地文件之前创建的全引用 bundle（1,769,790,945 字节，SHA-256 为 `d6613c5ef350f87f0e778908f8396a18768fd04bf3618f4d3216bfcc9ce3ce87`）和上面三个遗留目录，一起保存在本机的 `~/STAT3799_backups/stat3799-backup-20261126/`，权限只限本人。
- **分支**：两个 PR 合并后，删除了 3 个临时工作树、4 个本地分支和 3 个远端分支；Codex 的内部引用 `refs/codex/` 保持原样，没有运行 `git gc`。现在远端只剩 `main`。
