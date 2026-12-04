# Tori Py Cron Implementation Plan

## Phase 0: Package and contracts

- Add the optional `tori-py-cron` distribution and public facade.
- Define `Clock`, overlap policy, `@Cron`, and `@Interval` metadata.
- Define typed request and lifecycle event DTOs and the two stream-binding
  helpers required by the application's sole Persistent Streams root.
- Document dependency, at-least-once, and single-active-instance boundaries.

## Phase 1: Discovery and runtime

- Discover explicitly registered providers and compile direct decorated async
  methods into immutable plans during Tori lifecycle initialization.
- Validate cron expressions with `croniter` and validate positive finite
  intervals and supported no-argument method signatures.
- Start one scheduler loop after stream publisher dependencies are ready.
- Publish stable run requests; consume them through the Persistent Streams
  handler; invoke the task through a fresh exact-owner work scope.
- Record start and terminal outcome events. Catch ordinary task exceptions and
  publish failure without retry; propagate publication and cancellation errors
  so the request remains replayable.
- Stop tick admission and drain tracked work during application quiescence.

## Phase 2: Acceptance

- Add focused package behavior tests for discovery, schedules, overlap,
  run-event publication, redelivery, and shutdown.
- Run the repository's `uv`-based Ruff, formatting, type, test, and artifact
  gates before release.
