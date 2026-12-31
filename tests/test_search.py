import math
import unittest

from agent_postmortems import load_repository, search, stats

from .support import EXAMPLES, CollectionTest


class RecurrenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = load_repository(EXAMPLES)

    def top(self, query: str, expected: str) -> None:
        matches = search(self.repo, query)
        self.assertEqual(matches[0].id, expected)
        self.assertGreater(matches[0].score, 0.3)
        self.assertTrue(matches[0].matched_terms)
        incident = next(r for r in self.repo.incidents if r.id == expected)
        self.assertEqual(matches[0].prevention_rule, incident.prevention_rule)
        self.assertEqual(matches[0].regression_test, incident.regression_test)

    def test_output_cutoff(self) -> None:
        self.top(
            "finish_reason=length: max_tokens 8192 reached, partial empty output", "PM-001"
        )

    def test_idle_restart(self) -> None:
        self.top("Watchdog restarts idle workers as stale despite healthy heartbeats", "PM-002")

    def test_locked_database(self) -> None:
        self.top("sqlite3.OperationalError: database is locked", "PM-003")

    def test_duplicate_fixes(self) -> None:
        self.top("Two bots opened near-identical PRs with the same patch again", "PM-004")

    def test_schema_change(self) -> None:
        self.top(
            "Invalid arguments: expected string type, received integer ID after schema update",
            "PM-005",
        )

    def test_matched_terms_are_readable_words_from_the_query(self) -> None:
        match = search(self.repo, "received string arguments instead of integer")[0]
        self.assertIn("string", match.matched_terms)
        self.assertIn("received", match.matched_terms)

    def test_ignore_numeric_ids_paths_and_trace_noise(self) -> None:
        plain = search(self.repo, "database is locked")
        noisy = search(
            self.repo,
            "File /jobs/984/timeout.py line 12345 47fd30ca-2fab-4eef-a988-1294e1216a92 database is locked",
        )
        self.assertEqual(plain, noisy)

    def test_no_overlap_or_only_stopwords_returns_no_matches(self) -> None:
        for query in ("", "the and of it is", "12345", "unrelatedword"):
            self.assertEqual(search(self.repo, query, threshold=0), [])

    def test_rank_limit_and_inclusive_threshold(self) -> None:
        query = "worker timeout restart database argument validation"
        matches = search(self.repo, query, threshold=0)
        self.assertGreater(len(matches), 2)
        scores = [m.score for m in matches]
        self.assertEqual(scores, sorted(scores, reverse=True))
        self.assertTrue(all(0 <= score <= 1 for score in scores))
        self.assertEqual(search(self.repo, query, limit=1, threshold=scores[0]), matches[:1])
        self.assertEqual(search(self.repo, query, threshold=1), [])

    def test_invalid_ranking_parameters(self) -> None:
        with self.assertRaises(ValueError):
            search(self.repo, "worker", limit=0)
        for value in (math.nan, math.inf, -0.1, 1.1):
            with self.assertRaises(ValueError):
                search(self.repo, "worker", threshold=value)

    def test_example_statistics(self) -> None:
        counts = stats(self.repo)
        self.assertEqual(counts["total"], 5)
        self.assertEqual(counts["by_status"], {"open": 2, "mitigated": 1, "closed": 2})
        self.assertEqual(
            counts["by_severity"], {"low": 0, "medium": 1, "high": 3, "critical": 1}
        )
        by_affected, top_tags = counts["by_affected"], counts["top_tags"]
        assert isinstance(by_affected, dict)
        assert isinstance(top_tags, dict)
        self.assertEqual(by_affected["search_tool"], 2)
        self.assertEqual(list(top_tags.items())[:2], [("retry", 3), ("worker", 2)])
        self.assertEqual(counts["closed_without_test"], 0)


class LocalSearchTests(CollectionTest):
    def test_empty_collection(self) -> None:
        repo = load_repository(self.root)
        self.assertEqual(search(repo, "worker"), [])
        self.assertEqual(stats(repo)["total"], 0)

    def test_tied_scores_keep_numeric_order(self) -> None:
        self.incident(2)
        self.incident(1)
        matches = search(load_repository(self.root), "partial")
        self.assertEqual([m.id for m in matches], ["PM-001", "PM-002"])

    def test_tag_counts_are_per_incident_and_case_insensitive(self) -> None:
        self.incident(tags="[partial, Partial, partial, timeout]")
        self.incident(2, tags="[PARTIAL, retry]")
        self.assertEqual(
            stats(load_repository(self.root))["top_tags"],
            {"partial": 2, "retry": 1, "timeout": 1},
        )
