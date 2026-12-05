"""DubDesk 的 MCP 服务：让 Claude、Codex、opencode 等 AI 客户端在对话里直接操作 DubDesk。"""

from app.mcp_tools.server import build_mcp

__all__ = ["build_mcp"]
