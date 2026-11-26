# 数据存放说明

从源码或项目的 `dist/刷题软件/` 启动时，程序数据保存在项目根目录的 `data/`。独立解压的发行版使用 EXE 同级的 `data/`。首次启动会创建空数据库、`imports/` 和 `exports/`，首次保存题图时创建图片目录。

| 相对数据目录的位置 | 内容 |
| --- | --- |
| `quiz_app.db` | 题库、练习与考试记录、错题轮次、重点题和设置 |
| `imports/` | 存放待导入的 Word、文本和 PDF 原文件，也是导入题库对话框的默认位置 |
| `media/question_images/` | 导入的题图，数据库按相对路径引用 |
| `exports/` | 错题本 Word 和 JSON 的默认导出目录，保存时可以另选位置 |

## 备份与恢复

关闭所有使用这套数据的软件窗口，再复制整个 `data/`。恢复时先将当前目录改名留存，然后将备份放回原位。程序可以从任意位置导入原文件；希望原文件也随库备份时，先将它放入 `imports/`。

测试或旧脚本显式设置 `PYQUIZ_DB_PATH` 时，程序使用指定的数据库，并以它的父目录为数据目录。在 PowerShell 中可运行 `Remove-Item Env:PYQUIZ_DB_PATH -ErrorAction SilentlyContinue` 恢复默认位置。
