export type ArchTone = 'pine' | 'amber' | 'indigo' | 'coral' | 'plum'

export interface PrincipleItem {
  id: string
  num: string
  title: string
  desc: string
  tone: ArchTone
}

export interface WorkflowStep {
  id: string
  num: string
  short: string
  /** 图中节点标题下的一行小字 */
  tag: string
  title: string
  subtitle: string
  tone: ArchTone
  input: string
  output: string
  highlights: string[]
  codePath: string
  routeTo?: { name: string; query?: Record<string, string>; label: string }
}

export interface EntryComparison {
  id: 'web' | 'mcp'
  badge: string
  title: string
  tone: ArchTone
  auth: string
  transport: string
  steps: string[]
  guardrail: string
  routeTo: { name: string; query?: Record<string, string>; label: string }
}

export interface PipelineStageResult {
  id: string
  step: string
  name: string
  tag: string
  tone: ArchTone
  before?: string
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
  tone: ArchTone
  summary: string
  details: string[]
  codePath: string
  routeTo?: { name: string; query?: Record<string, string>; label: string }
}

export interface DegradationRule {
  capability: string
  fallback: string
  effect: string
}

export interface QcLayerSpec {
  level: string
  title: string
  subtitle: string
  cost: string
  tone: ArchTone
  checks: string[]
  catches: string
  action: string
  codePath: string
}

export interface TechGroup {
  id: string
  title: string
  subtitle: string
  tone: ArchTone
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
  if (!cfg.qc_auto_retry) return compact ? '自动重试已关闭' : '自动重试已关闭：未通过的片段直接进入人工试听'
  const n = `${r ? '' : '默认'}≤${cfg.qc_max_retries} 次`
  return compact ? `回检未通过 · 换 Seed 自动重试（${n}）` : `未通过：换 Seed 自动重试（${n}）并择优`
}

export const PRINCIPLES: PrincipleItem[] = [
  {
    id: 'local-tts',
    num: '01',
    title: '语音合成完全本地',
    desc: 'TTS 与 ASR 回检全部运行在本地独立子进程，音频与参考声纹不离机，空闲自动释放显存。',
    tone: 'indigo',
  },
  {
    id: 'deterministic',
    num: '02',
    title: '确定性优先于猜测',
    desc: '人工词典优先级最高，数字、公式、单位由学科规则与 wetext 处理，结果可复现、可单元测试。',
    tone: 'amber',
  },
  {
    id: 'fidelity',
    num: '03',
    title: '忠实度由程序把关',
    desc: 'LLM 或外部 AI 写回分段时，强制过 JSON Schema 与数值/符号集合校验，不靠提示词口头承诺。',
    tone: 'coral',
  },
  {
    id: 'model-agnostic',
    num: '04',
    title: '客户端不绑定模型',
    desc: '统一 TTSEngine 适配器与能力表抽象，引擎不支持语速/停顿/情绪时由服务层自动降级处理。',
    tone: 'pine',
  },
]

