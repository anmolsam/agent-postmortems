---
id: PM-002
title: Healthy idle workers caught in a restart loop
date: 2026-02-11
severity: high
affected:
  - supervisor
  - worker
root_cause: The supervisor used last job completion as a liveness signal during idle periods.
blast_radius: All four workers restarted every five minutes while their queues were empty.
regression_test: "PR-82"
prevention_rule: Require a missed heartbeat and a failed health probe before restarting a worker. Cap restart attempts.
status: closed
tags: [supervisor, idle, heartbeat, stale, restart, worker]
---

## Summary

A quiet queue triggered repeated false stale alarms. Each replacement worker
passed its health check and was terminated again five minutes later.

## Timeline

- 00:10 UTC - The queue drained.
- 00:15 UTC - The supervisor replaced every idle worker.
- 00:30 UTC - A restart counter crossed its alert threshold.

## Root Cause

The watchdog calculated staleness from task activity. A healthy worker without
new work could never advance its last completed job timestamp.

## Detection

Heartbeats arrived throughout the restart loop. There were no pending jobs or
failed probes.

## Resolution

The supervisor now reads the heartbeat independently of queue depth. A quiet
period longer than two watchdog windows passed without a restart.

## Prevention

Simulate an empty queue with fresh heartbeats, then stop heartbeats and fail a
probe. Only the second case should allow a bounded restart.
