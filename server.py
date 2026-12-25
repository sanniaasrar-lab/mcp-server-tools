#!/usr/bin/env python3
"""Entry point: run the MCP server over stdio.

Usage:
    python3 server.py

The server reads newline-delimited JSON-RPC 2.0 messages from stdin and
writes responses to stdout. Point any MCP client at this command, or run
`python3 demo.py` to see it work end to end.
"""

from src.server import serve

if __name__ == "__main__":
    serve()
