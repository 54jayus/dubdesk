// 「原理与架构」页的说明内容。
// 文字风格与其他页面一致：直接说做了什么、为什么，不用口号和形容词。
// 能对照代码核实的部分（代码路径、路由、数据表、依赖版本、重试默认值）由 tests/architectureData.test.ts 检查。

type RouteTarget = { name: string; query?: Record<string, string>; label: string }

export interface PrincipleItem {
  id: string
  title: string
  desc: string
}

export interface WorkflowStep {
  id: string
  num: string
  short: string
  /** 图中节点标题下的一行小字 */
  tag: string
  title: string
  input: string
  output: string
  highlights: string[]
  codePath: string
  routeTo?: RouteTarget
}

export interface EntryComparison {
  id: 'web' | 'mcp'
  title: string
  auth: string
  transport: string
  steps: string[]
  guardrail: string
  routeTo: RouteTarget
}

export interface PipelineStageResult {
  id: string
  step: string
  name: string
  after: string
  note: string
  tokens?: { text: string; kind: 'plain' | 'strip' | 'dict' | 'rule' | 'pinyin' | 'meta' }[]
}

export interface TextDemoScenario {
  subject: 'electrical' | 'math'
  subjectLabel: string
  raw: string
  subjectDiffHint: string
  stages: Record<'conservative' | 'natural', PipelineStageResult[]>
  jsonPreview: Record<'conservative' | 'natural', string>
}

export interface ArchNodeSpec {
  id: string
  layer: 'client' | 'server' | 'worker' | 'store'
  layerLabel: string
  title: string
  subtitle: string
  summary: string
  details: string[]
  codePath: string
  routeTo?: RouteTarget
}

export interface DegradationRule {
  capability: string
  fallback: string
  effect: string
}

export interface QcLayerSpec {
  level: string
  title: string
  cost: string
  checks: string[]
  catches: string
  action: string
  codePath: string
}

export interface TechGroup {
  id: string
  title: string
  items: { name: string; version?: string; role: string }[]
  rationale: string
}

export interface DbTableSpec {
  name: string
  role: string
  keyFields: string
}

export interface ExportTreeItem {
  path: string
  desc: string
  indent: number
  isDir?: boolean
}

/** 自动重试设置（取自 GeneralSettings；未读到时按后端默认值显示） */
export interface RetrySettings {
  qc_auto_retry: boolean
  qc_max_retries: number
}

export const DEFAULT_RETRY: RetrySettings = { qc_auto_retry: true, qc_max_retries: 3 }

/** 图中重试闭环的说明文字，跟随实际设置：次数可调、也可关闭 */
export function retryLabel(r: RetrySettings | null | undefined, compact = false): string {
  const cfg = r ?? DEFAULT_RETRY
  if (!cfg.qc_auto_retry) return compact ? '自动重试已关闭' : '自动重试已关闭，没通过的片段直接交给人工试听'
  const n = `最多 ${cfg.qc_max_retries} 次${r ? '' : '（默认）'}`
  return compact ? `没通过就换种子重新合成，${n}` : `没通过：换种子重新合成，${n}，留最好的一版`
}

export const PRINCIPLES: PrincipleItem[] = [
  {
    id: 'local-tts',
    title: '声音只在本机合成',
    desc: 'TTS 和 ASR 都在本机的独立子进程里运行，录音和音频不上传。模型空闲一段时间后自动卸载，显存还给系统。',
  },
  {
    id: 'deterministic',
    title: '能查表的不靠猜',
    desc: '读法先看发音词典，再看学科规则表和 wetext。同样的输入总得到同样的读法，也能写测试固定下来。',
  },
  {
    id: 'fidelity',
    title: 'AI 改写要过程序检查',
    desc: '云端 LLM 或外部 AI 写回的分段，要通过 JSON Schema 和数字、符号的比对，原文里的数值少一个都不行。',
  },
  {
    id: 'model-agnostic',
    title: '换引擎不用改界面',
    desc: '各引擎通过同一个 TTSEngine 接口接入，并声明自己支持什么。不支持语速、停顿或情绪时，由服务端用后处理补上。',
  },
]

