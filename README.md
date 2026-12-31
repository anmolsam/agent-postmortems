# agent-postmortems

Keep agent failures in version control as small, searchable Markdown records.
Each record connects a symptom to a cause, a prevention rule and a regression
test. A pull request check brings open incidents back into review when a change
touches an affected tool or role.

A truncated response can look like a successful empty search. A quiet worker
can look dead. Recording **how to tell the difference** gives the next agent
something useful to check before it retries a failing action.

The Python package, CLI and read-only MCP server share one implementation.
Python 3.10 or newer is required. There are no runtime dependencies, background
services, embedding models or network calls.

## Architecture

```text
                 postmortems/001-*.md ... NNN-*.md
                                 |
                                 v
                 parse frontmatter + validate fields
                 check IDs, dates and local test paths
                                 |
                                 v
                      in-memory collection
                        /        |        \
                       v         v         v
                INDEX.md     TF-IDF     statistics
               write/check   search
                    |          ^             |
changed paths ----> PR gate    |             |
PR references ----> |       log text         |
                    v          v             v
                CLI exit    ranked        counts
                  code      matches

       CLI commands ----> shared Python API <---- stdio MCP tools
          read/write                               read-only
```

## 60-second quickstart

From this checkout, install the package into a virtual environment.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install .
agent-postmortems validate examples
agent-postmortems index examples --check
agent-postmortems search "sqlite3.OperationalError: database is locked" --root examples
```

The first match is [PM-003](examples/postmortems/003-sqlite-lock.md). It
recommends a rollback and bounded retries, and links the fix to `#103`.
Browse all five incidents in the [example index](examples/INDEX.md).

Start an independent collection and try the gate.

```sh
agent-postmortems init journal
agent-postmortems new --root journal --title "Search returned a partial page" \
  --affected search_tool --tags timeout,partial --severity high \
  --prevention-rule "Check the finish reason before accepting an empty result."
agent-postmortems validate journal
agent-postmortems index journal --check
agent-postmortems check-pr --root journal --changed-files src/search_tool.py --reference PM-001
```

Omit `--reference PM-001` to see the gate reject the change. Edit the new file
in `journal/postmortems/`, replace the draft values and run
`agent-postmortems index journal` to refresh its table.

For an uninstalled checkout, prefix commands with `PYTHONPATH=src` and replace
`agent-postmortems` with `python -m agent_postmortems`.

## Python API

Load a snapshot once to use the same records for validation and ranking.
Reload it after editing the files.

```python
from agent_postmortems import check_index, load_repository, search

repo = load_repository("examples")
for issue in check_index(repo):
    print(issue)
if repo.ok:
    for match in search(repo, "watchdog restarts idle workers", limit=1):
        print(match.id, match.prevention_rule, match.regression_test)
```

`repo.ok` covers the incident files. `check_index(repo)` includes those issues
and index drift. Each issue has `path`, `field`, `message` and `level`.

## CLI reference

The collection root holds `INDEX.md` and the `postmortems/` directory. It
defaults to the working directory. Use the positional `DIR` for `init`,
`validate` and `index`, or `--root DIR` for the other commands.

| Command | Behavior |
| --- | --- |
| `init [DIR] [--ci]` | Create `postmortems/TEMPLATE.md` and an index. Add an optional pull request workflow. Existing files are preserved. |
| `new --title TEXT [options]` | Allocate the highest ID plus one, validate the draft, create the file and update the index. |
| `validate [DIR]` | Report schema, filename, numbering and regression test problems with the file and field. |
| `index [DIR]` | Replace `INDEX.md` from a valid collection in numeric order. |
| `index [DIR] --check` | Run validation and compare the index byte for byte without writing. |
| `check-pr [--reference PM-NNN] [--pr-text TEXT]` | Check integrity and enforce open prevention rules. Choose one source of paths from `--base REF` (default `HEAD~1`), `--worktree` or `--changed-files [FILE ...]`. |
| `search QUERY [--limit N] [--threshold SCORE] [--json]` | Rank matching incidents. Use `-` for stdin or `--file FILE` in place of `QUERY`. |
| `stats [--json]` | Show totals by severity, status and affected name, the ten most frequent tags and the count of closed incidents without a valid test reference. |
| `mcp` | Serve read-only tools over newline-delimited JSON-RPC on stdio. |

