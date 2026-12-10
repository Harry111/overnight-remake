# 复刻智能体安装说明

这是给本机 Codex 或 Claude Code 的安装任务。按顺序执行，每完成一步，实际运行对应检查，再更新进度。可以由 Agent 完成的安装与配置直接做。需要用户登录、实名、做人工验证、配置 Key、充值或授权调用时，告诉用户当前只需做哪一步、链接和完成标志，等用户完成再检查。

在仓库的 `config/setup-progress.local.md` 记已通过的步骤、当前阻塞和下个检查。中断后读取记录，从未通过的检查接续。记录版本与检查结果即可，密钥、密码、Cookies 和个人身份信息留在用户的本地配置或浏览器中。让用户在编辑器中自行填写密钥。验证时调用模型，只报告通过或错误码。

## 1. 识别环境和准备仓库

1. 判断用户在 Windows 还是 macOS，当前 Agent 是 Codex 还是 Claude Code。检查 `git --version`，缺少 Git 时 Windows 可用 Winget 的 `Git.Git`，macOS 可用 `xcode-select --install`。使用当前工作区里的本仓库，或在用户可写的位置克隆 `https://github.com/Harry111/overnight-remake.git`。已有检出时先查看 `git status` 和 `git remote -v`，保留用户的修改。 [Git 安装入口](https://git-scm.com/downloads)
2. Codex 从仓库根目录打开，使用 `.agents/skills/`。Claude Code 在同一仓库把 `.agents/skills/` 的三个完整技能目录复制到本地 `.claude/skills/`，然后从仓库根目录启动。复制前比较同名目录，保留用户自己改过的版本。目录间的相对引用依赖三个技能放在同一层。 [Codex 技能目录](https://developers.openai.com/codex/skills) · [Claude Code 技能目录](https://code.claude.com/docs/en/skills)
3. 检查三个入口 `ai-short-film-production`、`script-short-film`、`runninghub-playwright-generate` 都有 `SKILL.md`，运行 `git rev-parse --show-toplevel` 核实根目录。启动任务时用 Codex 的 `$ai-short-film-production` 或 Claude Code 的 `/ai-short-film-production`，并保持该仓库为工作目录。

## 2. 安装本地依赖

检查 Python 3.10+、Chrome、`ffmpeg`、`ffprobe`。已经安装的直接使用。Windows 可用 Winget 安装缺的组件，例如 `Python.Python.3.12`、`Google.Chrome`、`Gyan.FFmpeg`。macOS 已有 Homebrew 时可用 `brew install python ffmpeg` 和 `brew install --cask google-chrome`。没有可用的包管理器时给当前缺项的官方链接，等用户完成。 [Python](https://www.python.org/downloads/) · [Chrome](https://www.google.com/chrome/) · [FFmpeg](https://ffmpeg.org/download.html)

用 Python 建 `.venv`，用其中的解释器执行 `python -m pip install -r requirements.txt`，安装 Playwright 和 Requests。Windows 的解释器是 `.venv/Scripts/python.exe`，macOS 是 `.venv/bin/python`。下文命令中的 `python` 指这个解释器。需要时在当前终端更新安装软件后的 PATH。后续项目也用同一解释器跑脚本。Chromium 或 Chrome 在非默认路径时可在 Agent 的运行环境设置 `RH_CHROME`。

检查下列命令，显示 Python、Playwright、浏览器、FFmpeg 和 ffprobe 均可用后继续。此命令只查本机。

```sh
python -X utf8 .agents/skills/runninghub-playwright-generate/scripts/rh.py doctor
```

## 3. 申请并检查百炼 Omni

1. 引导用户登录阿里云百炼，按页面要求完成开通，进入「管理 → API Key」，在计划调用的地域和业务空间创建 Key。需要调用的模型是 `qwen3.8-omni-flash`，用于带原音拆解参考片和审生成片。 [北京 API Key 创建入口](https://bailian.console.aliyun.com/cn-beijing/settings/api-key) · [其他地域与官方步骤](https://help.aliyun.com/zh/model-studio/get-api-key/)
2. 告诉用户费用来自两处。Omni 按用量计费，百炼价格表给该模型的中国内地部署列有 100 万 Token 免费额度，账户实际剩余额度和适用条件以控制台为准。RunningHub 的视频生成另用该平台自己的额度。 [百炼价格表](https://help.aliyun.com/zh/model-studio/model-pricing) · [查看免费额度](https://help.aliyun.com/zh/model-studio/model-usage-statistics)
3. 仅在目标文件尚无时，把 `config/omni.example.json` 复制为 `config/omni.local.json`，让用户自己在编辑器里把 Key 填入 `api_key`。北京公共地址可用默认设置。若用户的工作空间提供专属地址或在其他地域，让用户同时填写同地域的 `base_url`，以 `/compatible-mode/v1` 结尾。已有 `DASHSCOPE_API_KEY` 或 `DASHSCOPE_BASE_URL` 环境变量时，它们各自优先。 [接入地址总览](https://help.aliyun.com/zh/model-studio/base-url)
4. 用户同意调用后，运行下列最小请求检查模型。HTTP 401/403 时，请用户核对 Key、地域、模型权限和额度。成功后查看 `config/omni-usage.local.jsonl` 最后一行的用量字段。日志只放模型、请求模式、终止状态和服务端返回的 Token 用量。

```sh
python -X utf8 .agents/skills/ai-short-film-production/scripts/omni.py --ping
```

## 4. 保存国际版 RunningHub 账号

请用户在国际版 RunningHub 注册，或者使用自己已有的邮箱和密码。首次注册和平台要求的人工验证由用户在网站完成。 [RunningHub 国际版](https://www.runninghub.ai/) · [平台条款](https://www.runninghub.ai/defray-protocol)

仅在目标配置尚无时把 `config/tools.example.json` 复制为 `config/tools.local.json`。用工具配置里的 `credentials` 字段登记账号 TXT，默认是同目录的 `config/accounts.local.txt`。建好空白文件后，让用户在自己的编辑器中按下面的两行格式填写并保存。密码留在本地文件，由生产脚本读取。安装使用一组账号。

```text
你的国际版 RunningHub 登录邮箱
你的 RunningHub 密码
```

脚本运行时复用已有登录状态。需要重新登录时，脚本从 TXT 填写账号和密码。遇到平台验证时，用 `rh login` 打开同一浏览器档案，让用户完成验证，再续跑原批次。

## 5. 配置 V2 工作流

优先沿用用户已经取得、有权使用的标准 V2 工作流，也可以在 `config/tools.local.json` 登记自己的兼容模板。公开仓库当前提供 V2 的配置示例，工作流 JSON 由用户提供。RunningHub 额度按平台实际运行条件结算。 [RunningHub 付费规则](https://www.runninghub.ai/defray-protocol)

默认模板路径是 `config/workflows/v2.json`。其他模板可在 `workflows` 下另建条目，填写文件路径和成片输出节点。配置里相对路径以 `config/tools.local.json` 所在目录为起点。V2 默认输出节点为 `VHS_VideoCombine` #144。

确认配置文件、账号 TXT 和模板路径后，安装步骤结束。用户需要验证时可自行使用一段素材，按使用手册发起任务。 [使用手册](USER_GUIDE.md)
