import json
import subprocess
import unittest

from agent_postmortems import check_index, load_repository
from agent_postmortems.authoring import create_incident, initialize

from .support import EXAMPLES, CollectionTest, cli


class AuthoringTests(CollectionTest):
    def test_init_and_new_in_empty_directory(self) -> None:
        root = self.root / "journal"
        init = cli("init", str(root), "--ci")
        self.assertEqual(init.returncode, 0, init.stderr)
        self.assertTrue((root / "postmortems" / "TEMPLATE.md").is_file())
        self.assertTrue((root / ".github" / "workflows" / "postmortems.yml").is_file())
        self.assertEqual(check_index(load_repository(root)), ())
        created = cli(
            "new",
            "--title",
            'A "partial" result: #1',
            "--severity",
            "high",
            "--affected",
            "search_tool",
            "--affected",
            "reviewer",
            "--tags",
            "retry,cutoff",
            "--date",
            "2026-04-30",
            "--root-cause",
            "A deadline",
            "--blast-radius",
            "One run",
            "--regression-test",
            "#101",
            "--prevention-rule",
            "Check the result.",
            "--status",
            "closed",
            cwd=root,
        )
        self.assertEqual(created.returncode, 0, created.stderr)
        repo = load_repository(root)
        self.assertEqual(check_index(repo), ())
        incident = repo.incidents[0]
        self.assertEqual(incident.path, "postmortems/001-a-partial-result-1.md")
        self.assertEqual(incident.title, 'A "partial" result: #1')
        self.assertEqual(incident.severity, "high")
        self.assertEqual(incident.affected, ("search_tool", "reviewer"))
        self.assertEqual(incident.tags, ("retry", "cutoff"))
        self.assertEqual(incident.date, "2026-04-30")
        self.assertEqual(incident.regression_test, "#101")
        self.assertIn("## Timeline", incident.body)

    def test_init_preserves_local_template_index_and_workflow(self) -> None:
        created = initialize(self.root, ci=True)
        for name in created:
            (self.root / name).write_text("hand-edited", encoding="utf-8")
        self.assertEqual(initialize(self.root, ci=True), [])
        for name in created:
            self.assertEqual((self.root / name).read_text(encoding="utf-8"), "hand-edited")

    def test_new_preserves_an_unrelated_index_and_rolls_back_the_draft(self) -> None:
        index = self.root / "INDEX.md"
        index.write_text("# Existing project index", encoding="utf-8")
        result = cli("new", "--title", "New incident", cwd=self.root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("unrecognized INDEX.md", result.stderr)
        self.assertEqual(index.read_text(encoding="utf-8"), "# Existing project index")
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_custom_template_is_used(self) -> None:
        initialize(self.root)
        template = self.folder / "TEMPLATE.md"
        with template.open("a", encoding="utf-8") as stream:
            stream.write("\n## Follow-up\n\nRecord $id.\n")
        name = create_incident(self.root, title="A failure")
        self.assertIn("Record PM-001.", (self.root / name).read_text(encoding="utf-8"))

    def test_new_uses_highest_number_after_a_gap(self) -> None:
        self.incident(3)
        result = cli("new", "--root", str(self.root), "--title", "Query timed out")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.folder / "004-query-timed-out.md").exists())
        self.assertTrue(load_repository(self.root).ok)
        self.assertIn("PM-004", (self.root / "INDEX.md").read_text(encoding="utf-8"))

    def test_new_refuses_missing_closed_test_without_partial_files(self) -> None:
        before = self.index().read_bytes()
        result = cli("new", "--title", "Unverified", "--status", "closed", cwd=self.root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("regression_test", result.stderr)
        self.assertEqual(list(self.folder.iterdir()), [])
        self.assertEqual((self.root / "INDEX.md").read_bytes(), before)

    def test_bad_template_fails_before_creation(self) -> None:
        (self.folder / "TEMPLATE.md").write_text("not valid", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "frontmatter"):
            create_incident(self.root, title="Test")
        self.assertEqual([p.name for p in self.folder.iterdir()], ["TEMPLATE.md"])

    def test_parallel_writer_refused_without_removing_its_lock(self) -> None:
        lock = self.folder / ".new.lock"
        lock.touch()
        with self.assertRaisesRegex(ValueError, "another writer"):
            create_incident(self.root, title="Test")
        self.assertTrue(lock.exists())


class CommandTests(CollectionTest):
    def test_validate_and_index_generate_then_check(self) -> None:
        self.incident()
        valid = cli("validate", str(self.root))
        self.assertEqual(valid.returncode, 0, valid.stderr)
        self.assertEqual(cli("index", "--check", cwd=self.root).returncode, 1)
        self.assertEqual(cli("index", cwd=self.root).returncode, 0)
        self.assertEqual(cli("index", str(self.folder), "--check").returncode, 0)
        self.incident(date="2026-02-29")
        invalid = cli("validate", cwd=self.root)
        self.assertEqual(invalid.returncode, 1)
        self.assertIn("postmortems/001-response.md: error: date", invalid.stderr)
        self.assertEqual(cli("index", cwd=self.root).returncode, 1)

    def test_check_pr_explicit_files_and_acknowledgements(self) -> None:
        self.incident()
        self.index()
        args = ("check-pr", "--changed-files", "src/search_tool.py")
        failure = cli(*args, cwd=self.root)
        self.assertEqual(failure.returncode, 1)
        self.assertIn("PM-001", failure.stderr)
        self.assertEqual(cli(*args, "--reference", "PM-001", cwd=self.root).returncode, 0)
        self.assertEqual(cli(*args, "--pr-text", "See PM-001.", cwd=self.root).returncode, 0)
        self.assertEqual(cli(*args, "--pr-text", "See PM-0010", cwd=self.root).returncode, 1)
        self.assertEqual(cli("check-pr", "--changed-files", cwd=self.root).returncode, 0)

    def test_worktree_checks_local_changes_before_the_first_commit(self) -> None:
        self.incident()
        self.index()
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        # Keep the local journal out of Git so it cannot satisfy its own gate.
        (self.root / ".gitignore").write_text("/postmortems/\n/build/\n", encoding="utf-8")
        (self.root / "build").mkdir()
        (self.root / "build" / "search_tool.py").touch()
        args = ("check-pr", "--worktree")
        self.assertEqual(cli(*args, cwd=self.root).returncode, 0)

        path = "src/new tools/search_tool.py"
        (self.root / path).parent.mkdir(parents=True)
        (self.root / path).touch()
        untracked = cli(*args, cwd=self.root)
        self.assertEqual(untracked.returncode, 1, untracked.stderr)
        self.assertIn(f"{path} touches open PM-001", untracked.stderr)
        self.assertEqual(cli(*args, "--reference", "PM-001", cwd=self.root).returncode, 0)

        subprocess.run(["git", "add", "--", path], cwd=self.root, check=True)
        staged = cli(*args, cwd=self.root)
        self.assertEqual(staged.returncode, 1, staged.stderr)
        self.assertIn(f"{path} touches open PM-001", staged.stderr)

    def test_pr_without_git_or_changed_files_fails_cleanly(self) -> None:
        self.index()
        for args in (("--base", "main"), ("--worktree",)):
            with self.subTest(args=args):
                result = cli("check-pr", *args, cwd=self.root)
                self.assertEqual(result.returncode, 1)
                self.assertIn("--changed-files", result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_stats_json_counts_closed_missing_test_despite_validation_error(self) -> None:
        self.incident(status="closed")
        result = cli("stats", "--json", cwd=self.root)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["closed_without_test"], 1)
        self.assertIn("regression_test", result.stderr)

    def test_search_reads_utf8_file(self) -> None:
        path = self.root / "incident.log"
        path.write_text("sqlite3.OperationalError: database is locked", encoding="utf-8")
        result = cli("search", "--file", str(path), "--json", "--root", str(EXAMPLES))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)[0]["id"], "PM-003")

    def test_missing_log_has_clean_diagnostic(self) -> None:
        result = cli("search", "--file", str(self.root / "missing.log"), cwd=EXAMPLES)
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing.log", result.stderr)
        self.assertNotIn("Traceback", result.stderr)


