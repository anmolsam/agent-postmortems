---
id: PM-003
title: SQLite lock crashes the write worker
date: 2026-03-19
severity: critical
affected: [worker, db_query]
root_cause: Concurrent writes raised an uncaught sqlite3.OperationalError with no retry or backoff.
blast_radius: Pending updates stopped for every job sharing the database.
regression_test: "#103"
prevention_rule: Roll back a locked transaction and retry with bounded exponential backoff. Surface exhausted retries without killing the worker.
status: closed
tags:
  - sqlite
  - database
  - lock
  - retry
  - backoff
  - worker
---

## Summary

A write worker exited after `sqlite3.OperationalError: database is locked`.
Queued updates accumulated until the worker was restored.

## Timeline

- 14:20 UTC - A maintenance transaction acquired the write lock.
- 14:21 UTC - A second connection tried to commit an update.
- 14:24 UTC - The worker exit and growing queue triggered an alert.

## Root Cause

The database permits one writer at a time. The worker treated transient lock
contention as a fatal database error and let the exception escape its loop.

## Detection

The crash trace ended in the SQLite write path. Read checks remained healthy.

## Resolution

The long transaction was released. Replaying the queued writes with their
original job keys restored the missing updates without duplicate commits.

## Prevention

Hold a write lock on one connection and retry on a second. Verify a successful
commit after release, a bounded failure on sustained contention, and immediate
propagation of unrelated operational errors.