export const WORKFLOW_STEPS: WorkflowStep[] = [
  {
    id: 'ingest',
    num: '1',
    short: '分页',
    tag: '按课件页切分',
    title: '粘贴文稿，按页切分',
    input: '讲稿原文，可以带【第 N 页】标记和公式符号',
    output: '文稿和按页切好的 sections',
    highlights: [
      '单独一行的【第 N 页】不会被读出来，但会留作时间轴和逐页校对的位置',
      '可以选内容领域（通用、数学、电学），同一个符号在不同领域读法不同',
      '保守模式逐字保留原文；自然口语模式只调整说法，数字和公式不动',
    ],
    codePath: 'backend/app/services/text/sections.py',
    routeTo: { name: 'projects', label: '打开文稿' },
  },
  {
    id: 'preprocess',
    num: '2',
    short: '预处理',
    tag: '词典 · 规则',
    title: '把书面写法转成读法，并断句',
    input: '文稿、发音词典、学科规则表',
    output: '片段列表：原文、读法、语气、停顿、拼音标注',
    highlights: [
      '词典里的读法替换最先生效，DIAC 这类缩写不会被后面的规则拆开',
      '日期、金额交给 wetext；公式、单位、上下标查学科规则表（units.tsv、symbols.tsv）',
      'LLM 是可选的。关掉后只用规则断句；开着时，它的输出也要过忠实度检查',
    ],
    codePath: 'backend/app/services/text/pipeline.py',
    routeTo: { name: 'settings', query: { tab: 'llm' }, label: '云端 LLM 设置' },
  },
  {
    id: 'proofread',
    num: '3',
    short: '校对',
    tag: '锁定多音字',
    title: '逐页校对，锁定多音字',
    input: '预处理后的片段和多音字提示',
    output: '定稿片段，以及片段或词典里锁定的读音',
    highlights: [
      '只有多音字可能读成少见读音时才标出来，点一下就能锁定这个片段的读音',
      '整体替换片段前会存快照，在编辑页可以撤销',
      '改了文字、读音、语速或音色的片段，会自动标成「待重新生成」',
    ],
    codePath: 'frontend/src/pages/ProjectEditor.vue',
    routeTo: { name: 'dictionary', label: '发音词典' },
  },
  {
    id: 'synthesize',
    num: '4',
    short: '合成',
    tag: '缓存 · 多版本',
    title: '在本机显卡上逐段合成',
    input: '待生成的片段，加上同风格的参考录音（8–15 秒）',
    output: '原始音频、处理后音频（-16 LUFS）和版本记录',
    highlights: [
      '引擎、参考录音、文本、语速、情绪、拼音都相同时，直接复用上次的结果',
      '每次合成都留一个版本，可以对比试听，也可以回到上一版',
      '显卡任务由一个线程依次执行；服务重启后，没做完的任务会重新排队',
    ],
    codePath: 'backend/app/services/generation/service.py',
    routeTo: { name: 'voices', label: '音色' },
  },
  {
    id: 'qc',
    num: '5',
    short: '质检',
    tag: '回检 · 提示',
    title: '三层自动质检',
    input: '合成后的音频和应读文本',
    output: '结论（通过、重试后通过、待确认）和差异位置',
    highlights: [
      '第一层看语速、静音比例和削波；第二层用 FunASR 转写，转成不带声调的拼音后逐字比对',
      '没通过的片段换一个种子（每次加 1）重新合成，默认最多 3 次，可在设置里调整或关闭；每次的结果都保留，自动选最好的一版',
      '第三层提示 ASR 分辨不出的声调和多音字，以及连续字母密集的地方',
    ],
    codePath: 'backend/app/services/qc/check.py',
    routeTo: { name: 'settings', query: { tab: 'qc' }, label: '质检设置' },
  },
  {
    id: 'export',
    num: '6',
    short: '交付',
    tag: 'WAV · 时间轴',
    title: '试听可疑片段，导出交付包',
    input: '定稿的音频版本和按页时间轴',
    output: 'WAV、MP3、分段 ZIP，或 dubdesk.export v1 交付包',
    highlights: [
      '「只看需要试听的」只列出质检有疑问或还没听过的片段；也可以从某一页开始连续播放',
      '每段统一到 -16 LUFS、峰值 -1 dBFS，片段之间按 pause_after_ms 插入停顿',
      '交付包里有 audio.wav、manifest.json（按页时间轴）、subtitles.srt 和分段音频',
    ],
    codePath: 'backend/app/services/export.py',
    routeTo: { name: 'projects', label: '打开文稿' },
  },
]

export const ENTRY_MODES: EntryComparison[] = [
  {
    id: 'web',
    title: '在浏览器里用',
    auth: '访问口令，登录后用 HttpOnly Cookie 保持会话',
    transport: 'HTTP · /api/v1',
    steps: [
      '局域网里任何一台电脑用浏览器打开服务地址，不用装客户端',
      '在编辑页粘贴文稿、预处理、逐页校对和试听',
      '提交单段或整篇生成，页面上能看到进度和各个版本',
      '下载 WAV、MP3 或交付包',
    ],
    guardrail: '网页和接口由同一个服务提供，不需要开放跨域；LLM 密钥只存在服务端',
    routeTo: { name: 'projects', label: '打开文稿' },
  },
  {
    id: 'mcp',
    title: '让 AI 助手来操作（MCP）',
    auth: '单独的 MCP 令牌（Bearer），拒绝浏览器发起的跨站请求',
    transport: 'Streamable HTTP · /mcp',
    steps: [
      'Claude Code、Codex、opencode 等客户端用它们自己的模型，DubDesk 不需要另配 LLM',
      'AI 先读取分段和读音规则，再标注断句、语气和停顿',
      '写回的分段经过忠实度检查，网页编辑页会自动刷新，也能撤销',
      '调用 export_package 拿到一个 24 小时内有效的下载地址',
    ],
    guardrail: '保守模式下不允许改字；会删掉已生成音频的写入，必须先得到用户同意',
    routeTo: { name: 'settings', query: { tab: 'ai' }, label: 'AI 接入设置' },
  },
]

