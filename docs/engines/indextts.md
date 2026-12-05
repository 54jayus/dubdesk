# IndexTTS-2.5 引擎

- 仓库：https://github.com/index-tts/index-tts （当前测试版本 v2.5，提交 d9e41aa）
- 权重：ModelScope / HuggingFace `IndexTeam/IndexTTS-2.5`，约 5.1 GB
- 许可：bilibili 模型使用协议（见仓库 LICENSE / LICENSE_ZH.txt）
  - 允许免费使用；月活超 1 亿或年营收超 10 亿元的主体需另行取得书面授权
  - 须保留版权声明与协议副本
  - 生成内容也属协议定义的「衍生作品」，不得用于训练其他商用 AI 模型

## 运行方式

IndexTTS 要求 Python 3.10–3.11 与 torch 2.8（CUDA 12.8），与服务端环境不同，因此：

- 模型装在**独立目录**，用 uv 管理自己的环境；
- 服务端通过子进程启动 `backend/engine_hosts/indextts_host.py`（运行在模型环境中），以 JSON 行协议通信；
- 卸载引擎即结束子进程，显存完整释放。

## 安装

在纯英文、无空格的路径下（以 `D:\tts-models` 为例）：

```powershell
winget install --id astral-sh.uv -e
$env:UV_PYTHON_INSTALL_DIR = "D:\tts-models\.uv\python"
$env:UV_CACHE_DIR = "D:\tts-models\.uv\cache"
$env:GIT_LFS_SKIP_SMUDGE = "1"
git clone https://github.com/index-tts/index-tts.git D:\tts-models\index-tts
cd D:\tts-models\index-tts
uv sync                      # 不加 --all-extras：DeepSpeed 在 Windows 上难以安装，且非必需
modelscope download --model IndexTeam/IndexTTS-2.5 --local_dir checkpoints
# 或：hf download IndexTeam/IndexTTS-2.5 --local-dir checkpoints
```

首次运行还会自动下载若干小模型到 `HF_HOME`（服务端默认设为 `D:\tts-models\.hf`）。

## 启用

`backend/.env`：

```
ENABLED_ENGINES=mock,indextts
DEFAULT_ENGINE=indextts
INDEXTTS_DIR=D:/tts-models/index-tts
PRELOAD_ENGINE=true
```

## 能力与映射

| 项目 | 实现 |
| --- | --- |
| 音色 | 音色的默认参考片段（`spk_audio_prompt`） |
| 语气 | 与片段风格匹配的参考片段作为情绪参考（`emo_audio_prompt`，`emo_alpha=0.8`）；没有匹配片段时只用音色参考 |
| 语速 | `duration_factor = 1 / 语速`，范围 0.5–2.0 |
| 读音 | 词典标注逐字写入文本：`<重|CHONG2><根|GEN1>`（ü 写作 V） |
| 停顿 | 不支持原生控制，由后处理插入静音 |
| 采样率 | 22050 Hz |

## 参考片段与情绪

IndexTTS 会把参考片段的语气整体搬过来：没有单独的情绪参考时，模型直接用音色参考做情绪参考，强度固定为 1.0。
所以参考片段的语气就是生成结果的基调：

- **默认参考**选平稳的正常讲解，8–15 秒，不要选激动、夸张或带笑的片段；
- 强调、提问等风格各录一段作为情绪参考，按片段风格自动选用，强度 0.8；
- 官方示例音色（`examples/voice_*.wav`）多是影视、广告类的表演腔，用来克隆会显得情绪过强，不能代表讲课效果。
