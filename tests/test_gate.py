import subprocess
from unittest.mock import patch

from agent_postmortems import check_pr, load_repository
from agent_postmortems.gate import changed_files, worktree_files

from .support import CollectionTest


class GateTests(CollectionTest):
    def setUp(self) -> None:
        super().setUp()
        self.incident()
        self.index()

    def test_open_incident_blocks_exact_component_words(self) -> None:
        repo = load_repository(self.root)
        for path in (
            "tools/search_tool.py",
            "src/SEARCH-TOOL/runner.py",
            "tools/searchTool.ts",
            "roles/researcher/worker.py",
            r"tools\search_tool.py",
            "tests/test_search_tool.py",
        ):
            with self.subTest(path=path):
                issues = check_pr(repo, [path])
                self.assertEqual(len(issues), 1)
                self.assertIn("PM-001", str(issues[0]))
                self.assertIn("Reject partial results", str(issues[0]))

    def test_ignores_partial_words_and_unrelated_files(self) -> None:
        repo = load_repository(self.root)
        self.assertEqual(
            check_pr(repo, ["src/researchers.py", "src/search_toolkit.py", "docs.md"]), ()
        )
        self.assertEqual(check_pr(repo, []), ())

    def test_changed_existing_incident_satisfies_gate(self) -> None:
        issues = check_pr(
            load_repository(self.root), ["researcher.py", "./postmortems/001-response.md"]
        )
        self.assertEqual(issues, ())

    def test_only_real_incident_files_count(self) -> None:
        for path in ("postmortems/removed.md", "INDEX.md", "postmortems/TEMPLATE.md"):
            with self.subTest(path=path):
                self.assertTrue(check_pr(load_repository(self.root), ["researcher.py", path]))

    def test_each_affected_incident_must_be_acknowledged(self) -> None:
        self.incident(2)
        self.index()
        repo = load_repository(self.root)
        paths = ["researcher.py"]
        self.assertEqual(len(check_pr(repo, paths, ["PM-001"])), 1)
        self.assertEqual(check_pr(repo, paths, ["PM-001", "PM-002"]), ())

    def test_closed_and_mitigated_do_not_block(self) -> None:
        self.incident(status="closed", regression_test="#45")
        self.incident(2, status="mitigated")
        self.index()
        self.assertEqual(check_pr(load_repository(self.root), ["researcher.py"]), ())

    def test_acknowledgement_cannot_override_drift_or_missing_test(self) -> None:
        self.incident(status="closed")
        issues = check_pr(
            load_repository(self.root), ["postmortems/001-response.md"], ["PM-001"]
        )
        self.assertEqual({i.field for i in issues}, {"regression_test", "index"})

    def test_changed_paths_must_be_relative(self) -> None:
        for path in ("../search_tool.py", "/search_tool.py", ""):
            with self.subTest(path=path), self.assertRaises(ValueError):
                check_pr(load_repository(self.root), [path])

    def test_git_diff_parses_null_separated_paths_without_a_shell(self) -> None:
        result = subprocess.CompletedProcess([], 0, b"src/a b.py\0src/new\nfile.py\0", b"")
        with (
            patch("pathlib.Path.exists", return_value=True),
            patch("agent_postmortems.gate.subprocess.run", return_value=result) as run,
        ):
            self.assertEqual(
                changed_files(self.root, "main"), ["src/a b.py", "src/new\nfile.py"]
            )
        command = run.call_args.args[0]
        self.assertEqual(command[:2], ["git", "diff"])
        self.assertIn("-z", command)
        self.assertIn("--name-only", command)
        self.assertIn("main...HEAD", command)
        self.assertNotIn("shell", run.call_args.kwargs)

    def test_git_failure_is_not_an_empty_change_set(self) -> None:
        result = subprocess.CompletedProcess([], 128, b"", b"bad revision")
        with (
            patch("pathlib.Path.exists", return_value=True),
            patch("agent_postmortems.gate.subprocess.run", return_value=result),
        ):
            with self.assertRaisesRegex(ValueError, "bad revision"):
                changed_files(self.root, "missing")
        with self.assertRaises(ValueError):
            changed_files(self.root, "--help")
        with self.assertRaisesRegex(ValueError, "no local Git"):
            changed_files(self.root, "main")

    def test_worktree_preserves_paths_and_checks_both_sides_of_moves(self) -> None:
        (self.root / ".git").mkdir()
        output = b" D src/search_tool.py\0A  src/client.py\0 M  notes.txt\0?? dir/a\nb.py\0"
        result = subprocess.CompletedProcess([], 0, output, b"")
        with patch("agent_postmortems.gate.subprocess.run", return_value=result) as run:
            paths = worktree_files(self.root)
        self.assertEqual(
            paths, ["src/search_tool.py", "src/client.py", " notes.txt", "dir/a\nb.py"]
        )
        self.assertIn("--no-renames", run.call_args.args[0])
        self.assertIn("-z", run.call_args.args[0])
        self.assertIn("PM-001", str(check_pr(load_repository(self.root), paths)[0]))

    def test_worktree_status_failure_does_not_pass_the_gate(self) -> None:
        (self.root / ".git").mkdir()
        result = subprocess.CompletedProcess([], 128, b"", b"unreadable index")
        with (
            patch("agent_postmortems.gate.subprocess.run", return_value=result),
            self.assertRaisesRegex(
                ValueError, "cannot read working tree status: unreadable index"
            ),
        ):
            worktree_files(self.root)