export const TEXT_DEMO_SCENARIOS: Record<'electrical' | 'math', TextDemoScenario> = {
  electrical: {
    subject: 'electrical',
    subjectLabel: '电学',
    raw: '【第 3 页】当 IBQ=20μA 时，R1∥R2 存在重根，DIAC 导通。',
    subjectDiffHint: '电学里 ∥ 读「并」，μA 读「微安」，Ω 读「欧」。DIAC 在词典里，所以先被替换。',
    stages: {
      conservative: [
        {
          id: 'strip',
          step: '1',
          name: '去掉页码标记',
          after: '当 IBQ=20μA 时，R1∥R2 存在重根，DIAC 导通。',
          note: '【第 3 页】从正文里拿出来，记到按页时间轴上，不送去合成。',
          tokens: [
            { text: '【第 3 页】→ 时间轴', kind: 'strip' },
            { text: '当 IBQ=20μA 时，R1∥R2 存在重根，DIAC 导通。', kind: 'plain' },
          ],
        },
        {
          id: 'dict',
          step: '2',
          name: '发音词典',
          after: '当 IBQ=20μA 时，R1∥R2 存在重根，D-I-A-C 导通。',
          note: '词典最先生效，按完整的英文词匹配；替换后的内容后面的规则不会再改。',
          tokens: [
            { text: '当 IBQ=20μA 时，R1∥R2 存在重根，', kind: 'plain' },
            { text: 'D-I-A-C', kind: 'dict' },
            { text: ' 导通。', kind: 'plain' },
          ],
        },
        {
          id: 'norm',
          step: '3',
          name: '学科规则和 wetext',
          after: '当 I B Q等于二十微安 时，R一并R二 存在重根，D-I-A-C 导通。',
          note: '按电学规则：20μA 读「二十微安」，∥ 读「并」；字母变量逐个字母读。',
          tokens: [
            { text: '当 ', kind: 'plain' },
            { text: 'I B Q等于二十微安', kind: 'rule' },
            { text: ' 时，', kind: 'plain' },
            { text: 'R一并R二', kind: 'rule' },
            { text: ' 存在重根，', kind: 'plain' },
            { text: 'D-I-A-C', kind: 'dict' },
            { text: ' 导通。', kind: 'plain' },
          ],
        },
        {
          id: 'pinyin',
          step: '4',
          name: '标注多音字',
          after: '当 I B Q等于二十微安 时，R一并R二 存在 重[chong2]根，D-I-A-C 导通。',
          note: '按词匹配，不按单字；只给容易读错的多音字加拼音，前后文保持不变。',
          tokens: [
            { text: '当 I B Q等于二十微安 时，R一并R二 存在 ', kind: 'plain' },
            { text: '重根 (chong2 gen1)', kind: 'pinyin' },
            { text: '，D-I-A-C 导通。', kind: 'plain' },
          ],
        },
        {
          id: 'segment',
          step: '5',
          name: '断句，定语气和停顿',
          after: '原文不变，只标注 style="explanation"、pause_after_ms=500。',
          note: '不开 LLM 时按规则断句；开了 LLM 时，由它补充语气和停顿。',
          tokens: [
            { text: 'style: explanation', kind: 'meta' },
            { text: 'speed: 1.0', kind: 'meta' },
            { text: 'pause: 500ms', kind: 'meta' },
          ],
        },
        {
          id: 'fidelity',
          step: '6',
          name: '忠实度检查',
          after: '通过：去掉标点后与原文完全一致；IBQ、20、μA、R1、∥、R2、DIAC 都在。',
          note: '格式不对或文字对不上时，告诉模型差在哪里再试，最多 2 次；还不行就改用规则断句的结果。',
        },
      ],
      natural: [
        {
          id: 'strip',
          step: '1',
          name: '去掉页码标记',
          after: '当 IBQ=20μA 时，R1∥R2 存在重根，DIAC 导通。',
          note: '【第 3 页】记到按页时间轴上。后面改成口语，这一句也还属于这一页。',
          tokens: [
            { text: '【第 3 页】→ 时间轴', kind: 'strip' },
            { text: '当 IBQ=20μA 时，R1∥R2 存在重根，DIAC 导通。', kind: 'plain' },
          ],
        },
        {
          id: 'dict',
          step: '2',
          name: '发音词典',
          after: '当 IBQ=20μA 时，R1∥R2 存在重根，D-I-A-C 导通。',
          note: '词典总是先于模型改写，所以缩写的读法不会被改成口语。',
          tokens: [
            { text: '当 IBQ=20μA 时，R1∥R2 存在重根，', kind: 'plain' },
            { text: 'D-I-A-C', kind: 'dict' },
            { text: ' 导通。', kind: 'plain' },
          ],
        },
        {
          id: 'norm',
          step: '3',
          name: '学科规则和 wetext',
          after: '当 I B Q等于二十微安 时，R一并R二 存在重根，D-I-A-C 导通。',
          note: '公式、数值和单位在改口语之前就已经转成了固定的读法。',
          tokens: [
            { text: '当 ', kind: 'plain' },
            { text: 'I B Q等于二十微安', kind: 'rule' },
            { text: ' 时，', kind: 'plain' },
            { text: 'R一并R二', kind: 'rule' },
            { text: ' 存在重根，', kind: 'plain' },
            { text: 'D-I-A-C', kind: 'dict' },
            { text: ' 导通。', kind: 'plain' },
          ],
        },
        {
          id: 'pinyin',
          step: '4',
          name: '标注多音字',
          after: '重根 → chong2 gen1，存在片段的 pronunciations 字段里。',
          note: '读音单独存成字段，句子怎么改，这个读音都还在。',
          tokens: [{ text: '重根 (chong2 gen1)', kind: 'pinyin' }],
        },
        {
          id: 'segment',
          step: '5',
          name: '改成口语并断句',
          after: '当 I B Q等于二十微安的时候，R一并R二这里会出现重根，紧接着 D-I-A-C 就会导通。',
          note: '书面的连接词可以换成讲课的说法，长句拆短一些，方便换气。',
          tokens: [
            { text: 'style: reasoning', kind: 'meta' },
            { text: 'pause: 600ms', kind: 'meta' },
          ],
        },
        {
          id: 'fidelity',
          step: '6',
          name: '忠实度检查',
          after: '通过：IBQ、20μA、R1∥R2、重根、DIAC 都保留，原文覆盖率够。',
          note: '口语模式允许连接词不同，但数字、变量和符号一个都不能少；覆盖率不够会标出来提醒。',
        },
      ],
    },
    jsonPreview: {
      conservative: `{
  "section": "第 3 页",
  "text": "当 IBQ=20μA 时，R1∥R2 存在重根，DIAC 导通。",
  "spoken_text": "当 I B Q等于二十微安 时，R一并R二 存在重根，D-I-A-C 导通。",
  "style": "explanation",
  "speed": 1.0,
  "pause_after_ms": 500,
  "pronunciations": [{ "word": "重根", "pinyin": "chong2 gen1" }]
}`,
      natural: `{
  "section": "第 3 页",
  "text": "当 IBQ=20μA 的时候，R1∥R2 这里会出现重根，紧接着 DIAC 就会导通。",
  "spoken_text": "当 I B Q等于二十微安的时候，R一并R二这里会出现重根，紧接着 D-I-A-C 就会导通。",
  "style": "reasoning",
  "speed": 1.0,
  "pause_after_ms": 600,
  "pronunciations": [{ "word": "重根", "pinyin": "chong2 gen1" }]
}`,
    },
  },
  math: {
    subject: 'math',
    subjectLabel: '数学',
    raw: '【第 5 页】若 l1∥l2 且角 Ω=30°，方程有重根（见 2026-03-15 例题）。',
    subjectDiffHint: '数学里 ∥ 读「平行于」，Ω 读「奥米伽」而不是「欧」。日期交给 wetext。',
    stages: {
      conservative: [
        {
          id: 'strip',
          step: '1',
          name: '去掉页码标记',
          after: '若 l1∥l2 且角 Ω=30°，方程有重根（见 2026-03-15 例题）。',
          note: '【第 5 页】记成这一页的起点；不可见的空白和全角半角也在这一步统一。',
          tokens: [
            { text: '【第 5 页】→ 时间轴', kind: 'strip' },
            { text: '若 l1∥l2 且角 Ω=30°，方程有重根（见 2026-03-15 例题）。', kind: 'plain' },
          ],
        },
        {
          id: 'dict',
          step: '2',
          name: '发音词典',
          after: '若 l1∥l2 且角 Ω=30°，方程有重根（见 2026-03-15 例题）。',
          note: '这句没有词典里的词，原样交给下一步。',
        },
        {
          id: 'norm',
          step: '3',
          name: '学科规则和 wetext',
          after: '若 l一平行于l二 且角 奥米伽等于三十度，方程有重根（见 二零二六年三月十五日 例题）。',
          note: '数学规则处理 ∥、Ω 和 30°；日期单独切出来交给 wetext。',
          tokens: [
            { text: '若 ', kind: 'plain' },
            { text: 'l一平行于l二', kind: 'rule' },
            { text: ' 且角 ', kind: 'plain' },
            { text: '奥米伽等于三十度', kind: 'rule' },
            { text: '，方程有重根（见 ', kind: 'plain' },
            { text: '二零二六年三月十五日', kind: 'rule' },
            { text: ' 例题）。', kind: 'plain' },
          ],
        },
        {
          id: 'pinyin',
          step: '4',
          name: '标注多音字',
          after: '方程有 重[chong2]根，避免读成 zhong4。',
          note: '只锁定登记过的易错词；其他多音字交给 TTS 自己判断，再由第三层质检提示。',
          tokens: [{ text: '重根 (chong2 gen1)', kind: 'pinyin' }],
        },
        {
          id: 'segment',
          step: '5',
          name: '断句，定语气和停顿',
          after: '按标点断句，原文一字不改，标注 style="reasoning"。',
          note: '保守模式只调断句、停顿和读音，适合推导过程这类不能改字的讲稿。',
          tokens: [
            { text: 'style: reasoning', kind: 'meta' },
            { text: 'speed: 1.0', kind: 'meta' },
            { text: 'pause: 500ms', kind: 'meta' },
          ],
        },
        {
          id: 'fidelity',
          step: '6',
          name: '忠实度检查',
          after: '通过：l1、∥、l2、Ω、30°、2026-03-15 都保留。',
          note: '数字或公式被改动时，会被拦下并标出差异。',
        },
      ],
      natural: [
        {
          id: 'strip',
          step: '1',
          name: '去掉页码标记',
          after: '若 l1∥l2 且角 Ω=30°，方程有重根（见 2026-03-15 例题）。',
          note: '保留【第 5 页】的位置；括号里的补充说明留到断句时处理停顿。',
          tokens: [
            { text: '【第 5 页】→ 时间轴', kind: 'strip' },
            { text: '若 l1∥l2 且角 Ω=30°，方程有重根（见 2026-03-15 例题）。', kind: 'plain' },
          ],
        },
        {
          id: 'dict',
          step: '2',
          name: '发音词典',
          after: '若 l1∥l2 且角 Ω=30°，方程有重根（见 2026-03-15 例题）。',
          note: '没有命中词典，原样交给下一步。',
        },
        {
          id: 'norm',
          step: '3',
          name: '学科规则和 wetext',
          after: '若 l一平行于l二 且角 奥米伽等于三十度，方程有重根（见 二零二六年三月十五日 例题）。',
          note: '符号和日期都由规则转好，不让模型去猜。',
          tokens: [
            { text: 'l一平行于l二', kind: 'rule' },
            { text: '奥米伽等于三十度', kind: 'rule' },
            { text: '二零二六年三月十五日', kind: 'rule' },
          ],
        },
        {
          id: 'pinyin',
          step: '4',
          name: '标注多音字',
          after: '重根 → chong2 gen1。',
          note: '拼音跟着片段一起传给合成。',
          tokens: [{ text: '重根 (chong2 gen1)', kind: 'pinyin' }],
        },
        {
          id: 'segment',
          step: '5',
          name: '改成口语并断句',
          after: '如果 l一平行于l二，而且角奥米伽等于三十度，那这个方程就会有重根，具体可以看二零二六年三月十五日的例题。',
          note: '「若…且…」改成课堂上的说法，几何条件和日期一个不少。',
          tokens: [
            { text: 'style: explanation', kind: 'meta' },
            { text: 'pause: 550ms', kind: 'meta' },
          ],
        },
        {
          id: 'fidelity',
          step: '6',
          name: '忠实度检查',
          after: '通过：l1、∥、l2、Ω、30°、重根、2026-03-15 都没有被改，覆盖率正常。',
          note: '口语化只改说法，不改条件、数字和日期。',
        },
      ],
    },
    jsonPreview: {
      conservative: `{
  "section": "第 5 页",
  "text": "若 l1∥l2 且角 Ω=30°，方程有重根（见 2026-03-15 例题）。",
  "spoken_text": "若 l一平行于l二 且角 奥米伽等于三十度，方程有重根（见 二零二六年三月十五日 例题）。",
  "style": "reasoning",
  "speed": 1.0,
  "pause_after_ms": 500,
  "pronunciations": [{ "word": "重根", "pinyin": "chong2 gen1" }]
}`,
      natural: `{
  "section": "第 5 页",
  "text": "如果 l1∥l2，而且角 Ω=30°，那这个方程就会有重根，具体可以看 2026-03-15 的例题。",
  "spoken_text": "如果 l一平行于l二，而且角奥米伽等于三十度，那这个方程就会有重根，具体可以看二零二六年三月十五日的例题。",
  "style": "explanation",
  "speed": 1.0,
  "pause_after_ms": 550,
  "pronunciations": [{ "word": "重根", "pinyin": "chong2 gen1" }]
}`,
    },
  },
}