`new` also accepts `--date`, `--severity`, `--affected`, `--root-cause`,
`--blast-radius`, `--regression-test`, `--prevention-rule`, `--status` and
`--tags`. Both `--affected` and `--tags` accept comma-separated or repeated
values. Defaults are today's local date, `medium`, `open`, role `agent`, tag
`untriaged` and a planned `tests/test_<slug>.py` path. Complete the draft before
review. Customize `TEMPLATE.md` using `$field_name` placeholders. Frontmatter
values are quoted automatically and body placeholders use plain text. `new`
only refreshes an existing `INDEX.md` if it contains the generator marker.
Back up an unrelated index before explicitly replacing it with `index`.

Exit codes are **0** for success including warnings, **1** for invalid data,
drift, a gate rejection or an operational failure, and **2** for usage errors.
Diagnostics go to stderr. Search and stats still return data for parseable
records when validation fails. Check the exit code as well as the result.

### Recurrence matching

```sh
printf '%s\n' 'healthy worker idle but watchdog keeps restarting it' |
  agent-postmortems search - --root examples --limit 2 --threshold 0.2 --json
agent-postmortems search --file incident.log --root examples
```

Search splits identifiers, discards common words and numeric or path noise,
and normalizes common word endings. Titles, causes and tags receive extra
weight. The score combines TF-IDF cosine similarity (70%), coverage of query
terms known to the collection (20%) and tag overlap (10%). A shared term is
required. Ties follow numeric ID order. The inclusive threshold ranges from
0 to 1 and defaults to 0.1. The default limit is 5.

JSON output is an array of objects with `id`, `title`, `score`, `matched_terms`,
`prevention_rule` and `regression_test`. Scores measure word overlap. Review the
cause before applying a rule to a new failure with different circumstances.

### Check local changes before committing

Run `agent-postmortems check-pr --worktree` at the Git checkout root to check
staged changes, unstaged edits and untracked files together. Git supplies both
paths of a rename and skips ignored untracked files. The gate reads the
collection on disk, so even an unstaged incident edit can satisfy the review
requirement. Use `--base` in CI to check the committed changes.

Try it from this checkout. The temporary repo keeps the example journal out of
Git so copying the incidents won't count as an update to them.

```sh
demo=$(mktemp -d)
git init -q "$demo"
cp -R examples/postmortems examples/INDEX.md "$demo/"
printf '/postmortems/\n/INDEX.md\n' > "$demo/.gitignore"
mkdir "$demo/src"
touch "$demo/src/search_tool.py"
agent-postmortems check-pr --root "$demo" --worktree  # exits 1 and shows PM-005
agent-postmortems check-pr --root "$demo" --worktree --reference PM-005
```

### Pull request policy

1. Validate every incident and check the index. Errors always block the change.
2. By default, read repository-relative paths from `git diff --name-only BASE...HEAD`.
   The default base is `HEAD~1`. Supply the actual base revision for multi-commit
   changes. Use `--worktree` for local changes or `--changed-files` with a
   complete list of paths outside Git. An explicitly empty list runs integrity
   checks only.
3. For each open incident, compare each affected name to contiguous words in
   each path. Matching ignores case, splits punctuation and separates camel
   case. `search_tool` matches `src/search-tool/client.py` and
   `tests/test_searchTool.py`. It skips `src/search_toolkit.py`.
4. A change adding or updating any incident present in the validated collection
   satisfies the review requirement. Otherwise acknowledge **each** matching
   open ID using repeatable `--reference PM-001` or a standalone `PM-001` in
   `--pr-text`. An index-only edit, template edit or deleted incident does not
   count. Closed and mitigated incidents impose no path restriction.

```sh
agent-postmortems check-pr --base main
agent-postmortems check-pr --root examples --changed-files src/planner.py --reference PM-004
```

## Postmortem format

Use UTF-8 Markdown directly under `postmortems/`, one incident per file.
The opening and closing `---` delimit a small, string-only subset of YAML.
All fields shown below are required.

```markdown
---
id: PM-001
title: "Partial response: missing last page"
date: 2026-01-08
severity: high
affected: [researcher, search_tool]
root_cause: The caller accepted an interrupted stream as complete.
blast_radius: Three summaries omitted results.
regression_test: tests/test_turn_output.py::test_cutoff_is_incomplete
prevention_rule: Check the finish reason before accepting the last page.
status: open
tags:
  - timeout
  - truncation
---

## Summary
## Timeline
## Root Cause
## Detection
## Resolution
## Prevention
```

