"""The tools as an MCP server, and the client-side conversions (A2). YOURS, except the __main__ block.

MCP (Model Context Protocol) is how agents discover and call tools that live in another process. Here the
server wraps the same functions as tools.py, and mcp_bridge.MCPToolBox connects your agent to it:

    server = build_mcp_server(task_dir)          # yours
    tools = MCPToolBox(server)                   # provided; uses mcp_tools_to_openai + call_result_to_text
    run_agent(task_dir, llm_fn, tools=tools)     # the agent cannot tell the difference

`python -m pa4.mcp_server TASK_DIR` serves one task over stdio, so any MCP client can use your tools. (The Section B
team calls the tools in-process and does not need MCP.)
"""
from __future__ import annotations

import copy
import sys
from pathlib import Path
from typing import Annotated

from pydantic import Field

from mcp import types
from mcp.server.fastmcp import FastMCP

from . import tools as T

_P = T.PARAM_DESCRIPTIONS  # module level: the tool annotations below are evaluated in this module's globals


def build_mcp_server(task_dir) -> FastMCP:
    """Return a FastMCP server named "pa4-tools" exposing the six tools of tools.py for task_dir.

    Each MCP tool has the same name, the same parameter names, types and defaults (minus task_dir) and the
    same description as its entry in tools.TOOL_SPECS, and calls the tools.py function. A ToolError must
    reach the client as an MCP tool error (CallToolResult.isError is True), not as a normal result.
    """
    task_dir = Path(task_dir)
    server = FastMCP("pa4-tools")
    desc = {s["function"]["name"]: s["function"]["description"] for s in T.TOOL_SPECS}

    # ToolError is deliberately NOT caught: FastMCP turns an exception into a result with isError=True.
    @server.tool(name="list_files", description=desc["list_files"])
    def list_files() -> str:
        return T.list_files(task_dir)

    @server.tool(name="view_file", description=desc["view_file"])
    def view_file(path: Annotated[str, Field(description=_P["path"])],
                  start: Annotated[int, Field(description=_P["start"])] = 1,
                  window: Annotated[int, Field(description=_P["window"])] = T.VIEW_DEFAULT) -> str:
        return T.view_file(task_dir, path, start, window)

    @server.tool(name="search_code", description=desc["search_code"])
    def search_code(pattern: Annotated[str, Field(description=_P["pattern"])],
                    max_hits: Annotated[int, Field(description=_P["max_hits"])] = 30) -> str:
        return T.search_code(task_dir, pattern, max_hits)

    @server.tool(name="edit_file", description=desc["edit_file"])
    def edit_file(path: Annotated[str, Field(description=_P["path"])],
                  old_str: Annotated[str, Field(description=_P["old_str"])],
                  new_str: Annotated[str, Field(description=_P["new_str"])]) -> str:
        return T.edit_file(task_dir, path, old_str, new_str)

    @server.tool(name="edit_lines", description=desc["edit_lines"])
    def edit_lines(path: Annotated[str, Field(description=_P["path"])],
                   start: Annotated[int, Field(description=_P["start"])],
                   end: Annotated[int, Field(description=_P["end"])],
                   new_text: Annotated[str, Field(description=_P["new_text"])]) -> str:
        return T.edit_lines(task_dir, path, start, end, new_text)

    @server.tool(name="run_tests", description=desc["run_tests"])
    def run_tests() -> str:
        return T.run_tests(task_dir)

    return server


def mcp_tools_to_openai(mcp_tools: list[types.Tool]) -> list[dict]:
    """Convert the result of an MCP tools/list into OpenAI function specs.

    One spec per tool, in order: {"type": "function", "function": {"name": tool.name, "description":
    tool.description or "", "parameters": tool.inputSchema}}. Copy the schema; do not mutate the input.
    """
    return [{"type": "function", "function": {"name": t.name, "description": t.description or "",
                                              "parameters": copy.deepcopy(t.inputSchema)}} for t in mcp_tools]


def call_result_to_text(result: types.CallToolResult) -> str:
    """Turn an MCP CallToolResult into the string the model sees.

    Join the .text of every TextContent item with "\\n"; any other content item becomes
    f"[{item.type} content omitted]". If result.isError is true, prefix the whole thing with "ERROR: " so the
    agent loop treats it like any other tool error.
    """
    parts = []
    for item in result.content or []:
        if isinstance(item, types.TextContent):
            parts.append(item.text)
        else:
            parts.append(f"[{getattr(item, 'type', 'unknown')} content omitted]")
    text = "\n".join(parts)
    return "ERROR: " + text if result.isError else text


if __name__ == "__main__":  # PROVIDED: serve one task over stdio, for any MCP client
    build_mcp_server(sys.argv[1]).run()
