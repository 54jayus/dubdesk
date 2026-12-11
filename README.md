# DubDesk

本地部署的 AI 配音工作台：粘贴文稿 → 智能预处理（断句、语气、停顿、读音）→ 用克隆的声音合成 → 自动质检 → 逐段试听、重生成、导出。

适用于教学视频、课程、科普讲解、有声内容等需要「稳定音色 + 准确读音」的场景；对公式、单位、字母符号、多音字的读法做了专门处理。

- **服务端**：API 服务 + 本地 TTS 推理引擎（Python / FastAPI，需要 NVIDIA GPU），同时托管 Web 客户端。
- **Web 客户端**：浏览器中的配音工作台（Vue 3）。任何设备打开浏览器即可使用，无需安装。
- **AI 助手接入（MCP）**：在 Claude Code、Codex、opencode、Cherry Studio 等客户端的对话里直接处理文稿，用客户端现有的模型，无需另配 API。
- **云端 LLM**（可选）：网页里一键预处理用；只做文本理解，语音合成完全在本地。

设计文档见 [docs/design.md](docs/design.md)。其他项目使用配音结果时，按 [交付包格式](docs/export-format.md)（整篇音频 + 按页时间轴 + 字幕）读取。

## 当前进度

| 阶段 | 状态 |
| --- | --- |
| 阶段 0：模型能力验证 | IndexTTS-2.5 已实测（RTF 0.71、显存约 6 GB），已用真实说话人录音复测；文本路线定为「规则规范化 + 词典拼音」；待试听确认音色 |
| 阶段 1：核心服务 | 已完成：鉴权、音色、文稿/片段、GPU 队列、版本与缓存、导出；已接入 IndexTTS-2.5（子进程隔离运行） |
| 阶段 2：文本流水线 | 已完成规则规范化、词典、规则断句、LLM 预处理与忠实度校验、脱敏 |
| 阶段 3：Web 工作台 | 已完成：文稿编辑、片段校对、多音字提示与一键锁定、整体替换可撤销、音色、词典、设置（AI 接入、云端 LLM、质检、备份、口令）、深色模式、进度、试听、版本、导出 |
| 阶段 4：质量与稳定性 | 已完成：三层自动质检（ASR 安装见 [docs/engines/funasr.md](docs/engines/funasr.md)）、运行状态监测、自动备份与恢复、开机自启、空闲释放显存与耗时统计（见 [docs/deployment.md](docs/deployment.md)） |

`mock` 引擎用提示音代替语音，用于在没有 GPU 模型时联调。真实模型安装与启用见 [docs/engines/indextts.md](docs/engines/indextts.md)。

## 快速开始（服务端主机）

需要：Python 3.12、FFmpeg、Node.js 20+（构建 Web 客户端）。

```powershell
git clone https://github.com/<owner>/dubdesk.git
cd dubdesk
.\scripts\install.ps1     # 创建虚拟环境、安装依赖、构建 Web 客户端
                          # 加 -WithAsr 同时安装 ASR 回检环境（可选，见 docs/engines/funasr.md）
                          # 安装时会随机生成访问口令并打印出来（保存在 backend\.env）
.\scripts\start.ps1
```

Linux 上用对应的 shell 脚本：

```bash
./scripts/install.sh      # 加 --with-asr 同时安装 ASR 回检环境
./scripts/start.sh
```

浏览器打开启动时打印的局域网地址（如 `http://192.168.1.100:8000`），输入口令即可使用。API 文档在 `/docs`。

部署细节（防火墙、固定 IP、开机自启、模型缓存路径）见 [docs/deployment.md](docs/deployment.md)。

## 在 AI 对话里处理文稿（MCP）

1. 网页「设置 → AI 接入」，打开开关，按你的客户端复制配置（Claude Code 是一条命令，Codex、opencode 是配置文件片段）。
2. 在对话里说「用 DubDesk 处理文稿《第 3 集》」。AI 会先读取分段规则，再按规则断句、标语气和停顿、提示多音字，写回后网页编辑页自动刷新。
3. 不满意可以在编辑页点「撤销」，恢复替换前的分段。

