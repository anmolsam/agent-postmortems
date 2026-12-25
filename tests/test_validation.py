from agent_postmortems import load_repository, stats

from .support import CollectionTest


class SchemaTests(CollectionTest):
    def test_minimal_body_and_scalar_affected(self) -> None:
        self.incident(affected="db_query", title="'A: #123'")
        repo = load_repository(self.root)
        self.assertTrue(repo.ok)
        self.assertEqual(repo.incidents[0].affected, ("db_query",))
        self.assertEqual(repo.incidents[0].title, "A: #123")

    def test_reports_every_missing_field_with_path(self) -> None:
        path = self.folder / "001-empty.md"
        path.write_text("---\n---\n", encoding="utf-8")
        issues = load_repository(self.root).issues
        self.assertEqual(
            {issue.field for issue in issues},
            {
                "id",
                "title",
                "date",
                "severity",
                "affected",
                "root_cause",
                "blast_radius",
                "regression_test",
                "prevention_rule",
                "status",
                "tags",
            },
        )
        self.assertTrue(all(issue.path == "postmortems/001-empty.md" for issue in issues))

    def test_empty_and_wrong_field_types(self) -> None:
        self.incident(
            title="  ", tags="timeout", affected="[]", root_cause="[x]", blast_radius='""'
        )
        self.assertEqual(
            {i.field for i in load_repository(self.root).issues},
            {"title", "tags", "affected", "root_cause", "blast_radius"},
        )

    def test_rejects_blank_list_items(self) -> None:
        self.incident(tags='[ok, " "]', affected="\n  - worker\n  - ")
        self.assertEqual(
            {i.field for i in load_repository(self.root).issues}, {"tags", "affected"}
        )

    def test_affected_names_need_matchable_words(self) -> None:
        self.incident(affected="[worker, ---]")
        repo = load_repository(self.root)
        self.assertFalse(repo.ok)
        self.assertEqual(repo.issues[0].field, "affected")

    def test_bad_dates_and_enums(self) -> None:
        for when in ("2025-02-29", "2026-13-01", "2026-1-1", "20260101", "2026-W12-3"):
            with self.subTest(when=when):
                self.incident(date=when, severity="fatal", status="active")
                repo = load_repository(self.root)
                self.assertFalse(repo.ok)
                self.assertEqual({i.field for i in repo.issues}, {"date", "severity", "status"})

    def test_rejects_noncanonical_or_unusable_id(self) -> None:
        for value in ("PM-000", "PM-01", "001", "pm-001", "PM-0001", "PM-" + "9" * 5000):
            with self.subTest(value=value[:10]):
                self.incident(id=value)
                self.assertEqual(load_repository(self.root).issues[0].field, "id")

    def test_id_must_match_safe_filename(self) -> None:
        self.incident(filename="002-wrong.md")
        self.incident(2, filename="002-bad name.md")
        repo = load_repository(self.root)
        self.assertFalse(repo.ok)
        self.assertEqual(len(repo.issues), 2)
        self.assertTrue(all("filename" in i.message for i in repo.issues))

    def test_duplicate_id_names_both_files(self) -> None:
        self.incident(filename="001-first.md")
        self.incident(filename="001-second.md")
        issue = load_repository(self.root).issues[0]
        self.assertIn("duplicate PM-001", str(issue))
        self.assertIn("001-first.md", str(issue))
        self.assertIn("001-second.md", str(issue))

    def test_gap_in_numbers_is_only_a_warning(self) -> None:
        self.incident(2)
        self.incident(5)
        repo = load_repository(self.root)
        self.assertTrue(repo.ok)
        self.assertEqual([issue.level for issue in repo.issues], ["warning", "warning"])
        self.assertIn("PM-001", repo.issues[0].message)
        self.assertIn("PM-003 through PM-004", repo.issues[1].message)

    def test_invalid_utf8_or_parse_failure_does_not_hide_other_files(self) -> None:
        (self.folder / "001-invalid.md").write_bytes(b"\xff")
        (self.folder / "002-invalid.md").write_text("---\ntitle: 'oops\n---", encoding="utf-8")
        self.incident(3)
        repo = load_repository(self.root)
        self.assertEqual([r.id for r in repo.incidents], ["PM-003"])
        self.assertEqual(repo.issues[0].field, "file")
        self.assertIn("002-invalid.md: error: title: line 2", str(repo.issues[1]))

    def test_missing_collection_is_an_error(self) -> None:
        self.assertFalse(load_repository(self.root / "absent").ok)

    def test_template_and_non_markdown_are_ignored(self) -> None:
        for name in ("TEMPLATE.md", "other.txt"):
            (self.folder / name).write_text("work in progress", encoding="utf-8")
        self.assertEqual(load_repository(self.root).issues, ())


