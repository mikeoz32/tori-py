# Tori Py Cron Architecture

## Purpose

`tori-py-cron` is a small Tori Py integration for code-defined scheduled provider
methods. It delegates cron expression parsing and next-occurrence calculation to
`croniter`; it does not implement a cron parser, a database-backed job store, or
distributed scheduler coordination.

The package adds decorator metadata, startup discovery over the compiled Tori
provider graph, one lifecycle-owned scheduler runtime, and task-run records in
Persistent Streams. Applications can consume the task event stream with ordinary
stream handlers and build their own projections. A database projection is an
application choice and is not a runtime dependency.

## Public contract

- `@Cron(expression, overlap=...)` declares a calendar schedule.
- `@Interval(seconds, overlap=...)` declares a fixed elapsed interval.
- Decorated methods belong to explicitly registered providers. Startup compiles
  immutable plans from `DiscoveryService`; no filesystem/package scan or global
  decorator registry is used.
- `Clock.now()` supplies the current instant. The default clock returns an
  aware UTC datetime. There is no schedule-specific time-zone option.
- Exactly one scheduler runtime is active per deployment. The package does not
  elect a leader or coordinate multiple application replicas.
- Ticks that occur while the process is stopped are skipped. Ordinary task
  exceptions are recorded and are not retried. If a durable adapter retains an
  accepted uncheckpointed request after a process crash, it can redeliver that
  request and execution is at least once at that failure boundary. In-memory
  streams are process local and do not preserve requests across restarts.
- Overlap policy is per schedule: `SKIP` suppresses a tick while a prior run of
  that schedule is active; `ALLOW` permits concurrent runs subject to the finite
  scheduler limit.
- A tick admitted by the scheduler's overlap check is appended as a request.
  Scheduler-side `SKIP` records a lifecycle event without appending a request.
  An already published request can also be marked `SKIPPED` if the stream
  handler observes an overlapping run when it consumes it.

## Streams composition

The application owns one `PersistentStreamsModule` root. `cron_stream_bindings()`
returns two typed bindings to include in that root:

1. `tori-cron-requests` stores run requests consumed by the package's internal
   stream handler. Durability and restart recovery depend on the configured
   adapter and its retention.
2. `tori-cron-events` stores lifecycle records (`started`, `succeeded`,
   `failed`, and `skipped`) consumed by application projections.

The worker consumes only request records; lifecycle records use a separate
stream so the worker cannot consume its own outcome events. The scheduler module
injects the configured publishers for these aliases. Streams remain the
canonical task-run log. Rebuilding application projections requires retaining
the relevant records; the package does not introduce SQL persistence or a
second stream root.

The bindings do not configure named-producer deduplication. Repeating an append
with the same `record_id` can create another stored record. A definite
`BACKPRESSURED` receipt means no append occurred, so the publisher retries the
same payload and ID with cancellable capped exponential backoff. This transport
retry applies to both requests and lifecycle events; it does not invoke a task
method again. The scheduler advances only after an accepted request receipt.
Other non-accepted outcomes, including `TIMED_OUT` and `INDETERMINATE`, are not
blindly retried: they stop the scheduler without advancing, or raise from the
event handler and leave its request uncheckpointed. Redelivery after uncertain
outcomes can append duplicate lifecycle records. Projections should deduplicate
events by `event_id` and use `run_id` as the occurrence identity.

Task identities are derived from the owning module, provider token, and method
name. A scheduled occurrence has a stable run ID derived from that task identity
and its scheduled instant. Task methods take no positional arguments in the
initial API; projections receive full lifecycle metadata from the event stream.

## Lifecycle and execution

At startup the runtime discovers provider methods, validates metadata and
signatures, and computes each next occurrence. For a tick admitted by overlap
policy, it appends a run request before work begins; scheduler-side `SKIP`
instead publishes a `skipped` event. The internal stream handler resolves the
owning provider through a
fresh module-qualified `WorkScopeFactory` scope. It publishes a terminal outcome
before returning successfully so the request can checkpoint. Ordinary handler
errors produce a failure event and checkpoint the request. A crash or stream
publication uncertainty before that point leaves the request uncheckpointed; a
durable adapter may replay it if it retains the record.

At quiescence the scheduler stops creating requests and waits for admitted local
work within the application shutdown deadline. In-flight stream requests remain
uncheckpointed when cancellation interrupts execution and a durable adapter may
redeliver them if it retains the records.

## Explicit non-goals

- Dynamic schedule CRUD, one-shot jobs, arbitrary task arguments, or a generic
  task queue API.
- Distributed locks, leader election, multiple active scheduler replicas,
  automatic task retries, dead-lettering, or a database-backed canonical store.
- Custom cron syntax, task result serialization, or a built-in history UI.

## Dependency boundary

`tori-py-cron` depends on Tori Py, `tori-py-persistent-streams`, and `croniter`.
It does not depend on SQLAlchemy, RabbitMQ, or an application database. A
durable deployment still needs a durable Persistent Streams adapter.