export const WORKFLOW_STEPS: WorkflowStep[] = [
  {
    id: 'ingest',
    num: '01',
    short: '文稿分页',
    tag: '按页结构',
    title: '文稿录入与按页结构识别',
    subtitle: '粘贴讲稿，自动锚定课件页码',
    tone: 'pine',
    input: '原始讲稿文本（可含【第 N 页】结构标记与公式符号）',
    output: '文稿实体 + 按页切分的 sections 结构',
    highlights: [
      '独占一行的【第 N 页】标记在朗读阶段剥离，但保留为时间轴与逐页校对锚点',
      '支持选择内容领域（通用 / 数学 / 电学），决定同名符号的学科读法',
      '支持保守模式（逐字保留）与自然口语模式（仅润色口语、锁死数值公式）',
    ],
    codePath: 'backend/app/services/text/sections.py',
    routeTo: { name: 'projects', label: '前往文稿列表' },
  },
  {
    id: 'preprocess',
    num: '02',
    short: '文本预处理',
    tag: '词典·规则·LLM',
    title: '多级文本流水线与语义断句',
    subtitle: '词典优先 → 规则规范化 → 可选 LLM',
    tone: 'amber',
    input: '原始文稿 + 发音词典 + 学科规则表',
    output: '结构化片段列表（含文本、读法文本、语气、停顿、拼音标注）',
    highlights: [
      '词典中的「读法替换」最先触发，避免缩写（如 DIAC）被规则拆碎或吞读',
      '通用日期/金额交 wetext，公式/单位/上下标走自研学科规则表（units.tsv / symbols.tsv）',
      '云端 LLM 与外部 MCP 助手均受忠实度门禁校验，关闭 LLM 时纯规则照常运行',
    ],
    codePath: 'backend/app/services/text/pipeline.py',
    routeTo: { name: 'settings', query: { tab: 'llm' }, label: '配置云端 LLM' },
  },
  {
    id: 'proofread',
    num: '03',
    short: '片段校对',
    tag: '多音字锁定',
    title: '按页校对与多音字精准锁定',
    subtitle: '仅提示易错词，改动可撤销',
    tone: 'amber',
    input: '预处理草稿片段 + CPP/g2pM 风险提示',
    output: '定稿片段与片段级/词典级读音锁定',
    highlights: [
      '仅在多音字应读「较少见读音」时标出荧光笔提示，支持一键锁定片段级读音',
      '整体替换片段自动保留快照，不满意可在编辑页一键撤销恢复',
      '修改文字、读音、语速或音色后，通过参数哈希自动标出「待重新生成」片段',
    ],
    codePath: 'frontend/src/pages/ProjectEditor.vue',
    routeTo: { name: 'dictionary', label: '管理发音词典' },
  },
  {
    id: 'synthesize',
    num: '04',
    short: '本地合成',
    tag: '缓存·多版本',
    title: '单 GPU 串行推理与版本缓存',
    subtitle: '子进程隔离 + 缓存复用 + 崩溃恢复',
    tone: 'indigo',
    input: '待生成片段 + 匹配风格的音色参考录音（8–15 秒）',
    output: '原始音频 + 后处理音频（-16 LUFS）+ 版本记录',
    highlights: [
      '按引擎、版本、参考音频、合成文本、语速、情绪、拼音计算缓存键，命中直接复用',
      '每个片段每次合成独立保留版本，可随时对比试听并一键回退到「上一版」',
      '独立 GPU 线程串行调度，预处理网络 IO 不阻塞推理；服务重启后未完任务自动恢复排队',
    ],
    codePath: 'backend/app/services/generation/service.py',
    routeTo: { name: 'voices', label: '管理声音音色' },
  },
  {
    id: 'qc',
    num: '05',
    short: '三层质检',
    tag: 'ASR·风险标红',
    title: '声学快筛 + FunASR 回检 + 风险标红',
    subtitle: '偶发错读自动换种子重试',
    tone: 'coral',
    input: '合成后音频 + 期望朗读文本',
    output: '质检结论（通过 / 重试后通过 / 待确认）与差异高亮',
    highlights: [
      '第 1 层检查语速、静音比与削波；第 2 层 FunASR 转写后转无声调拼音 difflib 对齐',
      '未通过片段自动换种子（每次 +1）重新合成（默认最多 3 次，可在设置中调整或关闭），保留全版本并自动择优',
      '第 3 层对 ASR 难以判断的声调/多音字与连续密集字母标出人工复核提示',
    ],
    codePath: 'backend/app/services/qc/check.py',
    routeTo: { name: 'settings', query: { tab: 'qc' }, label: '调整质检策略' },
  },
  {
    id: 'export',
    num: '06',
    short: '试听交付',
    tag: 'WAV·时间轴',
    title: '定向试听与标准化交付包导出',
    subtitle: '只听可疑段，一键交付下游剪辑',
    tone: 'plum',
    input: '已定稿音频版本 + 按页时间轴',
    output: 'WAV / MP3 / 分段 ZIP / dubdesk.export v1 交付包',
    highlights: [
      '支持「只看需要试听的」与「从本页连播」，对照课件逐页确认，大幅减少听审耗时',
      '后处理统一标准化至 -16 LUFS、-1 dBFS 峰值限制，并按 pause_after_ms 精准插停顿',
      '交付包含 audio.wav、manifest.json（按页时间轴）、subtitles.srt 与分段音频，供下游直接读取',
    ],
    codePath: 'backend/app/services/export.py',
    routeTo: { name: 'system', label: '查看系统与备份' },
  },
]

export const ENTRY_MODES: EntryComparison[] = [
  {
    id: 'web',
    badge: '浏览器直连',
    title: 'Web 配音工作台',
    tone: 'pine',
    auth: '同源 HttpOnly Cookie 口令会话',
    transport: '局域网 HTTP · /api/v1/*',
    steps: [
      '任意设备浏览器打开服务端地址，无需安装客户端',
      '在编辑页粘贴文稿、一键规则/LLM 预处理、逐页试听校对',
      '单段或整篇下发 GPU 生成任务，实时轮询进度与版本对比',
      '直接下载 WAV / MP3 / 标准化交付包 ZIP',
    ],
    guardrail: '与后端同源托管 frontend/dist，免 CORS 暴露，LLM 密钥不出服务端',
    routeTo: { name: 'projects', label: '打开文稿工作台' },
  },
  {
    id: 'mcp',
    badge: 'AI 助手协作',
    title: 'MCP 协议接入（Streamable HTTP）',
    tone: 'indigo',
    auth: '独立 MCP Bearer 令牌 + 拒绝跨站请求',
    transport: 'Streamable HTTP · /mcp',
    steps: [
      'Claude Code / Codex / opencode 等对话客户端复用自身大模型',
      'AI 先拉取分段与读音规则，按规范完成断句、语气与停顿标注',
      '写回片段经服务端忠实度校验，网页编辑页自动刷新并可一键撤销',
      '调用 export_package 生成 24 小时一次性下载地址直接交付',
    ],
    guardrail: '保守模式防改字校验；会删除已有音频的写入操作必须显式征得用户同意',
    routeTo: { name: 'settings', query: { tab: 'ai' }, label: '配置 AI 接入' },
  },
]

