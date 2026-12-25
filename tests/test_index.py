from dataclasses import replace

from agent_postmortems import check_index, generate_index, load_repository, write_index

from .support import EXAMPLES, CollectionTest


class IndexTests(CollectionTest):
    def issues(self) -> str:
        return "\n".join(map(str, check_index(load_repository(self.root))))

    def test_example_index_is_generated_and_current(self) -> None:
        repo = load_repository(EXAMPLES)
        self.assertEqual(len(repo.incidents), 5)
        self.assertEqual(check_index(repo), ())
        self.assertEqual((EXAMPLES / "INDEX.md").read_bytes(), generate_index(repo).encode())

    def test_empty_collection(self) -> None:
        path = self.index()
        self.assertIn("| ID | Title |", path.read_text(encoding="utf-8"))
        self.assertFalse(self.issues())

    def test_numeric_sort_is_deterministic_across_four_digits(self) -> None:
        for number in (1000, 2, 999, 1):
            self.incident(number)
        repo = load_repository(self.root)
        self.assertEqual([r.number for r in repo.incidents], [1, 2, 999, 1000])
        forward = generate_index(repo)
        reverse = generate_index(replace(repo, incidents=tuple(reversed(repo.incidents))))
        self.assertEqual(forward, reverse)
        self.assertLess(forward.index("PM-999"), forward.index("PM-1000"))
        self.assertEqual(self.index().read_bytes(), forward.encode())
        self.assertEqual([i.level for i in check_index(repo)], ["warning"])

    def test_table_escapes_pipes_backslashes_and_html(self) -> None:
        self.incident(title=r"Search | path\value <empty> & missing")
        text = self.index().read_text(encoding="utf-8")
        self.assertIn(r"Search \| path\\value &lt;empty&gt; &amp; missing", text)
        self.assertFalse(self.issues())

    def test_missing_index_is_reported_but_not_written(self) -> None:
        self.incident()
        self.assertIn("missing", self.issues())
        self.assertFalse((self.root / "INDEX.md").exists())

    def test_changed_metadata_is_stale_and_check_does_not_write(self) -> None:
        self.incident()
        path = self.index()
        before = path.read_bytes()
        self.incident(severity="low")
        self.assertIn("stale", self.issues())
        self.assertEqual(path.read_bytes(), before)
        self.index()
        self.assertFalse(self.issues())

    def test_byte_drift_including_line_endings(self) -> None:
        path = self.index()
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        self.assertIn("stale", self.issues())

    def test_unindexed_file_and_dangling_entry(self) -> None:
        first = self.incident()
        self.index()
        first.unlink()
        self.incident(2)
        errors = self.issues()
        self.assertIn("dangling entry PM-001", errors)
        self.assertIn("unindexed incident PM-002", errors)
        self.assertIn("stale", errors)

    def test_wrong_id_for_existing_target(self) -> None:
        self.incident()
        path = self.index()
        path.write_text(
            path.read_text(encoding="utf-8").replace("PM-001", "PM-002"), encoding="utf-8"
        )
        self.assertIn("PM-002 points to PM-001", self.issues())

    def test_out_of_order_and_repeated_index_rows(self) -> None:
        self.incident()
        self.incident(2)
        path = self.index()
        lines = path.read_text(encoding="utf-8").splitlines()
        path.write_text(
            "\n".join([*lines[:-2], lines[-1], lines[-2], lines[-1]]), encoding="utf-8"
        )
        errors = self.issues()
        self.assertIn("non-monotonic", errors)
        self.assertIn("duplicate index number PM-002", errors)

    def test_validation_errors_prevent_overwriting_an_index(self) -> None:
        self.incident()
        before = self.index().read_bytes()
        self.incident(status="closed")
        self.assertIn("regression_test", self.issues())
        with self.assertRaises(ValueError):
            write_index(load_repository(self.root))
        self.assertEqual((self.root / "INDEX.md").read_bytes(), before)

    def test_invalid_utf8_index(self) -> None:
        self.index().write_bytes(b"\xff")
        self.assertIn("cannot read UTF-8", self.issues())
