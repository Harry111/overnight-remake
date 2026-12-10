# Remake Agent

[简体中文](README.md) · English

**Remake videos like a human, 100 times faster.**

It watches the footage, listens to the audio, spots mistakes, and reworks the shots that need it.

Analyze the reference → Adapt it → Prepare character sheets → Storyboard → Generate in batches → Review and revise each segment → Edit the final cut

**Swap characters · Change the visual style · Rewrite the story · Choose how closely to follow the reference**

![Workflow and key highlights: content layer reads and segments footage, writes prompts, prepares reference images; production layer batch-submits across accounts, retrieves from node #144, reviews and edits; cost-saving via account rotation, daily credits, failed-task retrieval, no double charging, and resolution step-down](assets/overview.jpg)

## Copy this into Codex to set it up

```text
Read https://github.com/Harry111/overnight-remake/blob/main/AGENT_SETUP.md and help me install and configure Remake Agent.
Guide me in English. For steps I need to do in the browser, tell me where to click, then verify the result.
```

Works with Codex and Claude Code. [Installation guide (Chinese)](AGENT_SETUP.md) · [User guide (Chinese)](USER_GUIDE.md)

## Watch the finished remake

**Witnessing a Betrayal on the Bridge · Full 35.875-second cut**

### [▶ Open the standalone player](examples/bridge/WATCH.md)

You can also play it right here. [Download the original-quality MP4](https://github.com/Harry111/overnight-remake/releases/download/v0.2.0/bridge-remake.mp4)

https://github.com/user-attachments/assets/884cf8b1-0a35-40ab-8394-d0eeaec1ba51

### [▶ Watch the product video remake](examples/product/WATCH.md)

**Full 30-second vertical product video.** Play it below. [Download the original-quality MP4](https://github.com/Harry111/overnight-remake/releases/download/v0.2.0/product-remake.mp4)

https://github.com/user-attachments/assets/27429d62-abe6-4b4a-902e-dfab2437f2c6

## From the first prompt to the final cut

**Getting started.** Give Codex the reference video and character sheets. It checks the assets, identifies the story and shots to retain, and prepares the generation tasks.

![Codex checking the reference video and character sheets before generation](examples/bridge/start.png)

**Final delivery.** Codex reviews the generated segments, edits them together, adds the planned dialogue and sound, and finishes the subtitles.

![Codex delivering the final cut with a subtitled video preview](examples/bridge/finished.png)

## Choose what to keep and what to change

| Workflow | What you can do |
| --- | --- |
| Recast | Keep the plot, key dialogue, and cuts. Use one character sheet per replacement, with front, side, back, and face views to guide the look across segments. |
| Restyle | Retain the setting, action, and emotional pacing while remaking the footage as warm 3D animation, stop motion, or another style. |
| Rewrite | Keep the hook, tension, and timing of the reveal, then tell a new story. You can also change just a few lines. |
| Start from a script | Give the agent a script. It turns the agreed plot and dialogue into a storyboard, then uses the same generation and editing workflow. |
| Make product videos | Supply product images, prompts, and a compatible workflow. Follow the reference's product-demo pacing and generate variants by product. |

**Analyze a whole scene with its original audio.** Alibaba Cloud Model Studio's Qwen3.8 Omni Flash takes both video and audio. It can use pauses, reactions, and transitions to decide where a segment should end, and carry the speaker, tone, and cut cues into each prompt. Codex checks key lines and continuity across segments. If a shot needs correcting, the rest of the cut can be reused. [Qwen-Omni video understanding](https://help.aliyun.com/zh/model-studio/qwen-omni)

**Use it for overnight batches.** Queue the job in the evening and review the finished batch in the morning. Keep the computer and agent task running so the background worker can submit, retrieve, and resume jobs while the agent reviews, revises, and edits. The headline's speed claim is a tagline. Delivery time depends on video length, queue times, and revisions. [User guide (Chinese)](USER_GUIDE.md#过夜任务与交付)

## What you need the first time

Alibaba Cloud Model Studio supplies Qwen3.8 Omni Flash (`qwen3.8-omni-flash`) for analysis and review. Save your own RunningHub Global login in `config/accounts.local.txt` and configure a compatible H3 workflow for generation. The setup agent checks Python, Chrome, FFmpeg, and Playwright on your machine. [Create a Model Studio API key](https://bailian.console.aliyun.com/cn-beijing/settings/api-key) · [RunningHub Global](https://www.runninghub.ai/) · [Full setup guide (Chinese)](AGENT_SETUP.md)

Explore the skills for [remaking reference footage](.agents/skills/ai-short-film-production/SKILL.md), [producing a video from a script](.agents/skills/script-short-film/SKILL.md), and [generating batches on RunningHub](.agents/skills/runninghub-playwright-generate/SKILL.md). Original code and documentation are under the [MIT License](LICENSE). External services and workflow templates have their own terms.

## WeChat community

Scan the QR code to join the Remake Agent WeChat group. This code is valid until December 17.

![QR code for the Remake Agent WeChat group](assets/wechat-group-qr.png)
