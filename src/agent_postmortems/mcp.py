"""Read-only MCP tools on a newline-delimited JSON-RPC 2.0 stream."""

from __future__ import annotations

import json
import math
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any, NoReturn

from . import __version__
from .index import check_index
from .repository import SEVERITIES, STATUSES, has_errors, load_repository, stats
from .search import search

PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
Object = dict[str, Any]


class RPCError(Exception):
    def __init__(self, code: int, message: str) -> None:
        self.code = code
        super().__init__(message)


def _tool(
    name: str,
    description: str,
    properties: Object | None = None,
    required: tuple[str, ...] = (),
) -> Object:
    return {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": properties or {},
            "required": list(required),
            "additionalProperties": False,
        },
    }


TOOLS = [
    _tool(
        "list_postmortems",
        "List incident summaries, optionally filtering by status, severity and affected name.",
        {
            "status": {"type": "string", "enum": list(STATUSES)},
            "severity": {"type": "string", "enum": list(SEVERITIES)},
            "affected": {"type": "string", "minLength": 1},
        },
    ),
    _tool(
        "get_postmortem",
        "Get one incident and its Markdown body by ID.",
        {"id": {"type": "string", "minLength": 1}},
        ("id",),
    ),
    _tool(
        "search_similar_incidents",
        "Rank past failures and return prevention rules and tests.",
        {
            "query": {"type": "string", "minLength": 1},
            "limit": {"type": "integer", "minimum": 1, "default": 5},
            "threshold": {"type": "number", "minimum": 0, "maximum": 1, "default": 0.1},
        },
        ("query",),
    ),
    _tool("check_index", "Check validation, numbering and INDEX.md drift."),
    _tool("validate_postmortems", "Validate incident metadata and closed regression tests."),
    _tool("postmortem_stats", "Count incidents by severity, status, affected name and tag."),
]


def _arguments(name: object, args: object) -> Object:
    tool = next((spec for spec in TOOLS if spec["name"] == name), None)
    if not tool:
        raise RPCError(-32602, "Unknown tool")
    if not isinstance(args, dict):
        raise RPCError(-32602, "Expected an arguments object")
    schema = tool["inputSchema"]
    properties = schema["properties"]
    for key in schema["required"]:
        if key not in args:
            raise RPCError(-32602, f"Missing argument: {key}")
    for key, value in args.items():
        if key not in properties:
            raise RPCError(-32602, f"Unexpected argument: {key}")
        spec = properties[key]
        if spec["type"] == "string":
            valid = (
                isinstance(value, str)
                and bool(value.strip())
                and ("enum" not in spec or value in spec["enum"])
            )
        else:
            valid = (
                type(value) in (int, float)
                and (spec["type"] != "integer" or type(value) is int)
                and value >= spec["minimum"]
                and ("maximum" not in spec or value <= spec["maximum"])
            )
        if not valid:
            raise RPCError(-32602, f"Invalid argument: {key}")
    return args


def _call(root: Path, params: Object) -> Object:
    name = params.get("name")
    args = _arguments(name, params.get("arguments", {}))
    repo = load_repository(root)
    if name == "list_postmortems":
        summaries = []
        for record in repo.incidents:
            if "status" in args and record.status != args["status"]:
                continue
            if "severity" in args and record.severity != args["severity"]:
                continue
            if "affected" in args and args["affected"] not in record.affected:
                continue
            summary = asdict(record)
            del summary["body"]
            summaries.append(summary)
        return {"postmortems": summaries}
    if name == "get_postmortem":
        for record in repo.incidents:
            if record.id == args["id"]:
                return asdict(record)
        raise RPCError(-32602, "Unknown postmortem ID")
    if name == "search_similar_incidents":
        matches = search(repo, **args)
        return {"matches": [asdict(match) for match in matches]}
    if name == "postmortem_stats":
        return stats(repo)
    issues = check_index(repo) if name == "check_index" else repo.issues
    return {"ok": not has_errors(issues), "issues": [asdict(issue) for issue in issues]}


def _dispatch(root: Path, method: str, params: Object) -> Object:
    if method == "initialize":
        version = params.get("protocolVersion", PROTOCOLS[0])
        return {
            "protocolVersion": version if version in PROTOCOLS else PROTOCOLS[0],
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "agent-postmortems", "version": __version__},
        }
    if method in ("ping", "notifications/initialized"):
        return {}
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call":
        data = _call(root, params)
        return {
            "content": [{"type": "text", "text": json.dumps(data)}],
            "structuredContent": data,
            "isError": False,
        }
    raise RPCError(-32601, "Method not found")


def _invalid_constant(value: str) -> NoReturn:
    raise ValueError(f"Invalid JSON number: {value}")


def handle_line(root: Path, line: bytes) -> Object | None:
    request_id: object = None
    try:
        try:
            request = json.loads(line.decode("utf-8"), parse_constant=_invalid_constant)
        except (ValueError, RecursionError) as exc:
            raise RPCError(-32700, "Parse error") from exc
        if (
            not isinstance(request, dict)
            or request.get("jsonrpc") != "2.0"
            or not isinstance(request.get("method"), str)
        ):
            raise RPCError(-32600, "Invalid Request")
        if "id" not in request:
            # Initialized and other notifications require no response or persistent state.
            return None
        identity = request["id"]
        if identity is not None and (
            type(identity) not in (int, float, str)
            or (isinstance(identity, float) and not math.isfinite(identity))
        ):
            raise RPCError(-32600, "Invalid request ID")
        request_id = identity
        params = request.get("params", {})
        if not isinstance(params, dict):
            raise RPCError(-32602, "Expected a params object")
        result = _dispatch(root, request["method"], params)
        return {"jsonrpc": "2.0", "id": request_id, "result": result}
    except RPCError as exc:
        error = {"code": exc.code, "message": str(exc)}
    except Exception:
        # One failed request must not terminate the client's stream or expose local paths.
        error = {"code": -32603, "message": "Internal error"}
    return {"jsonrpc": "2.0", "id": request_id, "error": error}


def serve(root: Path) -> None:
    for line in sys.stdin.buffer:
        response = handle_line(root, line)
        if response is not None:
            print(json.dumps(response, allow_nan=False), flush=True)
