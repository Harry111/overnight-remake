# 校准（第一次使用或网站改版后）

`rh_site.py` 里标了 CALIBRATE 的地方还没在真实网站上验证过。在真实任务中，`rh` 第一次报「需要校准」时，就按本文处理：改到 `rh doctor` 全部通过，再回到原任务继续生产。不需要另开校准任务。日常生产中不会再遇到这一步。

## 原则

- **只改 `scripts/rh_site.py`**，账号表格式认不出时再改 `rh_infra.parse_line`。日常生产中出的错由 doctor 子 agent 处理，见 [doctor.md](doctor.md)。
- 每改一处，就重跑 `rh doctor`，直到全部打 ✔。
- 网页上的操作一律通过 Playwright 完成：用 `expect_file_chooser` 或 `set_input_files` 传文件，**不弹 Windows 文件框**，不依赖窗口焦点，不用剪贴板。
- 密码、Cookie、令牌不写进代码、日志或聊天，校准记录里只写账号别名。
- 校准完，在 `rh_site.py` 文件开头写一行：哪天、在哪个账号上验证通过了哪些步骤。

## 准备

```powershell
python -m pip install playwright
where.exe ffprobe ffmpeg
```

本机要装 Chrome。找不到时，在批次文件里写 `"chrome": "C:\\完整路径\\chrome.exe"`。

建一个只含一段的测试批次，图和提示词用真实已审的，例如 `测试批次.json`：

```json
{"name": "校准测试", "jobs": ["任务/01_V1.json"], "aspect": "9:16"}
```

## 步骤

1. **自检**：`python -X utf8 rh.py doctor 测试批次.json --keep`
   - 「账号表：认出 N 个账号」要和实际账号数一致，不一致就改 `rh_infra.parse_line`。注意不要把密码打印出来。
   - 打 ✘ 的步骤下面会写「需要校准：…」，只改那一处。常见位置如下：

   | doctor 指向 | 要核对的网页事实 |
   | --- | --- |
   | `WORKSPACE_URL` / `LOGIN_URL` / `login_state` | 工作区和登录页的地址；没登录时怎么认出来（跳转到登录页，还是弹出登录框） |
   | `login` | 切到密码登录的方式、账号和密码输入框、登录按钮、是否必须勾选协议、平台拒绝登录时的提示文字 |
   | `identity_matches` | 页面上或用户信息接口里当前登录的账号。改到能确认“不是这个号”时返回 False |
   | `list_workflow_ids` / `find_existing_workflow` | 工作流卡片如何拿到工作流编号（卡片可能不是链接） |
   | `import_workflow` | 导入按钮在哪（可能藏在下拉菜单里）、导入后要不要点确认、新编号从哪里拿（新页地址、接口回执或列表新增卡片） |
   | `editor_url` | 编辑页地址的格式 |
   | `RUN_SELECTORS` / `CONFIRM_SELECTORS` | Plus 和 Standard 两档各自唯一可见的运行按钮；该档位有二次确认时，填确认按钮 |

2. **试填**：`doctor 测试批次.json --fill 01_V1`，在不提交的情况下读回通过。
3. **真跑一段**：`rh start 测试批次.json`，再 `rh wait 测试批次.json`。
   - 核对以下几点：
     - 成片保存到 `output` 指定的路径；
     - 日志里依次出现「平台已受理」「任务已结束」「预览已保存」「本地技术检查通过」「运行按钮已恢复」（#144 不再有取消这一步）；
     - 窗口最后自动关闭。
   - 任务卡读不到状态时，先确认编辑页上的任务列表是否可见，再校准 `ensure_task_panel`。读卡的选择器是 `retrieve_existing_task.ROWS`。
   - 提交被拒时，把回执里的 `msg` 原文补进 `CREDIT_MSG` 或 `AUTH_MSG`。
4. **每日积分**：窗口登录后，脚本通过福利中心领取每日积分，doctor 会记录领取结果。用实际显示的「领取积分」和「已领取」校验 `rh_site.claim_daily`。领取尝试后提交仍收到明确的积分不足回执时，脚本删除该账号，未受理的片段回队交给其他可用账号。
5. **并行**：建 3 段的批次，`"max_windows": 3`，然后 `rh start`。核对以下几点：
   - 窗口是一个一个加载的，前一个就绪后下一个才开始；
   - 窗口标题带 `[剧集简称 段号 · 别名]`，空闲时只带 `[别名]`；
   - 每个窗口提交后自己取片，接着领下一段；
   - 全部完成后窗口都关掉了；
   - `rh status` 里没有残留窗口。
6. **续跑**：跑到一半时运行 `rh stop --now`，再 `rh start`。核对已受理的任务会接回原窗口，按任务号取片。
   - 如果重新打开的编辑页上看不到这条任务的 #144 预览，记下这个现象。这时只能等它在原窗口出片，不要用任务历史里带水印的文件代替。
7. **两个 Codex 窗口同时跑**：一个批次用 `from_end`，另一个用 `from_start`，核对两边不会用到同一个账号。
8. **后台存活**：`rh start` 返回后，等 Codex 这条命令结束，再用 `rh status` 确认后台还在运行。
   - 后台被一起结束的话，记下现象，告诉用户。

## 可选：沿用旧登录状态

旧流程的登录状态在 `%LOCALAPPDATA%\Codex-RH-20261120\*-state.json`。新流程改为每个账号一个浏览器档案，放在 `%LOCALAPPDATA%\RH-Orchestrator\profiles\<别名>`，第一次会重新登录一次，之后一直复用，不需要迁移旧文件。
