"""get_guide 工具返回的说明：给 AI 看的操作指南，按主题分节，保持简短。"""

from __future__ import annotations

INSTRUCTIONS = """你正在操作 DubDesk（本地部署的 AI 配音工作台）：文稿 → 分段预处理（断句、语气、语速、停顿、读音）→ 用克隆音色合成 → 自动质检 → 人工试听与导出。
推荐流程：list_projects / get_project 了解现状 → 按 get_guide(topic="preprocess") 的规则分段 → set_segments 写回 → 用户在网页上检查，或用 generate 生成。
第一次处理文稿前先调用 get_guide(topic="preprocess")。不确定某段怎么读时，用 preview_reading 查看系统实际会送给模型朗读的文本。
会删除已生成音频的操作，必须先征得用户同意再带确认参数重试；用户拒绝后不要重复发起。"""

GUIDE: dict[str, str] = {
    "overview": """# DubDesk 概览
- 文稿（project）：一篇要配音的文字，含原文 original_text 和若干片段（segment）。
- 片段：一次合成的单位。source_text 是你写的原文，text 是系统规范化后实际朗读的文本（数字、公式、单位已转成读法）。
- 音色（voice）：克隆的说话人，含多段参考录音，按风格（讲解、提问、强调……）挑选参考片段。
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
speed：0.85–1.15，默认 1.0；强调、总结可略慢。
pause_after_ms：逗号级 250–350，句号级 500–700，问句 700，段落结束 900，重点之前 800。
notes：提醒人工校对的事项（读音拿不准、公式有歧义），没有就留空。
pronunciations：只给真正拿不准、模型可能读错的多音字，格式 {"word": "重根", "pinyin": "chong2 gen1"}（带声调数字，音节数与汉字数一致）。
不要给常用词标注：标注会让被标的字失去汉字上下文、锁定声调（「一」「不」不再变调），反而更不自然。""",
    "pronunciation": """# 读音
- 多音字默认由 TTS 模型按上下文判断，常见词基本正确。
- 片段级标注（set_segments / update_segment 的 pronunciations）：只影响这一段。
- 发音词典（dictionary_add）：对所有文稿生效，只收反复出现、模型又容易读错的词（专业术语、人名地名、行业读法），并在 note 里写明出处。
- 读法替换（kind=reading）：整词换一种写法朗读，如 HOLD → hold、DAC0832 的特殊读法。
- preview_reading 可查看规范化结果、会被标注的词和风险提示（多音字、字母串）。
- 多音字提示只出现在「按上下文应读较少见读音」的位置，并给出建议读音和 locks（可直接作为这一段的 pronunciations）。
  提示来自轻量模型，可能不准：确定读音后再锁定。""",
    "review": """# 质检与试听
get_project 返回每段的 qc_state：pass 通过 / retried 重试后通过 / review 待确认 / confirmed 已人工确认 / unchecked 未回检（未启用 ASR）。
review 的片段带 asr（识别出的文字、差异），可据此判断是漏字、多字还是读错，再用 update_segment 改写原文或标注读音后重新 generate。
ASR 查不出声调错误，hints 里的多音字提示需要人工试听确认。""",
}

TOPICS = tuple(GUIDE)
