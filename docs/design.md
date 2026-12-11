# DubDesk 开发设计文档

| 项目 | 内容 |
| --- | --- |
| 文档版本 | V1.1（在 V1.0 方案基础上合并评审意见） |
| 项目类型 | 本地部署的 AI 配音系统（声音克隆 + 智能文本预处理） |
| 架构 | 服务端（API 服务 + 本地推理引擎）+ Web 客户端，单仓库，局域网访问 |
| 服务端运行要求 | 带 NVIDIA GPU 的主机（当前环境：Windows 11 + RTX 4070 SUPER 12 GB） |
| 客户端运行要求 | 任意现代浏览器（当前环境：MacBook Air） |

---

## 1. 项目概述

### 1.1 定位

输入文稿文本，经云端 LLM 预处理（断句、语气、停顿、读音），再由服务端本地 TTS 模型用克隆的音色生成语音，最后在 Web 客户端里试听、修改、重生成和导出。

不做：PPT 解析、PPT 生成、视频合成、本地 LLM、多 GPU、分布式队列、多用户权限、公网服务。

### 1.2 核心原则

1. **TTS 推理完全本地**，不依赖云端 TTS。
2. **文本预处理可用云端 LLM，但必须可关闭**；关闭后走纯规则流程，系统照样能用。
3. **不改知识内容**：公式、数值、单位、结论不得被 LLM 改动，由程序校验，而不是靠提示词承诺。
4. **客户端不绑定模型**：客户端只认识统一的语音控制协议和模型「能力表」；换模型只改服务端推理引擎适配器与配置。
5. **确定性优先**：数字、公式、单位读法由规则实现；人工词典优先级最高。
6. **不按操作系统划分代码**：只划分「服务端 / Web 客户端」；操作系统只是部署环境，服务端代码应能在 Windows 与 Linux 上运行。

### 1.3 评审后相对 V1.0 的主要变化

| 变化 | 原因 |
| --- | --- |
| 新增「阶段 0：模型能力验证」 | 情绪、语速、多音字控制能否实现取决于模型，必须先实测 |
| 引擎适配器增加 `capabilities()` | 模型不支持的控制项自动降级，前端据此置灰 |
| 音色 = 多段 8–15 秒参考片段（带风格标签） | 零样本克隆用短参考；按风格选参考片段是最可靠的语气控制 |
| 发音词典以数据库为准，JSON 仅作导入/导出 | 避免两份数据源不一致 |
| 数字/公式规范化改为规则实现 | 结果确定、可单元测试 |
| LLM 输出增加 Schema 校验 + 忠实度校验 | 把「不改内容」从原则变成程序检查 |
| 片段音频版本化 + 参数哈希缓存 | 重生成可对比、可回退；未改动片段不重复推理 |
| 新增 projects（文稿）实体 | 理清文稿、片段、生成任务的关系 |
| API 协议由 FastAPI 自动生成 OpenAPI，前端生成 TS 类型 | 不手写两份定义 |
| 预处理与 GPU 推理分离 | 网络 IO 不阻塞 GPU 队列 |
| 新增 ASR 回检（阶段 4） | 自动发现漏字、重复、乱读 |
| 按「服务端 / Web 客户端」划分，不按 Windows / Mac 划分 | 操作系统只是当前部署环境 |
| 明确部署细节 | 纯英文路径、开机自启、防火墙、固定 IP、禁止睡眠 |

---

## 2. 系统架构

```
 Web 客户端（任意设备的浏览器）
 ┌───────────────────────────┐
 │ Vue 3 工作台               │
 │ 文稿编辑 / 片段校对 / 音色  │
 │ 任务进度 / 试听 / 导出      │
 └─────────────┬─────────────┘
               │ 局域网 HTTP（同源，Cookie 口令）
               ▼
 服务端（GPU 主机）
 ┌──────────────────────────────────────────┐
 │ API 服务（FastAPI）                        │
 │  ├─ 文本流水线：规范化 → 词典 → 断句        │
 │  │     └─(可选) 云端 LLM + 忠实度校验 ──────┼──► 云端 LLM API
 │  ├─ 项目 / 片段 / 音色 / 词典 管理          │
 │  ├─ 生成队列（GPU 串行推理 + 回检流水线）    │
 │  │     └─ TTS 引擎适配器 ── 本地模型（CUDA） │
 │  ├─ 音频后处理：响度、停顿、拼接、导出       │
 │  └─ SQLite + storage/                      │
 │ 同时托管前端静态文件 frontend/dist          │
 └──────────────────────────────────────────┘
```

