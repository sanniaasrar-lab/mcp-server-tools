"""MCP Server Tools: a dependency-free Model Context Protocol server."""

from .server import MCPServer, serve
from .tools import TOOLS

__all__ = ["MCPServer", "serve", "TOOLS"]
