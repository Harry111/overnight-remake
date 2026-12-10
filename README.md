# AI 短片制片技能

两套 Codex 技能覆盖参考视频分析、MiniMax H3 分镜和提示词、RunningHub 批量制片、审片和剪辑。

| 技能 | 用途 |
| --- | --- |
| [ai-short-film-production](.agents/skills/ai-short-film-production/SKILL.md) | 拆解参考视频、准备角色和场景参考、生成分段生产稿并完成剪辑 |
| [runninghub-playwright-generate](.agents/skills/runninghub-playwright-generate/SKILL.md) | 用已有工作流批量生成、下载、检查视频，并用任务回执续跑 |

## 安装和配置

在克隆的仓库中打开 Codex。两套技能位于 `.agents/skills/`。安装 Python 3.10+，运行 `python -m pip install -r requirements.txt`。RunningHub 网页生成另需 Chrome，以及 PATH 上可用的 `ffmpeg` 和 `ffprobe`。

百炼使用运行环境里的 `DASHSCOPE_API_KEY`。业务空间需要专属地址时，设置 `DASHSCOPE_BASE_URL`。

把 `config/tools.example.json` 复制为 `config/tools.local.json`。将你有权使用的 RunningHub 工作流放到 `config/workflows/v2.json`，或在配置文件修改路径与输出节点。账号表默认是 `config/accounts.local.txt`，每行写邮箱或手机号、逗号、密码。使用独立的本地账号表，脚本会更新失效账号的记录。可用 `RH_TOOL_CONFIG` 指定其他配置文件。网页自动化的适用范围以 [RunningHub 服务条款](https://www.runninghub.ai/defray-protocol) 和实际授权为准。

## 运行入口

在制片任务中调用 `$ai-short-film-production`。任务和批次 JSON 的格式见上表的 RunningHub 技能。用 `check` 检查本地配置和任务文件，再用 `start` 提交生成。

```powershell
python -X utf8 .agents/skills/runninghub-playwright-generate/scripts/rh.py check ./批次.json
python -X utf8 .agents/skills/runninghub-playwright-generate/scripts/rh.py start ./批次.json
```

[MIT 许可证](LICENSE)适用于本仓库原创代码和文档。[MiniMax H3 官方指南](https://github.com/MiniMax-AI/MiniMax-H3)与第三方工具和平台服务适用各自的条款。
