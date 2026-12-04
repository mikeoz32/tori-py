# Tori Py Cron Specifications

Governing documents:

- [`TORI_PY_CRON_ARCHITECTURE.md`](../../TORI_PY_CRON_ARCHITECTURE.md)
- [`TORI_PY_CRON_IMPLEMENTATION_PLAN.md`](../../TORI_PY_CRON_IMPLEMENTATION_PLAN.md)

## Initial contract

- Cron expressions are evaluated by `croniter`; scheduler execution is owned by
  Tori lifecycle.
- Schedules are static decorator metadata on explicit providers.
- One application-wide Persistent Streams root includes the request and
  lifecycle event bindings returned by `cron_stream_bindings()`.
- Requests and lifecycle events use distinct streams. Application projections
  consume lifecycle events independently.
- Stream bindings do not enable named-producer deduplication. Projections must
  deduplicate events by `event_id` and use `run_id` as the occurrence identity.
- A `BACKPRESSURED` receipt triggers cancellable capped backoff retries of the
  same request or event payload and ID. This transport retry does not retry the
  task method; schedule advancement waits for an accepted request receipt.
- Other non-accepted outcomes, including `TIMED_OUT` and `INDETERMINATE`, are
  not blindly retried. Request publication stops the scheduler without
  advancing; lifecycle publication raises so the request remains uncheckpointed
  and may be redelivered by a durable adapter that retains it.
- A durable adapter can redeliver an accepted uncheckpointed request after an
  interruption while it retains that record. In-memory streams are process
  local and do not preserve requests across restarts. Ordinary task exceptions
  are terminal for that occurrence and are not automatically retried.
- Missed occurrences during downtime are skipped. Overlap is per schedule and
  bounded by the scheduler's finite active-work limit.
- Scheduler-side `SKIP` records a `SKIPPED` lifecycle event without creating a
  request record. A request already published can also be marked `SKIPPED` if
  the handler detects an overlapping run when consuming it.

## Package phases

| Phase | Result | Status |
| --- | --- | --- |
| C0 | Distribution, decorators, stream event contracts | Complete |
| C1 | Startup discovery, scheduler runtime, scoped handler execution | Complete |
| C2 | Acceptance, hardening, and release readiness | Complete |