export const ARCH_NODES: Record<string, ArchNodeSpec> = {
  web: {
    id: 'web',
    layer: 'client',
    layerLabel: '使用方',
    title: '网页工作台',
    subtitle: 'Vue 3 · 同源 Cookie',
    summary: '在浏览器里编辑文稿、逐页试听、管理音色和词典、查看生成进度、导出交付包。',
    details: [
      '构建好的网页由 FastAPI 和接口一起提供，不需要配置跨域',
      '用 Hash 路由，服务端不需要为前端路由做回退配置',
      '接口类型由 openapi-typescript 从 shared/openapi.json 生成',
    ],
    codePath: 'frontend/src/',
    routeTo: { name: 'projects', label: '打开文稿' },
  },
  mcp: {
    id: 'mcp',
    layer: 'client',
    layerLabel: '使用方',
    title: 'AI 助手（MCP）',
    subtitle: 'Streamable HTTP · /mcp',
    summary: 'Claude Code、Codex、opencode、Cherry Studio 等客户端可以直接读写文稿、导出交付包。',
    details: [
      '用单独的 Bearer 令牌鉴权，可以随时重新生成；拒绝浏览器发起的跨站请求',
      '用客户端自己的模型，DubDesk 这边不需要配置云端 LLM',
      '写回的分段要过忠实度检查；会删掉音频的操作需要用户确认',
    ],
    codePath: 'backend/app/mcp_tools/server.py',
    routeTo: { name: 'settings', query: { tab: 'ai' }, label: 'AI 接入设置' },
  },
  api: {
    id: 'api',
    layer: 'server',
    layerLabel: '服务',
    title: '接口和网页托管',
    subtitle: 'FastAPI · /api/v1',
    summary: '一个服务提供全部接口、登录校验、OpenAPI 描述和构建好的网页。',
    details: [
      '接口按 health、auth、voices、projects、segments、jobs、dictionary、audio、settings、system 划分',
      'index.html 不缓存；带哈希的 assets/ 长期缓存',
      '支持 Cookie 和 Bearer 两种登录方式',
    ],
    codePath: 'backend/app/main.py',
    routeTo: { name: 'system', label: '系统状态' },
  },
  textPipe: {
    id: 'textPipe',
    layer: 'server',
    layerLabel: '服务',
    title: '文本处理',
    subtitle: '词典 · 规则 · 断句 · 检查',
    summary: '在接口线程里做读法转换、词典匹配和可选的 LLM 预处理，不占用显卡队列。',
    details: [
      '顺序：去页码 → 词典替换 → 学科规则和 wetext → 多音字标注 → 断句 → 忠实度检查',
      '发给云端 LLM 之前，可以先把姓名、电话、学号等替换掉',
      '长文稿按段落分块发送，块的边界不会切在句子中间',
    ],
    codePath: 'backend/app/services/text/',
    routeTo: { name: 'dictionary', label: '发音词典' },
  },
  queue: {
    id: 'queue',
    layer: 'server',
    layerLabel: '服务',
    title: '生成队列',
    subtitle: '单线程 · 缓存 · 重启续做',
    summary: '一个工作线程依次合成所有片段，避免抢显存。不同片段可以同时排队，也可以取消。',
    details: [
      '缓存键由引擎、版本、参考录音、文本、语速、情绪和拼音算出',
      '按引擎声明的能力补上它不支持的功能：变速、插入静音、按风格选参考录音',
      '服务重启时，运行中的任务会改回排队状态，继续做完',
    ],
    codePath: 'backend/app/workers/generation.py',
    routeTo: { name: 'system', label: '队列状态' },
  },
  audioProc: {
    id: 'audioProc',
    layer: 'server',
    layerLabel: '服务',
    title: '音频处理和质检',
    subtitle: 'FFmpeg · -16 LUFS',
    summary: '裁掉首尾静音、统一响度、必要时变速，然后跑三层质检，没通过的自动重试。',
    details: [
      '每段统一到 -16 LUFS，峰值不超过 -1 dBFS；原始音频和处理后的音频都保存',
      '整篇拼接时按 pause_after_ms 插入停顿，同时生成 SRT 字幕和按页时间轴',
      '质检没通过就换种子重新合成，每次的结果都保留，自动选最好的一版',
    ],
    codePath: 'backend/app/services/audio/',
    routeTo: { name: 'settings', query: { tab: 'qc' }, label: '质检设置' },
  },
  tts: {
    id: 'tts',
    layer: 'worker',
    layerLabel: '模型',
    title: 'TTS 子进程',
    subtitle: 'IndexTTS-2.5 / 模拟引擎',
    summary: '本地声音克隆模型在单独的子进程里运行，PyTorch 和 CUDA 的依赖不进主服务。',
    details: [
      'IndexTTS-2.5 实测 RTF 约 0.71，显存约 6 GB，可以用不同风格的参考录音',
      '空闲超时后结束子进程，显存全部释放',
      '模拟引擎只发提示音，没有显卡也能把整个流程跑通、跑测试',
    ],
    codePath: 'backend/app/engines/',
    routeTo: { name: 'voices', label: '音色' },
  },
  asr: {
    id: 'asr',
    layer: 'worker',
    layerLabel: '模型',
    title: 'ASR 子进程',
    subtitle: 'FunASR Paraformer-zh · CPU',
    summary: '在独立的 Python 环境里运行中文语音识别，用于第二层质检。',
    details: [
      '默认用 CPU，不和 TTS 抢显存',
      '识别结果和应读文本都转成不带声调的拼音再比对，同音字不会误报',
      '需要单独安装（install.ps1 -WithAsr）；没装时，质检结果显示为「未回检」',
    ],
    codePath: 'backend/app/services/qc/asr.py',
    routeTo: { name: 'system', label: '系统状态' },
  },
  llm: {
    id: 'llm',
    layer: 'worker',
    layerLabel: '模型',
    title: '云端 LLM（可选）',
    subtitle: 'OpenAI 兼容接口 · 只处理文字',
    summary: '只用来断句、标注语气和停顿。声音合成始终在本机。',
    details: [
      'API 密钥只存在服务端，网页上只显示末几位',
      '可以整个关掉，关掉后用规则断句，其他功能不受影响',
      '在设置页可以拉取模型列表、测试连接',
    ],
    codePath: 'backend/app/services/text/llm.py',
    routeTo: { name: 'settings', query: { tab: 'llm' }, label: '云端 LLM 设置' },
  },
  sqlite: {
    id: 'sqlite',
    layer: 'store',
    layerLabel: '存储',
    title: 'SQLite 数据库',
    subtitle: 'SQLAlchemy 2.0',
    summary: '一个数据库文件，保存文稿、片段、音色、词典、音频版本和任务状态。',
    details: [
      '主要的表：voices、voice_references、projects、segments、segment_audios、jobs、job_items、pronunciation_entries',
      '发音词典以数据库为准，JSON 只用于导入导出',
      '可以定时自动备份，也可以手动备份；用 scripts/restore.py 恢复',
    ],
    codePath: 'backend/app/models/__init__.py',
    routeTo: { name: 'system', label: '备份' },
  },
  storage: {
    id: 'storage',
    layer: 'store',
    layerLabel: '存储',
    title: '文件目录 storage/',
    subtitle: '参考录音 · 音频 · 备份',
    summary: '存放录音、音频和备份这些二进制文件，不进 Git。',
    details: [
      'voices/：检查过的 8–15 秒参考录音和对应文字',
      'audio/：每个片段每个版本的原始音频和处理后音频',
      'backups/：按保留份数自动轮换，可以选择是否包含音频',
    ],
    codePath: 'storage/',
    routeTo: { name: 'settings', query: { tab: 'backup' }, label: '备份设置' },
  },
  exportPkg: {
    id: 'exportPkg',
    layer: 'store',
    layerLabel: '存储',
    title: '交付包',
    subtitle: 'dubdesk.export v1',
    summary: '给剪辑工程、课件视频和播放器用的固定文件格式，和 DubDesk 内部的数据库结构无关。',
    details: [
      '包含整篇 audio.wav、按页时间轴 manifest.json、UTF-8 的 subtitles.srt 和分段音频 segments/',
      '格式由 shared/export.schema.json（JSON Schema 2020-12）描述，下游可以据此校验',
      '通过 MCP 导出时，得到一个带随机密钥、24 小时内有效的下载地址',
    ],
    codePath: 'shared/export.schema.json',
    routeTo: { name: 'projects', label: '打开文稿' },
  },
}

