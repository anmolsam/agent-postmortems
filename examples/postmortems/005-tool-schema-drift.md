---
id: PM-005
title: "Tool schema drift rejects legacy arguments"
date: 2026-05-14
severity: high
affected: [researcher, search_tool]
root_cause: The caller cached an older argument schema after the tool changed accepted types and ID formats.
blast_radius: Every request containing a numeric identifier or a deprecated type alias failed validation.
regression_test: tests/test_search_tool.py::test_current_schema
prevention_rule: Validate arguments against the advertised tool schema and refresh it on a version change before retrying.
status: open
tags: [schema, arguments, validation, types, drift, identifier]
---

## Summary

The search tool rejected a request with `expected string, received integer`.
Older callers continued to send numbers and a retired type alias.

## Timeline

- 16:00 UTC - A tool update required string identifiers.
- 16:04 UTC - Argument validation failures rose.
- 16:18 UTC - A replay with the current schema succeeded.

## Root Cause

The caller reused a cached tool description across versions. Its formatter
kept sending an integer ID and the old alias instead of the accepted string.

## Detection

Repeated invalid argument errors included the expected type and ID format.
The same requests passed after the schema cache was refreshed.

## Resolution

The stale description was invalidated and the affected requests were replayed
with validated arguments. Automatic retries remain paused for invalid input.

## Prevention

Check example calls against the current schema. Include numbers as strings,
removed aliases and malformed IDs in the contract tests.
