# 交付包格式（dubdesk.export v1）

DubDesk 把一篇文稿的配音结果导出为**交付包**：一个 zip，包含整篇音频、时间轴清单、字幕和分段音频。
剪辑工程、课件视频合成、播放器等其他项目只依赖这个格式，不依赖 DubDesk 的数据库或接口。

- 网页：文稿页「交付包」按钮（全部片段生成后可用）。
- 接口：`POST /api/v1/projects/{id}/export?format=package` 下载 zip；
  `GET /api/v1/projects/{id}/timeline` 只返回清单（不打包音频），适合程序先查时间轴。
- AI 助手（MCP）：`export_package` 工具在服务端生成交付包，返回一次性下载地址 `/mcp/exports/…`（地址带随机密钥，24 小时内直接 GET，不需要令牌；关闭 AI 接入后失效）；每篇文稿保留最近 3 个。
- 机器可读的约定：[`shared/export.schema.json`](../shared/export.schema.json)（JSON Schema 2020-12），读取方可以用它校验。

## 包内文件

```
<文稿标题>_交付包.zip
├── manifest.json     时间轴清单（下文）
├── audio.wav         整篇音频：单声道 16 位 PCM，片段之间按设定插入停顿
├── subtitles.srt     字幕，UTF-8
└── segments/
    ├── 001.wav       各片段的音频（与 audio.wav 里对应部分相同，不含之后的停顿）
    └── …
```

## manifest.json

```json
{
  "format": "dubdesk.export",
  "version": 1,
  "generator": "DubDesk 0.1.0",
  "generated_at": "2026-12-06T08:00:00+00:00",
  "project": { "id": 4, "title": "第13课 共射静态分析", "kind": "lecture", "subject": "electrical",
               "mode": "conservative", "voice": { "id": 2, "name": "倪海燕（内部测试）" } },
  "roles": [],
  "audio": { "file": "audio.wav", "sample_rate": 22050, "channels": 1, "duration": 272.083 },
  "subtitles": { "srt": "subtitles.srt" },
  "sections": [
    { "index": 1, "label": "第 1 页", "start": 0.0, "end": 14.62, "segments": [1, 2] },
    { "index": 2, "label": "第 2 页", "start": 14.62, "end": 41.3, "segments": [3, 4, 5, 6] }
  ],
  "segments": [
    { "index": 1, "id": 120, "start": 0.0, "end": 6.84, "pause_after": 0.6,
      "text": "同学们好，欢迎来到今天的微课课堂。", "spoken_text": "同学们好，欢迎来到今天的微课课堂。",
      "speaker": null, "style": "explanation", "section": 1, "file": "segments/001.wav", "qc": "pass" }
  ]
}
```

| 字段 | 说明 |
| --- | --- |
| `format` / `version` | 固定为 `dubdesk.export` / `1`。读取方先检查这两项 |
| `audio.duration` | 整篇时长（秒）。所有时间都是相对 `audio.wav` 开头的秒数，保留 3 位小数 |
| `segments[].start` / `end` | 这一段语音的起止时刻，`end` 不含之后的停顿 |
| `segments[].pause_after` | 之后的停顿秒数，下一段的 `start` = 这一段的 `end` + `pause_after`；最后一段为 0 |
| `segments[].text` | 原文写法（`IBQ=20μA`），用于字幕和显示 |
| `segments[].spoken_text` | 实际朗读的文本（`I B Q等于二十微安`），用于核对读法 |
| `project.kind` | `lecture` 讲课 / `drama` 情景剧（多角色）。`project.voice` 在情景剧里是旁白的音色 |
| `roles` | 情景剧里说过话的角色，按第一次出场排序：`{name, voice, segments}`，`segments` 是这个角色说的片段 `index`；讲课为空数组 |
| `segments[].speaker` | 说这段的角色名（对应 `roles[].name`），旁白和讲课为 `null` |
| `segments[].section` | 所在节的 `index`；原文没有结构标记时为 `null` |
| `segments[].qc` | 质检结论：`pass` 通过 / `retried` 重试后通过 / `review` 待确认 / `confirmed` 人工已确认 / `unchecked` 未回检 |
| `segments[].qc_detail` | 质检详情（新增字段，旧版导出没有，读取方应允许缺省）：`asr`（`heard` 识别文字、`status` pass/minor/fail、`error_rate`、`diffs` 差异，未启用回检为 `null`）、`audio_ok`、`attempts` 合成次数、`advice` 重试用完仍未通过时的改法建议、`warnings`、`hints` 多音字等风险提示、`pronunciations` 读音标注、`readings` 读法替换、`speaker` 与参考录音的说话人相似度（设置里开启后才有）、`acoustic` 声学测量（停顿里的换气声 `breaths`、句末音高变化 `end_pitch`，只记录不参与结论）。`diffs[].start/end` 是 `spoken_text` 里的字符位置，`ignored: true` 的是不计入结论的填充音 |
| `segments[].words` | 可选：每个字（数字、字母串算一项）在整篇里的起止秒数 `{text, start, end}`，`text` 取自 `spoken_text`。来自 ASR 回检的时间戳，读错、漏读的字按前后插值；未启用回检时没有这一项。可做逐字字幕。一段拆成几条字幕时，`subtitles.srt` 也按它切换 |
| `sections` | 原文中独占一行的 `【…】` 标记（如 `【第 3 页】`）切出的节，见下文 |

