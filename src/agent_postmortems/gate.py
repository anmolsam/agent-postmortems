"""A deterministic PR policy shared by local checks and CI."""

from __future__ import annotations

import re
import subprocess
from collections.abc import Iterable
from pathlib import Path, PurePosixPath

from .index import check_index
from .repository import Issue, Repository


def changed_files(root: Path, base: str) -> list[str]:
    if not base or base.startswith("-") or "\0" in base:
        raise ValueError("expected a base revision")
    if not (root / ".git").exists():
        raise ValueError("no local Git checkout, provide --changed-files")
    result = subprocess.run(
        [
            "git",
            "diff",
            "--no-ext-diff",
            "--no-renames",
            "--name-only",
            "-z",
            f"{base}...HEAD",
            "--",
        ],
        cwd=root,
        capture_output=True,
        check=False,
    )
    if result.returncode:
        detail = result.stderr.decode(errors="replace").strip()
        raise ValueError(f"cannot diff {base}...HEAD: {detail or 'check the base revision'}")
    return [
        part.decode(errors="surrogateescape") for part in result.stdout.split(b"\0") if part
    ]


def _words(name: str) -> tuple[str, ...]:
    name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name)
    return tuple(re.findall(r"[^\W_]+", name.casefold()))


def _touches(component: str, path: str) -> bool:
    wanted, actual = _words(component), _words(path)
    return bool(wanted) and any(
        actual[start : start + len(wanted)] == wanted for start in range(len(actual))
    )


def check_pr(
    repo: Repository, files: Iterable[str], references: Iterable[str] = ()
) -> tuple[Issue, ...]:
    """Always check integrity. A changed incident or an explicit ID addresses a warning."""
    issues = list(check_index(repo))
    paths = {PurePosixPath(path.replace("\\", "/")).as_posix() for path in files}
    for path in paths:
        if path in ("", ".") or path.startswith("/") or ".." in path.split("/"):
            raise ValueError("changed files must be repository-relative paths")
    if any(record.path in paths for record in repo.incidents):
        return tuple(issues)

    acknowledged = set(references)
    for record in repo.incidents:
        if record.status != "open" or record.id in acknowledged or not record.prevention_rule:
            continue
        touched = sorted(
            path for path in paths if any(_touches(name, path) for name in record.affected)
        )
        if touched:
            issues.append(
                Issue(
                    record.path,
                    "prevention_rule",
                    f"{touched[0]} touches open {record.id}: {record.prevention_rule} "
                    f"Update an incident or reference {record.id}.",
                )
            )
    return tuple(issues)
