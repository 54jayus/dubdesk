# FunASR（自动质检的 ASR 回检）

生成每个片段后，用 [FunASR](https://github.com/modelscope/FunASR)（MIT）的 Paraformer-zh 模型识别音频，
再与合成文本按读音比对，找出漏读、多读、重复和字母读错的位置。未通过的片段自动分级重试（先换随机种子，字母缩写附近出错再换写法，见 design.md「质检」）。

ASR 跑在独立的 Python 环境里（和 IndexTTS 一样通过子进程通信），默认用 CPU，不占 TTS 的显存。
实测每段约 0.3 秒，首次加载约 35 秒（之后常驻）。

## 安装

**用安装脚本（推荐）**：安装服务时加一个参数，脚本会建好环境、下载模型，并在 `backend/.env` 中启用回检。

Windows：

```powershell
.\scripts\install.ps1 -WithAsr                        # 默认装到仓库所在盘的 tts-models\funasr
.\scripts\install.ps1 -WithAsr -AsrDir E:\models\funasr  # 指定位置
```

Linux（macOS、Git Bash 也可用）：

```bash
./scripts/install.sh --with-asr                             # 默认装到 ~/tts-models/funasr
./scripts/install.sh --with-asr --asr-dir /opt/models/funasr  # 指定位置
```

需要先装好 [uv](https://docs.astral.sh/uv/)（Windows：`winget install astral-sh.uv`；Linux：`curl -LsSf https://astral.sh/uv/install.sh | sh`）。uv 不在 PATH 时，脚本也会到它的默认安装位置查找。重复运行是安全的，已装好的部分会跳过。

**手动安装**（想自己控制时）：用 uv 建一个独立环境，装 CPU 版 PyTorch 和 FunASR（不改系统 Python）：

```powershell
mkdir D:/tts-models/funasr; cd D:/tts-models/funasr
uv venv --python 3.11 .venv
uv pip install --python .venv/Scripts/python.exe torch torchaudio --index-url https://download.pytorch.org/whl/cpu
uv pip install --python .venv/Scripts/python.exe funasr
```

Linux 把 `.venv/Scripts/python.exe` 换成 `.venv/bin/python`。

在 `backend/.env` 中启用：

```
ASR_ENABLED=true
ASR_DIR=D:/tts-models/funasr
```

手动安装时，模型在第一次回检时自动下载到 `<ASR_DIR>/.modelscope`（约 1 GB）。

没装或没启用 ASR 也能正常使用，片段会显示「未回检」；配置了但环境缺失时只在日志里警告。

## 比对规则

- 双方都转成不带声调的拼音再比，同音字、写法差异（「U B E」与「UBE」、「二」与「2」、「两」与「二」）不算错。
- **未通过**：连续两个以上的字不同、任何字母不同，或差异超过 10%。会自动重试。
- **单字差异**（minor）：只有零散的单字多读、漏读或非同音替换（「门外」→「门卫」）。同音字已被过滤，剩下的都是真错：
  同样自动重试，重试后仍在就交给人工确认（review），不放行。多出的「啊、嗯」等填充音不计入（标 `ignored`）。
- 声调和多音字 ASR 查不出来，由风险提示（`config/text_rules/polyphones.tsv`）标出，交给人耳确认。

## 实测（2026-12-05）

用阶段 0 的字母读法对照音频（每种写法 3 个种子）：

| 写法 | 通过回检 | 未通过 |
| --- | --- | --- |
| 原样（UBE、ICBO、IBQ） | 4/9 | 5/9：「UBE」识别成「右臂」，「ICBO」识别成「ic 部」 |
| 字母加空格 | 8/9 | 1/9：「右 BE」，U 读得不清 |

与人工试听的结论一致。
