# 历史备份与导出工具

| 入口 | 用途 |
| --- | --- |
| [2026-10-31 首次备份](backups/github_backup_2026-10-31/) | 当时收录了哪些路径、排除了什么，以及第三方来源、远端文件树、上传状态和仓库截图 |
| [2026-11-02 补传清单](backups/github_sync_2026-11-02/UPLOAD_MANIFEST.json) | 当次补传的每个文件的大小、SHA256 和所属实验 |
| [2026-11-02 发布记录](backups/github_publish_2026-11-02/) | 11 月 2 日发布时用的结果说明、文件清单、依赖列表和发布脚本 |
| [objlist_v1 期间的路径迁移记录](backups/objlist_v1_operations_2026-11-03/) | 11 月 3 日 objlist_v1 实验期间留下的路径迁移记录 |
| [快照导出脚本](tools/export_project_snapshot.py) | 首次备份时用的本地导出工具 |
| [地图检查脚本](tools/check_repo_map.py) | 核对根 README 的仓库地图与实际跟踪的目录是否一致 |

清单里的路径是备份当天的仓库布局；之后的路径变化，以及根目录两份清单副本的核对，见[仓库整理记录](../docs/repo_maintenance.md)。

要核对首页的仓库地图，在仓库根目录运行 `python3 -B admin/tools/check_repo_map.py`；也可以在命令后面指定某个标签或分支。
