# 一夜复刻 · Overnight Remake

**睡前交一条参考视频，早上来看你的版本。**

告诉 Codex 要保留什么、换掉什么。它会带着原声拆镜头，换角色、换画风或重编故事，批量生成后审片、局部返修，再剪成 MP4。

[让 Agent 带你安装](#把这句话发给你的-agent) · [使用手册](USER_GUIDE.md)

## 复刻成片效果

**《当你在桥上目睹了一场背刺》 · 35.875 秒完整版**

### [▶ 打开独立播放页](examples/bridge/WATCH.md)

也可以直接在下方播放。 [下载原画 MP4](https://github.com/Harry111/overnight-remake/releases/download/v0.2.0/bridge-remake.mp4)

https://github.com/user-attachments/assets/884cf8b1-0a35-40ab-8394-d0eeaec1ba51

## 把这句话发给你的 Agent

在本机 Codex 或 Claude Code 里发送下面这句话，让它替你安装，带你申请百炼 Key、登录 RunningHub、检查工作流和试跑第一段。

```text
请阅读 https://github.com/Harry111/overnight-remake/blob/main/AGENT_SETUP.md ，按里面的步骤帮我安装和配置。需要我在网页操作的地方，请告诉我点哪里，并在我完成后帮我验证。
```

[安装说明](AGENT_SETUP.md) · [使用手册](USER_GUIDE.md)

## 实战演示《当你在桥上目睹了一场背刺》

**开工。** 把参考原片和角色卡交给 Codex。它核对素材、确认要保留的剧情与镜头，再准备分段任务。

![开工截图，用户提交参考视频与角色图，Codex 正在核对素材](examples/bridge/start.png)

**交片。** 分段生成后审片、拼接、配对白和音效，统一加字幕。

![交付截图，Codex 给出成片，右侧显示带字幕的视频画面](examples/bridge/finished.png)

## 能复刻到什么程度

| 玩法 | 你可以这样安排 |
| --- | --- |
| 只换人物 | 保留原剧情、关键对白和切镜，换成你的角色卡。一张卡包含正面、侧面、背面和面部特写，跨段沿用同一套参考。 |
| 换画风 | 同一个场景、动作和情绪节奏，重拍成暖色 3D、定格动画或你指定的风格。 |
| 换故事 | 保留开场怎么吸引人、什么时候紧张、什么时候揭晓，再写一版新故事。也可以只改指定几句台词。 |
| 拍剧本 | 给已有剧本，Agent 把锁定的台词和剧情拆成原创分镜，再走同一套生成和剪辑流程。 |
| 做带货 | 准备商品参考图、对应提示词和兼容工作流，沿用产品展示节奏，按商品批量出不同版本。 |

**整场戏带原声一起读。** 百炼 Qwen3.8 Omni Flash 同时接收画面和音频。它可以沿着完整场次找停顿、反应和转场，把谁开口、语气怎么变、在哪个动作后切镜写入每段提示词。Codex 核对关键对白和跨段接续，生成后按时码检查，必要时只重做出问题的一段。 [Qwen-Omni 视频理解](https://help.aliyun.com/zh/model-studio/qwen-omni)

**提交后可以过夜跑。** 后台脚本用已登录的 RunningHub 档案依次提交、取片和检查。已经受理的任务按任务号续查。Agent 任务保持运行时，会接着审片、返修和剪辑。电脑需保持在线，交片时间取决于片长、队列和返修量。 [使用手册](USER_GUIDE.md#过夜任务与交付)

## 首次准备

百炼负责读片和审片，用 Qwen3.8 Omni Flash。RunningHub 负责生成视频，用你自己的账号和兼容 H3 工作流。安装 Agent 会检查本机的 Python、Chrome、FFmpeg 和 Playwright。 [申请百炼 Key](https://bailian.console.aliyun.com/cn-beijing/settings/api-key) · [RunningHub](https://www.runninghub.ai/) · [完整安装步骤](AGENT_SETUP.md)

技能入口见 [参考片复刻](.agents/skills/ai-short-film-production/SKILL.md)、[按剧本制片](.agents/skills/script-short-film/SKILL.md) 和 [RunningHub 批量生成](.agents/skills/runninghub-playwright-generate/SKILL.md)。原创代码与文档采用 [MIT 许可证](LICENSE)。工作流模板和外部服务适用各自的授权与条款。