### 节（sections）：按页时间轴

讲稿里的 `【第 N 页】` 等结构标记不朗读，但决定了课件翻页的位置。导出时 DubDesk 把每个片段与原文对齐，
记下它落在哪个标记之后：

- 各节**首尾相接、覆盖整段音频**：第一节从 0 开始，每节结束在下一节第一段开始的时刻（含中间的停顿），
  最后一节结束在音频末尾。在 `start` 时刻切到这一页即可，不会出现空档。
- 跨页的片段按它开头所在的页计；标记之前的开场白算第一节。
- 自然口语模式改写过、和原文对不上的片段，沿用前一段的页。
- 没有片段的标记不出现，所以 `index` 可能不连续；以 `label` 显示、以 `index` 关联。
- 网页校对用的 `GET /api/v1/projects/{id}` 也返回同样的分页（`sections[].segment_ids`），不含时间。

### 情景剧（kind = drama）

情景剧示例（片段只列出相关字段）：

```json
"roles": [
  { "name": "张三", "voice": { "id": 3, "name": "男声A" }, "segments": [1, 3] },
  { "name": "李四", "voice": { "id": 5, "name": "女声B" }, "segments": [2] }
],
"segments": [
  { "index": 1, "speaker": "张三", "text": "你怎么才来？", "...": "..." },
  { "index": 2, "speaker": "李四", "text": "路上堵车了。", "...": "..." },
  { "index": 3, "speaker": "张三", "text": "算了，开始吧。", "...": "..." },
  { "index": 4, "speaker": null, "text": "两人走进会议室。", "...": "..." }
]
```

`text` 只有台词，不含「张三：」。字幕默认不带说话人，需要时按 `speaker` 自行加上。
这些字段是后来增加的，`version` 仍为 1；旧版导出没有 `kind`、`roles`、`speaker`，按讲课处理。

### 字幕（subtitles.srt）

每段一条或几条：显示原文写法，去掉句末标点；超过 28 字时在句内标点处拆开，按字数在这一段的时间内分配。

## 项目交付包（dubdesk.project-export v1）

一个项目（一部片子的全部文稿）可以整体导出为**项目交付包**：按项目里的顺序，每篇一个目录，目录里就是上文那份完整的单篇交付包；外加把各篇拼起来的整片音频、整片字幕和索引 `project.json`。

- 网页：项目工作台「导出项目交付包」按钮（项目里每篇都全部生成后可用）；旁边的菜单可选整片里篇与篇之间不留空白或空 2 秒，默认空 1 秒。
- 接口：`POST /api/v1/groups/{id}/export?gap_ms=1000` 下载 zip；有没生成完的文稿时返回 400 并列出是哪几篇。
- AI 助手（MCP）：`export_group_package` 工具，返回一次性下载地址，规则同 `export_package`；每个项目保留最近 3 个。

```
<项目名>_项目交付包.zip
├── project.json      索引（下文）
├── full.wav          整片音频：各篇的 audio.wav 按顺序拼接，篇与篇之间空 gap 秒
├── full.srt          整片字幕：各篇字幕按它在整片里的起点平移后合并
├── 01_片头/          第 1 篇的单篇交付包：manifest.json、audio.wav、subtitles.srt、segments/
├── 02_什么是ICU/
└── …
```

目录名是「序号_标题」，序号至少两位，按篇数补零；标题里文件名不能用的字符（`\ / : * ? " < > |`）会去掉。各篇目录里的时间都从这一篇的 0 秒算起，和单独导出这一篇完全一样。

`project.json`：

| 字段 | 说明 |
| --- | --- |
| `format` / `version` | 固定为 `dubdesk.project-export` / `1` |
| `generator` / `generated_at` | 导出程序版本、导出时间（UTC，ISO 8601） |
| `project` | `{id, name, description}`：项目编号、名字、简介 |
| `documents[]` | 每篇一项，按项目里的顺序：`index`（从 1 起）、`id`、`title`、`kind`、`dir`（目录，带结尾 `/`）、`manifest`（这一篇 manifest.json 的路径）、`duration`（秒）、`start` / `end`（在 full.wav 里的起止秒数） |
| `full` | `{audio, subtitles, sample_rate, channels, gap, duration}`：整片音频和字幕的文件名、采样率、声道数、篇间空白（秒）、总时长（秒） |

把某一篇的片段时间换算到整片：片段在这篇里的 `start` + 这篇在 `documents[]` 里的 `start`。

## 版本约定

- 只增加字段时 `version` 不变，读取方应**忽略不认识的字段**。
- 删除、改名或改变已有字段含义时 `version` 加 1，并在本文档写明差异。
