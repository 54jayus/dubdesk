"""引擎宿主进程的通信协议（仅用标准库，可被任意 Python 版本的模型环境导入）。

服务端 ⇄ 宿主进程：每行一个 JSON。
  请求  {"id": 1, "cmd": "synthesize", ...参数}
        {"id": 2, "cmd": "shutdown"}
  响应  {"id": 1, "ok": true, "result": {...}}
        {"id": 1, "ok": false, "error": "..."}
宿主启动完成后先输出一行 {"ready": true, "info": {...}}。

模型代码会向 stdout 打印大量日志，所以宿主在启动时把 sys.stdout 重定向到 stderr，
协议数据写到原始 stdout 文件描述符上。
"""

from __future__ import annotations

import json
import os
import sys
import traceback
from collections.abc import Callable
from typing import Any


def serve(load: Callable[[], dict[str, Any]], handlers: dict[str, Callable[[dict[str, Any]], dict[str, Any]]]) -> None:
    proto_out = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr  # 模型日志全部进 stderr

    def send(obj: dict[str, Any]) -> None:
        proto_out.write(json.dumps(obj, ensure_ascii=False) + "\n")
        proto_out.flush()

    try:
        info = load()
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        send({"ready": False, "error": f"{type(e).__name__}: {e}"})
        return
    send({"ready": True, "info": info})

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as e:
            send({"id": None, "ok": False, "error": f"无效请求：{e}"})
            continue
        rid = req.get("id")
        cmd = req.get("cmd")
        if cmd == "shutdown":
            send({"id": rid, "ok": True, "result": {}})
            return
        handler = handlers.get(cmd)
        if handler is None:
            send({"id": rid, "ok": False, "error": f"未知命令：{cmd}"})
            continue
        try:
            send({"id": rid, "ok": True, "result": handler(req)})
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            send({"id": rid, "ok": False, "error": f"{type(e).__name__}: {e}"})