class ExampleCommands(unittest.TestCase):
    def test_search_stdin_limit_and_json(self) -> None:
        result = cli(
            "search",
            "-",
            "--limit",
            "1",
            "--threshold",
            "0.2",
            "--json",
            stdin="idle worker restart after heartbeat",
            cwd=EXAMPLES,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["id"], "PM-002")
        self.assertGreaterEqual(data[0]["score"], 0.2)

    def test_search_human_output_and_no_matches(self) -> None:
        result = cli("search", "database is locked", cwd=EXAMPLES)
        for expected in ("PM-003", "Matched:", "Prevention:", "Regression test: #103"):
            self.assertIn(expected, result.stdout)
        self.assertIn(
            "No similar", cli("search", "database", "--threshold", "1", cwd=EXAMPLES).stdout
        )

    def test_stats_human_and_json(self) -> None:
        result = cli("stats", "--root", str(EXAMPLES))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Total: 5", result.stdout)
        self.assertIn("open=2", result.stdout)
        self.assertEqual(json.loads(cli("stats", "--json", cwd=EXAMPLES).stdout)["total"], 5)

    def test_usage_exit_code(self) -> None:
        for args in (
            (),
            ("new",),
            ("search",),
            ("search", "one", "--limit", "0"),
            ("search", "one", "--threshold", "nan"),
            ("search", "one", "--threshold", "1.1"),
            ("check-pr", "--base", "main", "--changed-files", "file.py"),
            ("check-pr", "--worktree", "--base", "main"),
            ("check-pr", "--worktree", "--changed-files"),
        ):
            with self.subTest(args=args):
                result = cli(*args, cwd=EXAMPLES)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("usage:", result.stderr)