export const DEGRADATION_RULES: DegradationRule[] = [
  { capability: '语速', fallback: '用 FFmpeg atempo 变速', effect: '音高不变' },
  { capability: '停顿', fallback: '按 pause_after_ms 插入静音', effect: '精确到毫秒' },
  { capability: '情绪、风格', fallback: '换用同一音色下对应风格的参考录音', effect: '零样本克隆下最稳定的做法' },
  { capability: '拼音', fallback: '保留原词，标上「读音未控制」', effect: '这个片段会出现在待试听列表里' },
]

export const QC_LAYERS: QcLayerSpec[] = [
  {
    level: '第一层',
    title: '声学检查',
    cost: '只做计算，几乎不花时间',
    checks: ['空音频或明显截断', '语速异常（每秒少于 1.5 字或多于 9 字）', '静音超过一半', '削波'],
    catches: '模型输出崩坏、漏掉大段、被截断',
    action: '严重的直接判为没通过，换种子重试',
    codePath: 'backend/app/services/audio/processing.py',
  },
  {
    level: '第二层',
    title: '转写回检',
    cost: '每段做一次 CPU 识别',
    checks: [
      '在子进程里用 Paraformer-zh 转写合成的音频',
      '两边都转成不带声调的拼音，用 difflib 逐个音节比对',
      '写法不同但读音相同的不算错，比如「UBE」和「U B E」、「2」和「二」',
      '连续 2 个以上字不同、字母读错，或差异超过 10%，判为没通过',
    ],
    catches: '漏字、多字、重复、字母读错或没读出来',
    action: '换种子（每次加 1）重新合成，默认最多 3 次，可在设置里调整；每次都保留，选最好的一版',
    codePath: 'backend/app/services/qc/compare.py',
  },
  {
    level: '第三层',
    title: '多音字和密集字母提示',
    cost: '本地轻量模型，大约 2% 的片段会被提示',
    checks: [
      '从 CPP 数据集统计出 195 个常读错的多音字（polyphones.tsv）',
      '用 pypinyin 词库和 g2pM（纯 NumPy，准确率约 97%）按上下文判断读音',
      '只在可能读成少见读音、而且还没锁定时提示；轻声不提示',
      '连续 4 个以上字母的地方也会提示',
    ],
    catches: '声调读错、多音字读错、字母缩写读得太快',
    action: '在编辑页高亮，旁边有锁定按钮；锁定后不再提示',
    codePath: 'backend/app/services/qc/risk.py',
  },
]

