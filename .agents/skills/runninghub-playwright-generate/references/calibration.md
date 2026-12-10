# RunningHub 网页校准

准备一个有正式参考图和提示词的单段批次。先用 `rh doctor` 确认本机依赖，再运行 `rh login --check`。用户在专用浏览器窗口完成登录和验证。检查 `rh check 批次.json` 的模板和任务文件。

1. 用 `rh doctor 批次.json --keep` 打开编辑页，找到第一个失败的步骤。在保留的窗口里对照实际页面重新定位。
2. 需要核对的页面入口包括工作台和登录状态（`rh_site.login_state`）、工作流列表和导入（`rh_site.import_workflow`）、当前档位的唯一运行按钮（`rh_site.RUN_SELECTORS`），以及任务列表是否展开（`rh_site.ensure_task_panel`）。
3. 用 `rh doctor 批次.json --fill 01_V1` 实测填写和读回。回执、超时、下载或续查的逻辑问题，按 [故障诊断](doctor.md) 用原批次日志复现。
4. 针对已获准的试跑，按 [安装说明](../../../../AGENT_SETUP.md#6-用-10-秒示例跑通读片生成和下载) 提交一段，核对原任务号、输出归属、文件保存和技术校验。接受回执尚未明确时，先核对历史再处理。
