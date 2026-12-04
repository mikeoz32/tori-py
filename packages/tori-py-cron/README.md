# tori-py-cron

Croniter-backed scheduled provider methods for Tori Py. `@Cron` and
`@Interval` attach static metadata to explicitly registered provider methods.
One `CronModule` discovers those methods from the compiled application graph
and owns their scheduler lifecycle.

## Compose one scheduler

Add both Cron stream bindings to the application's one Persistent Streams root.
Pass that same root to `CronModule.for_root()` and import Cron once in the app:

```python
from tori_py import injectable, module
from tori_py_cron import Cron, CronModule, cron_stream_bindings
from tori_py_persistent_streams import (
    PersistentStreamsModule,
    PersistentStreamsOptions,
)
from tori_py_persistent_streams.testing import InMemoryPersistentStreamsModule

streams = PersistentStreamsModule.for_root(
    PersistentStreamsOptions(bindings=cron_stream_bindings()),
    imports=(InMemoryPersistentStreamsModule.for_root(),),
)
cron = CronModule.for_root(imports=(streams,))


async def compact_expired_records() -> None:
    """Replace this body with an application-owned maintenance operation."""


@injectable()
class Housekeeping:
    @Cron("0 2 * * *")
    async def compact(self) -> None:
        await compact_expired_records()


@module(imports=(cron,), providers=(Housekeeping,))
class ApplicationModule:
    pass
```

`compact_expired_records()` is an application-owned async operation. The
in-memory adapter above keeps the snippet broker free; replace it with the
adapter module for your deployment. The repository's
[Cron recipe](../../docs/recipes/cron.md) includes a complete local app, a
three-app RPC and projection demo, and RabbitMQ configuration.

From the repository root, run the examples with:

```text
uv run python -m examples.tori_py.cron.local
uv run python -m examples.tori_py.cron.distributed_in_memory
uv run pytest examples/tori_py/cron -q
```

## Runtime contract

- Schedules are code-defined and static at startup. Cron expressions are parsed
  and advanced by [`croniter`](https://github.com/pallets-eco/croniter).
- The default `UtcClock` returns UTC wall time. A custom `Clock` must return an
  aware datetime; it supplies wall time for Cron schedules and event
  timestamps. Intervals use monotonic event-loop time. Missed ticks during
  downtime are skipped.
- The app has one scheduler. Cron does not coordinate replicas; run exactly one
  scheduler deployment for a schedule set.
- `SKIP` and bounded `ALLOW` overlap are configured per task. Task methods are
  async instance methods with no arguments.
- A scheduled method does not receive `run_id` or `scheduled_for`. Use a stable
  business key or a convergent/idempotent operation for business effects.
- Ticks admitted by the scheduler's overlap check become request records in
  `CRON_REQUEST_STREAM`; ticks suppressed by scheduler-side `SKIP` emit a
  `SKIPPED` event without a request. The request handler can also mark a
  published request `SKIPPED` if it detects overlap when consuming it.
  Lifecycle transitions are appended to `CRON_EVENT_STREAM`. Applications can
  attach independent stream handlers to build projections without adding a
  database dependency to Cron.
- A durable adapter can redeliver an accepted, uncheckpointed request after an
  interruption while it retains the record. In-memory streams are process
  local and non-durable, so they do not preserve requests across process
  restarts. Ordinary task exceptions publish a terminal failure event and are
  not retried as tasks. Definite transport backpressure retries the same record;
  this transport retry does not retry the task method. Other non-accepted
  outcomes, including `TIMED_OUT` and `INDETERMINATE`, are not blindly retried:
  request publication stops without advancing that schedule, while an
  unconfirmed lifecycle event leaves its request uncheckpointed for replay.
- Stream bindings do not enable named-producer deduplication. Projections must
  deduplicate by `event_id`; `run_id` identifies one scheduled occurrence.
  Cron lifecycle events report method execution status, not a remote worker's
  business result.

The package does not require SQLAlchemy or another database. If an application
wants a durable run-history projection, choose and compose its store separately.
For deployment limits and RabbitMQ Streams configuration, see the
[Cron recipe](../../docs/recipes/cron.md#rabbitmq-deployment).