export const TECH_GROUPS: TechGroup[] = [
  {
    id: 'frontend',
    title: '前端',
    items: [
      { name: 'Vue 3', version: '^3.5', role: '界面' },
      { name: 'TypeScript', version: '~5.9', role: '类型检查' },
      { name: 'Vite', version: '^8.4', role: '开发服务器和构建' },
      { name: 'Vue Router', version: '^5.6', role: 'Hash 路由' },
      { name: 'openapi-typescript', version: '^7.13', role: '从 shared/openapi.json 生成接口类型' },
      { name: 'CSS 变量', role: '浅色、深色两套主题，没有用组件库' },
    ],
    rationale: '运行时只依赖 vue 和 vue-router 两个包。',
  },
  {
    id: 'backend',
    title: '后端',
    items: [
      { name: 'FastAPI', version: '>=0.115', role: '接口、启动和关闭流程、网页托管（Python 3.12）' },
      { name: 'Pydantic v2', version: '>=2.7', role: '请求和响应校验，生成 OpenAPI' },
      { name: 'SQLAlchemy 2.0', version: '>=2.0', role: '操作 SQLite' },
      { name: 'Uvicorn', version: '>=0.30', role: 'ASGI 服务器' },
      { name: 'MCP Python SDK', version: '>=2.3', role: '通过 Streamable HTTP 提供 AI 工具' },
      { name: 'httpx', version: '>=0.27', role: '调用云端 LLM' },
    ],
    rationale: '只在一台带显卡的电脑上运行，所以没有 Redis、Celery 或 PostgreSQL，一个进程就够了。',
  },
  {
    id: 'nlp',
    title: '文字和读音',
    items: [
      { name: 'wetext', version: '>=0.2', role: '日期、时间、金额、电话等的读法' },
      { name: '学科规则表', role: 'config/text_rules/ 下的 TSV：单位、希腊字母、数学符号' },
      { name: 'g2pM', version: '>=0.1.2', role: '按上下文判断多音字读音' },
      { name: 'pypinyin', version: '>=0.51', role: '转拼音，也用于 ASR 比对' },
      { name: 'CPP 多音字数据集', role: '统计出常读错的多音字表' },
    ],
    rationale: '通用的写法交给现成的库；公式和单位用自己维护的规则表，每条读法都注明出处。',
  },
  {
    id: 'audio',
    title: '语音和音频',
    items: [
      { name: 'IndexTTS-2.5', role: '本地声音克隆（CUDA）' },
      { name: 'FunASR Paraformer-zh', role: '中文语音识别，CPU 运行' },
      { name: 'FFmpeg', role: '转码、变速、封装' },
      { name: 'pyloudnorm、soundfile', role: '响度统一和读写音频' },
      { name: 'NumPy', version: '>=1.26', role: '裁静音、拼接、计算声学指标' },
    ],
    rationale: 'TTS 和 ASR 放在子进程里，主服务的依赖保持简单，空闲时也能把显存完全释放。',
  },
  {
    id: 'contract',
    title: '接口约定和测试',
    items: [
      { name: 'shared/openapi.json', role: '由后端导出，前端据此生成类型' },
      { name: 'shared/export.schema.json', role: '交付包格式' },
      { name: 'pytest', role: '接口、MCP、引擎、质检、导出和运维脚本的测试' },
      { name: '读法回归语料', role: '80 条公开用例、工科回归集和本地私有回归集' },
    ],
    rationale: '改读法规则必须跑回归语料，免得修好一个公式，又把以前校对过的稿子读错。',
  },
]

