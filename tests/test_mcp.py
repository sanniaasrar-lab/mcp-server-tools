"""Unit tests for the MCP server protocol and tools.

Run from the project root:  python3 -m unittest discover -s tests -v
"""

import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.server import MCPServer
from src.tools import (
    calculator,
    datetime_helper,
    document_search,
    text_summarizer,
    unit_converter,
)


def rpc(server, method, params=None, request_id=1):
    return server.handle(
        {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {}}
    )


class TestProtocol(unittest.TestCase):
    def setUp(self):
        self.server = MCPServer()

    def test_initialize(self):
        response = rpc(self.server, "initialize", {"protocolVersion": "2024-11-05"})
        result = response["result"]
        self.assertEqual(result["protocolVersion"], "2024-11-05")
        self.assertEqual(result["serverInfo"]["name"], "mcp-server-tools")
        self.assertIn("tools", result["capabilities"])

    def test_initialized_notification_has_no_response(self):
        response = self.server.handle(
            {"jsonrpc": "2.0", "method": "notifications/initialized"}
        )
        self.assertIsNone(response)
        self.assertTrue(self.server.initialized)

    def test_ping(self):
        self.assertEqual(rpc(self.server, "ping")["result"], {})

    def test_tools_list_has_schemas(self):
        tools = rpc(self.server, "tools/list")["result"]["tools"]
        names = {tool["name"] for tool in tools}
        self.assertEqual(
            names,
            {"calculator", "document_search", "unit_converter",
             "datetime_helper", "text_summarizer"},
        )
        for tool in tools:
            self.assertTrue(tool["description"])
            self.assertEqual(tool["inputSchema"]["type"], "object")
            self.assertIn("properties", tool["inputSchema"])

    def test_tools_call_success(self):
        response = rpc(
            self.server, "tools/call",
            {"name": "calculator", "arguments": {"expression": "6 * 7"}},
        )
        result = response["result"]
        self.assertFalse(result["isError"])
        self.assertEqual(json.loads(result["content"][0]["text"])["result"], 42)

    def test_tools_call_tool_error_is_iserror(self):
        response = rpc(
            self.server, "tools/call",
            {"name": "calculator", "arguments": {"expression": "1 / 0"}},
        )
        self.assertTrue(response["result"]["isError"])
        self.assertIn("zero", response["result"]["content"][0]["text"])

    def test_unknown_tool_is_invalid_params(self):
        response = rpc(self.server, "tools/call", {"name": "nope", "arguments": {}})
        self.assertEqual(response["error"]["code"], -32602)

    def test_unknown_method(self):
        response = rpc(self.server, "resources/list")
        self.assertEqual(response["error"]["code"], -32601)

    def test_invalid_request(self):
        response = self.server.handle({"method": "ping"})
        self.assertEqual(response["error"]["code"], -32600)

    def test_parse_error(self):
        response = json.loads(self.server.handle_line("this is not json"))
        self.assertEqual(response["error"]["code"], -32700)
        self.assertIsNone(response["id"])

    def test_blank_line_ignored(self):
        self.assertIsNone(self.server.handle_line("   "))


class TestCalculator(unittest.TestCase):
    def test_arithmetic_and_functions(self):
        self.assertEqual(calculator({"expression": "(12 + 8) * sqrt(9)"})["result"], 60)
        self.assertEqual(calculator({"expression": "2 ** 10"})["result"], 1024)
        self.assertAlmostEqual(calculator({"expression": "pi"})["result"], 3.14159, places=4)

    def test_rejects_code_execution(self):
        for bad in ["__import__('os')", "open('x')", "1; 2", "[1,2][0]"]:
            with self.assertRaises(ValueError):
                calculator({"expression": bad})

    def test_division_by_zero(self):
        with self.assertRaises(ValueError):
            calculator({"expression": "1 / 0"})


class TestDocumentSearch(unittest.TestCase):
    def test_finds_leave_policy(self):
        output = document_search({"query": "annual leave days", "top_k": 2})
        self.assertEqual(output["results"][0]["document"], "leave_policy.md")
        self.assertIn("20 days", output["results"][0]["snippet"])

    def test_no_match_returns_empty(self):
        output = document_search({"query": "quantum bananas"})
        self.assertEqual(output["results"], [])

    def test_bad_top_k(self):
        with self.assertRaises(ValueError):
            document_search({"query": "leave", "top_k": 99})


class TestUnitConverter(unittest.TestCase):
    def test_length(self):
        self.assertAlmostEqual(
            unit_converter({"value": 5, "from_unit": "mile", "to_unit": "km"})["result"],
            8.04672, places=5,
        )

    def test_mass(self):
        self.assertAlmostEqual(
            unit_converter({"value": 1, "from_unit": "kg", "to_unit": "lb"})["result"],
            2.204623, places=5,
        )

    def test_temperature(self):
        self.assertEqual(
            unit_converter({"value": 100, "from_unit": "celsius",
                            "to_unit": "fahrenheit"})["result"], 212.0)

    def test_mismatched_categories(self):
        with self.assertRaises(ValueError):
            unit_converter({"value": 1, "from_unit": "kg", "to_unit": "km"})


class TestDatetimeHelper(unittest.TestCase):
    def test_add_days(self):
        output = datetime_helper(
            {"action": "add_days", "date": "2026-12-25", "days": 30})
        self.assertEqual(output["result_date"], "2027-01-24")

    def test_days_between(self):
        output = datetime_helper(
            {"action": "days_between", "start_date": "2026-12-25",
             "end_date": "2027-01-01"})
        self.assertEqual(output["days"], 7)

    def test_now_and_bad_action(self):
        self.assertIn("utc_datetime", datetime_helper({"action": "now"}))
        with self.assertRaises(ValueError):
            datetime_helper({"action": "yesterday"})


class TestTextSummarizer(unittest.TestCase):
    TEXT = (
        "Cats are small domestic animals. Cats sleep for long hours every day. "
        "Dogs are loyal domestic animals. Many families keep cats and dogs as pets."
    )

    def test_summary_sentence_count(self):
        output = text_summarizer({"text": self.TEXT, "max_sentences": 2})
        self.assertEqual(output["sentences_used"], 2)
        self.assertEqual(output["sentences_total"], 4)
        self.assertTrue(output["summary"])

    def test_short_text_returned_whole(self):
        output = text_summarizer({"text": "One sentence only.", "max_sentences": 2})
        self.assertEqual(output["summary"], "One sentence only.")


class TestStdioTransport(unittest.TestCase):
    """End-to-end: spawn the real server process and speak JSON-RPC."""

    def test_server_process(self):
        root = Path(__file__).resolve().parent.parent
        process = subprocess.Popen(
            [sys.executable, str(root / "server.py")],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        )
        try:
            def send(message):
                process.stdin.write(json.dumps(message) + "\n")
                process.stdin.flush()

            send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
            init = json.loads(process.stdout.readline())
            self.assertEqual(init["result"]["serverInfo"]["name"], "mcp-server-tools")

            send({"jsonrpc": "2.0", "method": "notifications/initialized"})
            send({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                  "params": {"name": "unit_converter",
                             "arguments": {"value": 100, "from_unit": "cm",
                                           "to_unit": "m"}}})
            call = json.loads(process.stdout.readline())
            output = json.loads(call["result"]["content"][0]["text"])
            self.assertEqual(output["result"], 1.0)
        finally:
            process.stdin.close()
            process.stdout.close()
            process.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
