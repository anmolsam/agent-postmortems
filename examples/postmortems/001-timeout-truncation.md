---
id: PM-001
title: "Timeout truncation silently drops tool output"
date: 2026-01-08
severity: high
affected: [researcher, search_tool]
root_cause: The caller accepted a partial response after the output token limit or turn deadline.
blast_radius: Three research summaries omitted the final page of results.
regression_test: tests/test_turn_output.py::test_cutoff_is_incomplete
prevention_rule: Check the finish reason and page count before accepting output. Resume from the last complete page on timeout.
status: mitigated
tags: [timeout, truncation, tokens, partial, output, retry]
---

## Summary

The researcher reported no findings for a query that returned several pages.
A tool timeout left an empty final result. A longer run produced truncated text.

## Timeline

- 09:02 UTC - The search started with a shared time budget.
- 09:03 UTC - The turn hit its deadline during the last page.
- 09:12 UTC - A reviewer compared the summary to the result count.

## Root Cause

The completion check only looked for a successful transport response. It ignored
a finish reason of `length`, a max token cutoff, and an interrupted stream.

## Detection

A nonzero hit count paired with an empty payload exposed the omission.

## Resolution

The researcher fetched smaller pages and flagged interrupted responses as
incomplete. Replaying the three queries recovered the missing results.

## Prevention

Record the next page cursor on every complete response. Exercise both a hard
time limit and an output-token limit before enabling automatic retries.