- **ID and filename** use `PM-001` with `001-short-title.md` or `001.md`.
  Start at 1, pad to three digits and continue with `PM-1000`. Slugs contain
  lowercase ASCII letters, digits and hyphens. The template is excluded.
- **Title, root cause, blast radius and prevention rule** are nonempty single-line
  strings. Include an actionable check in the prevention rule.
- **Date** is a real calendar date in `YYYY-MM-DD` form.
- **Severity** is `low`, `medium`, `high` or `critical`. **Status** is `open`,
  `mitigated` or `closed`.
- **Affected** accepts one role or tool name or a list. Each name must have
  at least one letter or digit for path matching. **Tags** requires a nonempty
  list. Use `[a, b]` or one `- item` per line. Quote items with commas.
- **Regression test** accepts a repository-relative test file, an optional
  `::test_name` or `::Class::test_name` suffix, or a PR reference such as
  `"#123"` or `PR-123`. Use a test directory such as `tests/` or a filename
  such as `test_worker.py` or `worker.test.js`. A `.md`, `.rst` or `.txt` file
  must have an explicit test or spec name. A planned file is allowed
  until closure. Closed incidents require an existing regular file within
  the root or a PR reference. Selectors and PR references are checked for
  syntax only. No tests are executed and no remote PRs are queried.

Bare scalars preserve colons and number signs. Double quotes use JSON escapes.
Inside single quotes, double an apostrophe to escape it. Blank lines and
whole-line `#` comments are allowed. Nested mappings, multiline values and
duplicate keys are rejected. The six body headings above are recommended.
Use the timeline for timestamped observations and the prevention section for
the test scenario.

Numbering gaps produce warnings. Duplicate IDs, filename mismatches and
non-monotonic index rows fail validation or drift checks. A missing index,
stale content, unindexed incidents and dangling rows fail `index --check`.
Regenerate with `index` after editing metadata.

## MCP server

Configure a stdio client with the installed CLI. Set `--root` to the collection
directory relative to the client's working directory or use an absolute path.

```json
{
  "mcpServers": {
    "agent-postmortems": {
      "command": "agent-postmortems",
      "args": ["mcp", "--root", "examples"]
    }
  }
}
```

The equivalent module command is `python -m agent_postmortems mcp --root examples`.
Send one JSON-RPC 2.0 object per line. The server handles `initialize`,
`notifications/initialized`, `ping`, `tools/list` and `tools/call`. Notifications
are silent. Requests return a single JSON response. Each call reloads the
collection. Tools take no filesystem paths.

| Tool | Arguments | Result |
| --- | --- | --- |
| `list_postmortems` | Optional `status`, `severity`, `affected` | Filtered summaries in `postmortems` |
| `get_postmortem` | `id` | Full record including the Markdown body |
| `search_similar_incidents` | `query`, optional `limit` and `threshold` | Ranked `matches` with rules and tests |
| `check_index` | None | `ok` and validation plus drift `issues` |
| `validate_postmortems` | None | `ok` and validation `issues` |
| `postmortem_stats` | None | Same counts as `stats --json` |

Tool results include a JSON text content block and the same object in
`structuredContent`. Failed checks return `ok: false` with diagnostics.
Malformed JSON, unknown methods and invalid tool arguments return JSON-RPC
errors. For example, after initialization a client may send this line.

```json
{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"search_similar_incidents","arguments":{"query":"database is locked","limit":1}}}
```

## GitHub Actions

The [project workflow](.github/workflows/ci.yml) runs tests, lint, formatting
and example validation on Python 3.10, 3.12 and 3.13. For a consuming repository,
`init --ci` writes the following PR gate. Configure the install step to use
your reviewed distribution of this package before enabling the workflow.

```yaml
name: Postmortems
on: [pull_request]
permissions:
  contents: read
jobs:
  gate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: python -m pip install agent-postmortems
      - run: agent-postmortems check-pr --base "$BASE" --pr-text="$PR_TEXT"
        env:
          BASE: ${{ github.event.pull_request.base.sha }}
          PR_TEXT: ${{ github.event.pull_request.body }}
```

## Contributing

Use generic, reproducible failure scenarios. Remove private log text,
identifiers and local paths. Add a regression test for each behavior change.
Run these checks from the project root in a virtual environment.

```sh
python -m pip install -e . pytest ruff mypy
pytest
ruff check .
ruff format --check .
mypy src
agent-postmortems validate examples
agent-postmortems index examples --check
```

## License

[MIT](LICENSE). Copyright (c) 2026 agent-postmortems contributors.
