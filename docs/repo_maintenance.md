# 仓库整理记录 · 2026-11-25

整理分支 `reorg/2026-11-25` 从远端 `main` 的 `4878f2d67780fc134d3d20cd7c5d6aa8272fee71` 建立。附注标签 `experiments-complete-2026-11-22` 指向同一提交并已推送。原工作副本另有本地提交；本分支以任务指定的远端实验快照为准。

## 路径对照

| 旧路径 | 整理后的位置 | Git 跟踪文件数与依据 |
| --- | --- | --- |
| `outputs/` | [原位](../outputs/) | 10/22 的编辑清单记录了 10/17 源稿及 10/22 交付稿的绝对路径 |
| `work/stat3799_first_meeting/` | [原位](../work/stat3799_first_meeting/) | [文献索引](../REFERENCES.md)第 69 行仍引用 `update_reading.mjs` |
| `work/progress_slides_20261017/` | [course_materials/progress_slides_20261017/](../course_materials/progress_slides_20261017/) | 38，整目录迁移 |
| `work/progress_slides_20261022/` | [原位](../work/progress_slides_20261022/) | [编辑清单](../work/progress_slides_20261022/edit_manifest.json)记录原稿备份位置，由构建与核验脚本维护 |
| `work/stat3799_speech/` | [course_materials/speech/](../course_materials/speech/) | 31，整目录迁移 |
| `output/github_backup_2026-10-31/` | [admin/backups/github_backup_2026-10-31/](../admin/backups/github_backup_2026-10-31/) | 6，首次备份清单、远端树及截图 |
| `output/github_sync_2026-11-02/` | [admin/backups/github_sync_2026-11-02/](../admin/backups/github_sync_2026-11-02/) | 1，补传清单 |
| `tools/export_project_snapshot.py` | [admin/tools/export_project_snapshot.py](../admin/tools/export_project_snapshot.py) | 1，导出脚本 |

逐路径用 `git grep` 检查了跟踪内容。10/22 的编辑清单还记录逐页编辑与核验状态，属于课程编辑档案，超出允许保留旧引用的范围。因此保留表中三项，并在[课程材料页](../course_materials/README.md)提供原位入口。迁移的五项均沿用原文件内容。

根目录的 `BACKUP_MANIFEST.json` 和 `BACKUP_EXCLUSIONS.json` 经 `cmp` 核对与首次备份的同名文件逐字节相同，随后用 `git rm` 移除根副本。原始 `git diff --name-status -M100%` 将每个同名同内容的根文件推断为迁入 admin 的来源，并将旧归档路径列为删除。对照整理前后的树，对应的 77 组旧路径和新路径 blob ID 全部相同，两个根路径均已移除。这两种展示得到相同的最终文件树。

## 实验与历史保护

原实验区 123,383 个跟踪文件、第三方源码区 6,765 个跟踪文件保持路径、文件模式和 blob ID。实验模块有跨文件导入，数据和结果由 `Path(__file__)` 定位，已冻结清单与旧报告引用原路径。只在实验目录及其结果根目录新增导航 README。第三方快照、根文献索引、第三方来源清单和实验依赖文件保留原位。整个整理使用新增提交，历史提交和主分支保持原状。

## 远端分支清理

每个分支均使用 `git merge-base --is-ancestor` 核查，并在删除前复查远端提交、删除后核对远端引用。以下七个已合并分支已删除。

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

原电脑主工作副本的 `git status --porcelain --ignored -uall` 快照如下。大小为逐文件逻辑字节数。此次只汇总路径元数据。

| 顶层位置 | 未跟踪文件 | 字节 | 忽略文件 | 字节 |
| --- | ---: | ---: | ---: | ---: |
| `.chart-data-74rpYi` | 0 | 0 | 2 | 517,132 |
| `.chart-data-FPdxDJ` | 0 | 0 | 2 | 517,132 |
| `.chart-data-I5adMU` | 0 | 0 | 2 | 517,537 |
| `.chart-data-KAtg8h` | 0 | 0 | 2 | 517,524 |
| `outputs` | 3 | 357,938 | 0 | 0 |
| `work` | 46,156 | 2,159,584,634 | 101,514 | 8,366,511,540 |

历史扫描包含删除分支前全部可达引用与本地提交。整理前共 277 个提交、119,330 个唯一纳入检查的 blob。排除第三方快照目录和任何以 `.env` 起头的文件，检查原始字节并检查 ZIP/Office/JAR 与 GZIP 压缩成员。宽松模式按指定前缀后至少 3 个候选字符匹配，较长模式要求至少 20 个。宽松模式有以下四条路径，较长模式为 0。仅记录路径及首次相关提交。

| 路径 | 提交 |
| --- | --- |
| `work/gpt4scene_smoke/objlist_v1_finalize.py` | `5040a18d6a0b482885cfe621ecf06805832c8d0c` |
| `work/gpt4scene_smoke/results/analysis_v2/deps/pycocoevalcap/meteor/meteor-1.5.jar` | `6dc7b19ca99c93d75b4ff110833894e445d5a9d7` |
| `work/gpt4scene_smoke/test_fresh_validation.py` | `01a4de9af6136be15122ae89e256338b40a540fb` |
| `work/gpt4scene_smoke/test_spatial.py` | `15d0e11821363d8d941ae2f24a86c9878e0ac57a` |

## 公开前需复核的材料

- 个人信息。首次会议和 [CV 课件](../outputs/STAT3799_First_Meeting_WANG_ZIJIE_CV_Updated.pptx)含个人经历。
- 数据分发范围。[ScanNet 衍生标记帧](../work/gpt4scene_smoke/data/images_2D/val/2D_image_mark_val_64imgs/scene0011_00/0.jpg)、[验证集标注](../work/gpt4scene_smoke/data/annotation/scanqa_val.json)及图像归档需要按原许可核对公开条件。
- 第三方许可。各快照与其子组件分别遵循上游条款，见[文献索引](../REFERENCES.md)、[GPT4Scene 许可](../work/literature_code/GPT4Scene-and-VLN-R1/LICENSE)及 [GroundingDINO 许可](../work/literature_code/SpatialCLI/tool_servers/third_party/GroundingDINO/LICENSE)。
- 绝对路径。[10 月 22 日构建脚本](../work/progress_slides_20261022/build.mjs)和编辑清单等记录了个人电脑的本机用户名与目录结构。

## 验证

