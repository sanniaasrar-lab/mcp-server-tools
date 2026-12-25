"""MCP-style server speaking JSON-RPC 2.0 over stdio.

Implements the core Model Context Protocol lifecycle by hand (standard
library only, so it runs anywhere offline):

    initialize  ->  notifications/initialized  ->  tools/list, tools/call, ping

Transport: newline-delimited JSON on stdin/stdout, exactly how MCP stdio
servers communicate with clients such as Claude Desktop or an IDE.
"""

from __future__ import annotations

import json
import sys
from typing import Any, Optional

from .tools import TOOLS

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "mcp-server-tools", "version": "1.0.0"}

# JSON-RPC 2.0 error codes
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603


def _result(request_id: Any, result: Any) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _error(request_id: Any, code: int, message: str) -> dict:
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": code, "message": message},
    }


class MCPServer:
    """Handles one JSON-RPC message at a time; transport lives in serve()."""

    def __init__(self) -> None:
        self.initialized = False
        self.client_info: dict = {}

    # -- protocol methods --------------------------------------------------

    def _initialize(self, params: dict) -> dict:
        self.client_info = params.get("clientInfo", {})
        return {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER_INFO,
        }

    def _tools_list(self) -> dict:
        return {"tools": [tool["definition"] for tool in TOOLS.values()]}

    def _tools_call(self, request_id: Any, params: dict) -> dict:
        name = params.get("name")
        arguments = params.get("arguments", {})
        if not isinstance(arguments, dict):
            return _error(request_id, INVALID_PARAMS, "'arguments' must be an object")
        tool = TOOLS.get(name)
        if tool is None:
            return _error(
                request_id,
                INVALID_PARAMS,
                f"Unknown tool: {name!r}. Available: {sorted(TOOLS)}",
            )
        try:
            output = tool["function"](arguments)
        except ValueError as exc:
            # Tool-level error: reported inside the result, per MCP spec,
            # so the model/client can see it and retry with better input.
            return _result(
                request_id,
                {
                    "content": [{"type": "text", "text": str(exc)}],
                    "isError": True,
                },
            )
        return _result(
            request_id,
            {
                "content": [
                    {"type": "text", "text": json.dumps(output, indent=2)}
                ],
                "isError": False,
            },
        )

    # -- dispatcher --------------------------------------------------------

    def handle(self, message: Any) -> Optional[dict]:
        """Return the response dict, or None for notifications."""
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            request_id = message.get("id") if isinstance(message, dict) else None
            return _error(request_id, INVALID_REQUEST, "Invalid JSON-RPC 2.0 request")

        method = message.get("method")
        params = message.get("params") or {}
        request_id = message.get("id")
        is_notification = "id" not in message

        if not isinstance(method, str):
            return _error(request_id, INVALID_REQUEST, "'method' must be a string")
        if not isinstance(params, dict):
            return _error(request_id, INVALID_PARAMS, "'params' must be an object")

        if method == "notifications/initialized":
            self.initialized = True
            return None
        if method.startswith("notifications/"):
            return None  # unknown notifications are ignored, per JSON-RPC

        if method == "initialize":
            return _result(request_id, self._initialize(params))
        if method == "ping":
            return _result(request_id, {})
        if method == "tools/list":
            return _result(request_id, self._tools_list())
        if method == "tools/call":
            return self._tools_call(request_id, params)

        if is_notification:
            return None
        return _error(request_id, METHOD_NOT_FOUND, f"Method not found: {method}")

    def handle_line(self, line: str) -> Optional[str]:
        """Parse one line of JSON, return one line of JSON (or None)."""
        line = line.strip()
        if not line:
            return None
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            return json.dumps(_error(None, PARSE_ERROR, "Parse error: invalid JSON"))
        try:
            response = self.handle(message)
        except Exception as exc:  # never crash the server on one bad message
            request_id = message.get("id") if isinstance(message, dict) else None
            response = _error(request_id, INTERNAL_ERROR, f"Internal error: {exc}")
        return json.dumps(response) if response is not None else None


def serve(stdin=None, stdout=None) -> None:
    """Run the stdio transport loop until stdin closes."""
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    server = MCPServer()
    for line in stdin:
        response = server.handle_line(line)
        if response is not None:
            stdout.write(response + "\n")
            stdout.flush()


if __name__ == "__main__":
    serve()