- LLM 密钥只存在服务端 `.env`，浏览器拿不到。
- Web 客户端与 API 同源（构建产物由服务端托管），无需 CORS。开发期可在任意机器运行 Vite 开发服务器，用代理把 `/api` 转到服务端。

---

## 3. 仓库组织

单仓库 `dubdesk`：

```
dubdesk/
├── backend/                 # 服务端：API 服务 + 推理引擎（Python 3.12 / FastAPI）
│   ├── app/
│   │   ├── main.py          # 入口：路由、静态文件、生命周期
│   │   ├── api/             # 路由（health, auth, voices, projects, segments, jobs, dictionary, audio）
│   │   ├── core/            # 配置、数据库、鉴权
│   │   ├── models/          # ORM 表
│   │   ├── schemas/         # 请求/响应模型（OpenAPI 的唯一来源）
│   │   ├── engines/         # TTS 适配器：base / mock / 具体模型
│   │   ├── services/
│   │   │   ├── text/        # 规范化、断句、词典、LLM、忠实度
│   │   │   ├── audio/       # 后处理、拼接、导出
│   │   │   └── generation/  # 生成调度、缓存、版本
│   │   └── workers/         # GPU 队列
│   ├── tests/
│   ├── requirements.txt
│   └── .env.example
├── frontend/                # Web 客户端（Vue 3 + TypeScript + Vite）
├── shared/openapi.json      # 由后端导出，前端据此生成类型
├── scripts/                 # 安装、启动、导出 OpenAPI、模型评测
├── storage/                 # 运行时数据（不入库）
└── docs/
```

`storage/` 下：`models/`（权重）、`voices/`（参考音频）、`audio/`（生成结果，按片段版本存放）、`exports/`、`database/`、`logs/`。

---

## 4. 核心模块

### 4.1 文本流水线

```
原始文稿
  → 清理（全半角、空白、不可见字符）
  → 读法替换（词典中的「读法替换」词条，先于规则生效）   [确定性]
  → 规则规范化（数字、公式、单位、符号 → 可读中文，按学科） [确定性]
  → 多音字标注（词典中的「多音字拼音」词条，最长匹配）     [确定性]
  → 断句：规则断句；或 LLM 语义断句 + 语气/停顿标注       [可选云端]
  → 忠实度校验（LLM 模式下）
  → 结构化片段（可人工逐段修改）
```

**两种模式**

- **保守模式**：只调整断句、标点、停顿、读音，正文逐字保留。
- **自然口语模式**：允许把书面语改为口语，但公式、数值、单位、术语不可变。

**忠实度校验**（LLM 输出后自动执行，结果展示在片段旁）：

1. 输出必须通过 JSON Schema；失败重试 2 次后回退到规则断句。
2. 原文中的数字、字母变量、公式符号集合必须在输出中完整出现。
3. 保守模式下，去除标点后的拼接文本必须与原文一致；自然模式下计算字符覆盖率，低于阈值则标红提醒。
4. 长文本按段落分块调用，块边界不跨句。

**规则规范化**（`services/text/normalizer.py`）采用「通用写法用现成库 + 领域写法自己写规则」的分工：

