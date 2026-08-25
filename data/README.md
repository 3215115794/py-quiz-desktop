# 本地数据目录

软件运行时会在此目录创建 `quiz_app.db`。数据库文件属于本机数据，已在 `.gitignore` 中排除，不会提交到仓库。

题干数字修复规则同样属于本机题库数据。Windows 版本默认从
`%LOCALAPPDATA%\PyQuizDesktop\numeric_stem_repair.json` 读取，也支持在源码项目的
`data\numeric_stem_repair.json` 中维护。两个位置都不会提交到仓库。

规则文件格式如下，其中示例内容是虚构文本：

```json
{
  "version": 1,
  "description": "本机题干修复规则",
  "repairs": [
    {
      "old_stem": "年第一个示例事件发生",
      "new_stem": "2026 年第一个示例事件发生"
    }
  ]
}
```
