# 第三方组件与数据说明

DubDesk 本身以 [Apache License 2.0](LICENSE) 发布。本文列出项目使用或参考的第三方软件、模型和数据，以及各自的许可证。各组件的许可证以其官方仓库为准；下表为编写时（2026-12）核对的结果。

## 1. 随仓库提供的第三方数据

以下数据复制或派生自第三方项目，保留原许可证：

| 文件 | 来源 | 许可证 | 说明 |
| --- | --- | --- | --- |
| `backend/tests/data/wetext/*.txt` | [WeTextProcessing](https://github.com/wenet-e2e/WeTextProcessing) `tn/chinese/test/data/`（提交 03dd854） | Apache-2.0 | 原样复制，作为测试用例 |
| `config/text_rules/units.tsv`（部分行） | WeTextProcessing `tn/chinese/data/measure/units_en.tsv` | Apache-2.0 | 已修改：按国际单位大小写整理，读法与 GB 3100 单位名称核对，并补充了单位 |
| `config/text_rules/polyphones.tsv` | [g2pM](https://github.com/kakaobrain/g2pM) 的 CPP 数据集 | Apache-2.0 | 派生数据：由 `scripts/build_polyphones.py` 统计各字读音占比生成，不含原始例句 |

Copyright 归原作者所有。WeTextProcessing © WeNet 社区；g2pM / CPP © Kakao Brain。Apache-2.0 全文见本仓库 [LICENSE](LICENSE)。

## 2. 服务端 Python 依赖（`backend/requirements.txt`，安装时下载，不随仓库分发）

| 组件 | 许可证 |
| --- | --- |
| [FastAPI](https://github.com/fastapi/fastapi) | MIT |
| [Uvicorn](https://github.com/encode/uvicorn) | BSD-3-Clause |
| [Pydantic](https://github.com/pydantic/pydantic)、[pydantic-settings](https://github.com/pydantic/pydantic-settings) | MIT |
| [SQLAlchemy](https://github.com/sqlalchemy/sqlalchemy) | MIT |
| [python-multipart](https://github.com/Kludex/python-multipart) | Apache-2.0 |
| [NumPy](https://github.com/numpy/numpy) | BSD-3-Clause（部分捆绑组件另有许可） |
| [python-soundfile](https://github.com/bastibe/python-soundfile) | BSD-3-Clause（捆绑的 libsndfile 为 LGPL-2.1） |
| [pyloudnorm](https://github.com/csteinmetz1/pyloudnorm) | MIT |
| [HTTPX](https://github.com/encode/httpx) | BSD-3-Clause |
| [pypinyin](https://github.com/mozillazg/python-pinyin) | MIT |
| [g2pM](https://github.com/kakaobrain/g2pM)（多音字读音预测） | Apache-2.0 |
| [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk)（AI 客户端接入） | MIT |
| [wetext](https://github.com/pengzhendong/wetext)（WeTextProcessing 的运行时） | Apache-2.0 |
| 开发：[pytest](https://github.com/pytest-dev/pytest)、[Ruff](https://github.com/astral-sh/ruff) | MIT |

间接依赖各自遵循其许可证。

## 3. Web 客户端依赖（`frontend/package.json`）

| 组件 | 许可证 |
| --- | --- |
| [Vue](https://github.com/vuejs/core)、[Vue Router](https://github.com/vuejs/router) | MIT（打包进构建产物） |
| 构建工具：Vite、@vitejs/plugin-vue、TypeScript、vue-tsc、openapi-typescript | MIT / Apache-2.0（TypeScript），仅开发时使用 |

## 4. 模型与外部程序（用户自行安装，不随仓库分发）

| 组件 | 许可证 | 注意 |
| --- | --- | --- |
| [IndexTTS](https://github.com/index-tts/index-tts)（语音合成） | 代码与权重适用 bilibili 模型使用协议（Model Use License Agreement） | 使用前请阅读其协议：对商用规模、生成内容的用途（如不得用于训练其他商用模型）等有限制 |
| [FunASR](https://github.com/modelscope/FunASR)（ASR 回检，可选） | MIT | |
| [Paraformer-zh](https://www.modelscope.cn/models/iic/speech_seaco_paraformer_large_asr_nat-zh-cn-16k-common-vocab8404-pytorch) 模型 | Apache-2.0（以模型卡为准） | |
| [PyTorch](https://github.com/pytorch/pytorch) | BSD-3-Clause | |
| [FFmpeg](https://ffmpeg.org/)（音频转换与导出） | LGPL-2.1+ / GPL（取决于编译选项） | 作为外部程序调用，不随项目分发 |
| 云端 LLM（可选） | 按所用服务商的条款 | 只发送文本，可开启脱敏 |

## 5. 读法数据的参考来源

符号表、单位表、词典种子中的读法按下列公开资料查证，只引用读法事实，未复制其文本：

- 全国科学技术名词审定委员会审定名（经维基百科「希腊字母」条目）
- 维基百科「数学符号表」
- GB 3100《国际单位制及其应用》、GB 3102.5《电学和磁学的量和单位》
- 中国大陆中小学数学教材的通行读法

每一行的出处写在数据文件的「来源」列中。

## 6. 声音克隆的授权

本项目只提供工具。克隆任何人的声音都必须取得其本人授权，并遵守所在地关于深度合成、肖像与声音权益的法律法规；生成内容按需标注为 AI 合成。
