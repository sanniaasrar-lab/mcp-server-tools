# MCP Server Tools

A **Model Context Protocol (MCP)** server built from scratch in pure Python
(standard library only — no packages to install, no API key, works offline).
It speaks **JSON-RPC 2.0 over stdio**, the same transport MCP hosts such as
Claude Desktop and AI-enabled IDEs use, and exposes five useful tools that
any MCP client or AI agent can discover and call.

Built by **Sannia Satti** as part of a Generative AI engineering portfolio.

## What is MCP?

The Model Context Protocol is an open standard that lets AI assistants
connect to external tools and data through one common interface, instead of
every app writing custom integrations. An MCP **host** (the AI app) runs an
MCP **client**, which talks to MCP **servers** like this one. The client:

1. Sends `initialize` to agree on the protocol version and capabilities.
2. Sends `notifications/initialized` to complete the handshake.
3. Sends `tools/list` to discover what the server can do — each tool comes
   with a name, a description, and a JSON Schema for its inputs, which is
   exactly what a language model needs to decide how to call it.
4. Sends `tools/call` with a tool name and arguments, and reads the result.

All messages are JSON-RPC 2.0, one JSON object per line on stdin/stdout.

## Architecture

```
┌────────────────────┐   JSON-RPC 2.0    ┌──────────────────────────────┐
│  MCP host / client │ ────────────────► │  server.py  (stdio transport)│
│  (Claude Desktop,  │ ◄──────────────── │        │                     │
│   IDE, demo.py)    │   one JSON/line   │  src/server.py  (protocol)   │
└────────────────────┘                   │  initialize · ping           │
                                         │  tools/list · tools/call     │
                                         │        │                     │
                                         │  src/tools.py  (5 tools)     │
                                         │  calculator · document_search│
                                         │  unit_converter              │
                                         │  datetime_helper             │
                                         │  text_summarizer             │
                                         └──────────────────────────────┘
```

- `src/server.py` — the protocol layer: message validation, method
  dispatch, JSON-RPC error codes, and the stdio read/write loop. A bad
  message never crashes the server.
- `src/tools.py` — the five tool implementations plus their MCP
  definitions (`name`, `description`, `inputSchema`).
- `demo.py` — a small MCP client that spawns the server as a subprocess
  and runs the full lifecycle, printing every message.
- `data/sample_docs/` — fictional company policy documents used by
  `document_search`.

## Tools

| Tool | What it does | Example input |
|---|---|---|
| `calculator` | Safely evaluates maths expressions (AST-based, never `eval`): `+ - * / // % **`, parentheses, `sqrt/abs/round/min/max/sin/cos/tan/log/log10/exp/floor/ceil`, constants `pi`, `e` | `{"expression": "(12 + 8) * sqrt(9)"}` |
| `document_search` | Keyword search over the bundled sample policy documents; returns ranked snippets with scores | `{"query": "annual leave days", "top_k": 2}` |
| `unit_converter` | Length (mm, cm, m, km, inch, ft, yard, mile), mass (g, kg, tonne, lb, oz), temperature (celsius, fahrenheit, kelvin) | `{"value": 5, "from_unit": "mile", "to_unit": "km"}` |
| `datetime_helper` | Current UTC time, add days to a date, count days between dates | `{"action": "add_days", "date": "2026-12-25", "days": 30}` |
| `text_summarizer` | Extractive summary: picks the most important sentences by word frequency | `{"text": "...", "max_sentences": 2}` |

## Run it

Requires Python 3.10+. Nothing to install.

```bash
# See a client talk to the server end to end
python3 demo.py

# Run the server itself (waits for JSON-RPC messages on stdin)
python3 server.py

# Run the tests (27 tests)
python3 -m unittest discover -s tests -v
```

Or open `mcp_server_tools.ipynb` in Google Colab / Jupyter for a guided,
step-by-step version in simple English.

## Connect from an MCP client

Add this to your MCP host's config (for example Claude Desktop's
`claude_desktop_config.json`), using the real path on your machine:

```json
{
  "mcpServers": {
    "mcp-server-tools": {
      "command": "python3",
      "args": ["/path/to/mcp-server-tools/server.py"]
    }
  }
}
```

Restart the host; the five tools appear automatically via `tools/list`.

## Example messages (from a real `demo.py` run)

Handshake:

```json
>>> {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "demo-client", "version": "1.0.0"}}}
<<< {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": "2024-11-05", "capabilities": {"tools": {"listChanged": false}}, "serverInfo": {"name": "mcp-server-tools", "version": "1.0.0"}}}
>>> {"jsonrpc": "2.0", "method": "notifications/initialized"}
```

Calling the calculator:

```json
>>> {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "calculator", "arguments": {"expression": "(12 + 8) * sqrt(9) + 2 ** 5"}}}
<<< {"jsonrpc": "2.0", "id": 3, "result": {"content": [{"type": "text", "text": "{\n  \"expression\": \"(12 + 8) * sqrt(9) + 2 ** 5\",\n  \"result\": 92\n}"}], "isError": false}}
```

Searching the sample documents:

```json
>>> {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "document_search", "arguments": {"query": "how many days of annual leave", "top_k": 2}}}
```

returns `leave_policy.md` first (score 13) with the snippet *"Full-time
employees receive 20 days of annual leave and 10 days of sick leave every
year, plus public holidays."*

Other real demo results: 5 miles = **8.04672 km**; 37 °C = **98.6 °F**;
2026-12-25 + 30 days = **2027-01-24 (Sunday)**; 2026-12-25 → 2027-01-01 =
**7 days**.

Error handling follows the spec: a failing tool returns `isError: true`
inside the result (so the model can see and fix it), while protocol
problems return JSON-RPC errors — `-32700` parse error, `-32600` invalid
request, `-32601` method not found, `-32602` invalid params (for example
an unknown tool).

## Tests

27 unit tests cover the protocol lifecycle (`initialize`, notification,
`ping`, `tools/list` schemas, `tools/call`, every error code), each tool
(including calculator code-injection attempts such as `__import__('os')`,
which are rejected), and an end-to-end test that spawns the real server
process and speaks JSON-RPC over stdio.

```
Ran 27 tests in 0.154s
OK
```

## Project structure

```
mcp-server-tools/
├── server.py                  # entry point: python3 server.py
├── demo.py                    # demo MCP client (spawns the server)
├── mcp_server_tools.ipynb     # Colab notebook, simple English
├── src/
│   ├── server.py              # JSON-RPC 2.0 protocol + stdio transport
│   └── tools.py               # 5 tools + their MCP definitions
├── data/sample_docs/          # fictional policy docs for document_search
├── tests/test_mcp.py          # 27 unit tests
├── requirements.txt           # stdlib only — nothing to install
└── README.md
```

## Future work

- Add MCP **resources** and **prompts** alongside tools.
- Streamable HTTP transport in addition to stdio.
- Semantic document search with embeddings instead of keyword scoring.
- More tools: web fetch, file reading with an allow-list, SQL query.
- Port to the official MCP Python SDK and compare behaviour.
