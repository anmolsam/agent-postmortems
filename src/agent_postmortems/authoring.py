"""Initialize a collection and safely allocate its next number."""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from string import Template

from .index import write_index
from .repository import Repository, has_errors, load_repository, parse_incident

TEMPLATE = """---
id: $id
title: $title
date: $date
severity: $severity
affected: $affected
root_cause: $root_cause
blast_radius: $blast_radius
regression_test: $regression_test
prevention_rule: $prevention_rule
status: $status
tags: $tags
---

## Summary

What failed and who noticed?

## Timeline

List events with timestamps and time zones.

## Root Cause

Describe the mechanism and contributing conditions.

## Detection

What signal exposed the failure?

## Resolution

How was service restored and verified?

## Prevention

Describe the guardrail and the regression test.
"""

WORKFLOW = """name: Postmortems
on: [pull_request]
permissions:
  contents: read
jobs:
  gate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: python -m pip install agent-postmortems
      - run: agent-postmortems check-pr --base "$BASE" --pr-text="$PR_TEXT"
        env:
          BASE: ${{ github.event.pull_request.base.sha }}
          PR_TEXT: ${{ github.event.pull_request.body }}
"""


def initialize(directory: Path, *, ci: bool = False) -> list[str]:
    """Create missing files without replacing local edits."""
    root = directory.resolve()
    folder = root / "postmortems"
    if folder.is_symlink():
        raise ValueError("postmortems must be a local directory")
    folder.mkdir(parents=True, exist_ok=True)
    targets = {folder / "TEMPLATE.md": TEMPLATE}
    if ci:
        workflows = root / ".github" / "workflows"
        if workflows.parent.is_symlink() or workflows.is_symlink():
            raise ValueError("workflow directory must be local")
        workflows.mkdir(parents=True, exist_ok=True)
        targets[workflows / "postmortems.yml"] = WORKFLOW
    created = []
    for file, content in targets.items():
        if not file.exists():
            with file.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(content)
            created.append(file.relative_to(root).as_posix())
    if not (root / "INDEX.md").exists():
        repo = load_repository(root)
        _require_valid(repo)
        write_index(repo)
        created.append("INDEX.md")
    return created


def _require_valid(repo: Repository) -> None:
    if not repo.ok:
        raise ValueError("\n".join(map(str, repo.issues)))


def _render(template: str, values: dict[str, str | list[str]]) -> str:
    header, delimiter, body = template.partition("\n---\n")
    quoted = {key: json.dumps(value, ensure_ascii=False) for key, value in values.items()}
    readable = {
        key: value if isinstance(value, str) else ", ".join(value)
        for key, value in values.items()
    }
    return (
        Template(header).safe_substitute(quoted)
        + delimiter
        + Template(body).safe_substitute(readable)
    )


def create_incident(
    directory: Path,
    *,
    title: str,
    severity: str = "medium",
    affected: Sequence[str] = ("agent",),
    tags: Sequence[str] = ("untriaged",),
    when: str | None = None,
    root_cause: str = "Under investigation",
    blast_radius: str = "Scope under investigation",
    regression_test: str | None = None,
    prevention_rule: str = "Require review before repeating the failed action.",
    status: str = "open",
) -> str:
    root = directory.resolve()
    folder = root / "postmortems"
    if not folder.exists():
        initialize(root)
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("expected a local postmortems directory")
    lock = folder / ".new.lock"
    try:
        lock.touch(exist_ok=False)
    except FileExistsError as exc:
        raise ValueError("another writer holds postmortems/.new.lock") from exc
    try:
        repo = load_repository(root)
        _require_valid(repo)
        number = repo.incidents[-1].number + 1 if repo.incidents else 1
        stem = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
        slug = re.sub("[^a-z0-9]+", "-", stem.lower())[:72].strip("-") or "incident"
        path = f"postmortems/{number:03d}-{slug}.md"
        values: dict[str, str | list[str]] = {
            "id": f"PM-{number:03d}",
            "title": title,
            "date": when if when is not None else date.today().isoformat(),
            "severity": severity,
            "affected": list(affected),
            "root_cause": root_cause,
            "blast_radius": blast_radius,
            "regression_test": (
                regression_test
                if regression_test is not None
                else f"tests/test_{slug.replace('-', '_')}.py"
            ),
            "prevention_rule": prevention_rule,
            "status": status,
            "tags": list(tags),
        }
        source = folder / "TEMPLATE.md"
        if source.is_symlink():
            raise ValueError("TEMPLATE.md must be a regular file")
        template = source.read_text(encoding="utf-8") if source.exists() else TEMPLATE
        text = _render(template, values)
        record, issues = parse_incident(root, path, text)
        if not record or has_errors(issues):
            raise ValueError("\n".join(map(str, issues)))

        target = root / path
        stream = target.open("x", encoding="utf-8", newline="\n")
        try:
            with stream:
                stream.write(text)
            updated = Repository(root, (*repo.incidents, record), repo.issues)
            write_index(updated, protect_existing=True)
        except (OSError, ValueError):
            target.unlink()
            raise
        return path
    finally:
        lock.unlink()