export const TEXT_DEMO_SCENARIOS: Record<'electrical' | 'math', TextDemoScenario> = {
  electrical: {
    subject: 'electrical',
    subjectLabel: '电学领域',
    raw: '【第 3 页】当 IBQ=20μA 时，R1∥R2 存在重根，DIAC 导通。',
    subjectDiffHint: '电学模式下：∥ 读「并」，μA 读「微安」，Ω 读「欧」；DIAC 先命中词典防字母吞读。',
    stages: {
      conservative: [
        {
          id: 'strip',
          step: '01',
          name: '清理与结构剥离',
          tag: '确定性',
          tone: 'pine',
          after: '当 IBQ=20μA 时，R1∥R2 存在重根，DIAC 导通。',
          note: '独占一行的【第 3 页】剥离出正文，记入按页时间轴 sections[0]，不送入语音合成。',
          tokens: [
            { text: '【第 3 页】→ section #1', kind: 'strip' },
            { text: '当 IBQ=20μA 时，R1∥R2 存在重根，DIAC 导通。', kind: 'plain' },
          ],
        },
        {
          id: 'dict',
          step: '02',
          name: '人工词典 · 读法替换',
          tag: '最高优先级',
          tone: 'amber',
          after: '当 IBQ=20μA 时，R1∥R2 存在重根，D-I-A-C 导通。',
          note: '先于规则生效并按完整英文词最长匹配；替换结果不再被后续规则改写。',
          tokens: [
            { text: '当 IBQ=20μA 时，R1∥R2 存在重根，', kind: 'plain' },
            { text: 'D-I-A-C', kind: 'dict' },
            { text: ' 导通。', kind: 'plain' },
          ],
        },
        {
          id: 'norm',
          step: '03',
          name: '学科规则 + wetext 规范化',
          tag: 'units.tsv / symbols.tsv',
          tone: 'amber',
          after: '当 I B Q等于二十微安 时，R一并R二 存在重根，D-I-A-C 导通。',
          note: '按「电学」查表：20μA → 二十微安，∥ → 并；字母变量逐字母隔开。',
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
          step: '04',
          name: '多音字拼音标注',
          tag: '最长词匹配',
          tone: 'indigo',
          after: '当 I B Q等于二十微安 时，R一并R二 存在 重[chong2]根，D-I-A-C 导通。',
          note: '按词而非单字匹配，仅在易错多音字上注入带声调拼音，保留周围汉字上下文。',
          tokens: [
            { text: '当 I B Q等于二十微安 时，R一并R二 存在 ', kind: 'plain' },
            { text: '重根 (chong2 gen1)', kind: 'pinyin' },
            { text: '，D-I-A-C 导通。', kind: 'plain' },
          ],
        },
        {
          id: 'segment',
          step: '05',
          name: '断句与韵律协议',
          tag: '保守模式',
          tone: 'indigo',
          after: '逐字保留原文，仅标注 style="explanation"、pause_after_ms=500。',
          note: '关闭 LLM 时由规则断句直接产出；开启 LLM 时补充语气、风格与停顿节奏。',
          tokens: [
            { text: 'style: explanation', kind: 'meta' },
            { text: 'speed: 1.0', kind: 'meta' },
            { text: 'pause: 500ms', kind: 'meta' },
          ],
        },
        {
          id: 'fidelity',
          step: '06',
          name: '忠实度门禁校验',
          tag: '程序强校验',
          tone: 'coral',
          after: '校验通过：去标点正文 100% 一致，数值/符号集 {IBQ, 20, μA, R1, ∥, R2, DIAC} 零缺失。',
          note: '若 Schema 或去标点比对失败，自动指明差异位置重试（最多 2 次），仍失败则安全回退规则断句。',
        },
      ],
      natural: [
        {
          id: 'strip',
          step: '01',
          name: '清理与结构剥离',
          tag: '确定性',
          tone: 'pine',
          after: '当 IBQ=20μA 时，R1∥R2 存在重根，DIAC 导通。',
          note: '独占一行的【第 3 页】记录到按页时间轴 sections[0]，口语改写后仍锚定该页。',
          tokens: [
            { text: '【第 3 页】→ section #1', kind: 'strip' },
            { text: '当 IBQ=20μA 时，R1∥R2 存在重根，DIAC 导通。', kind: 'plain' },
          ],
        },
        {
          id: 'dict',
          step: '02',
          name: '人工词典 · 读法替换',
          tag: '最高优先级',
          tone: 'amber',
          after: '当 IBQ=20μA 时，R1∥R2 存在重根，D-I-A-C 导通。',
          note: '人工词典始终优先于模型改写，确保专业缩写读法不被口语化破坏。',
          tokens: [
            { text: '当 IBQ=20μA 时，R1∥R2 存在重根，', kind: 'plain' },
            { text: 'D-I-A-C', kind: 'dict' },
            { text: ' 导通。', kind: 'plain' },
          ],
        },
        {
          id: 'norm',
          step: '03',
          name: '学科规则 + wetext 规范化',
          tag: 'units.tsv / symbols.tsv',
          tone: 'amber',
          after: '当 I B Q等于二十微安 时，R一并R二 存在重根，D-I-A-C 导通。',
          note: '所有公式、数值与电学单位在进入口语润色前已锁定标准可读文本。',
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
          step: '04',
          name: '多音字拼音标注',
          tag: '最长词匹配',
          tone: 'indigo',
          after: '重根 → chong2 gen1（保留在 pronunciations 字段随片段流转）。',
          note: '多音字读音以结构化字段附加，确保口语化断句后依然精准锁定。',
          tokens: [
            { text: '重根 (chong2 gen1)', kind: 'pinyin' },
          ],
        },
        {
          id: 'segment',
          step: '05',
          name: '语义口语化断句',
          tag: '自然口语模式',
          tone: 'indigo',
          after: '当 I B Q等于二十微安的时候，R一并R二这里会出现重根，紧接着 D-I-A-C 就会导通。',
          note: '允许把书面连接词调成更适合讲课的口语节奏，拆分成更易呼吸的短句与强调语气。',
          tokens: [
            { text: 'style: reasoning', kind: 'meta' },
            { text: 'pause: 600ms', kind: 'meta' },
          ],
        },
        {
          id: 'fidelity',
          step: '06',
          name: '忠实度门禁校验',
          tag: '实体集合 + 覆盖率',
          tone: 'coral',
          after: '校验通过：核心实体 {IBQ, 20μA, R1∥R2, 重根, DIAC} 全部保留，字符覆盖率达标。',
          note: '自然口语模式放宽连接词差异，但对数字/变量/符号集合零容忍，覆盖率低于阈值即标红提醒。',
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
    subjectLabel: '数学领域',
    raw: '【第 5 页】若 l1∥l2 且角 Ω=30°，方程有重根（见 2026-03-15 例题）。',
    subjectDiffHint: '数学模式下：∥ 读「平行于」，Ω 读希腊字母「奥米伽」而非「欧」；日期交 wetext 处理。',
    stages: {
      conservative: [
        {
          id: 'strip',
          step: '01',
          name: '清理与结构剥离',
          tag: '确定性',
          tone: 'pine',
          after: '若 l1∥l2 且角 Ω=30°，方程有重根（见 2026-03-15 例题）。',
          note: '提取【第 5 页】建立课件分页锚点，正文中不可见空白与全半角统一规范。',
          tokens: [
            { text: '【第 5 页】→ section #5', kind: 'strip' },
            { text: '若 l1∥l2 且角 Ω=30°，方程有重根（见 2026-03-15 例题）。', kind: 'plain' },
          ],
        },
        {
          id: 'dict',
          step: '02',
          name: '人工词典 · 读法替换',
          tag: '最高优先级',
          tone: 'amber',
          after: '若 l1∥l2 且角 Ω=30°，方程有重根（见 2026-03-15 例题）。',
          note: '扫描读法替换表，若本句无特定术语覆盖则无损进入学科规则层。',
        },
        {
          id: 'norm',
          step: '03',
          name: '学科规则 + wetext 规范化',
          tag: '分工协作',
          tone: 'amber',
          after: '若 l一平行于l二 且角 奥米伽等于三十度，方程有重根（见 二零二六年三月十五日 例题）。',
          note: '数学规则覆盖 ∥→平行于、Ω→奥米伽、30°→三十度；标准日期片段精准切出交由 wetext。',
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
          step: '04',
          name: '多音字拼音标注',
          tag: '最长词匹配',
          tone: 'indigo',
          after: '方程有 重[chong2]根（避免 TTS 误读为「重 zhong4」）。',
          note: '仅锁定已登记的易错术语；普通上下文多音字仍交给 TTS 与第 3 层质检协同处理。',
          tokens: [
            { text: '重根 (chong2 gen1)', kind: 'pinyin' },
          ],
        },
        {
          id: 'segment',
          step: '05',
          name: '断句与韵律协议',
          tag: '保守模式',
          tone: 'indigo',
          after: '按标点自然切分，保持原文一字不差，标注 style="reasoning"。',
          note: '保守模式只调整断句、停顿和读音，确保严谨推导讲稿零改写。',
          tokens: [
            { text: 'style: reasoning', kind: 'meta' },
            { text: 'speed: 1.0', kind: 'meta' },
            { text: 'pause: 500ms', kind: 'meta' },
          ],
        },
        {
          id: 'fidelity',
          step: '06',
          name: '忠实度门禁校验',
          tag: '程序强校验',
          tone: 'coral',
          after: '校验通过：数值与符号集 {l1, ∥, l2, Ω, 30°, 2026-03-15} 完整保留。',
          note: '任何未经允许的数字或公式改动都会被拦截并标记差异。',
        },
      ],
      natural: [
        {
          id: 'strip',
          step: '01',
          name: '清理与结构剥离',
          tag: '确定性',
          tone: 'pine',
          after: '若 l1∥l2 且角 Ω=30°，方程有重根（见 2026-03-15 例题）。',
          note: '保留【第 5 页】锚点，括号内补充说明可交由后续语义断句处理停顿。',
          tokens: [
            { text: '【第 5 页】→ section #5', kind: 'strip' },
            { text: '若 l1∥l2 且角 Ω=30°，方程有重根（见 2026-03-15 例题）。', kind: 'plain' },
          ],
        },
        {
          id: 'dict',
          step: '02',
          name: '人工词典 · 读法替换',
          tag: '最高优先级',
          tone: 'amber',
          after: '若 l1∥l2 且角 Ω=30°，方程有重根（见 2026-03-15 例题）。',
          note: '词典优先检查通过，继续向下流转。',
        },
        {
          id: 'norm',
          step: '03',
          name: '学科规则 + wetext 规范化',
          tag: '分工协作',
          tone: 'amber',
          after: '若 l一平行于l二 且角 奥米伽等于三十度，方程有重根（见 二零二六年三月十五日 例题）。',
          note: '学科符号与日期规范化全部由确定性规则先落盘，不依赖模型临场猜测。',
          tokens: [
            { text: 'l一平行于l二', kind: 'rule' },
            { text: '奥米伽等于三十度', kind: 'rule' },
            { text: '二零二六年三月十五日', kind: 'rule' },
          ],
        },
        {
          id: 'pinyin',
          step: '04',
          name: '多音字拼音标注',
          tag: '最长词匹配',
          tone: 'indigo',
          after: '重根 → chong2 gen1。',
          note: '词典拼音标注继续透传至合成请求。',
          tokens: [{ text: '重根 (chong2 gen1)', kind: 'pinyin' }],
        },
        {
          id: 'segment',
          step: '05',
          name: '语义口语化断句',
          tag: '自然口语模式',
          tone: 'indigo',
          after: '如果 l一平行于l二，而且角奥米伽等于三十度，那这个方程就会有重根，具体可以看二零二六年三月十五日的例题。',
          note: '把文言式的「若…且…」转为流畅的课堂口语，同时完整保住几何条件与日期。',
          tokens: [
            { text: 'style: explanation', kind: 'meta' },
            { text: 'pause: 550ms', kind: 'meta' },
          ],
        },
        {
          id: 'fidelity',
          step: '06',
          name: '忠实度门禁校验',
          tag: '实体集合 + 覆盖率',
          tone: 'coral',
          after: '校验通过：条件 {l1, ∥, l2, Ω, 30°, 重根, 2026-03-15} 无篡改，覆盖率正常。',
          note: '确保口语化只改变表达流畅度，绝不改变任何定理条件或日期数字。',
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
    layerLabel: '接入层 · Client',
    title: 'Web 工作台',
    subtitle: 'Vue 3 SPA · 同源 Cookie',
    tone: 'pine',
    summary: '浏览器中的零安装配音工作台，负责文稿编辑、按页试听、音色与词典管理、任务进度监控及交付导出。',
    details: [
      '生产态构建为静态资源由 FastAPI 同源托管，无需配置 CORS',
      '使用 Vue Router Hash 路由，单文件部署免服务器回退配置',
      '通过 openapi-typescript 从 shared/openapi.json 自动生成严格接口类型',
    ],
    codePath: 'frontend/src/',
    routeTo: { name: 'projects', label: '前往文稿列表' },
  },
  mcp: {
    id: 'mcp',
    layer: 'client',
    layerLabel: '接入层 · Client',
    title: 'AI 助手（MCP）',
    subtitle: 'Streamable HTTP · /mcp',
    tone: 'pine',
    summary: '让 Claude Code、Codex、opencode、Cherry Studio 等客户端直接读写 DubDesk 文稿与导出交付包。',
    details: [
      '使用独立 Bearer 令牌鉴权（可随时重置），拒绝浏览器跨站请求',
      '复用客户端已有大模型能力，无需在 DubDesk 另行配置云端 LLM 密钥',
      '写回片段强制经过服务端忠实度校验，删音频操作必须二次确认',
    ],
    codePath: 'backend/app/mcp_tools/server.py',
    routeTo: { name: 'settings', query: { tab: 'ai' }, label: '查看 AI 接入设置' },
  },
  api: {
    id: 'api',
    layer: 'server',
    layerLabel: '服务编排层 · FastAPI',
    title: 'REST API 与静态托管',
    subtitle: 'FastAPI · /api/v1 & dist',
    tone: 'indigo',
    summary: '单体服务统一承载全部业务接口、鉴权守卫、OpenAPI 契约导出与前端构建产物托管。',
    details: [
      '覆盖 health、auth、voices、projects、segments、jobs、dictionary、audio、settings、system',
      'index.html 设为 no-cache，带哈希的 assets/ 设为 immutable 长期缓存',
      '仅监听局域网，支持 HttpOnly Cookie 与 Bearer Token 双认证方式',
    ],
    codePath: 'backend/app/main.py',
    routeTo: { name: 'system', label: '查看系统状态' },
  },
  textPipe: {
    id: 'textPipe',
    layer: 'server',
    layerLabel: '服务编排层 · FastAPI',
    title: '文本流水线',
    subtitle: '词典 · 规则 · 断句 · 校验',
    tone: 'amber',
    summary: '在请求线程/线程池中执行文本规范化、词典匹配与可选 LLM 预处理，彻底与 GPU 推理队列解耦。',
    details: [
      '分层处理：结构剥离 → 读法替换 → 学科规则 & wetext → 多音字标注 → 断句 → 忠实度校验',
      '发送云端 LLM 前支持正则脱敏（姓名、电话、学号等），保护讲稿隐私',
      '长文稿按段落分块处理且块边界不跨句，防止上下文溢出',
    ],
    codePath: 'backend/app/services/text/',
    routeTo: { name: 'dictionary', label: '打开发音词典' },
  },
  queue: {
    id: 'queue',
    layer: 'server',
    layerLabel: '服务编排层 · FastAPI',
    title: '单 GPU 生成队列',
    subtitle: '串行推理 · 缓存键 · 崩溃恢复',
    tone: 'indigo',
    summary: '单工作线程顺序调度全部片段合成任务，避免显存争抢，同时支持不同片段并发排队与任务取消。',
    details: [
      '参数哈希缓存键覆盖引擎、版本、参考片段、合成文本、语速、情绪与拼音',
      '自动根据引擎 EngineCapabilities 执行降级（语速变速、停顿插静音、风格选参考音）',
      '服务异常重启时自动将 running 状态任务重置为 queued 继续完成',
    ],
    codePath: 'backend/app/workers/generation.py',
    routeTo: { name: 'system', label: '查看队列监控' },
  },
  audioProc: {
    id: 'audioProc',
    layer: 'server',
    layerLabel: '服务编排层 · FastAPI',
    title: '音频后处理与质检调度',
    subtitle: 'FFmpeg · -16 LUFS · 三层 QC',
    tone: 'coral',
    summary: '对引擎原始音频做静音裁剪、响度标准化与变速降级，随后驱动三层自动质检与重试闭环。',
    details: [
      '单段统一标准化至 -16 LUFS，峰值限制 -1 dBFS，原始音频与后处理结果分别落盘',
      '支持按 pause_after_ms 精准拼接整篇音频，生成 SRT 字幕与按页时间轴清单',
      '质量异常触发自动换 Seed 重试并保留全部候选版本，自动挑出最佳版本',
    ],
    codePath: 'backend/app/services/audio/',
    routeTo: { name: 'settings', query: { tab: 'qc' }, label: '调整质检参数' },
  },
  tts: {
    id: 'tts',
    layer: 'worker',
    layerLabel: '隔离推理层 · Subprocess / External',
    title: 'TTS 引擎子进程',
    subtitle: 'IndexTTS-2.5 (CUDA) / mock',
    tone: 'indigo',
    summary: '通过统一 TTSEngine 抽象与子进程通信运行本地声音克隆模型，彻底隔离 PyTorch/CUDA 依赖。',
    details: [
      'IndexTTS-2.5 实测 RTF 约 0.71、显存占用约 6 GB，支持零样本多风格参考音频克隆',
      '支持空闲超时自动卸载子进程，显存可完整归还给操作系统',
      '内置 mock 引擎生成提示音，无 GPU 环境下也能完成全链路联调与回归测试',
    ],
    codePath: 'backend/app/engines/',
    routeTo: { name: 'voices', label: '管理参考音色' },
  },
  asr: {
    id: 'asr',
    layer: 'worker',
    layerLabel: '隔离推理层 · Subprocess / External',
    title: 'ASR 回检子进程',
    subtitle: 'FunASR Paraformer-zh (CPU)',
    tone: 'coral',
    summary: '运行在独立 Python 环境子进程中的中文语音识别引擎，负责自动质检第 2 层转写回检。',
    details: [
      '默认运行在 CPU，不与本地 TTS 模型争夺 GPU 显存',
      '将识别文本与期望文本统一转为无声调拼音后再做 difflib 对齐，过滤同音字误报',
      '可选安装（install.ps1 -WithAsr），未启用时系统自动降级为「未回检」状态',
    ],
    codePath: 'backend/app/services/qc/asr.py',
    routeTo: { name: 'system', label: '查看 ASR 状态' },
  },
  llm: {
    id: 'llm',
    layer: 'worker',
    layerLabel: '隔离推理层 · Subprocess / External',
    title: '云端 LLM（可选）',
    subtitle: 'OpenAI 兼容接口 · 仅文本理解',
    tone: 'amber',
    summary: '仅用于网页一键语义断句、语气与停顿标注；语音合成与声音克隆全程在本地完成。',
    details: [
      'API 密钥仅保存在服务端配置中，前端只显示脱敏提示且永不下发明文',
      '全局可关闭，关闭后自动走纯规则断句流程，不影响任何核心合成功能',
      '支持在设置页在线拉取模型列表与连通性测试',
    ],
    codePath: 'backend/app/services/text/llm.py',
    routeTo: { name: 'settings', query: { tab: 'llm' }, label: '配置云端 LLM' },
  },
  sqlite: {
    id: 'sqlite',
    layer: 'store',
    layerLabel: '存储与交付层 · Persistence',
    title: 'SQLite 关系数据库',
    subtitle: 'SQLAlchemy 2.0 · 8 张核心表',
    tone: 'plum',
    summary: '零外部数据库依赖的单文件存储，作为文稿、片段、音色、词典、音频版本与任务状态的唯一真相源。',
    details: [
      '核心表：voices、voice_references、projects、segments、segment_audios、jobs、job_items、pronunciation_entries',
      '发音词典以数据库为准，JSON 仅作导入/导出交换格式，避免双源漂移',
      '支持定时自动备份与一键手动快照（配合 scripts/restore.py 安全恢复）',
    ],
    codePath: 'backend/app/models/__init__.py',
    routeTo: { name: 'system', label: '管理数据备份' },
  },
  storage: {
    id: 'storage',
    layer: 'store',
    layerLabel: '存储与交付层 · Persistence',
    title: '本地文件仓库 storage/',
    subtitle: '音色 · 多版本音频 · 备份 · 日志',
    tone: 'plum',
    summary: '按职责分层存放运行时二进制资产（不入 Git），支撑版本回退、缓存复用与灾备归档。',
    details: [
      'voices/ 保存校验后的 8–15 秒参考录音及逐字稿',
      'audio/ 按片段与版本保存 raw 与 processed 双份音频文件',
      'backups/ 按保留策略自动轮转归档，可选是否包含可重新生成的音频',
    ],
    codePath: 'storage/',
    routeTo: { name: 'settings', query: { tab: 'backup' }, label: '配置自动备份' },
  },
  exportPkg: {
    id: 'exportPkg',
    layer: 'store',
    layerLabel: '存储与交付层 · Persistence',
    title: '标准化交付包',
    subtitle: 'dubdesk.export v1 · JSON Schema',
    tone: 'pine',
    summary: '面向下游剪辑工程、课件视频合成与播放器的稳定文件契约，解耦 DubDesk 内部数据库结构。',
    details: [
      '包含整篇 audio.wav、按页时间轴 manifest.json、UTF-8 subtitles.srt 与分段音频 segments/',
      '附带机器可读的 shared/export.schema.json（JSON Schema 2020-12）供下游校验',
      'MCP 模式可生成带随机密钥的 24 小时一次性下载地址 /mcp/exports/…',
    ],
    codePath: 'shared/export.schema.json',
    routeTo: { name: 'projects', label: '前往导出交付包' },
  },
}

export const DEGRADATION_RULES: DegradationRule[] = [
  { capability: '语速控制', fallback: 'FFmpeg atempo 后处理变速', effect: '保持原音高不变，平滑调速' },
  { capability: '原生停顿', fallback: '后处理按 pause_after_ms 插入静音', effect: '时间轴毫秒级精准可控' },
  { capability: '情绪 / 风格', fallback: '匹配该音色下同风格参考片段', effect: '零样本克隆最稳妥的语气控制' },
  { capability: '拼音标注', fallback: '保留原词并打「读音未控制」提醒', effect: '自动进入人工试听列表防漏网' },
]

export const QC_LAYERS: QcLayerSpec[] = [
  {
    level: 'L1',
    title: '音频声学指标快筛',
    subtitle: '毫秒级纯计算 · 零额外推理成本',
    cost: '成本 ≈ 0',
    tone: 'amber',
    checks: ['空音频 / 极短异常截断检测', '语速异常（< 1.5 或 > 9 字/秒）', '静音占比超过 50% 判定失败', '峰值削波自动标记提示'],
    catches: '明显模型崩坏、漏读大段、静音截断',
    action: '严重项直接判定未通过并进入换 Seed 重试',
    codePath: 'backend/app/services/audio/processing.py',
  },
  {
    level: 'L2',
    title: 'FunASR 语音转写回检',
    subtitle: '无声调拼音对齐 · 自动换 Seed 重试闭环',
    cost: '每段 1 次 CPU 识别',
    tone: 'coral',
    checks: [
      '独立子进程运行 Paraformer-zh 转写合成音频',
      '双方统一转为无声调拼音后用 difflib 逐音节对齐',
      '过滤同音字与写法差异（「UBE」vs「U B E」、「2」vs「二」）',
      '连续 2+ 字不同、字母错读或差异 > 10% 判定未通过',
    ],
    catches: '漏字、多字、卡顿重复、英文字母错读或吞读',
    action: '自动换种子（每次 +1）重新合成，默认最多 3 次、可在设置中调整；保留全部版本并自动选最优版本',
    codePath: 'backend/app/services/qc/compare.py',
  },
  {
    level: 'L3',
    title: '多音字与密集字母风险提示',
    subtitle: '弥补 ASR 查不出声调的盲区',
    cost: '纯本地轻量模型 · 仅 ~2% 命中率',
    tone: 'indigo',
    checks: [
      '基于 CPP 数据集统计生成 195 个高频易错多音字表（polyphones.tsv）',
      '结合 pypinyin 词库与 g2pM（纯 NumPy，约 97% 准确率）按上下文预测',
      '只在「应读较少见读音」且尚未锁定时提示，自动忽略轻声噪音',
      '额外标记连续 4 个以上字母密集处提醒复核',
    ],
    catches: '声调错误、语境多音字误读、密集字母缩写',
    action: '编辑页荧光笔标出并附带「一键锁定」按钮，已锁定后自动静默',
    codePath: 'backend/app/services/qc/risk.py',
  },
]

export const TECH_GROUPS: TechGroup[] = [
  {
    id: 'frontend',
    title: '前端工作台',
    subtitle: '轻量、零框架臃肿、强类型契约',
    tone: 'pine',
    items: [
      { name: 'Vue 3', version: '^3.5', role: '组合式 API 与响应式工作台界面' },
      { name: 'TypeScript', version: '~5.9', role: '全链路静态类型约束' },
      { name: 'Vite', version: '^8.4', role: '极速开发代理与静态产物构建' },
      { name: 'Vue Router', version: '^5.6', role: 'Hash 路由，单机托管免服务器回退' },
      { name: 'openapi-typescript', version: '^7.13', role: '由 shared/openapi.json 自动生成 API 类型' },
      { name: '原生 CSS 变量系统', role: '零第三方 UI 库，完整浅色/深色双主题' },
    ],
    rationale: '省去重型组件库，整个前端仅有 vue 与 vue-router 两个运行依赖，构建快、包体轻、样式高度统一。',
  },
  {
    id: 'backend',
    title: '后端服务与协议',
    subtitle: '单机免运维、双协议接入',
    tone: 'indigo',
    items: [
      { name: 'Python 3.12 + FastAPI', version: '>=0.115', role: 'REST API、生命周期调度与静态托管' },
      { name: 'Pydantic v2', version: '>=2.7', role: '请求/响应校验与 OpenAPI 唯一来源' },
      { name: 'SQLAlchemy 2.0 + SQLite', version: '>=2.0', role: '零外部数据库依赖的关系型持久化' },
      { name: 'Uvicorn', version: '>=0.30', role: 'ASGI 高性能服务运行时' },
      { name: 'MCP Python SDK', version: '>=2.3', role: 'Streamable HTTP 协议暴露 AI 协作工具' },
      { name: 'httpx', version: '>=0.27', role: '可选云端 LLM 异步/同步客户端' },
    ],
    rationale: '面向单机 GPU 工作站场景，不引入 Redis/Celery/PostgreSQL 等重型运维组件，一个进程即可全功能运行。',
  },
  {
    id: 'nlp',
    title: '文本与语言处理',
    subtitle: '通用靠成熟库，领域靠可查证规则',
    tone: 'amber',
    items: [
      { name: 'WeTextProcessing (wetext)', version: '>=0.2', role: '日期、时间、金额、电话等通用中文规范化' },
      { name: '学科规则表 (TSV)', role: 'config/text_rules/ 维护国标单位、希腊字母与数学符号读法' },
      { name: 'g2pM', version: '>=0.1.2', role: '纯 NumPy 语境多音字预测，CPP 集准确率 ~97%' },
      { name: 'pypinyin', version: '>=0.51', role: '拼音转换、词库优先匹配与 ASR 拼音对齐' },
      { name: 'CPP 多音字数据集', role: '离线统计生成 195 个高频易错多音字提示表' },
    ],
    rationale: '通用写法不重复造轮子，公式/电学单位绝不交给通用库乱猜；所有读法均保留国标或教材出处。',
  },
  {
    id: 'audio',
    title: '本地语音与音频引擎',
    subtitle: '子进程隔离、广播级响度统一',
    tone: 'coral',
    items: [
      { name: 'IndexTTS-2.5', role: '本地零样本声音克隆引擎（CUDA，RTF ~0.71，显存 ~6 GB）' },
      { name: 'FunASR Paraformer-zh', role: '独立环境 CPU 语音识别，驱动第 2 层自动质检' },
      { name: 'FFmpeg', role: '音频转码、atempo 保音高变速与格式封装' },
      { name: 'pyloudnorm + soundfile', role: '单段 -16 LUFS 响度标准化与 -1 dBFS 峰值限制' },
      { name: 'NumPy', version: '>=1.26', role: '波形静音裁剪、停顿拼接与声学指标计算' },
    ],
    rationale: '将重依赖的 TTS/ASR 模型关进独立子进程，主服务保持干净轻量，且空闲时可彻底回收 GPU 显存。',
  },
  {
    id: 'contract',
    title: '契约与工程质量保障',
    subtitle: '单一真相源与金标回归测试',
    tone: 'plum',
    items: [
      { name: 'shared/openapi.json', role: '后端 Pydantic 导出，前端自动同步类型零手写' },
      { name: 'shared/export.schema.json', role: 'JSON Schema 2020-12 定义 dubdesk.export v1 交付标准' },
      { name: 'pytest 回归测试套件', role: '覆盖 API、MCP、引擎、质检、导出与运维流程' },
      { name: 'WeText + 金标语料集', role: '80 条公开用例 + 工科公开回归集 + 本地私有回归集' },
    ],
    rationale: '任何规则微调都必须过金标语料回归，确保修复一个公式读法不会破坏已校对过的历史讲稿。',
  },
]

export const DB_TABLES: DbTableSpec[] = [
  { name: 'projects', role: '文稿主表', keyFields: 'title · subject · mode · voice_id · engine_id' },
  { name: 'segments', role: '结构化片段', keyFields: 'idx · text · style · speed · pause_after_ms · pronunciations' },
  { name: 'segment_audios', role: '多版本音频与缓存', keyFields: 'cache_key · seed · raw_path · processed_path · duration' },
  { name: 'voices', role: '声音音色档案', keyFields: 'name · engine_id · default_speed · consent_note' },
  { name: 'voice_references', role: '多风格参考录音', keyFields: 'audio_path · transcript · style · duration · is_default' },
  { name: 'jobs / job_items', role: '生成任务与子项', keyFields: 'status · total · done · failed · error' },
  { name: 'pronunciation_entries', role: '发音词典唯一源', keyFields: 'kind (pinyin/reading) · word · pinyin · priority' },
]

export const EXPORT_TREE: ExportTreeItem[] = [
  { path: '<文稿标题>_交付包.zip', desc: 'dubdesk.export v1 标准化交付包', indent: 0, isDir: true },
  { path: 'manifest.json', desc: '整篇元信息、按页 sections 时间轴、每段起止秒数与质检态', indent: 1 },
  { path: 'audio.wav', desc: '整篇拼接音频（单声道 16-bit PCM，-16 LUFS，含句间停顿）', indent: 1 },
  { path: 'subtitles.srt', desc: 'UTF-8 字幕（显示原文写法，超 28 字自动按句内标点拆分）', indent: 1 },
  { path: 'segments/', desc: '独立分段音频目录（不含句后停顿，供精细剪辑微调）', indent: 1, isDir: true },
  { path: '001.wav · 002.wav · …', desc: '与 manifest.json 中 segments[].file 一一对应', indent: 2 },
]
