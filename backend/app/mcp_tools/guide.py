"""get_guide 工具返回的说明：给 AI 看的操作指南，按主题分节，保持简短。"""

from __future__ import annotations

INSTRUCTIONS = """你正在操作 DubDesk（本地部署的 AI 配音工作台）：文稿 → 分段预处理（断句、语气、语速、停顿、读音）→ 用克隆音色合成 → 自动质检 → 人工试听与导出。
推荐流程：list_projects / get_project 了解现状 → 按 get_guide(topic="preprocess") 的规则分段 → 对全文调用一次 preview_reading → set_segments 一次写回 → 用户在网页上检查，或用 generate 生成 → 用户试听后用 export_package 导出交付包。
第一次处理文稿前先调用 get_guide(topic="preprocess")；情景剧（多角色）再看 get_guide(topic="drama")。不确定某段怎么读时，用 preview_reading 查看系统实际会送给模型朗读的文本。
删除文稿、删除音色、会删除已生成音频的操作，必须先征得用户同意再带确认参数重试；用户拒绝后不要重复发起。"""

GUIDE: dict[str, str] = {
    "overview": """# DubDesk 概览
- 文稿（project）：一篇要配音的文字，含原文 original_text 和若干片段（segment）。
- 项目（group）：文稿的分组，如同一部剧的各集、同一门课的各讲。文稿多时先 list_groups，再 list_projects(group_id=…)；
  新建文稿时用 group_id 归到项目里，整理已有文稿用 move_projects。只有一层，不嵌套。
  处理一个项目前先 get_group 看概览（顺序、进度、下一步、角色、项目读音）；简介和默认设置用 update_group 改。
  只在这个题材里出现或读法不同的词（如医学缩写）用 add_group_pronunciation 加项目读音，不要加进全局词典；
  已有片段要应用时，征得用户同意后调用 apply_group_pronunciations。
  整个项目一起做：generate_group 按项目里的顺序生成各篇没生成和改过的片段，export_group_package 导出项目交付包（每篇一个目录 + 整片音频和字幕）。
- 片段：一次合成的单位。source_text 是你写的原文，text 是系统规范化后实际朗读的文本（数字、公式、单位已转成读法）。
- 音色（voice）：克隆的说话人，含多段参考录音，按风格（讲解、提问、强调……）挑选参考片段。
  新建音色用 create_voice（授权说明 consent_note 须由用户提供），再用 add_voice_reference 加参考录音：
  文件在 DubDesk 服务器上传 server_path；在你这边就用 get_reference_upload_url 拿一次性地址，curl 上传；只有很小的文件才用 audio_base64。
- 修改音色的名称、描述、授权说明、默认语速用 update_voice。
- 删除用 delete_projects / delete_voices：不可恢复，不带 confirm 调用会列出将删掉什么，给用户确认后再带 confirm=true。
- 生成（generate）：GPU 串行合成，带自动质检（音频指标 + ASR 回检 + 多音字等风险提示）。
- 网页地址与 MCP 同一个服务；你写回的分段会立即出现在网页的文稿编辑页，用户可撤销整体替换。""",
    "preprocess": """# 分段预处理规则（set_segments）
硬性规则（服务端会校验，不通过会拒绝并指出差异位置）：
1. 不得增删或改动实质内容。保守模式（conservative）下除标点外逐字保留；自然口语模式（natural）可调整为口语，但公式、数字、字母变量、单位、结论不得改变。
2. 数字、公式、单位、字母保持原写法（写 2x，不要写「二x」）：读法由服务端规则统一转换，保证确定性。
3. 不要遗漏原文任何有效内容，也不要添加原文没有的结论。独占一行的【页码】《标题》等结构标记不朗读，可以省略。
4. 讲稿里单独成行的短标题：紧跟页码标记的页面名称（封面、知识导入、学习目标、结束页）不是口播，直接省略，不要并进句子；
   章节标题（一、认识可控硅）可以省略，也可以作为过渡句保留（去掉编号更自然）。这两类省略不算遗漏。

分段：每段 8–80 字，按语义完整切分，优先在句号、问号、分号处切；一段只表达一个意思。
style：explanation（讲解）/ question（提问）/ emphasis（强调）/ example（举例）/ reasoning（推导）/ summary（总结）。
speed：默认 1.0，一般用 0.85–1.15，强调、总结可略慢；用户要求明显放慢或加快时可到 0.5–2.0，先生成一段让用户试听。
情绪（可选，不填就按 style 挑音色里风格对应的参考录音，讲课一般不用填）：
- emotion：情绪向量，只写用到的几项，如 {"angry": 0.7, "surprised": 0.2}；适合情景剧台词。一段以一两种情绪为主，别把八项都填上。
- emotion_text：一句话描述情绪（「压着火气、咬牙说」），由模型理解；和 emotion 二选一。
- emotion_weight：强度 0–1，不填用默认（向量、文字 0.65）。强度太大容易失真、音色变样，激烈的台词也不建议超过 0.85。
- 拿不准的情绪写进 notes，让用户试听后再调；改单段用 update_segment，reset_emotion=true 恢复默认。
pause_after_ms：逗号级 250–350，句号级 500–700，问句 700，段落结束 900，重点之前 800。
notes：提醒人工校对的事项（读音拿不准、公式有歧义），没有就留空。

读音（pronunciations）：
- 分段前先对全文调用一次 preview_reading（可传全文），不要逐句查：hints 只出现在模型可能读错的位置，带 context 和可直接使用的 locks。
- 只锁 hints 指出的位置：按上下文能确定读音的，就从它给的 locks 里选对应的一条锁定（提示通常只有几处，这几处要锁）；
  确定不了的写进 notes。没有提示的词不要标注，同一个字在全文反复出现（如每个「调」）也不要逐处锁定：
  标注会让被标的字失去汉字上下文、锁定声调（「一」「不」不再变调），反而更不自然。
- 格式 {"word": "重根", "pinyin": "chong2 gen1"}：带声调数字，轻声写 5（的 → de5），音节数与汉字数一致。
- 不要凭印象断言读音。认为提示或系统读法不对时，写进 notes 并给出依据（《现代汉语词典》、教材、行业标准）；
  说不出依据就只写「读音待人工确认」，不要锁定。
- set_segments 里有误的读音标注不会拒绝整批写入，只跳过并在 skipped_pronunciations 里列出；需要时用 update_segment 单独修正，不要重发全部分段。
- 没有提示的位置默认不采用锁定（服务端规则，列在 skipped_pronunciations 里）：试用中「为了」「都有」「转回」「更好」
  这类锁定都让声调变怪。确有依据才带 confirm_unhinted=true 重新提交，会在 unhinted_locks 里列出并标为需要试听。
- 不要锁轻声（拼音带 5，「的、地、得」以外）：服务端一律不采用。模型按上下文自然会读轻，锁定反而读怪
  （「为了」锁成 wei4 le5 读成「胃蕾」，「左边的」锁成 bian5 de5 后声调怪异）。
- 生僻词（模型不认识，锁拼音也读崩，如「谵妄」）：不要改原文，用这一段的 readings 换成常用的同音字
  [{"word": "谵妄", "reading": "沾旺"}]，字幕和导出的 text 仍是「谵妄」，合成和 ASR 回检按「沾旺」。
  可以先用 preview_reading(readings=…) 看效果；全文反复出现的词改用 dictionary_add(kind=reading)。
- set_segments 的返回已包含写入后的每段朗读文本、读音标注和提示（segments），不需要再 get_project 核对。""",
    "drama": """# 情景剧（kind=drama）
- 新建时 create_project(kind="drama")，已有文稿用 update_project(kind="drama")。原文里「张三：台词」「李四（小声）：台词」会自动识别成角色。
- 角色（role）：每个角色一个音色。文稿在项目里时，角色建在项目上，同一部剧各集共用，配一次音色就行。list_roles 查看，set_role 新建 / 改音色 / 改名。
- 旁白（没有说话人的叙述）用文稿自己的 voice_id，片段不填 role。
- set_segments：每段写 role（角色名），text 只写台词，不要带「张三：」；说话人标记、单独一行的（舞台说明）不用念，省略不算遗漏。
  同一句台词里的（小声）这类说明：不念，改成这一段的 emotion_text（「压低声音说」）。一段只属于一个角色，换人就分段。
- 新出现的角色会自动新建，但没有音色：返回里 next 会列出来。音色要问用户选（list_voices），不要自己指定；然后用 set_role 设置。
- 所有用到的角色都有音色后才能 generate；导出时 manifest 每段带 speaker（角色名，旁白为 null）。
- 台词的情绪用 emotion / emotion_text（见 preprocess 主题）；对白之间的停顿一般 300–600，抢话可以更短。""",
    "pronunciation": """# 读音
- 多音字默认由 TTS 模型按上下文判断，常见词基本正确。
- 片段级标注（set_segments / update_segment 的 pronunciations）：只影响这一段。
- 发音词典（dictionary_add）：对所有文稿生效，只收反复出现、模型又容易读错的词（专业术语、人名地名、行业读法），并在 note 里写明出处。
- 读法替换（kind=reading）：整词换一种写法朗读，如 HOLD → hold、DAC0832 的特殊读法，
  也用于模型不认识的生僻词换成同音常用字（谵妄 → 沾旺）。只在一段里出现的用片段的 readings（set_segments / update_segment），
  不进全局词典。原文（字幕、导出的 text）不变。
- 字母缩写反复多读、漏读（自动重试几次都不通过，如「DIAC 的」C 读两遍）：加读法替换，字母用连字符连接（DIAC → D-I-A-C），
  语速接近逐个念字母；用顿号（D、I、A、C）也能读对，但每个字母后会停顿，偏慢。只给出过问题的词加，
  能读对的缩写不要加：连字符会让个别组合连读（PNPN 读成近似「偏偏」）。改措辞（加「这个器件」）不解决问题。
- preview_reading 可查看规范化结果、会被标注的词和风险提示（多音字、字母串）。
- 多音字提示只出现在「按上下文应读较少见读音」的位置，并给出建议读音和 locks（可直接作为这一段的 pronunciations）。
  提示来自轻量模型，可能不准：确定读音后再锁定。""",
    "review": """# 质检与试听
get_project 返回每段的 qc_state：pass 通过 / retried 重试后通过 / review 待确认 / confirmed 已人工确认 / unchecked 未回检（未启用 ASR）。
review 的片段带 asr（识别出的文字、差异），可据此判断是漏字、多字还是读错，再用 update_segment 改写原文或标注读音后重新 generate。
asr.status 为 minor 是单字差异：同音字已被过滤，剩下的多字、漏字、非同音替换（门外 → 门卫）都是真错，会自动重试，
重试后仍在就是 review，不要当作通过。差异里 ignored=true 的是多出的「啊、嗯」等填充音，不计入。
自动重试是分级的：先换随机种子，差异在字母缩写附近再换写法（加空格、连字符、停顿），都不行才变成 review。
review 的片段可能带 advice（按差异给出的改法建议），优先照它处理：
生僻词读错（谵 → 奇）用 readings 换同音字，不要改原文；中文紧接字母缩写时吞字（「送进ICU」），可改写成「送进了ICU」。
字母串的差异先让用户试听确认：ASR 对逐个念的字母不准（会把 D 听成「地」），差异不一定是真错。
ASR 查不出声调错误，hints 里的多音字提示需要人工试听确认。
说话人相似度偏低（「试听：和参考录音的说话人相似度偏低」）表示音色可能跑偏，让用户试听，不行就重新 generate。
片段带 audio_stale 表示改过还没重新生成，先 generate 再导出。

# 导出（export_package）
全部片段生成后可导出交付包：整篇音频 audio.wav + 按页时间轴 manifest.json + 字幕 subtitles.srt + 分段音频（格式见 DubDesk 仓库 docs/export-format.md）。
manifest 每段的 words 是每个字在整篇里的起止秒数（来自 ASR，可做逐字字幕），qc_detail 带 ASR 识别结果、差异（位置相对 spoken_text）、提示和读音标注，下游可据此自动拦截可疑的句子。
返回 download_url（一次性链接，24 小时内直接 GET，不需要令牌，如 curl -o 标题_交付包.zip 地址；也可以发给用户在浏览器里打开）和服务端路径 server_path（与 DubDesk 同一台电脑时可直接读）。
返回里有 needs_listening 时，说明还有片段没人工试听，交给用户前要提醒；有改过没重新生成的片段时会拒绝导出，用户同意用旧音频才传 allow_stale=true。""",
}

TOPICS = tuple(GUIDE)