服务端会校验 AI 写回的内容：保守模式下除标点外不能增删改字，不通过时会指出差异位置让 AI 重写；会删除已生成音频的操作必须先征得你的同意。
生成并试听后，可以让 AI 导出交付包（`export_package`），它会拿到一个 24 小时有效的下载地址，自己下载或发给你在浏览器里打开。
配音按项目开展：首页是项目卡片（篇数、生成进度、已生成时长），点进去是项目工作台，只看这个项目的文稿。工作台里文稿按项目里的顺序排（拖动或菜单里上移、下移调整），顶部汇总进度并指出「下一步」该做哪一篇；可以设项目默认的类型、音色、引擎、内容领域，之后在项目里新建的文稿直接用上；编辑页顶部有「项目 › 项目名 › 第几篇」和上一篇、下一篇，不用退回列表。
整个项目可以一起生成和交付：工作台的「生成全部」按顺序把各篇没生成和改过的片段排进队列（没分段、缺音色的文稿会跳过并说明原因），进度在列表里实时更新；都生成后「导出项目交付包」得到一个 zip，每篇一个目录（和单篇交付包一样），外加整片音频、整片字幕和索引 project.json，格式见 [docs/export-format.md](docs/export-format.md)。AI 也能做这两件事（`generate_group`、`export_group_package`）。
项目里共用的东西也在工作台里管：情景剧的角色在这里配一次音色，各篇都用上；**项目读音**只在本项目生效、同一个词优先于全局「发音词典」，适合这个题材特有的术语和缩写（比如医学科普里的 ECMO、PICC），新加的读音在预处理和编辑片段时生效，已有片段点「用到已有片段」一次性重新标注（变了的片段会显示待重新生成）。AI 可以用 `get_group` 看项目概览（顺序、进度、下一步、角色、项目读音），`update_group` 改简介和默认设置，`add_group_pronunciation`、`apply_group_pronunciations` 加项目读音并用到已有片段。
「全部文稿」里能跨项目查找、勾选多篇一起移动；标题像「剧名·第 1 集」这样带前缀的，可以一键按前缀整理成项目。AI 也能按项目列出文稿、新建项目、移动文稿（`list_groups`、`create_group`、`move_projects`），在项目里新建文稿不指定音色时用项目的默认音色。
情景剧（多角色）：文稿类型选「情景剧」，原文写成「张三：台词」「李四（小声）：台词」，预处理时自动识别角色，名字后括号里的说明不念、当作情绪提示，单独一行的（舞台说明）跳过；没有说话人的句子是旁白，用文稿的音色。每个角色在角色面板里选一个音色，文稿在项目里时角色是项目共用的，各集配一次就行（单独做好的一集移进项目时，同名角色自动合并，以项目里已选的音色为准）；每段可以改说话人。导出的交付包每段带 `speaker`，并列出各角色的音色。AI 也能按角色分段（`set_segments` 每段写 `role`）、查看和设置角色（`list_roles`、`set_role`），规则见 `get_guide(topic="drama")`。
AI 也能新建音色（`create_voice`，授权说明须由你提供）并添加参考录音（`add_voice_reference`）：录音在 DubDesk 服务器上就直接给路径；在 AI 那边的电脑上，它会用 `get_reference_upload_url` 拿一个 1 小时内有效、只能用一次的上传地址，用 curl 上传；很小的文件也可以直接传 base64。
AI 还能改音色的名称、描述、授权说明和默认语速（`update_voice`），以及删除文稿和音色（`delete_projects`、`delete_voices`）；删除不可恢复，须先征得你的同意。语速范围与网页一致（0.5–2.0）。
AI 接入使用独立的令牌（可随时重新生成），拒绝浏览器跨站请求。客户端和服务端不在同一台电脑时，用服务端的局域网地址打开网页再复制配置，地址会自动是局域网地址；在本机复制的，把 127.0.0.1 换成局域网地址。

## 开发

见 [docs/development.md](docs/development.md)。

```powershell
# 服务端
cd backend
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python -m pytest
.\.venv\Scripts\python -m uvicorn app.main:app --reload

# Web 客户端（可在任意机器上，用 VITE_API_TARGET 指向服务端）
cd frontend
npm install
npm run dev
```

## 目录

```
backend/    服务端：API 服务 + 推理引擎适配器
frontend/   Web 客户端
shared/     由服务端导出的 OpenAPI 协议、交付包清单的 JSON Schema
config/     文本规则（符号、单位读法，多音字提示表）
scripts/    安装、启动、导出协议、模型评测
docs/       设计、部署、开发、模型评测文档
storage/    运行时数据（不入库）
```

## 致谢与许可

本项目以 [Apache License 2.0](LICENSE) 发布。

感谢以下开源项目与数据（完整清单与许可证见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)）：

- [IndexTTS](https://github.com/index-tts/index-tts)：语音合成与声音克隆模型。**模型适用 bilibili 模型使用协议**，与本项目的 Apache-2.0 不同，对商用规模和生成内容的用途有限制，使用前请阅读。
- [FunASR](https://github.com/modelscope/FunASR) 与 Paraformer-zh：自动质检中的语音识别回检。
- [WeTextProcessing](https://github.com/wenet-e2e/WeTextProcessing) / [wetext](https://github.com/pengzhendong/wetext)：中文文本规范化；部分单位数据与测试用例取自该项目。
- [g2pM](https://github.com/kakaobrain/g2pM) 的 CPP 数据集：多音字提示表由其统计生成。
- [pypinyin](https://github.com/mozillazg/python-pinyin)：拼音与多音字判断。
- FastAPI、SQLAlchemy、Pydantic、Vue、Vite、FFmpeg 等。

**声音授权**：克隆任何人的声音都必须取得其本人授权，并遵守所在地关于深度合成与声音权益的法律法规。系统在每个音色中记录授权说明。
