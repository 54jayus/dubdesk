# 开发指南

## 架构分层

| 层 | 位置 | 说明 |
| --- | --- | --- |
| Web 客户端 | `frontend/` | Vue 3 + TypeScript + Vite，只通过 `/api/v1` 与服务端交互 |
| API 服务 | `backend/app/api`, `services`, `models` | 业务、数据、文本流水线、LLM 调用、音频后处理 |
| 推理引擎层 | `backend/app/engines` | 统一的 `TTSEngine` 接口，每个模型一个适配器 |
| 生成队列 | `backend/app/workers` | 单工作线程串行使用 GPU，质检线程同时回检上一段 |

代码不按操作系统划分。服务端代码应能在 Windows 与 Linux 上运行；脚本分别提供 `.ps1` 与 `.sh`。

## 服务端

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
copy .env.example .env
.\.venv\Scripts\python -m uvicorn app.main:app --reload --host 0.0.0.0
```

- 测试：`.\.venv\Scripts\python -m pytest`
- 代码检查：`.\.venv\Scripts\ruff check app tests`
- 未设置 `APP_ACCESS_TOKEN` 时接口不鉴权，仅限本机开发。
- 如果数据库里已经设置过访问口令，开发调试时可用 `.\scripts\start.ps1 -Dev -NoAuth`（或设置环境变量 `DEV_NO_AUTH=true`），仅对本机回环地址免口令且不改动正式口令。

## Web 客户端

```sh
cd frontend
npm install
npm run dev          # http://localhost:5173，/api 代理到 VITE_API_TARGET（默认 http://127.0.0.1:8000）
npm run build        # 产物 frontend/dist，由服务端托管
```

`scripts/start.ps1`（`start.sh`）启动时会检查前端代码，比 `frontend/dist` 新就自动执行 `npm run build`；改了页面后重启服务即可看到，也可以手动构建后直接刷新网页，不用重启。

在另一台机器上开发客户端：`VITE_API_TARGET=http://<服务端IP>:8000 npm run dev`。

## API 协议

协议的唯一来源是 `backend/app/schemas`。修改接口后：

```powershell
backend\.venv\Scripts\python scripts\export_openapi.py   # 更新 shared/openapi.json
cd frontend; npm run gen:api                             # 更新 src/api/schema.d.ts
```

两份生成文件都提交到仓库，前后端改动放在同一个提交里。

## 接入新的 TTS 引擎

1. 在 `backend/app/engines/` 新建适配器，继承 `TTSEngine`：
   - `capabilities()` 如实声明能力（情绪控制方式、语速、拼音、采样率、单次最大字数等）；
   - `available()` 检查依赖与权重是否齐备；
   - `load()` / `unload()` 管理显存；
   - `synthesize()` 返回 float32 单声道音频，并在 `applied` 中注明实际生效的控制项。
2. 在 `engines/registry.py` 的 `ENGINE_CLASSES` 中登记。
3. 在 `.env` 的 `ENABLED_ENGINES` 中启用，可设为 `DEFAULT_ENGINE`。

引擎不支持的语速、停顿、风格、读音由 `services/generation` 统一降级，适配器不需要模拟。

模型的重型依赖（PyTorch、模型仓库）不写入 `requirements.txt`，在对应适配器的文档中单独说明，避免没有 GPU 的开发环境无法安装。

## 文本流水线

```
清理 → 断句（规则 / LLM + 忠实度校验）→ 逐段：读法替换 → 规则规范化（按学科）→ 多音字标注
```

- 规范化规则在 `services/text/normalizer.py`；日期、时间、金额等通用写法交给 wetext（`services/text/entities.py`）。
- 单位、符号读法是数据，在 `config/text_rules/*.tsv` 里改，不用改代码。按学科不同的读法在 `symbols.tsv` 的「学科」列区分。
- 自己维护的读法（tsv、词典种子）必须查证并写出处（国家标准、名词委译名、词典），不以录音为准；查不到可靠出处的不加。
- 数据库只做「补列」式轻量迁移（`core/db.py` 的 `_add_missing_columns`）：模型新增列时给出默认值即可，改列、删列需要另写迁移。
- 新增规则时同步在 `tests/test_normalizer.py` 加用例；改动若让 `tests/test_golden_corpus.py`（真实文稿回归集）失败，确认新读法更好后再逐条更新期望值。
- 优先找现成的成熟数据和库（WeTextProcessing、pypinyin 等），自己只写领域相关的部分。
- LLM 使用 OpenAI 兼容接口；输出不通过 Schema 或忠实度校验时重试，最终回退规则断句。
