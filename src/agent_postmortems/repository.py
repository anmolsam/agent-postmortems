"""Read a collection once, keeping diagnostics alongside its parseable records."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .frontmatter import FrontmatterError, Value, parse_frontmatter

SEVERITIES = ("low", "medium", "high", "critical")
STATUSES = ("open", "mitigated", "closed")
ID_PATTERN = re.compile(r"PM-([0-9]{3,})")
FILENAME = re.compile(r"([0-9]{3,})(?:-[a-z0-9]+(?:-[a-z0-9]+)*)?\.md")
PR_REFERENCE = re.compile(r"(?:#|PR-)[1-9][0-9]*")


@dataclass(frozen=True)
class Issue:
    path: str
    field: str
    message: str
    level: str = "error"

    def __str__(self) -> str:
        return f"{self.path}: {self.level}: {self.field}: {self.message}"


def has_errors(issues: tuple[Issue, ...] | list[Issue]) -> bool:
    return any(issue.level == "error" for issue in issues)


@dataclass(frozen=True)
class Postmortem:
    path: str
    id: str
    title: str
    date: str
    severity: str
    affected: tuple[str, ...]
    root_cause: str
    blast_radius: str
    regression_test: str
    prevention_rule: str
    status: str
    tags: tuple[str, ...]
    body: str

    @property
    def number(self) -> int:
        return int(self.id[3:])


@dataclass(frozen=True)
class Repository:
    root: Path
    incidents: tuple[Postmortem, ...]
    issues: tuple[Issue, ...]

    @property
    def ok(self) -> bool:
        return not has_errors(self.issues)


def _regression_error(root: Path, value: str, closed: bool) -> str | None:
    if PR_REFERENCE.fullmatch(value):
        return None
    path, *selectors = value.split("::")
    parts = path.removeprefix("./").split("/")
    if (
        any(p in ("", ".", "..") or not re.fullmatch(r"[\w.-]+", p) for p in parts)
        or any(not s.isidentifier() for s in selectors)
        or not Path(parts[-1]).suffix
    ):
        return "expected a relative test file, optionally with ::test_name, or #123 / PR-123"
    named_test = re.search(r"(?:^|[_.-])(?:tests?|spec)(?:[_.-]|$)", parts[-1])
    test_folder = set(parts[:-1]).intersection({"test", "tests", "spec", "specs", "__tests__"})
    documentation = Path(parts[-1]).suffix.lower() in {".md", ".rst", ".txt"}
    if not named_test and documentation:
        return "documentation must have an explicit test or spec filename to serve as a test"
    if not named_test and not test_folder:
        return "expected a test file name or a file in a test directory"
    if closed:
        target = root.joinpath(*parts)
        try:
            if not target.resolve().is_relative_to(root) or not target.is_file():
                return (
                    f"closed incident needs an existing test file inside the repository: {path}"
                )
        except (OSError, RuntimeError):
            return f"cannot verify test file: {path}"
    return None


def parse_incident(root: Path, path: str, text: str) -> tuple[Postmortem | None, list[Issue]]:
    """Validate one document. Keep records with usable IDs for diagnostics and stats."""
    try:
        fields, body = parse_frontmatter(text)
    except FrontmatterError as exc:
        return None, [Issue(path, exc.field, str(exc))]
    issues: list[Issue] = []

    def error(field: str, message: str) -> None:
        issues.append(Issue(path, field, message))

    def scalar(key: str) -> str:
        raw = fields.get(key)
        if not isinstance(raw, str) or not raw.strip() or not raw.isprintable():
            error(key, "required non-empty single-line string")
            return ""
        return raw.strip()

    def names(key: str) -> tuple[str, ...]:
        raw: Value = fields.get(key, [])
        if key == "affected" and isinstance(raw, str):
            raw = [raw]
        if (
            not isinstance(raw, list)
            or not raw
            or any(not item.strip() or not item.isprintable() for item in raw)
        ):
            error(
                key,
                "required non-empty list of names"
                if key == "tags"
                else "expected a role, tool, or non-empty list of names",
            )
            return ()
        if key == "affected" and any(not re.search(r"[^\W_]", item) for item in raw):
            error(key, "each affected name must contain a letter or digit for path matching")
            return ()
        return tuple(dict.fromkeys(item.strip() for item in raw))

    incident_id = scalar("id")
    title = scalar("title")
    when = scalar("date")
    severity = scalar("severity")
    affected = names("affected")
    cause = scalar("root_cause")
    radius = scalar("blast_radius")
    test = scalar("regression_test")
    prevention = scalar("prevention_rule")
    status = scalar("status")
    tags = names("tags")

    if when:
        try:
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", when):
                raise ValueError
            date.fromisoformat(when)
        except ValueError:
            error("date", "expected a real calendar date in YYYY-MM-DD form")
    if severity and severity not in SEVERITIES:
        error("severity", f"expected one of {', '.join(SEVERITIES)}")
    if status and status not in STATUSES:
        error("status", f"expected one of {', '.join(STATUSES)}")
    if test:
        problem = _regression_error(root, test, status == "closed")
        if problem:
            error("regression_test", problem)

    match = ID_PATTERN.fullmatch(incident_id)
    # A valid number must also fit in a filename.
    if (
        not match
        or len(match[1]) > 255
        or match[1] == "000"
        or match[1] != f"{int(match[1]):03d}"
    ):
        if incident_id:
            error("id", "expected PM-001, PM-002, ... with at least three digits")
        return None, issues
    filename = FILENAME.fullmatch(Path(path).name)
    if not filename or filename[1] != match[1]:
        error(
            "id", f"{incident_id} requires filename {match[1]}-short-title.md or {match[1]}.md"
        )

    return Postmortem(
        path,
        incident_id,
        title,
        when,
        severity,
        affected,
        cause,
        radius,
        test,
        prevention,
        status,
        tags,
        body,
    ), issues


def _numbering_issues(records: list[Postmortem]) -> list[Issue]:
    issues: list[Issue] = []
    seen: dict[int, str] = {}
    previous = 0
    for incident in records:
        number = incident.number
        if number in seen:
            issues.append(
                Issue(incident.path, "id", f"duplicate {incident.id}, also in {seen[number]}")
            )
            continue
        if number > previous + 1:
            missing = f"PM-{previous + 1:03d}"
            if number > previous + 2:
                missing += f" through PM-{number - 1:03d}"
            issues.append(
                Issue(incident.path, "id", f"numbering gap: missing {missing}", "warning")
            )
        seen[number] = incident.path
        previous = number
    return issues


def load_repository(directory: str | Path = ".") -> Repository:
    """Read the root's postmortems directory in numeric ID order."""
    root = Path(directory).resolve()
    folder = root / "postmortems"
    if folder.is_symlink() or not folder.is_dir():
        issue = Issue(
            "postmortems", "directory", "expected a local directory, run 'init' first"
        )
        return Repository(root, (), (issue,))
    records: list[Postmortem] = []
    issues: list[Issue] = []
    for file in sorted(folder.iterdir()):
        if file.name == "TEMPLATE.md" or file.suffix.lower() != ".md":
            continue
        path = file.relative_to(root).as_posix()
        if file.is_symlink() or not file.is_file():
            issues.append(Issue(path, "file", "expected a regular Markdown file"))
            continue
        try:
            text = file.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            issues.append(Issue(path, "file", f"cannot read UTF-8 document: {exc}"))
            continue
        record, problems = parse_incident(root, path, text)
        issues.extend(problems)
        if record:
            records.append(record)
    records.sort(key=lambda record: record.number)
    issues.extend(_numbering_issues(records))
    return Repository(root, tuple(records), tuple(issues))


def stats(repo: Repository) -> dict[str, object]:
    """Count parseable incidents, including those missing a required test."""
    by_severity = Counter(dict.fromkeys(SEVERITIES, 0))
    by_status = Counter(dict.fromkeys(STATUSES, 0))
    affected: Counter[str] = Counter()
    tags: Counter[str] = Counter()
    test_errors = {i.path for i in repo.issues if i.field == "regression_test"}
    missing = 0
    for record in repo.incidents:
        by_severity[record.severity] += 1
        by_status[record.status] += 1
        affected.update(record.affected)
        tags.update(set(tag.casefold() for tag in record.tags))
        if record.status == "closed" and record.path in test_errors:
            missing += 1
    ranked = sorted(tags.items(), key=lambda item: (-item[1], item[0]))
    return {
        "total": len(repo.incidents),
        "by_severity": dict(by_severity),
        "by_status": dict(by_status),
        "by_affected": dict(sorted(affected.items())),
        "top_tags": dict(ranked[:10]),
        "closed_without_test": missing,
    }
