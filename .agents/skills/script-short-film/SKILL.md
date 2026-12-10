---
name: script-short-film
description: 按剧本制片。用于从已有剧本（剧本文件、场次正文或分场稿）制作 AI 剧情短片，没有参考视频，适用于剧本拆解、原创分镜、H3 分镜提示词、RunningHub 分段生产、审片返修和剪辑成片。有参考视频要复刻或改编时，改用 ai-short-film-production。
---

<skill name="script-short-film">
  <context>
    <title>按剧本制片</title>
    <services>使用用户已配置并授权的 RunningHub 生成视频，使用百炼 Qwen 3.8 Omni Flash 审核生成片和粗剪。</services>
    <roles>
      <role name="Codex">默认由当前 Codex 编写或拆解剧本，做导演分析、写分镜和 H3 提示词，并负责自审、出图、审片结论、返修和剪辑。</role>
      <role name="Omni">百炼 Qwen 3.8 Omni Flash 只审核实际生成的片段、返修片和粗剪。把带目标音轨的片段交它核对语气、反应、切镜和声画同步，见 <reference href="references/omni-review.md">Omni 声画审片</reference>。</role>
      <role name="多 agent（可选）">只有用户布置任务时明确要求才启用：Luna 主 agent 负责执行，同一个 Sol 子 agent 负责剧本拆解与导演分析、分镜和提示词、审片。见 <reference href="references/multi-agent.md">多 agent 协作模式</reference>。</role>
    </roles>
  </context>
  <rules>
    <rule id="scope">按用户指定的场次范围和阶段直接执行。用户说“前三场”时，以剧本里标明的前三个场号为准。</rule>
    <rule id="completion_before_progress">先核对本步的实际产物，达到完成条件后才进入依赖它的下一步。同一步内可以并行开展彼此独立的工作。</rule>
    <rule id="review">用户指定审核的步骤，交付该步产物后等确认。其他步骤按完成条件自审后继续。用户说“自己判断、不要停”时，把推断写进 <code>项目要点.md</code> 并标为导演决定，继续往下做。</rule>
    <rule id="reuse">用户提供符合本次要求的已审定剧本拆解、分镜或图词时，从已完成的步骤之后接手。</rule>
    <rule id="agent_split">默认单 agent。<emphasis>只有用户布置任务时明确说要多 agent 协作，才按 <reference href="references/multi-agent.md">多 agent 协作模式</reference> 分工</emphasis>，并在 <code>项目要点.md</code> 记「协作模式：多 agent」。不要主动问。环境和页面故障按 RunningHub 的 doctor 指引处理。</rule>
    <rule id="listening">默认用 Omni 对带声音的片段做声画审片，Codex 对照分镜和实片判定。FFmpeg、抽帧和转录用于定位，语气和情绪以实际音轨听判为据。仍无法核实的，按时码记为待复核。</rule>
    <rule id="quality_first">返修穿帮、逻辑错误、说话人错位、项目硬性项未达标，以及定稿的关键表演效果丢失。<emphasis>观众仍能看懂关键变化，表演自然且符合定稿意图时，允许语速、气口、构图、动作或切镜秒点的自然差异。</emphasis> 判断标准见 <reference href="references/h3-and-review.md">H3 写法与审核</reference> 的「什么要返修」。</rule>
    <rule id="production_refs"><emphasis>提交给视频模型的参考图只能是角色卡、场景图和道具图，不能上传分镜草图、拼图或其他视频的截图。</emphasis></rule>
    <rule id="project_brief"><emphasis>用户在开头给的要求（画风、范围、important_rules 等）优先级最高，高于本 skill 的默认规则。</emphasis> 开工先把原文存进项目目录的 <code>项目要点.md</code>，每一步开始前和每次审核前都重读一遍，对话变长后也不能丢。</rule>
    <rule id="script_fidelity"><emphasis>剧本是事实来源。</emphasis> 按开工选定的剧本授权执行。默认台词原样锁定，不改字、不删句、不调顺序；人物关系、事件顺序、关键道具、证据文字和动作结果也不改。只在剧本没写到的地方补画面：站位、视线、表情、反应、环境。补的内容记为导演决定。</rule>
    <rule id="fact_vs_choice"><emphasis>分清剧本事实和导演选择。</emphasis> 剧本事实（谁做了什么、说了什么、结果如何、先后顺序）是验收线。机位、转场方式（白闪、溶解）、镜头秒点、某个动作怎么拍，是导演选择，用户没锁定就不当验收线。成片换了一种拍法，剧本事实都交代清楚且定稿的关键表演效果成立，就算通过。</rule>
    <rule id="voice_state"><emphasis>每句台词先定发声类型：画内对白、画外音、旁白、心声。</emphasis> 再问这个角色此刻能不能开口（在水下、被捂嘴、昏迷、不在画面里）。剧本标 vo、os、心声、旁白的，画面里这个角色的嘴不能动。写法见 <reference href="references/h3-and-review.md">H3 写法与审核</reference>「每句对白的绑定」第 4 条。</rule>
  </rules>
  <instructions>
    <execution_order>确认开工选项 → 剧本拆解 → 定角色与造型 → 定分镜和提示词 → 制备并核对参考图 → 分段生成和取片（按开工选项先试跑一段或直接批量）→ 单段审片和返修 → 剪辑成片 → 交付。</execution_order>
    <stage id="project_brief" order="0" title="确认项目要点与开工选项">
      <step>把用户开头的要求原文和剧本路径写进 <code>项目要点.md</code>，把本次要拍的场次原文另存为 <code>输入\剧本.md</code>。再在下面列出从中整理的硬性检查项。例如：只拍前三场，不扩写后续剧情；成片画风为 3D，不能生成真人；出场的具名人物只有哪几位；关键行为按什么顺序发生；穿搭和身材是核心卖点。后续的角色卡审核、提示词自审和审片都逐条对照这些检查项。</step>
      <step>按用户的话确定剧本授权，并写进 <code>项目要点.md</code>：
        <code>原样锁定</code>：台词、人物关系、事件顺序和动作结果都不改，只补画面。
        <code>允许微调</code>：为了好拍可以调整台词或动作；改动的句子交给用户过目。
        <code>只有梗概</code>：先补成完整剧本（分场、人物、对白），<emphasis>等用户确认后</emphasis>才拆解。
        用户指定其他授权时，按用户原话执行。</step>
      <step>用户在要求里锁定的镜头、动作或声画卡点，写进「必须保留」，写清验收标准。其余镜头实现按 <code>fact_vs_choice</code> 由导演决定。</step>
      <step>开工一起确认画风、画幅和交付方式，已明确的直接记录。按 <reference href="references/audio.md#开工先选声音方案">声音方案</reference> 记录各层音轨来源。用户未指定且项目没有既定声音方案时，直接用 D。</step>
      <step><emphasis>开工选项一次问完。</emphasis> 用户没说清的项，合成一条消息用选择题一次问完，每题标出推荐项，用户回「按推荐」就照推荐记录。已经说清的不再问，同一项目已有的选择直接沿用。用户说了“自己判断、不要停”时不问，按推荐记录并标为导演决定。所有选择写进 <code>项目要点.md</code>「开工选项」一节。
        1. 剧本授权：原样锁定（推荐）/ 允许微调 / 只有梗概，先补剧本。
        2. 画风：用户指定优先；没指定时按题材推荐一种，并写明是否避免真人写实。
        3. 画幅：9:16 竖屏（短剧推荐）/ 16:9 横屏。整片目标时长按台词和动作估计，不为凑整拖镜头。
        4. 声音：沿用已选方案。新项目未指定时用 D，生成需要的对白、音效和环境声，成片不加配乐。用户自带配音、配乐或整轨时，按声音方案记录素材和替换区间。
        5. 生产节奏：先试跑一段，审过再批量 / 直接批量。推荐：新项目、新角色、有对白和关键表演，或新的时长和分辨率组合时先试跑；同系列已经跑通、角色和设置都沿用时直接批量。
        6. 字幕：① 生成时让模型出字幕 / 不出（推荐）；② 剪辑时给成片统一加字幕（有对白时推荐）/ 不加。
        7. 工作流：V2（推荐，文戏不油）/ V1 旧版多参工作流。工作流登记在 <code>config/tools.local.json</code>，填进批次文件的 <code>workflow</code>。
        8. 分辨率：V2 短片默认以 0.5 MP 首跑。用户指定其他 MP 或分档时，按本次要求填写。失败后的降档按 RunningHub 技能处理。
        9. 交付：本地 MP4 和分段资料。
        协作模式不问，用户主动说了才记。</step>
      <completion_conditions>
        <condition><code>项目要点.md</code> 已写明场次范围、剧本授权、用户指定的硬性项、画风、画幅、声音方案和交付方式，每一项标明来源：用户指定、推荐默认或导演决定。剧本拆解后，只补充会影响实际制作的素材或验收条件。</condition>
      </completion_conditions>
    </stage>
    <stage id="script_breakdown" order="1" title="剧本拆解">
      <step>确认用户指定的场次范围和交付阶段。按 <reference href="references/storyboard.md">分镜指南</reference>「一、剧本拆解」写 <code>剧本拆解.md</code>：场次表（场号、地点、日夜、内外景、是否闪回或回忆及进出点）、场间因果、角色表、逐句台词与发声表、剧本事实和环境状态。</step>
      <step><emphasis>导演分析</emphasis>。读 <reference href="references/director.md">导演分析与创作指导</reference>，把「爆点与灵魂清单」写进 <code>项目要点.md</code>，依据写剧本场号和台词。按剧本授权写明必须保留与可自然发挥的内容。</step>
      <step>分场情节按剧本顺序写清人物关系、开场钩子、每场关键行动及其结果、揭晓时机和场间因果。节选同样要串通目标范围，必要时读会改变理解的前后场次（例如弄清某个称呼、某句心声的含义），但只按用户指定范围制作。</step>
      <step>逐句台词表一句一行，原文逐字照抄，写明场号、说话人、发声类型、角色此刻能否开口、嘴是否可见、谁听得见。角色表分清“实际出镜”和“只被提到”的人；剧本写了“村民”“黑衣人”这类无名人物的，按镜头需要作无名群演。</step>
      <step>将剧本拆解从头顺读一遍，逐场核对谁看到或听到什么、为什么行动、行动造成什么变化、怎样接下一场，并标出观众能看到或听到的依据。把当前行动需要的前提交代清楚。剧本刻意延后揭晓的信息按留白记录。剧本内部有矛盾，或缺口影响当前行动的因果时：剧本授权允许补写的，补上并记为导演决定，在分镜里交代观众能看到或听到的依据；锁定的，只问影响定稿的那个缺口。</step>
      <completion_conditions>
        <condition><emphasis>逐句台词表和剧本原文逐字比对一致，没有漏句，每句都有说话人和发声类型。场间因果能从头读通。「爆点与灵魂清单」已写进 <code>项目要点.md</code>。影响定稿的关键缺口得到澄清，或确定可按授权补写后，才进入下一步。</emphasis></condition>
      </completion_conditions>
    </stage>
    <stage id="characters" order="2" title="定角色与造型">
      <rules id="character_design" title="角色与造型">
        <rule id="character_profile">角色表每个出镜角色一行：名字、年龄、关系、一句性格或表演要点、说话气质。剧本人设表有写的照写，没写的由导演决定并标明。同一角色跨段保持同一身份和声线。</rule>
        <rule id="character_style">角色图定长相，成片按指定画风。2D 立绘可以用来定造型。要求 3D 动画时，保留 3D 动画感，避免生成真人写实风格。</rule>
        <rule id="character_card"><emphasis>每个出镜的具名角色都有自己的一张角色卡，这是默认要求，不需要用户另外提。</emphasis> 一张卡只有这一个角色：三视图（正面、侧面、背面全身）加面部特写，背景干净，按目标画风出图。禁止用多人合照、阵容图或多角色拼图当角色参考。场景和道具各自单独做图。每段只放这一段实际出镜的角色；图槽不够时，优先放露脸和说话的角色。无名群演只作背景、不露脸说话时不单独做卡；有特写或台词的，同样做单人卡。</rule>
        <rule id="character_wardrobe">按剧本和场景定服装。剧情中有换装就标出位置。逐场定服装剪裁、材质、鞋和配饰，跨场沿用实际定稿的穿搭。</rule>
        <rule id="character_review">Codex 根据剧本拆解和分镜写 H3 提示词，提交前逐段核对出场角色、造型和镜头怎么拍。出片后抽帧核对角色和镜头。有问题先定位时码，对照分镜查该段提示词和参考图，精修、自审后只返修受影响片段。</rule>
      </rules>
      <completion_conditions>
        <condition>角色表覆盖所有出镜角色，每人有性格或表演要点和造型说明；需要做卡的角色清单已列出。</condition>
      </completion_conditions>
    </stage>
    <stage id="storyboard_and_prompts" order="3" title="定分镜和提示词">
      <step>按 <reference href="references/storyboard.md">分镜指南</reference> 把每场拆成节拍和镜头，写进 <code>分镜.md</code>。先锁定目标范围的叙事顺序和声画时间线，再切段。<emphasis>通常每段约 15 秒，切点只放在自然换场或自然切镜的地方。</emphasis> 按正常语速试读台词，给反应和动作留时间。可依内容调整长短，工作流上限为 30 秒。不要为了凑时长在一个镜头中间切，也不要把一个连续动作或一句对白切到两段。片尾按实际长度收尾。</step>
      <step>逐段记录剧本场号、生成时长、机位、镜头、出镜与画外角色、对白时点和进入及离开时的状态。一段可含多个镜头。跨段以固定地标或道具为参照，写清前段末尾、后段开头的视线、站位、方向、手势和声音。决定笑点、悬念或揭晓的关键动作尽量在同段拍完起势、变化和落点。因为切点都在自然换场或切镜处，<emphasis>不用上一段的尾帧作下一段的首帧</emphasis>；跨段靠同一套角色卡、场景图，以及提示词里写清的开头状态接上。</step>
      <step><emphasis>先定关键台词的逐句表演，再写 H3。</emphasis> 在 <code>分镜.md</code> 对应镜头行标出承载转折、揭晓、笑点或人物关系变化的台词。按 <reference href="references/storyboard.md#关键台词怎么拍">关键台词怎么拍</reference> 写清开口前的动作和视线、语气何处变化、听者的可见反应、镜头在哪个动作或字句切换或停留，以及观众该看懂什么。普通台词简写说话人、原话、发声类型和镜头，按需要补一句说法。<emphasis>关键句缺这些要素时，回分镜补齐后再写 H3。</emphasis></step>
      <step>按 <reference href="references/audio.md">音效、配乐与后期</reference> 定声音来源和进出点。写 H3 前读 <reference href="references/h3-and-review.md">H3 写法与审核</reference> 及其英文指南，有对白时对照 <reference href="references/dialogue-example.md">关键对白 H3 范例</reference>。把关键台词的表演和切镜触发点写进 <code>detailed_description</code> 的实际镜头，原话放在台词标签内，表演放在标签外。为参考图定用途，标明影响剧情或连续性的「不能发生的事」。</step>
      <step>按开工选项的生产节奏写提示词。<emphasis>选「先试跑一段」时</emphasis>，分镜定稿后挑一段有代表性的（主要角色说话、关键表演或重点亮相都在里面）先写提示词并自审，其余段等试片审完、把暴露的问题改进去再定稿，可以在试片生成时先起草。<emphasis>选「直接批量」时</emphasis>，所有段写完、自审通过后一起提交。</step>
      <step>用户指定按已有角色图高保真呈现时，照图锁定脸、身材、妆发、服装、鞋袜和配饰，换装以用户允许的范围为准。</step>
      <step><emphasis>新设计的成年女角色，默认要高颜值、好身材、性感上镜。</emphasis> 定妆写清五官、妆发、肤质、身材比例和腿部线条。把服装本身当作塑造角色魅力的手段。包臀裙突出腰臀曲线，短裙和露腿穿搭突出腿部线条，黑丝、白丝按角色气质和场景搭出不同效果。逐场定服装剪裁、材质、鞋和配饰。用到裙装、丝袜时写清裙长、袜色、透度和覆盖范围，剧情中有换装就标出位置。剧本人设和场景不适合时（例如落魄、受伤、守丧），按剧本走。</step>
      <step><emphasis>成年女角色的亮相要主动拍出漂亮的脸、身材曲线和腿部线条。</emphasis> 在剧本允许的范围内，开场和首次亮相主动多给不同视角，利用走动、转身和换装后的镜头继续展示身材和穿搭。低机位正面拍走来的腿和鞋袜，侧面跟拍步态和裙摆，斜后方或侧面中全景拍包臀裙的轮廓，也可从腿部或裙摆往上摇，经过腰线落到脸和眼神。给腿部和全身构图留足可看清的时间。用户锁定了镜头或时点的按定稿执行。在分镜写清关键亮相的构图、运镜、人物步伐和接点。角色为未成年人或年龄未明确时，用脚步、动作和空间关系交代入场。</step>
      <completion_conditions>
        <condition><emphasis>Codex 写完后另做一轮逐镜自审。</emphasis> 以剧本、剧本拆解和分镜为依据，核对台词逐字一致、说话人和发声类型、镜头、动作、道具接续和每段「不能发生的事」。逐条把关键台词的语气落点、听者反应、切镜或停留与分镜对照。只写了「轻声」「克制」或只有秒点，仍看不出这场发生了什么变化的，退回补写。修正后重审。记录通过的提示词版本及待核实项。<emphasis>分镜和素材用途定稿后，就可以制备正式参考图。</emphasis></condition>
      </completion_conditions>
    </stage>
    <stage id="reference_assets" order="4" title="制备并核对参考图">
      <step><emphasis>先定剧本重点、跨场人员和环境状态，再出正式图。主角首样通过后，才批量制备其余人物图。</emphasis> 使用 ImageGen 且已有可用参考图（已通过的首样、同一地点的另一张场景图）有本地路径时，用 <code>referenced_image_paths</code> 传入，保持画风和地标一致。</step>
      <step>对照首样时，按 <code>项目要点.md</code> 的画风和人设检查年龄感、妆发、肤质、服装质感和光线，按定妆核对脸是否上镜、比例与腿部线条是否自然、服装是否衬出预定轮廓。涉及全身、腿部或鞋袜的分镜，核对同一角色参考能看清入镜的体态和穿搭。已有参考够用时直接复用，需要时补全身或鞋袜视图。发现偏差时，调整提示词，再做首样。</step>
      <step>按定稿准备或复用参考图。角色图锁定身份、造型和气质，道具图锁定外观和使用状态，场景图锁定布局、光线和关键位置。核对目标画风与光线。跨段沿用有效参考。同一地点的日夜或不同状态、道具的不同状态，优先由同一图衍生，保留相同地标。</step>
      <step>提交给视频模型的图只能是角色卡、场景图和道具图。按真实文件和上传顺序绑定 <code>Picture N</code>。交付每段的正式提示词、图序、时长、画幅和接点。实图就位后补准编号。需要改变镜头、人物或对白时，先更新分镜与提示词再改图。写生产任务文件时，每张图都标明用途（<code>角色:名字</code>、<code>场景:…</code>、<code>道具:…</code>），生产脚本据此拦下多人图和重复角色。</step>
      <step><emphasis>字幕按开工选项写进提示词。</emphasis> 选「不出字幕」时，提示词写明画面里没有字幕。模型仍然生成了字幕时：没有乱码就照用；有乱码的在剪辑时去掉。<emphasis>字幕问题不作为返修理由，也不要为了躲字幕删掉提示词里的台词</emphasis>，台词一删，模型就不出这句声音。剧情需要的画面文字（如票面印章、证据上的字）照常保留。</step>
      <completion_conditions>
        <condition>逐张打开正式参考图核对：每张角色卡里只有一个角色，并且是三视图加面部特写；逐条对照 <code>项目要点.md</code> 的检查项（如画风、穿搭、身材比例）。再复审提示词、图序、时长、画幅和接点。发现角色、道具状态、构图或编号不符时，修正后再提交。</condition>
      </completion_conditions>
    </stage>
    <stage id="generation_and_retrieval" order="5" title="分段生成和取片">
      <step><emphasis>生产全部交给 <reference href="../runninghub-playwright-generate/SKILL.md">RunningHub 批量生成</reference> 的 <code>rh.py</code>。不要手点网页，不要自己开浏览器窗口，不要自己写网页脚本。</emphasis> 脚本复用已登录的 Chrome 档案，完成加载工作流、填写读回、提交、取片和技术校验。</step>
      <step>每段写一份任务文件（提示词文件、按 Picture 顺序带用途的参考图、时长、成片路径），整批写一份批次文件。按声音方案决定是否必须保留模型输出的音轨，需保留时设 <code>require_audio</code> 为 <code>true</code>。工作流按开工选项写 <code>workflow</code>（默认 <code>v2</code>）。V2 短片在批次文件显式填 <code>"megapixels": 0.5</code>。用户指定某段不同的值或要求分档时，将对应值写入任务文件。默认 Plus 档。先运行 <code>rh check</code>，改到通过。</step>
      <step><emphasis>按开工选项的生产节奏提交。</emphasis> 选「先试跑一段」时，用 <code>rh start --only 试片段</code> 加 <code>rh wait</code> 只跑这一段，出片后按单段审核规则审。试片验证三件事：这套时长和分辨率能取回可用视频；角色长相、画风、表演基准和语气对路；“不能发生的事”锁得住。通过后把结论改进其余段的提示词，自审后把其余任务加进<emphasis>同一个</emphasis>批次文件再 <code>rh start</code>，试片会按已完成跳过。选「直接批量」时直接 <code>rh start</code> 全部。没有前后依赖的段并行跑，单段返修不拖住其他段。</step>
      <step>然后循环运行 <code>rh wait</code>：每拿到一段【新成片】，就按单段审核规则审这一段，后台同时继续生成。看到「后台已结束」后，读汇总，按 RunningHub skill 第四节处理剩下的情况。窗口准备失败、需要校准或同一错误出现两次时，运行 rh doctor，按输出定位并修复问题。</step>
      <step>V2 任务终态失败且没有本次预览时，按 <reference href="references/runninghub.md">共用 RunningHub 生产规则</reference> 处理。需要拆长段时，在分镜中找接近中点的自然切镜，保住整句对白和完整动作。</step>
      <completion_conditions>
        <condition><code>rh wait</code> 报告的【新成片】已经通过脚本的技术检查（归属、时长、画幅、音轨、解码），可以直接进入单段内容审核；可见水印在内容审核时顺带看。汇总里没有未处理的失败、回执不明或保留窗口。</condition>
      </completion_conditions>
    </stage>
    <stage id="review_and_delivery" order="6" title="审片、返修、剪辑和交付">
      <step><emphasis>单段审核</emphasis>。把实际带声的生成片交 <reference href="references/omni-review.md">Omni 声画审片</reference>，由 Codex 对照分镜复核，按 <reference href="references/h3-and-review.md">H3 写法与审核</reference> 检查穿帮、声源与角色状态、关键表演效果和切镜。有对白时按 <reference href="references/audio.md">音效、配乐与后期</reference> 核对原话、说话人、语气和声画同步。无对白时核对画面、动作音和约定的环境声或配乐。结论追加到 <code>审片记录.md</code>。通过的段写一行，返修项写时码、问题、改法和通过条件。需要贴声后核实的项目标为待复核。</step>
      <step><emphasis>版本表</emphasis>。<code>审片记录.md</code> 开头维护一张表：每段采用哪个画面版本、哪个声音版本、要不要合成、用户是否验收。用户已验收的版本直接锁定。剪辑只用表里标为采用的版本。</step>
      <step><emphasis>返修</emphasis>按 <code>quality_first</code> 处理。先想能不能剪修，剪后仍须保住定稿的关键表演效果。需要重出时回查实际提交的提示词与参考图，保留原有的关键语气、反应和切镜意图。明确改哪一个镜头，修好后把带声片段交 Omni，并对照分镜复核原问题、关键表演和前后接点。只重跑受影响的片段，沿用用户已验收的版本。平台和下载错误走生产排查。</step>
      <step><emphasis>剪辑成片</emphasis>，按 <reference href="references/editing.md">剪辑成片</reference> 执行：按分镜顺序拼接各段 → 删掉出问题的镜头或几帧 → 去掉乱码字幕 → 按 <reference href="references/audio.md">音效、配乐与后期</reference> 贴入约定的目标音轨 → 按开工选项统一加字幕。纯白闪、淡入淡出这类剪辑转场直接在后期加。然后用 Omni 对贴好目标音轨的粗剪做声画审片，Codex 按 <reference href="references/h3-and-review.md#粗剪自审与返修复核">粗剪自审与返修复核</reference> 顺看完整声画，核对关键台词的表演、切镜、接点、动作音同步和配乐来源，最后核对时长、画幅和编码。</step>
      <step><emphasis>交付</emphasis>。提供正式成片和对应的审片记录路径，注明未解决的片段。</step>
      <delivery_conditions>
        <condition><emphasis>单段和拼片均通过声画与叙事审核后，才按正式成片交付。关键行动、因果、对白归属或约定的重点亮相未通过的版本标为粗剪或待返修。</emphasis> 交付整片、分段提示词和图序。记录剩余偏差和实际秒数，说明需复核的片段。能播放、能拼接和审核通过分别记录状态。随手记录有效做法、踩坑、补救及验证结果。<emphasis>返修的根因是 skill 没写到的规则时（例如选角没考虑性格），在 <code>项目目录/技能修改记录.md</code> 写一条修改建议，等用户同意后再改 skill。</emphasis>要求核实传播效果时，以发布后的真实数据判断。</condition>
      </delivery_conditions>
    </stage>
  </instructions>
  <examples>
    <example id="inner_voice">
      <scenario>剧本：林悦萱落水下沉，标注「林悦萱 vo：……」。生成片约 5.8 秒切到她的水下侧脸，嘴在动。</scenario>
      <expected_action>记为逻辑错误兼声源错位，返修。剧本拆解里这句应标为心声、嘴不可见；提示词改为心声落在她松开的手、背影或空水面上，写明她的嘴不动。修订通过后只重跑这一段。</expected_action>
    </example>
    <example id="director_choice">
      <scenario>分镜设计了“完整水下下沉机位加独立纯白尾镜”。成片没拍全水下过程，但挣扎、下沉、心声和进入闪回都交代清楚了，画面带了没乱码的字幕。</scenario>
      <expected_action>水下机位和白镜是导演选择，字幕不算返修理由，判通过。纯白闪在剪辑时加。</expected_action>
    </example>
    <example id="flashback_leak">
      <scenario>回忆段里角色说了「开五枪」，生成片在回忆里就响了枪。</scenario>
      <expected_action>记为穿帮。提示词写明回忆段白闪进出、只说约定、全程无枪响，回到当下、事件发生后才开枪。参考图只保留角色卡、场景图和道具图。修订通过后只重跑这一段，复核回忆段和前后接点。</expected_action>
    </example>
    <example id="prompt_repair">
      <scenario>剧本写先站着接住对方，再单膝跪下。生成片在接抱前已经跪下。</scenario>
      <expected_action>Codex 找到实际提交的镜头条目，将动作写成站立张臂、接住、再单膝跪下。修订通过后重出，核对这三步和前后接点。</expected_action>
    </example>
  </examples>
</skill>