| 层 | 负责 | 实现 |
| --- | --- | --- |
| 通用写法 | 日期、时间、金额、电话、IP、编号 | [wetext](https://github.com/wenet-e2e/WeTextProcessing)（WeTextProcessing 运行时，Apache-2.0）；只把识别出的片段交给它，因为它处理公式、电学单位、型号会出错，还会把孤立小数误判为日期 |
| 领域写法 | 公式与运算符、分数与括号、上下标、数字范围、型号与标准号逐位读、字母符号逐字母读、函数名 | 项目规则（上下文判断，例如 3m 是「三米」还是「3 乘 m」） |
| 读法数据 | 单位、希腊字母与数学符号 | `config/text_rules/units.tsv`、`symbols.tsv`；单位表合并了 WeTextProcessing 的单位数据。只改数据不用改代码 |

**内容领域**：文稿有「内容领域」设置（通用 / 数学 / 电学），同一符号按学科取读法，例如 `∥` 在数学读「平行于」、在电学读「并」；`Ω` 在电学读「欧」（单位）、在数学读「奥米伽」（字母）。`symbols.tsv` 的「学科」列为空表示所有学科通用，填写的行覆盖通用读法。

**读法数据须查证**：项目自己维护的读法（符号表、单位表、词典种子）都要有可查的出处，写在数据的「来源」列或备注里，不以某个人的录音为准。当前出处：

| 数据 | 出处 |
| --- | --- |
| 希腊字母 | 全国科学技术名词审定委员会译名（[维基百科：希腊字母](https://zh.wikipedia.org/wiki/希腊字母)），如 τ 读「陶」、λ 读「拉姆达」、μ 读「谬」 |
| 单位 | GB 3100—1993、GB 3102.5—1993（全文见维基文库）；WeTextProcessing 单位表 |
| 数学符号 | [维基百科：数学符号表](https://zh.wikipedia.org/wiki/数学符号表) 与大陆中学教材读法 |
| sin、cos、tan 读英文 | 没有标准出处，按课堂惯例，已在代码中注明 |

没有可靠出处的读法不加入数据，交给模型或人工校对。

不能可靠判断的写法保留原样，并对规范化后残留的任何非常规字符给出「待校对」提示。文稿中独占一行的结构标记（`【第 1 页】`、`《标题》`）在清理阶段去掉，不朗读。

**测试集**：

- WeTextProcessing 公开用例（`tests/data/wetext/`，80 条），覆盖通用写法；有意不同的约定在测试中注明原因。
- 公开回归集（`tests/data/golden_public.tsv`），自编例句，覆盖电工电子、数学、物理、化学、日常数字等场景中的符号、单位、字母缩写、公式与范围，期望读法逐条人工审核。
- 本地回归集（`tests/data/golden_local.tsv` 等，不入库，存在时自动加入测试）：可放自己真实文稿中的片段，用来防止规则改动影响已校对过的读法。
- 多音字：CPP 数据集（g2pM，Apache-2.0，约 9.9 万句标注例句）用于生成多音字提示表（见 4.7 自动质检）；修订版 CVTE-Poly 可用于以后评估。

### 4.2 发音词典

- 数据库表为唯一数据源，支持导入/导出 JSON。默认词典为空：常见词的多音字由模型按上下文判断，词典只收模型容易读错、又会反复出现的词（专业术语、人名地名、行业读法）。标注有代价（被标的字失去汉字上下文、声调被锁定），所以不预置大量词条。
- 词条分两类：
  - **多音字拼音**（`kind=pinyin`）：带声调数字的拼音，空格分隔，如 `重根 → chong2 gen1`。生成时只给多音字加标注。
  - **读法替换**（`kind=reading`）：规范化之前把整词换成要读的文字，用于术语、缩写、英文词，如 `HOLD → hold`、`Modbus → mod bus`。英文词按完整单词匹配（`IC` 不会命中 `ICBO`），替换结果不再经过规则改写。
- 按词做**最长匹配**，不按单字替换（「重根」与「重要」中的「重」不同）。
- 每个词条在备注中写明读法出处；种子词条同样如此。
- 优先级：人工词典 > 规则 > LLM 判断。
- 引擎支持拼音输入时，把词条读音写入合成文本；不支持时记为「无法控制」，在片段上提示人工试听。

### 4.3 结构化片段协议

```json
{
  "index": 0,
  "text": "同学们，今天我们学习一元二次方程。",
  "source_text": "同学们，今天我们学习一元二次方程。",
  "style": "explanation",
  "emotion": "calm",
  "speed": 1.0,
  "pause_after_ms": 500,
  "pronunciations": [{"word": "重根", "pinyin": "chong2 gen1"}],
  "warnings": []
}
```

`style` 取值：`explanation` 讲解、`question` 提问、`emphasis` 强调、`example` 举例、`reasoning` 推导、`summary` 总结。

### 4.4 TTS 引擎适配器

```python
class TTSEngine(ABC):
    id: str
    def capabilities(self) -> EngineCapabilities: ...
    def load(self) -> None: ...
    def unload(self) -> None: ...
    def synthesize(self, req: SynthesisRequest) -> SynthesisResult: ...
```

`EngineCapabilities` 声明：是否支持情绪控制（文本/向量/参考音频）、语速、拼音标注、原生停顿、采样率、建议参考时长、最大单次文本长度。

**降级规则**（由 `services/generation` 统一执行，适配器无需关心）：

| 控制项 | 引擎不支持时 |
| --- | --- |
| 语速 | 后处理变速（ffmpeg `atempo`，保持音高） |
| 停顿 | 后处理插入静音 |
| 情绪/风格 | 选用该音色中风格匹配的参考片段 |
| 拼音 | 不处理，片段打「读音未控制」提示 |

首版内置 `mock` 引擎（生成合成音，不需要 GPU），用于前后端联调和自动测试。真实模型在阶段 0 选定后接入。

### 4.5 音色

- 一个音色 = 若干条参考片段，每条：音频（建议 8–15 秒、干净、无背景音乐）、逐字稿、风格标签、是否默认。
- 建议录制：平稳讲解 ×2、强调 ×1、提问 ×1、总结 ×1。
- 记录**授权说明**（谁的声音、授权范围、日期）。
- 上传时校验：格式、时长范围、采样率、削波、静音比例。

### 4.6 生成与任务

- **文稿（project）** 包含多个**片段（segment）**；每次「生成」建立一个 **job**，包含若干片段的合成。
- 每个片段的每次合成产生一个**音频版本（segment_audio）**，保留历史，可设为当前版本。
- **缓存键** = 哈希（引擎 ID + 引擎版本 + 参考片段 + 最终合成文本 + 语速 + 情绪 + 拼音）。命中则直接复用。
- **队列**：一个 GPU 工作线程串行合成；质检（ASR 回检，默认 CPU）交给单独的质检线程，GPU 合成下一段时同时回检上一段。
  回检不通过要重试的片段插到队首优先重新合成；一段的所有尝试都质检完，挑最好的版本，这一项才算完成。
  预处理（LLM）在请求线程/线程池中执行，不进 GPU 队列。
- **崩溃恢复**：启动时把 `running` 的 job/片段重置为 `queued`。
- job 状态：`queued` → `running` → `completed` / `failed` / `cancelled`；片段状态：`pending` / `queued` / `running` / `done` / `failed`。
- 进度：前端轮询 `GET /api/v1/jobs/{id}`（首版），后续可加 SSE。

### 4.7 音频后处理

- 保留引擎原始输出；后处理结果另存。
- 响度标准化到 -16 LUFS（单段），峰值限制 -1 dBFS。
- 首尾静音裁剪，按 `pause_after_ms` 插入句间停顿。
- 导出：WAV（默认）/ MP3；整篇拼接导出 + 分段 ZIP 导出；**交付包**（整篇音频 + 按页时间轴清单 manifest.json + SRT 字幕 + 分段音频），供剪辑和其他项目依赖，格式是 DubDesk 自己定义的稳定标准，见 [export-format.md](export-format.md)。
- 校对按页：原文里独占一行的 `【第 N 页】` 标记把片段列表分成页（与交付包的 sections 一致），每页显示段数和待试听数，可「从本页连播」，播到页尾停下，方便对着课件逐页校对。
- 检测：异常静音、时长与字数比异常（疑似吞字/重复）。
- 阶段 4：自动质检，让用户只听可疑的片段（见下文）。

**自动质检（阶段 4）**：目标是不必逐段全听，由系统挑出可疑片段。

| 层 | 检查 | 能发现 | 成本 |
| --- | --- | --- | --- |
| 1. 音频指标 | 语速（字/秒）、异常静音、削波、时长与字数比 | 明显崩坏、截断 | 几乎为零（已有部分） |
| 2. ASR 回检 | FunASR 转写后与合成文本逐字对齐；比较前统一转拼音，过滤同音字、写法差异（「U B E」与「UBE」、「二」与「2」）；只报读音不同的位置并高亮 | 漏字、多字、重复、字母读错 | 每段一次识别 |
| 3. 风险提示 | 标出多音字、字母公式密集处 | 声调与多音字（ASR 查不出） | 几乎为零 |

未通过第 2 层的片段（含单字差异 minor）自动分级重试，通过即停，最多 3 次（`QC_MAX_RETRIES`，网页「设置」可改），仍不过才交给人工（`qc/retry.py`）：
第 1 次只换随机种子；之后差异落在逐个念的字母串附近时，依次换写法——字母串与汉字间加空格、字母用连字符连接、字母串前加逗号停顿
（只动空格和标点，不影响 ASR 比对，也不改内容；用了哪种记在版本的 `qc.variant`，实际文本见 `synth_text`）。
换写法只在重试时、只针对出了问题的位置试，结果仍由回检把关，所以下面说的连字符副作用不会被放行。
用完次数仍不通过时，按差异给出改法建议（`qc.advice`：生僻字用 readings 换同音字、缩写前后加字隔开等），MCP 和导出清单都带上。试用中字母读两遍这类偶发错误换一两次种子就好；每次都不过的多半是系统性问题，换种子和改措辞都没用。例如「D I A C 的」总把 C 读两遍：IndexTTS 把英文转小写后切词，空格分开时是四个孤立字母，紧跟「的」时容易在最后一个字母上卡住；连写 DIAC 又被切成 di + ac 当单词读，会吞字母。解决办法是在发音词典加读法替换 DIAC → D-I-A-C（连字符连接，试用 4/4 通过，字母段时长 0.9–1.0 秒，与老师原声相当；顿号也能读对但偏慢，1.1–2.2 秒）。连字符不作为通用规则：PNPN 加连字符后会连读成近似「偏偏」，只给出过问题的缩写加。工作台显示汇总，例如「40 段：36 段通过，3 段重试后通过，1 段待确认」。

实现（`services/qc/`）：

- **第 1 层** `audio/processing.audio_check`：几乎为空、语速异常（< 1.5 或 > 9 字/秒）、静音超过一半算严重，直接判未通过并重试；削波只提示。
- **第 2 层** `qc/compare.py` + `qc/asr.py`：FunASR Paraformer-zh 跑在独立环境的子进程里（默认 CPU，见 [engines/funasr.md](engines/funasr.md)）。双方转成不带声调的拼音后用 difflib 对齐；连续两个以上的字不同、字母不同或差异超过 10% 判未通过，零散单字差异记为 minor：同音字已被过滤，剩下的都是真错，同样重试，重试后仍在就待人工确认（多出的「啊、嗯」填充音不计入）。重试的所有版本都保留，选最好的作为当前版本。
- **第 3 层** `qc/risk.py` + `qc/reading.py`：多音字表 `config/text_rules/polyphones.tsv` 由 `scripts/build_polyphones.py` 从 CPP 数据集生成（第二常见读音不少于 5%，195 字）。按上下文预测每个多音字应读什么：在 pypinyin 词库词里按词，否则用 g2pM（Apache-2.0，只依赖 numpy，CPP 测试集约 97%）。只在「应读较少见读音」时提示（TTS 最容易读成常见读音），提示写明应读什么；只差轻声的不提示（左边 bian5 与 biān：模型按上下文会读轻，锁成轻声反而读怪）；pypinyin 单字读音作第二意见，不一致时把两种读音都列出。每条提示附带「一键锁定」的片段级标注（多音字和相邻字组成词，只锁这一处）。词典或片段上已锁定读音的位置不提示（试用中 AI 锁定 29 个词产生 36 条「请确认」，淹没了真正要听的片段）。本地真实文稿回归集中约 2% 的句子有提示（旧规则约 12%）。另外标出连续 4 个以上的字母。
- **附带记录**（不参与结论）：每个字的时间（ASR 时间戳对齐，导出 `words` 和字幕切分用）、声学测量（停顿里的换气声、句末音高变化，
  校准后发现跨音色误报太多，只记录）、与参考录音的说话人相似度（CAM++，设置里开启，偏低时提醒试听）。见 [engines/funasr.md](engines/funasr.md)。
- 片段的质检结论：通过 / 重试后通过 / 待确认 / 已确认（人工点「确认无误」）/ 未回检（未启用 ASR）。工作台可「只看需要试听的」：待确认、未回检和有风险提示的片段。
- 试听进度：听过没问题就点「听过了」（待确认的点「确认无误」），片段从待听里去掉，「还剩 N 段」随之减少；重新生成或换版本后自动回到待听。
- 待重新生成：片段改过（文字、读音、语气、语速、音色、引擎）后，按当前设置算出的缓存键和当前音频的不同，标为「待重新生成」。「生成 N 段」只生成没有音频或待重新生成的片段，已经是当前设置生成的片段（包括人工选的版本、已确认听过的）保持不动；导出时如有待重新生成的片段会先提醒。
- 单段重新生成：改完让音频变旧时，提示条上直接带「重新生成」。同一文稿里不同片段的任务可以同时排队（按顺序执行），只有正在排队或生成的片段锁定编辑；和进行中任务重叠的片段、整篇生成仍会被拒绝。从片段上点的重新生成完成后自动展开版本列表、播放新音频，并把原来的音频标为「上一版」，可一键「用回上一版」。
- 试听快捷键（编辑页，焦点不在输入框时）：空格 播放 / 暂停，回车 标为听过并播下一段，J / K 下一段 / 上一段，R 重新生成当前段，? 显示说明。当前段有描边；配合「只看需要试听的」可以一路回车听完。
- 片段卡片：语速、段后停顿、读音标注收在「语速 · 停顿」按钮里（停顿有 300/600/1000 毫秒档位）；左边框标状态（红 = 失败或待确认，黄 = 待重新生成，绿 = 需要试听）。改文字后显示「已保存 · 撤销」。
- 原文：页码标记须独占一行，写在句子里的会当场提醒；片段和原文逐字对齐算覆盖率（`source_check`），保守模式下低于 85% 提示「片段只对上原文的 N%」。
- 文稿列表按进度筛选：未分段 / 待生成 / 待试听 / 可导出 / 已导出（`GET /projects` 返回 `stale_count`、`listen_count`、`exported_at`；导出 WAV、MP3、交付包或 AI 导出交付包都记导出时间）。
音高曲线判断声调目前不够准，暂不投入。

---

## 5. API（v1）

接口以后端 Pydantic 模型为准，`scripts/export_openapi.py` 导出到 `shared/openapi.json`，前端 `npm run gen:api` 生成 TypeScript 类型。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | /api/v1/health | 健康检查（含 GPU、引擎状态） |
| POST | /api/v1/auth/login | 口令登录，写入 Cookie |
| POST | /api/v1/auth/logout | 退出 |
| GET | /api/v1/engines | 引擎列表及能力表 |
| GET/POST | /api/v1/voices | 音色列表 / 创建 |
| GET/PATCH/DELETE | /api/v1/voices/{id} | 音色详情 / 修改 / 删除 |
| POST | /api/v1/voices/{id}/references | 上传参考片段 |
| DELETE | /api/v1/voices/{id}/references/{ref_id} | 删除参考片段 |
| POST | /api/v1/text/preprocess | 文本预处理（不落库，返回片段草稿） |
| GET/POST | /api/v1/groups | 项目列表（带篇数、片段数、已生成数、已生成时长、最近修改）/ 新建 |
| GET/PATCH/DELETE | /api/v1/groups/{id} | 项目工作台（按顺序的文稿 + 汇总）/ 改名、简介、默认设置 / 删除（文稿保留） |
| PUT | /api/v1/groups/{id}/order | 调整项目里文稿的顺序（须是该项目的全部文稿） |
| POST | /api/v1/groups/{id}/generate | 一键生成：每篇只生成没生成和待重新生成的片段，各建一个任务；返回任务和跳过的文稿 |
| POST | /api/v1/groups/{id}/export | 项目交付包（每篇一个交付包目录 + 整片音频、字幕和 project.json） |
| GET/POST | /api/v1/groups/{id}/dictionary | 项目读音列表 / 新增（只在本项目生效，同一个词优先于全局词典） |
| PATCH/DELETE | /api/v1/groups/{id}/dictionary/{entry_id} | 修改 / 删除项目读音 |
| POST | /api/v1/groups/{id}/dictionary/apply | 用项目读音重新标注本项目里含这些词的已有片段 |
| GET/POST | /api/v1/groups/{id}/roles | 项目共用的角色 / 新建 |
| PATCH/DELETE | /api/v1/groups/{id}/roles/{role_id} | 改名、换音色 / 删除（台词改为旁白） |
| POST | /api/v1/projects/move | 批量移进、移出项目（移进的排在最后） |
| GET/POST | /api/v1/projects | 文稿列表 / 创建（在项目里新建时，没指定的类型、音色、引擎、领域用项目默认） |
| GET/PATCH/DELETE | /api/v1/projects/{id} | 文稿详情（含片段）/ 修改 / 删除 |
| PUT | /api/v1/projects/{id}/segments | 整体替换片段列表 |
| PATCH | /api/v1/segments/{id} | 修改单个片段 |
| POST | /api/v1/projects/{id}/generate | 生成（全部或指定片段），返回 job |
| POST | /api/v1/segments/{id}/regenerate | 单段重生成 |
| GET | /api/v1/segments/{id}/versions | 片段音频版本列表 |
| POST | /api/v1/segments/{id}/versions/{vid}/select | 设为当前版本 |
| GET | /api/v1/jobs/{id} | 任务进度 |
| POST | /api/v1/jobs/{id}/cancel | 取消任务 |
| GET | /api/v1/audio/{version_id} | 片段音频 |
| POST | /api/v1/projects/{id}/export | 整篇导出（wav/mp3/zip） |
| GET/POST | /api/v1/dictionary | 词典列表 / 新增 |
| PATCH/DELETE | /api/v1/dictionary/{id} | 修改 / 删除 |
| POST | /api/v1/dictionary/import · GET /export | 导入 / 导出 JSON |

---

## 6. 数据模型（SQLite）

| 表 | 主要字段 |
| --- | --- |
| voices | id, name, description, engine_id, default_speed, consent_note, created_at |
| voice_references | id, voice_id, audio_path, transcript, style, duration, sample_rate, is_default |
| project_groups | id, name, description, default_voice_id, default_engine_id, default_kind, default_subject, created_at |
| projects | id, title, original_text, mode, voice_id, engine_id, group_id, position（项目里的顺序）, kind, subject, created_at, updated_at |
| segments | id, project_id, idx, text, source_text, style, emotion, speed, pause_after_ms, pronunciations(JSON), warnings(JSON), status, current_audio_id |
| segment_audios | id, segment_id, cache_key, engine_id, engine_version, reference_id, seed, raw_path, processed_path, duration, created_at |
| jobs | id, project_id, status, total, done, failed, error, created_at, finished_at |
| job_items | id, job_id, segment_id, status, error |
| pronunciation_entries | id, word, pinyin, category, note, enabled, priority |
| group_pronunciations | id, group_id, word, kind, pinyin, reading, note, enabled, created_at（项目读音，(group_id, word) 唯一） |

---

## 7. 安全

1. 服务只监听局域网；不做端口映射，不暴露公网。
2. 访问口令存放在 `.env`（`APP_ACCESS_TOKEN`）；登录后以 HttpOnly Cookie 维持会话；也支持 `Authorization: Bearer` 供脚本使用。
3. LLM 密钥只在服务端；`.env` 不入库。
4. 上传限制：参考音频 ≤ 20 MB，仅 wav/mp3/flac/m4a。
5. LLM 预处理可全局关闭；发送前可选脱敏（姓名、电话、学号等模式替换）。
6. 声音克隆须记录授权；不得克隆未授权的声音。
7. 定期备份 `storage/database` 与 `storage/voices`。

---

## 8. 开发阶段与验收

### 阶段 0：模型能力验证（先于业务开发）

- 在服务端主机上分别部署候选模型（当前为 Windows 原生，必要时 WSL2）。候选：IndexTTS 系列、Qwen3-TTS、CosyVoice 系列；**以实际可获取的版本和许可证为准**。
- 用同一组参考片段、同一组测试文本（`scripts/eval/texts.txt`：多音字、公式、提问、强调、长句）评测。
- 输出能力表：克隆相似度（主观打分）、自然度、情绪控制方式、拼音支持、长句稳定性、实时率（RTF）、显存占用、许可证。
- **验收**：选定主模型，写入 `docs/model-evaluation.md`。

### 阶段 1：TTS 核心服务

- FastAPI、SQLite、鉴权、音色管理、mock 引擎 + 主模型适配器、GPU 队列、片段版本与缓存、WAV 导出。
- **验收**：在客户端设备上通过 `/docs`（Swagger）或 curl 完成「建音色 → 建文稿 → 生成 → 下载」；连续 20 个片段生成无异常；服务重启后未完成任务可恢复。

### 阶段 2：文本流水线

- 规则规范化、词典、规则断句、LLM 预处理、忠实度校验、脱敏。
- **验收**：测试集中公式/数值零篡改；数学术语读音正确率达标；长文本（5000 字）可处理；LLM 关闭时流程可用。

### 阶段 3：Web 工作台

- 文稿编辑、片段校对表、音色管理、词典管理、进度、试听、单段重生成、版本切换、导出。
- **验收**：日常操作全部在浏览器中完成，无需命令行。

### 阶段 4：质量与稳定性

- ASR 回检、响度/时长异常检测、显存与速度优化、开机自启、健康监测、备份恢复。
- 已完成：三层自动质检（`services/qc/`）；健康监测（`/system/status`、`services/monitor.py`，网页「系统」页）；
  备份恢复（`services/backup.py`、`scripts/restore.py`，定时自动备份由 `services/maintenance.py` 执行）；
  开机自启（`scripts/autostart.ps1`、`scripts/autostart.sh`）；空闲卸载模型释放显存；每段合成耗时、实时率与任务预计剩余时间。

---

## 9. 部署

详见 [deployment.md](deployment.md)。要点：

- 项目与模型放在**纯英文、无空格路径**（如 `D:\apps\dubdesk`）；设置 `HF_HOME`、`MODELSCOPE_CACHE`、`TORCH_HOME` 到 `storage/models`，避开中文用户目录。
- 开发模式：服务端运行 API；Web 客户端用 `npm run dev`（可在同一台或另一台机器），Vite 代理 `/api` 到服务端。
- 正式模式：服务端构建 Web 客户端并托管 `frontend/dist`；任意设备浏览器访问 `http://<服务端 IP>:8000`，客户端设备无需安装或拉取代码。

---

## 10. 最终体验

打开浏览器 → 粘贴文稿 → 智能预处理 → 逐段校对（读音、语气、停顿）→ 选音色 → 生成 → 查看进度 → 试听、单段重生成、切换版本 → 导出整篇音频。