export const DB_TABLES: DbTableSpec[] = [
  { name: 'projects', role: '文稿', keyFields: 'title · subject · mode · voice_id · engine_id' },
  { name: 'segments', role: '片段', keyFields: 'idx · text · style · speed · pause_after_ms · pronunciations' },
  { name: 'segment_audios', role: '音频版本', keyFields: 'cache_key · seed · raw_path · processed_path · duration' },
  { name: 'voices', role: '音色', keyFields: 'name · engine_id · default_speed · consent_note' },
  { name: 'voice_references', role: '参考录音', keyFields: 'audio_path · transcript · style · duration · is_default' },
  { name: 'jobs / job_items', role: '生成任务', keyFields: 'status · total · done · failed · error' },
  { name: 'pronunciation_entries', role: '发音词典', keyFields: 'kind (pinyin/reading) · word · pinyin · priority' },
]

export const EXPORT_TREE: ExportTreeItem[] = [
  { path: '<文稿标题>_交付包.zip', desc: 'dubdesk.export v1', indent: 0, isDir: true },
  { path: 'manifest.json', desc: '文稿信息、按页时间轴、每段的起止时间和质检结果', indent: 1 },
  { path: 'audio.wav', desc: '整篇音频，单声道 16 位，-16 LUFS，含片段间停顿', indent: 1 },
  { path: 'subtitles.srt', desc: 'UTF-8 字幕，显示原文写法，超过 28 字按标点拆开', indent: 1 },
  { path: 'segments/', desc: '每段单独的音频，不含段后停顿，方便剪辑', indent: 1, isDir: true },
  { path: '001.wav、002.wav…', desc: '和 manifest.json 里的 segments[].file 对应', indent: 2 },
]
