"""导出 OpenAPI 文档到 shared/openapi.json，供 Web 客户端生成类型。

用法：backend/.venv/Scripts/python scripts/export_openapi.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.main import create_app  # noqa: E402

spec = create_app().openapi()
out = ROOT / "shared" / "openapi.json"
out.write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(f"已写入 {out.relative_to(ROOT)}（{len(spec['paths'])} 个路径）")