class RegressionTests(CollectionTest):
    def test_closed_incident_accepts_pr_references(self) -> None:
        self.incident(1, status="closed", regression_test='"#123"')
        self.incident(2, status="closed", regression_test="PR-24")
        self.assertTrue(load_repository(self.root).ok)

    def test_closed_with_existing_relative_file_and_selector(self) -> None:
        self.incident(status="closed")
        tests = self.root / "tests"
        tests.mkdir()
        (tests / "test_search.py").write_text(
            "def test_deadline():\n    pass\n", encoding="utf-8"
        )
        self.assertTrue(load_repository(self.root).ok)

    def test_closed_existing_file_without_selector(self) -> None:
        self.incident(status="closed", regression_test="test_worker.py")
        (self.root / "test_worker.py").touch()
        self.assertTrue(load_repository(self.root).ok)

    def test_closed_missing_reference_or_file_counted(self) -> None:
        self.incident(1, status="closed")
        self.incident(2, status="closed", regression_test=None)
        self.incident(3, status="open")
        repo = load_repository(self.root)
        self.assertFalse(repo.ok)
        self.assertEqual([i.field for i in repo.issues], ["regression_test", "regression_test"])
        self.assertIn("tests/test_search.py", repo.issues[0].message)
        self.assertEqual(stats(repo)["closed_without_test"], 2)

    def test_documentation_in_test_directory_is_not_regression_evidence(self) -> None:
        self.incident(status="closed", regression_test="tests/README.md")
        (self.root / "tests").mkdir()
        (self.root / "tests" / "README.md").write_text("# Test instructions", encoding="utf-8")
        repo = load_repository(self.root)
        self.assertFalse(repo.ok)
        self.assertEqual(stats(repo)["closed_without_test"], 1)

    def test_existing_directory_is_not_a_file(self) -> None:
        self.incident(status="closed")
        (self.root / "tests" / "test_search.py").mkdir(parents=True)
        self.assertFalse(load_repository(self.root).ok)

    def test_missing_test_file_allowed_before_close(self) -> None:
        self.incident()
        self.incident(2, status="mitigated")
        self.assertTrue(load_repository(self.root).ok)

    def test_rejects_unsafe_paths_and_invalid_references_even_when_open(self) -> None:
        for value in (
            "../tests/test_a.py",
            "tests/../test_a.py",
            "/test_file.py",
            "notes.md",
            "pending",
            "tests/test_a.py::",
            "tests/test_a.py::wrong name",
            "#0",
            "PR-x",
        ):
            with self.subTest(value=value):
                self.incident(regression_test=value)
                repo = load_repository(self.root)
                self.assertFalse(repo.ok)
                self.assertEqual(repo.issues[0].field, "regression_test")

    def test_symlink_cannot_escape_the_collection_root(self) -> None:
        nested = self.root / "collection"
        nested.mkdir()
        self.folder.rename(nested / "postmortems")
        self.folder = nested / "postmortems"
        self.incident(status="closed", regression_test="test_worker.py")
        external = self.root / "test_worker.py"
        external.touch()
        (nested / "test_worker.py").symlink_to(external)
        self.assertFalse(load_repository(nested).ok)
