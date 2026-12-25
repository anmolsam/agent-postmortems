from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from agent_postmortems import load_repository, write_index

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


def cli(*args: str, stdin: str = "", cwd: Path = ROOT) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run(
        [sys.executable, "-m", "agent_postmortems", *args],
        cwd=cwd,
        env=env,
        text=True,
        input=stdin,
        capture_output=True,
        timeout=15,
    )


class CollectionTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "postmortems"
        self.folder.mkdir()

    def incident(
        self, number: int = 1, *, filename: str | None = None, **changes: str | None
    ) -> Path:
        fields = {
            "id": f"PM-{number:03d}",
            "title": "Partial response",
            "date": "2024-02-29",
            "severity": "high",
            "affected": "[search_tool, researcher]",
            "root_cause": "The tool reached its time limit.",
            "blast_radius": "One response",
            "regression_test": "tests/test_search.py::test_deadline",
            "prevention_rule": "Reject partial results.",
            "status": "open",
            "tags": "[timeout, partial]",
        }
        lines = [f"{k}: {v}" for k, v in {**fields, **changes}.items() if v is not None]
        path = self.folder / (filename or f"{number:03d}-response.md")
        path.write_text(
            "\n".join(["---", *lines, "---", "", "## Summary", "Timed out.", ""]),
            encoding="utf-8",
        )
        return path

    def index(self) -> Path:
        return write_index(load_repository(self.root))
