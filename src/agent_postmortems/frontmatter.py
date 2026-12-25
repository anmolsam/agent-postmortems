"""The small, string-only frontmatter dialect used by incident files."""

from __future__ import annotations

import json
import re

Value = str | list[str]


class FrontmatterError(ValueError):
    def __init__(self, line: int, field: str, reason: str) -> None:
        self.line = line
        self.field = field
        super().__init__(f"line {line}: {reason}")


def _quoted(text: str) -> tuple[str, str]:
    if text.startswith("'"):
        match = re.match(r"'((?:[^']|'')*)'", text)
        if match is None:
            raise ValueError("unterminated single-quoted string")
        return match[1].replace("''", "'"), text[match.end() :]
    try:
        value, end = json.JSONDecoder().raw_decode(text)
    except ValueError as exc:
        raise ValueError("invalid double-quoted string or escape") from exc
    if not isinstance(value, str) or not value.isprintable():
        raise ValueError("expected a printable, single-line string")
    return value, text[end:]


def _scalar(text: str) -> str:
    if text.startswith(("'", '"')):
        value, rest = _quoted(text)
        if rest.strip():
            raise ValueError("unexpected text after quoted string")
        return value
    if text.startswith(("[", "{")):
        raise ValueError("nested values are unsupported")
    return text


def _inline_list(text: str) -> list[str]:
    if not text.endswith("]"):
        raise ValueError("missing closing ']'")
    rest = text[1:-1].strip()
    items: list[str] = []
    while rest:
        if rest.startswith(("'", '"')):
            value, rest = _quoted(rest)
            rest = rest.lstrip()
        else:
            value, comma, tail = rest.partition(",")
            if "[" in value or "]" in value:
                raise ValueError("unexpected bracket in list")
            value = _scalar(value.strip())
            if not value:
                raise ValueError("empty list item")
            rest = comma + tail
        items.append(value)
        if rest:
            if not rest.startswith(","):
                raise ValueError("expected ',' between list items")
            rest = rest[1:].lstrip()
            if not rest:
                raise ValueError("missing final list item")
    return items


def parse_frontmatter(text: str) -> tuple[dict[str, Value], str]:
    """Return fields and the unmodified Markdown body. No implicit type conversions."""
    lines = text.removeprefix("\ufeff").splitlines(keepends=True)
    if not lines or lines[0].rstrip() != "---":
        raise FrontmatterError(1, "frontmatter", "expected opening '---'")

    fields: dict[str, Value] = {}
    pending: str | None = None
    for line_no, line in enumerate(lines[1:], 2):
        if line.rstrip() == "---":
            return fields, "".join(lines[line_no:])
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped == "-" or stripped.startswith("- "):
            if pending is None:
                raise FrontmatterError(line_no, "frontmatter", "unexpected list item")
            items = fields[pending]
            if not isinstance(items, list):
                items = []
                fields[pending] = items
            try:
                items.append(_scalar(stripped[1:].strip()))
            except ValueError as exc:
                raise FrontmatterError(line_no, pending, str(exc)) from exc
            continue

        key, sep, raw = line.partition(":")
        key = key.rstrip()
        if not sep or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", key):
            raise FrontmatterError(
                line_no, "frontmatter", "expected a top-level 'field: value'"
            )
        if key in fields:
            raise FrontmatterError(line_no, key, "duplicate field")
        raw = raw.strip()
        pending = key if not raw else None
        try:
            fields[key] = _inline_list(raw) if raw.startswith("[") else _scalar(raw)
        except ValueError as exc:
            raise FrontmatterError(line_no, key, str(exc)) from exc
    raise FrontmatterError(len(lines) + 1, "frontmatter", "expected closing '---'")
