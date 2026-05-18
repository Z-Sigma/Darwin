import json
import os
from typing import Any, Dict

from .base import Tool, ToolContext, ToolResult
from .mcp_client import MCPManager


def _manager(ctx: ToolContext) -> MCPManager:
    path = ctx.mcp_config_path or os.path.join(ctx.workspace, ".darwin", "mcp.json")
    if not hasattr(ctx, "_mcp_manager") or ctx._mcp_manager is None:
        ctx._mcp_manager = MCPManager(path)  # type: ignore[attr-defined]
    return ctx._mcp_manager  # type: ignore[attr-defined]


class McpListTool(Tool):
    name = "mcp_list"
    description = "List tools from all configured MCP servers. No args. Config: .darwin/mcp.json in workspace."

    def run(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        try:
            mgr = _manager(ctx)
            if not mgr.servers():
                example = {
                    "servers": {
                        "filesystem": {
                            "command": "npx",
                            "args": ["-y", "@modelcontextprotocol/server-filesystem", ctx.workspace],
                        }
                    }
                }
                return ToolResult(
                    False,
                    "No MCP servers in config. Create .darwin/mcp.json:\n"
                    + json.dumps(example, indent=2),
                )
            return ToolResult(True, mgr.list_all_tools(), {"servers": mgr.servers()})
        except Exception as e:
            return ToolResult(False, str(e))


class McpCallTool(Tool):
    name = "mcp_call"
    description = (
        "Call an MCP tool. Args: server (name from config), tool (tool name), arguments (dict)."
    )

    def run(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        server = args.get("server", "")
        tool = args.get("tool", "")
        arguments = args.get("arguments") or {}
        if not server or not tool:
            return ToolResult(False, "Need server and tool")
        try:
            mgr = _manager(ctx)
            client = mgr.get_client(server)
            result = client.call_tool(tool, arguments)
            text = json.dumps(result, indent=2) if isinstance(result, (dict, list)) else str(result)
            return ToolResult(True, text[:16000], {"server": server, "tool": tool})
        except Exception as e:
            return ToolResult(False, str(e))
