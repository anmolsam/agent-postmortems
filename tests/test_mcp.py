from __future__ import annotations

import json
import unittest
from typing import Any

from agent_postmortems.mcp import handle_line

from .support import EXAMPLES, CollectionTest, cli


def request(method: str, identity: int | str, params: Any = None) -> str:
    return json.dumps(
        {
            "jsonrpc": "2.0",
            "id": identity,
            "method": method,
            "params": {} if params is None else params,
        }
    )


def call(name: str, identity: int, **arguments: Any) -> str:
    return request("tools/call", identity, {"name": name, "arguments": arguments})


class MCPTests(unittest.TestCase):
    def exchange(self, *lines: str) -> list[dict[str, Any]]:
        process = cli("mcp", "--root", str(EXAMPLES), stdin="\n".join(lines) + "\n")
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual(process.stderr, "")
        replies = [json.loads(line) for line in process.stdout.splitlines()]
        for reply in replies:
            self.assertEqual(reply["jsonrpc"], "2.0")
            self.assertIn("id", reply)
            self.assertNotEqual("error" in reply, "result" in reply)
        return replies

    def test_initialization_notification_ping_and_tools(self) -> None:
        replies = self.exchange(
            request("initialize", 0, {"protocolVersion": "2024-11-05", "capabilities": {}}),
            '{"jsonrpc":"2.0","method":"notifications/initialized"}',
            request("ping", "ping"),
            request("tools/list", 2),
        )
        self.assertEqual([r["id"] for r in replies], [0, "ping", 2])
        init, pong, listing = [r["result"] for r in replies]
        self.assertEqual(init["protocolVersion"], "2024-11-05")
        self.assertIn("tools", init["capabilities"])
        self.assertEqual(init["serverInfo"]["name"], "agent-postmortems")
        self.assertEqual(pong, {})
        tools = listing["tools"]
        self.assertEqual(len(tools), 6)
        self.assertEqual(
            {tool["name"] for tool in tools},
            {
                "list_postmortems",
                "get_postmortem",
                "search_similar_incidents",
                "validate_postmortems",
                "check_index",
                "postmortem_stats",
            },
        )
        for tool in tools:
            self.assertEqual(tool["inputSchema"]["type"], "object")
            self.assertFalse(tool["inputSchema"]["additionalProperties"])

    def test_all_tools_via_stdio(self) -> None:
        replies = self.exchange(
            request("initialize", 0),
            '{"jsonrpc":"2.0","method":"notifications/initialized"}',
            call("list_postmortems", 1),
            call("get_postmortem", 2, id="PM-003"),
            call(
                "search_similar_incidents",
                3,
                query="database is locked",
                limit=1,
                threshold=0.2,
            ),
            call("check_index", 4),
            call("validate_postmortems", 5),
            call("postmortem_stats", 6),
        )
        self.assertEqual([r["id"] for r in replies], list(range(7)))
        data = []
        for reply in replies[1:]:
            result = reply["result"]
            self.assertFalse(result["isError"])
            self.assertEqual(result["content"][0]["type"], "text")
            decoded = json.loads(result["content"][0]["text"])
            self.assertEqual(result["structuredContent"], decoded)
            data.append(decoded)
        self.assertEqual(len(data[0]["postmortems"]), 5)
        self.assertNotIn("body", data[0]["postmortems"][0])
        self.assertIn("## Summary", data[1]["body"])
        self.assertEqual(data[1]["id"], "PM-003")
        self.assertEqual(len(data[2]["matches"]), 1)
        self.assertEqual(data[2]["matches"][0]["id"], "PM-003")
        self.assertEqual(data[3], {"ok": True, "issues": []})
        self.assertEqual(data[4], {"ok": True, "issues": []})
        self.assertEqual(data[5]["total"], 5)

    def test_list_filters_are_combined(self) -> None:
        response = self.exchange(
            call("list_postmortems", 1, status="open", affected="search_tool", severity="high"),
        )[0]
        data = response["result"]["structuredContent"]["postmortems"]
        self.assertEqual([row["id"] for row in data], ["PM-005"])

    def test_parse_errors_invalid_requests_and_unknown_methods_do_not_end_session(self) -> None:
        replies = self.exchange(
            "{",
            "null",
            "[1]",
            '{"method":"ping","id":1}',
            "NaN",
            '{"jsonrpc":"2.0","method":"ping","id":false}',
            request("unknown", "unknown"),
            '{"jsonrpc":"2.0","method":"notifications/unrecognized"}',
            request("ping", 42),
        )
        self.assertEqual(len(replies), 8)
        self.assertEqual(
            [r["error"]["code"] for r in replies[:-1]],
            [-32700, -32600, -32600, -32600, -32700, -32600, -32601],
        )
        self.assertIsNone(replies[0]["id"])
        self.assertEqual(replies[-2]["id"], "unknown")
        self.assertEqual(replies[-1], {"jsonrpc": "2.0", "id": 42, "result": {}})

    def test_wrong_arguments_have_invalid_params_errors(self) -> None:
        replies = self.exchange(
            request("tools/call", 1, []),
            request("tools/call", 2, {"name": "postmortem_stats", "arguments": []}),
            call("missing", 3),
            call("get_postmortem", 4),
            call("get_postmortem", 5, id="PM-999"),
            call("list_postmortems", 6, status="future"),
            call("search_similar_incidents", 7, query="test", threshold=1.1),
            call("search_similar_incidents", 8, query="test", limit=True),
            call("search_similar_incidents", 9, query=[], limit=2),
            call("search_similar_incidents", 10, query="test", threshold=0, limit=-1),
            call("check_index", 11, root="elsewhere"),
            request("tools/call", 12, {"name": {}}),
            call("search_similar_incidents", 13, query=" "),
            request("ping", 14),
        )
        self.assertEqual([r["id"] for r in replies], list(range(1, 15)))
        self.assertEqual([r["error"]["code"] for r in replies[:-1]], [-32602] * 13)
        self.assertEqual(replies[-1]["result"], {})

    def test_invalid_encoding_and_unterminated_arrays_return_parse_errors(self) -> None:
        for raw in (b"\xff", b"[" * 5000):
            reply = handle_line(EXAMPLES, raw)
            assert reply is not None
            self.assertEqual(reply["error"]["code"], -32700)

    def test_deep_arrays_are_rejected_even_if_the_decoder_accepts_them(self) -> None:
        reply = handle_line(EXAMPLES, b"[" * 5000 + b"]" * 5000)
        assert reply is not None
        self.assertIn(reply["error"]["code"], (-32700, -32600))


class InvalidCollectionTests(CollectionTest):
    def test_validation_and_index_failures_are_tool_data(self) -> None:
        self.incident(status="closed")
        stdin = call("validate_postmortems", 1) + "\n" + call("check_index", 2) + "\n"
        result = cli("mcp", cwd=self.root, stdin=stdin)
        self.assertEqual(result.returncode, 0, result.stderr)
        data = [
            json.loads(line)["result"]["structuredContent"]
            for line in result.stdout.splitlines()
        ]
        self.assertEqual(len(data), 2)
        self.assertTrue(all(not item["ok"] for item in data))
        self.assertEqual([issue["field"] for issue in data[0]["issues"]], ["regression_test"])
        self.assertEqual(
            [issue["field"] for issue in data[1]["issues"]], ["regression_test", "index"]
        )
        self.assertFalse((self.root / "INDEX.md").exists())
