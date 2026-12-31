"""Command-line interface for incident collections."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path

from . import __version__
from .authoring import create_incident, initialize
from .gate import changed_files, check_pr, worktree_files
from .index import check_index, write_index
from .repository import SEVERITIES, STATUSES, Issue, has_errors, load_repository, stats
from .search import search


def _root_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--root", "--dir", type=Path, default=Path("."), help="collection root")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agent-postmortems", description="Record incidents and enforce prevention rules."
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="create a collection and template")
    init.add_argument("root", type=Path, nargs="?", default=Path("."), metavar="DIR")
    init.add_argument("--ci", action="store_true", help="also create a pull request workflow")

    new = commands.add_parser("new", help="create the next incident and refresh the index")
    _root_option(new)
    new.add_argument("--title", required=True)
    new.add_argument("--severity", choices=SEVERITIES, default="medium")
    new.add_argument("--status", choices=STATUSES, default="open")
    new.add_argument(
        "--affected", action="append", help="role or tool, repeatable or comma-separated"
    )
    new.add_argument("--tags", "--tag", action="append", help="repeatable or comma-separated")
    new.add_argument("--date", metavar="YYYY-MM-DD", help="defaults to the local date")
    new.add_argument("--root-cause", default="Under investigation")
    new.add_argument("--blast-radius", default="Scope under investigation")
    new.add_argument("--regression-test", help="relative test path or PR reference")
    new.add_argument(
        "--prevention-rule", default="Require review before repeating the failed action."
    )

    validate = commands.add_parser("validate", help="check incident files and numbering")
    index = commands.add_parser("index", help="generate or check INDEX.md")
    for sub in (validate, index):
        sub.add_argument("root", type=Path, nargs="?", default=Path("."), metavar="DIR")
    index.add_argument("--check", action="store_true", help="report drift without writing")

    gate = commands.add_parser("check-pr", help="check integrity and open prevention rules")
    _root_option(gate)
    changes = gate.add_mutually_exclusive_group()
    changes.add_argument("--base", default="HEAD~1", help="diff BASE...HEAD (default HEAD~1)")
    changes.add_argument(
        "--worktree",
        action="store_true",
        help="check staged, unstaged and untracked files in the local Git checkout",
    )
    changes.add_argument(
        "--changed-files", nargs="*", metavar="FILE", help="explicit changed paths"
    )
    gate.add_argument(
        "--reference",
        action="append",
        default=[],
        metavar="PM-NNN",
        help="acknowledge an incident (repeatable)",
    )
    gate.add_argument("--pr-text", default="", help="scan PR text for incident IDs")

    find = commands.add_parser("search", help="rank similar historical incidents")
    _root_option(find)
    source = find.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "query", nargs="?", metavar="QUERY", help="incident text or '-' for stdin"
    )
    source.add_argument("--file", type=Path, help="UTF-8 incident log or '-' for stdin")
    find.add_argument("--limit", type=int, default=5)
    find.add_argument("--threshold", type=float, default=0.1)
    find.add_argument("--json", action="store_true")

    summary = commands.add_parser("stats", help="summarize incident counts")
    _root_option(summary)
    summary.add_argument("--json", action="store_true")

    mcp = commands.add_parser("mcp", help="serve read-only MCP tools on stdio")
    _root_option(mcp)
    return parser


def _report(issues: tuple[Issue, ...], success: str = "") -> int:
    for issue in issues:
        print(issue, file=sys.stderr)
    if has_errors(issues):
        return 1
    if success:
        print(success)
    return 0


def _names(options: list[str] | None, default: str) -> list[str]:
    return [name.strip() for item in options or [default] for name in item.split(",")]


def _run(args: argparse.Namespace) -> int:
    root: Path = args.root
    if args.command == "init":
        created = initialize(root, ci=args.ci)
        print("Created " + ", ".join(created) if created else "Already initialized.")
        return 0
    if root.name == "postmortems" and root.is_dir() and not (root / "postmortems").is_dir():
        root = root.parent
    if args.command == "new":
        path = create_incident(
            root,
            title=args.title,
            severity=args.severity,
            status=args.status,
            when=args.date,
            affected=_names(args.affected, "agent"),
            tags=_names(args.tags, "untriaged"),
            root_cause=args.root_cause,
            blast_radius=args.blast_radius,
            regression_test=args.regression_test,
            prevention_rule=args.prevention_rule,
        )
        print(f"Created {path} and updated INDEX.md")
        return 0
    if args.command == "mcp":
        from .mcp import serve

        serve(root)
        return 0

    repo = load_repository(root)
    if args.command == "validate":
        return _report(repo.issues, f"Validated {len(repo.incidents)} incident(s).")
    if args.command == "index":
        if args.check:
            return _report(check_index(repo), "INDEX.md is up to date.")
        if repo.ok:
            write_index(repo)
        return _report(repo.issues, f"Wrote INDEX.md with {len(repo.incidents)} incident(s).")
    if args.command == "check-pr":
        files = args.changed_files
        if args.worktree:
            files = worktree_files(repo.root)
        elif files is None:
            files = changed_files(repo.root, args.base)
        references = args.reference + re.findall(r"\bPM-[0-9]{3,}\b", args.pr_text)
        return _report(check_pr(repo, files, references), "PR gate passed.")
    if args.command == "search":
        if args.query == "-" or args.file == Path("-"):
            query = sys.stdin.read()
        elif args.file:
            query = args.file.read_text(encoding="utf-8")
        else:
            query = args.query
        matches = search(repo, query, limit=args.limit, threshold=args.threshold)
        if args.json:
            print(json.dumps([asdict(m) for m in matches], indent=2))
        else:
            if not matches:
                print("No similar incidents.")
            for match in matches:
                print(f"{match.id}  {match.score:.3f}  {match.title}")
                print("  Matched:", ", ".join(match.matched_terms))
                print("  Prevention:", match.prevention_rule)
                print("  Regression test:", match.regression_test)
        return _report(repo.issues)
    counts = stats(repo)
    if args.json:
        print(json.dumps(counts, indent=2))
    else:
        for key, value in counts.items():
            if isinstance(value, dict):
                value = ", ".join(f"{k}={v}" for k, v in value.items()) or "none"
            print(f"{key.replace('_', ' ').capitalize()}: {value}")
    return _report(repo.issues)


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.command == "search":
        if args.limit < 1:
            parser.error("--limit must be positive")
        if not 0 <= args.threshold <= 1:
            parser.error("--threshold must be between 0 and 1")
    try:
        return _run(args)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
