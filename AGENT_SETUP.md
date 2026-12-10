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

## 4. 在独立浏览器里登录 RunningHub

1. 请用户在 RunningHub 注册或登录自己已有的账号，确认有权限运行目标工作流。如需补额度，让用户在网站确认金额和付款。让用户在脚本打开的专用 Chrome 窗口完成登录和必要验证。浏览器档案保留登录状态。平台要求重新验证时，用同一档案重新登录。 [RunningHub](https://www.runninghub.ai/) · [平台条款](https://www.runninghub.ai/defray-protocol)
2. 先运行 `login` 打开窗口。用户完成后运行 `login --check`，确认 Agent 和用户操作的是同一个本地档案。安装只使用这一个账号。

```sh
python -X utf8 .agents/skills/runninghub-playwright-generate/scripts/rh.py login
python -X utf8 .agents/skills/runninghub-playwright-generate/scripts/rh.py login --check
```

## 5. 配好 V2 工作流

1. 优先使用用户已有、可运行的 MiniMax H3 Ref2VA 工作流（用图作参考生成视频）。没有时，请用户在 RunningHub 工作流广场搜索 MiniMax H3、Ref2VA 或多参视频，打开有权限使用的模板，在画布的保存或导出菜单获取带 `nodes` 的工作流 JSON。当前 V2 配置匹配可设提示词、参考图、时长和分辨率的模板，成片输出是 `VHS_VideoCombine` 的 #144。用户已有其他兼容模板时，按实际设置登记；带货模板的 #161 单独登记。
2. 保存 V2 JSON 到 `config/workflows/v2.json`。首次把 `config/tools.example.json` 复制为 `config/tools.local.json`。已存在时保留其他条目，只补缺的模板和输出节点。文件中的路径相对 `config/tools.local.json`。Agent 检查 JSON 的 `nodes` 和 #144，并在下一步用 `rh check` 验证实际图槽和输入节点。拿不到兼容模板时，把这一项留在进度文件的待完成处。

## 6. 用 10 秒示例跑通读片、生成和下载

1. 把 `examples/first-run/` 复制到仓库内已忽略的 `生产/首次验收/`。里面有原创动画、原音和单独的蓝杯参考图。先用 FFmpeg 或 ffprobe 确认 `reference.mp4` 可读，约 10 秒，包含音轨。已做过的试跑沿用原目录和任务记录，避免再次扣除生成额度。
2. 得到用户的试跑授权后运行以下命令。查看返回的画外对白和蓝杯动作是否对应原片。把结果里的 H3 六字段正文提取到 `生产/首次验收/h3.txt`，核对 10 秒、`<Picture 1>` 指向 `cup.png`、人物在画外、声音和字幕要求。用 `rh check` 检查本地文件和模板，用 `rh doctor 批次 --fill 01_V1` 验证已登录、模板能打开、字段能写入和读回。`doctor` 会打开或导入工作流并试填，生成从 `start` 开始。

```sh
python -X utf8 .agents/skills/ai-short-film-production/scripts/omni.py --mode h3 --brief "生产/首次验收/brief.md" --video "生产/首次验收/reference.mp4" --output "生产/首次验收/omni-result.txt"
python -X utf8 .agents/skills/runninghub-playwright-generate/scripts/rh.py check "生产/首次验收/batch.json"
python -X utf8 .agents/skills/runninghub-playwright-generate/scripts/rh.py doctor "生产/首次验收/batch.json" --fill 01_V1
```

3. 本地检查和试填过关后，提交这一个 10 秒片段。记录收到的任务号，按同一批次续查。只有 `结果/01_V1.mp4` 已下载、可播放且音轨检查通过，才把云端试跑记为通过。若用户跳过试跑，记录本地检查结果与云端未验证的环节。

```sh
python -X utf8 .agents/skills/runninghub-playwright-generate/scripts/rh.py start "生产/首次验收/batch.json"
python -X utf8 .agents/skills/runninghub-playwright-generate/scripts/rh.py wait "生产/首次验收/batch.json"
```

## 7. 把控制权交还给用户

告诉用户安装和试跑各走到了哪一步、示例视频存在哪。给用户下面三句可以照抄的任务，提醒把素材实际路径带上。需要继续调画风、做新故事或过夜批量时，打开 [使用手册](USER_GUIDE.md)。

- 换人物。用复刻智能体重做这条参考片。保留剧情、台词和场景，男女主各换成我给的一张角色卡。
- 换画风。把这条片做成暖色 3D 动画。保留关键动作、原有画幅和切镜节奏，统一加字幕。
- 换故事。以这条片为参考，保留开场悬念和最后的翻转。先给我选一个新故事，选好后做成片。
