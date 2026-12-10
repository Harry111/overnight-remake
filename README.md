# 复刻智能体 · Remake Agent

简体中文 · [English](README.en.md)

**让你的codex Claude code等智能体像真人一样复刻视频，比真人快一百倍。**

它会看片、会听声音、会挑错、会返工。

拆片 → 改编 → 角色卡 → 分镜 → 批量生成 → 逐段审片返修 → 剪辑成片

**换人物 · 换画风 · 换故事 · 复刻程度由你定**

![项目流程与核心亮点：内容层读片拆段、写提示词、制备参考图，生产层多账号批量提交、盯 #144 取片、审片剪辑；省钱原理为账号池轮转、自动领积分、失败态取片、防重复扣费、降级重跑](assets/overview.jpg)

## 复制这句话给你的 Codex，它会带你装好

```text
请阅读 https://github.com/Harry111/overnight-remake/blob/main/AGENT_SETUP.md ，按里面的步骤帮我安装和配置。
需要我在网页操作的地方，请告诉我点哪里，并在我完成后帮我验证。
```

Codex 和 Claude Code 都可用。 [安装说明](AGENT_SETUP.md) · [使用手册](USER_GUIDE.md)

## 复刻成片效果

**《当你在桥上目睹了一场背刺》 · 35.875 秒完整版**

### [▶ 打开独立播放页](examples/bridge/WATCH.md)

也可以直接在下方播放。 [下载原画 MP4](https://github.com/Harry111/overnight-remake/releases/download/v0.2.0/bridge-remake.mp4)

https://github.com/user-attachments/assets/884cf8b1-0a35-40ab-8394-d0eeaec1ba51

### [▶ 观看带货复刻成片](examples/product/WATCH.md)

**带货视频 · 30 秒竖屏完整版**。下方可直接播放。 [下载原画 MP4](https://github.com/Harry111/overnight-remake/releases/download/v0.2.0/product-remake.mp4)

https://github.com/user-attachments/assets/27429d62-abe6-4b4a-902e-dfab2437f2c6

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

**过夜批量制作。** 晚上布置下去，早上收一批审好的成片。让电脑和 Agent 任务保持运行，后台脚本负责提交、取片和续查，Agent 接着审片、返修和剪辑。标语中的「一百倍」是宣传表达。实际交片时间取决于片长、平台排队和返修量。 [使用手册](USER_GUIDE.md#过夜任务与交付)

## 首次准备

百炼用 Qwen3.8 Omni Flash（`qwen3.8-omni-flash`）读片和审片。视频由 RunningHub 国际版生成，把自己的账号和密码存入本地 `config/accounts.local.txt`，再登记已有的兼容 H3 工作流。安装 Agent 会检查本机的 Python、Chrome、FFmpeg 和 Playwright。 [申请百炼 Key](https://bailian.console.aliyun.com/cn-beijing/settings/api-key) · [RunningHub 国际版](https://www.runninghub.ai/) · [完整安装步骤](AGENT_SETUP.md)

技能入口见 [参考片复刻](.agents/skills/ai-short-film-production/SKILL.md)、[按剧本制片](.agents/skills/script-short-film/SKILL.md) 和 [RunningHub 批量生成](.agents/skills/runninghub-playwright-generate/SKILL.md)。原创代码与文档采用 [MIT 许可证](LICENSE)。工作流模板和外部服务适用各自的授权与条款。

## 微信交流群

扫码加入「开源复刻智能体 交流群」。本张二维码在 12 月 17 日前有效。

![开源复刻智能体微信交流群二维码](assets/wechat-group-qr.png)
