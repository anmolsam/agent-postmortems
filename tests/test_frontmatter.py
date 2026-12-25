import unittest

from agent_postmortems import FrontmatterError, parse_frontmatter


class FrontmatterTests(unittest.TestCase):
    def test_scalar_types_remain_strings(self) -> None:
        fields, body = parse_frontmatter(
            "---\nid: 001\nflag: yes\nwhen: 2026-01-12\nref: #123\nmessage: key: value\n---\n"
        )
        self.assertEqual(
            fields,
            {
                "id": "001",
                "flag": "yes",
                "when": "2026-01-12",
                "ref": "#123",
                "message": "key: value",
            },
        )
        self.assertEqual(body, "")

    def test_double_and_single_quoted_escapes(self) -> None:
        fields, _ = parse_frontmatter(
            "---\ntitle: 'Worker''s result: #2'\nvalue: \"say \\\"hi\\\" \\\\ ok\"\n---"
        )
        self.assertEqual(fields, {"title": "Worker's result: #2", "value": 'say "hi" \\ ok'})

    def test_inline_commas_and_mixed_quoting(self) -> None:
        fields, _ = parse_frontmatter(
            """---
tags: [timeout, 'schema, drift', "a,b", "quoted [value]", 003]
empty: []
---
"""
        )
        self.assertEqual(
            fields["tags"], ["timeout", "schema, drift", "a,b", "quoted [value]", "003"]
        )
        self.assertEqual(fields["empty"], [])

    def test_block_lists_indented_or_flat(self) -> None:
        fields, _ = parse_frontmatter(
            """---
affected:
  - db_query
  # a second role

  - 'reviewer'
tags:
- retry
- "output, cutoff"
title: Outage
---"""
        )
        self.assertEqual(fields["affected"], ["db_query", "reviewer"])
        self.assertEqual(fields["tags"], ["retry", "output, cutoff"])
        self.assertEqual(fields["title"], "Outage")

    def test_preserves_body_and_additional_delimiters(self) -> None:
        source = "\ufeff---\r\ntitle: issue\r\n---\r\n\r\n## Summary\r\n---\r\ntext"
        self.assertEqual(
            parse_frontmatter(source), ({"title": "issue"}, "\r\n## Summary\r\n---\r\ntext")
        )

    def test_delimiters_are_required(self) -> None:
        for source in ("", "title: text", "---\ntitle: text\n", "prelude\n---\n---"):
            with self.subTest(source=source), self.assertRaises(FrontmatterError):
                parse_frontmatter(source)

    def test_duplicate_keys_report_the_second_line(self) -> None:
        with self.assertRaises(FrontmatterError) as caught:
            parse_frontmatter("---\ntitle: a\ntitle: b\n---")
        self.assertEqual(caught.exception.line, 3)
        self.assertEqual(caught.exception.field, "title")

    def test_invalid_list_and_quote_forms_report_the_field(self) -> None:
        for value in (
            "[x",
            "[x,,y]",
            "[,x]",
            "[x,]",
            "[[x]]",
            "['a' 'b']",
            "'unterminated",
            '"unterminated',
            '"a" more',
            r'"\q"',
            '{"key": 1}',
        ):
            with self.subTest(value=value), self.assertRaises(FrontmatterError) as caught:
                parse_frontmatter(f"---\ntags: {value}\n---")
            self.assertEqual(caught.exception.field, "tags")
            self.assertEqual(caught.exception.line, 2)

    def test_rejects_orphan_items_and_nested_maps(self) -> None:
        for line in (" - orphan", "nested:\n  key: value", "missing colon", "key: a\n- b"):
            with self.subTest(line=line), self.assertRaises(FrontmatterError):
                parse_frontmatter(f"---\n{line}\n---")
