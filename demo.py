#!/usr/bin/env python3
"""Demo MCP client.

Spawns the server (`python3 server.py`) as a subprocess and talks to it
over stdio with real JSON-RPC 2.0 messages, exactly like an MCP host
(Claude Desktop, an IDE, an agent framework) would:

    initialize -> notifications/initialized -> tools/list -> tools/call ...

Run:  python3 demo.py
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

SERVER = Path(__file__).resolve().parent / "server.py"


class MCPClient:
    """Minimal JSON-RPC client for an MCP stdio server."""

    def __init__(self) -> None:
        self.process = subprocess.Popen(
            [sys.executable, str(SERVER)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        self._next_id = 0

    def _send(self, message: dict) -> None:
        line = json.dumps(message)
        print(f"\n>>> {line}")
        self.process.stdin.write(line + "\n")
        self.process.stdin.flush()

    def request(self, method: str, params: dict | None = None) -> dict:
        self._next_id += 1
        self._send(
            {
                "jsonrpc": "2.0",
                "id": self._next_id,
                "method": method,
                "params": params or {},
            }
        )
        line = self.process.stdout.readline()
        if not line:
            raise RuntimeError("Server closed the connection unexpectedly")
        print(f"<<< {line.strip()}")
        return json.loads(line)

    def notify(self, method: str) -> None:
        self._send({"jsonrpc": "2.0", "method": method})

    def call_tool(self, name: str, arguments: dict) -> dict:
        response = self.request(
            "tools/call", {"name": name, "arguments": arguments}
        )
        text = response["result"]["content"][0]["text"]
        return json.loads(text)

    def close(self) -> None:
        self.process.stdin.close()
        self.process.stdout.close()
        self.process.wait(timeout=5)


def main() -> None:
    client = MCPClient()
    try:
        print("=" * 70)
        print("1. Handshake: initialize")
        print("=" * 70)
        init = client.request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "demo-client", "version": "1.0.0"},
            },
        )
        print("Server:", init["result"]["serverInfo"])
        client.notify("notifications/initialized")

        print("\n" + "=" * 70)
        print("2. Discover tools: tools/list")
        print("=" * 70)
        tools = client.request("tools/list")["result"]["tools"]
        for tool in tools:
            print(f" - {tool['name']}: {tool['description'][:70]}...")

        print("\n" + "=" * 70)
        print("3. Call each tool: tools/call")
        print("=" * 70)
        print("\ncalculator:", client.call_tool(
            "calculator", {"expression": "(12 + 8) * sqrt(9) + 2 ** 5"}))
        print("\ndocument_search:", json.dumps(client.call_tool(
            "document_search",
            {"query": "how many days of annual leave", "top_k": 2}), indent=2))
        print("\nunit_converter:", client.call_tool(
            "unit_converter",
            {"value": 5, "from_unit": "mile", "to_unit": "km"}))
        print("\nunit_converter (temperature):", client.call_tool(
            "unit_converter",
            {"value": 37, "from_unit": "celsius", "to_unit": "fahrenheit"}))
        print("\ndatetime_helper (add_days):", client.call_tool(
            "datetime_helper",
            {"action": "add_days", "date": "2026-12-25", "days": 30}))
        print("\ndatetime_helper (days_between):", client.call_tool(
            "datetime_helper",
            {"action": "days_between",
             "start_date": "2026-12-25", "end_date": "2027-01-01"}))
        print("\ntext_summarizer:", json.dumps(client.call_tool(
            "text_summarizer",
            {
                "text": (
                    "Generative AI is changing how software is built. "
                    "Large language models can write code, summarize documents "
                    "and answer questions. The Model Context Protocol lets AI "
                    "assistants connect to external tools in a standard way. "
                    "With MCP, one server can give many AI clients the same "
                    "tools. This makes AI applications easier to build and "
                    "safer to control."
                ),
                "max_sentences": 2,
            }), indent=2))

        print("\n" + "=" * 70)
        print("4. Error handling")
        print("=" * 70)
        bad = client.request(
            "tools/call",
            {"name": "calculator", "arguments": {"expression": "1 / 0"}},
        )
        print("Tool error (isError):", bad["result"]["isError"],
              "-", bad["result"]["content"][0]["text"])
        unknown = client.request("tools/call", {"name": "nope", "arguments": {}})
        print("Unknown tool error:", unknown["error"])
        print("\nping:", client.request("ping")["result"])
    finally:
        client.close()
    print("\nDemo finished successfully.")


if __name__ == "__main__":
    main()
