# 历史备份与导出工具

| 入口 | 用途 |
| --- | --- |
| [2026-10-31 首次备份](backups/github_backup_2026-10-31/) | 核对当时收录的路径、排除项、第三方来源、远端文件树、上传状态和仓库截图 |
| [2026-11-02 补传清单](backups/github_sync_2026-11-02/UPLOAD_MANIFEST.json) | 逐项查找当次补传文件的大小、SHA256 和对应实验 |
| [快照导出脚本](tools/export_project_snapshot.py) | 首次备份时使用的本地导出工具 |

清单中的路径记录的是备份当日的仓库布局。之后的路径变化，以及根目录两份清单的副本核对记录，见[仓库维护记录](../docs/repo_maintenance.md)。

从仓库根目录运行 `python3 -B admin/tools/check_repo_map.py` 可核对首页地图与当前提交的跟踪目录。命令也可指定标签或分支。[地图检查脚本](tools/check_repo_map.py)
