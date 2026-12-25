---
id: PM-004
title: Fix agents repeatedly open duplicate pull requests
date: 2026-04-03
severity: medium
affected: [planner, reviewer]
root_cause: Each retry created a new branch and pull request without checking the existing patch.
blast_radius: Reviewers received six near-identical changes for a single defect.
regression_test: tests/test_planner.py::test_reuse_open_pull_request
prevention_rule: Compute a stable change key and reuse an existing open pull request before creating a branch.
status: open
tags: [duplicate, pr, patch, churn, idempotency, retry]
---

## Summary

Two automated fix agents proposed the same change on different branches.
Every retry added another duplicate PR to the review queue.

## Timeline

- 10:05 UTC - The planner dispatched two fixes for one issue.
- 10:12 UTC - Both runs opened near-identical pull requests.
- 10:27 UTC - Retries created four more copies.

## Root Cause

Deduplication used a random branch name. The same patch acquired a fresh
identity on every run, even when the target revision had not changed.

## Detection

Reviewers noticed repeated titles and identical diffs for the same files.

## Resolution

The reviewer kept one pull request, closed the duplicates and paused automatic
submission for that change.

## Prevention

Reserve a key derived from the target and normalized diff before submission.
Race two planners in a test and assert that they return the same PR identifier.
