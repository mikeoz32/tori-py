# Scheduled work with Cron

[`tori-py-cron`](https://github.com/mikeoz32/tori-py/blob/main/packages/tori-py-cron/README.md) adds static,
croniter-backed schedules to explicitly registered Tori provider methods. It
uses the application's Persistent Streams root for run requests and lifecycle
events. Durability depends on the configured stream adapter; the in-memory
adapter is process local and non-durable. A database is optional: an application
can attach a stream handler and build its own projection.

## Compose one scheduler

Put both Cron bindings in the app's single Persistent Streams root. Import that
same root from `CronModule.for_root()` and import Cron once in the application:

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

`compact_expired_records()` is the application's async operation. The method is
an instance method with no task arguments. The in-memory adapter is used here to
keep the snippet broker free; replace it with an adapter module in a deployment.

Runnable repository examples use short intervals to finish promptly:

```text
uv run python -m examples.tori_py.cron.local
uv run python -m examples.tori_py.cron.distributed_in_memory
uv run pytest examples/tori_py/cron -q
```

[`local.py`](https://github.com/mikeoz32/tori-py/blob/main/examples/tori_py/cron/local.py) shows a single app with a
scheduled provider and request/event stream handlers. The in-memory adapter is
process local and non-durable; use it for composition and behavior examples.

## Run status and business idempotency

Ticks admitted by the scheduler's overlap check become `TaskRunRequested`
records. Ticks suppressed by scheduler-side `SKIP` produce a `SKIPPED`
lifecycle event without a request. The request consumer runs an admitted
provider in a fresh work scope and writes `STARTED`, then `SUCCEEDED` or
`FAILED` to `CRON_EVENT_STREAM`. A published request can also become `SKIPPED`
if the handler detects an overlapping run when it consumes it. Request and
lifecycle records use separate streams, so the worker cannot consume its own
outcomes.

These events define run status. `SUCCEEDED` means the scheduled method returned
normally. If it calls a remote service, the event does not report that service's
later business result. Use the RPC response or a separate business event to
carry that result.

An RPC deadline can expire after the worker committed its operation. The
scheduled method then raises an outcome-unknown error and Cron can publish
`FAILED`, even though the worker's business change succeeded. Task failures are
not automatically retried, but a later scheduled occurrence can call the
worker again. Make that operation convergent or protect it with an
application-owned idempotency key.

The scheduler does not pass `run_id` or `scheduled_for` into the task method.
Choose idempotency at the business boundary: pass a stable business period or
key when the operation is period-based, or make it convergent, such as
reconciling an index to desired state. Do not use current time as a substitute
for a missing occurrence ID when a replay can cross a period boundary.

When a durable adapter retains accepted uncheckpointed records,
Persistent Streams can redeliver them at least once after interruption. The
in-memory adapter is process local and non-durable, so it does not preserve
records across process restarts. RPC delivery follows the selected transport's
at-least-once contract. Lifecycle projections should store `event_id` with a
uniqueness constraint and deduplicate on it.
`run_id` identifies an occurrence and is shared by its lifecycle transitions;
it is not the event deduplication key. Cron's stream bindings do not configure
named-producer deduplication, so one event ID can appear in multiple stored
records after uncertain publication. A definite `BACKPRESSURED` receipt causes
the same record ID to be retried with cancellable backoff. This transport retry
does not rerun the task. `TIMED_OUT` and `INDETERMINATE` outcomes are not blindly
retried.

The runnable three-app harness in
[`distributed_in_memory.py`](https://github.com/mikeoz32/tori-py/blob/main/examples/tori_py/cron/distributed_in_memory.py)
composes a scheduler, a separate typed RPC worker, and a third app with its own
event consumer group. Those apps share an in-memory broker and log in one
process and shut down together. This demonstrates composition and projection
deduplication; it does not simulate independent-process durability or broker
failure.

## Distributed topology

Keep the three roles independently deployable:

| Process | Tori composition | Responsibility |
| --- | --- | --- |
| Scheduler | One `CronModule`, one Cron streams root, typed RPC client | Publishes due requests, consumes requests, calls worker, publishes lifecycle status |
| Worker | One `MicroservicesModule` service identity | Performs the business operation and owns its idempotency and business result |
| Projector | One Persistent Streams root with only `CRON_EVENT_STREAM` | Uses its own consumer group and builds a history projection keyed by `event_id` |

```mermaid
flowchart LR
    Scheduler[Singleton Cron scheduler] -->|append TaskRunRequested| Requests[(CRON_REQUEST_STREAM)]
    Requests -->|consume| Handler[Cron request handler]
    Handler -->|invoke in WorkScope| Provider[Scheduled provider]
    Provider -->|typed RPC| Worker[Separate worker service]
    Handler -->|append STARTED and terminal status| Events[(CRON_EVENT_STREAM)]
    Events -->|own consumer group| Projector[Run history projector]
```

The handler and scheduler live in the same scheduler application. The request
stream separates due-time publication from execution and recovery; the
projector reads lifecycle events independently from the worker's RPC result.

The RPC contract belongs to the application:

```python
import msgspec
from typing import Protocol
from tori_py_microservices import ServiceIdentity, rpc_call, service_contract

WORKER = ServiceIdentity("example", "index-worker", 1)


class ReconcileIndex(msgspec.Struct, frozen=True):
    index_name: str


@service_contract(WORKER)
class IndexWorker(Protocol):
    @rpc_call("reconcile-index", payload=ReconcileIndex, timeout=10)
    async def reconcile_current_index(self, index_name: str) -> str: ...
```

The scheduler registers the protocol with
`ClientsModule.register_cluster(..., contracts=(IndexWorker,))` and injects it
into its scheduled provider. The worker uses
`@rpc(IndexWorker.reconcile_current_index)` and binds the request with
`Annotated[ReconcileIndex, Payload()]`. The projector has a separate streams
root and consumer group:

```python
from typing import Annotated
from tori_py import controller
from tori_py_cron import CRON_EVENT_STREAM, TaskRunEvent
from tori_py_persistent_streams import StreamPayload, stream_handler


@controller()
class RunHistoryProjection:
    @stream_handler(
        stream=CRON_EVENT_STREAM,
        consumer_group="index-run-history-v1",
    )
    async def apply(self, event: Annotated[TaskRunEvent, StreamPayload()]) -> None:
        await projection_store.insert_if_event_id_is_new(event.event_id, event)
```

Here `projection_store` is an application-owned durable store. Insert the
projection update and unique `event_id` atomically if the history must survive a
process restart. Another view can consume with a different consumer group.

## RabbitMQ deployment

The scheduler and worker communicate over Microservices AMQP on port `5672`.
Persistent Streams use RabbitMQ's native Streams protocol on port `5552` and
require RabbitMQ 4.1 with the `rabbitmq_stream` plugin enabled. These are
separate connections and adapters. The RabbitMQ Persistent Streams adapter is
provisional and conditional; review its
[README](https://github.com/mikeoz32/tori-py/blob/main/packages/tori-py-persistent-streams-rabbitmq/README.md)
and [operations guide](https://github.com/mikeoz32/tori-py/blob/main/packages/tori-py-persistent-streams-rabbitmq/OPERATIONS.md)
before deployment.

For a consumer project, install the optional integrations explicitly:

```text
uv add tori-py-cron
uv add "tori-py-microservices[rabbitmq]" tori-py-persistent-streams-rabbitmq
```

Configure one native Streams root for the scheduler's request and event
bindings:

```python
import os

from tori_py_cron import CronModule, cron_stream_bindings
from tori_py_persistent_streams import (
    PersistentStreamsModule,
    PersistentStreamsOptions,
    PersistentStreamsRuntimeOptions,
)
from tori_py_persistent_streams_rabbitmq import (
    DeclarationMode,
    RabbitMqConnectionOptions,
    RabbitMqPersistentStreamsModule,
    RabbitMqPersistentStreamsOptions,
)
from tori_py_microservices import (
    ClientsModule,
    MicroservicesModule,
    RabbitMqModule,
    RabbitMqOptions,
    RabbitMqTransport,
)

streams_host = os.environ.get("TORI_STREAMS_HOST", "localhost")
streams_username = os.environ.get("TORI_STREAMS_USERNAME", "guest")
streams_password = os.environ.get("TORI_STREAMS_PASSWORD", "guest")
streams_vhost = os.environ.get("TORI_STREAMS_VHOST", "/")

native_streams = RabbitMqPersistentStreamsModule.for_root(
    RabbitMqPersistentStreamsOptions(
        connection=RabbitMqConnectionOptions(
            host=streams_host,
            username=streams_username,
            password=streams_password,
            vhost=streams_vhost,
            port=5552,
            connection_name="cron-scheduler-streams",
        ),
        declaration=DeclarationMode.REQUIRE_EXISTING,
        broker_managed_single_instance=True,
    )
)
streams = PersistentStreamsModule.for_root(
    PersistentStreamsOptions(
        bindings=cron_stream_bindings(),
        runtime=PersistentStreamsRuntimeOptions(
            owner_id="cron-scheduler-1",
            single_instance_consumer_groups=True,
        ),
    ),
    imports=(native_streams,),
)
deployed_cron = CronModule.for_root(imports=(streams,))

# RPC uses AMQP on its separate port and an independent adapter root.
amqp_url = os.environ.get(
    "TORI_RABBITMQ_AMQP_URL", "amqp://guest:guest@localhost:5672/"
)
scheduler_rpc = RabbitMqModule.for_root(
    RabbitMqOptions(amqp_url, connection_name="cron-scheduler-rpc")
)
rpc_reference = RabbitMqTransport()
worker_client = ClientsModule.register_cluster(
    rpc_reference,
    imports=(scheduler_rpc,),
    contracts=(IndexWorker,),
)

# The worker has its own AMQP app root in its own process.
worker_rpc = RabbitMqModule.for_root(
    RabbitMqOptions(amqp_url, connection_name="cron-worker-rpc")
)
worker_reference = RabbitMqTransport()
worker_service = MicroservicesModule.for_root(
    WORKER,
    transport=worker_reference,
    imports=(worker_rpc,),
)

# A separate process binds only the event stream and chooses its own group.
event_binding = cron_stream_bindings()[1]
history_native_streams = RabbitMqPersistentStreamsModule.for_root(
    RabbitMqPersistentStreamsOptions(
        connection=RabbitMqConnectionOptions(
            host=streams_host,
            username=streams_username,
            password=streams_password,
            vhost=streams_vhost,
            port=5552,
            connection_name="cron-history-streams",
        ),
        declaration=DeclarationMode.REQUIRE_EXISTING,
        broker_managed_single_instance=True,
    )
)
history_streams = PersistentStreamsModule.for_root(
    PersistentStreamsOptions(
        bindings=(event_binding,),
        runtime=PersistentStreamsRuntimeOptions(
            owner_id="cron-history-1",
            single_instance_consumer_groups=True,
        ),
    ),
    imports=(history_native_streams,),
)
```

The environment defaults above are for a local broker only. Use secret-managed
credentials in deployment. `REQUIRE_EXISTING` expects operators to provision
the request and event topology that matches `cron_stream_bindings()` before
startup.

For the RPC client, make a separate `RabbitMqModule.for_root(RabbitMqOptions(amqp_url))`
with a `RabbitMqTransport()` reference, then pass that reference and module to
`ClientsModule.register_cluster(..., contracts=(IndexWorker,))`. The worker
uses the same AMQP adapter root shape with
`MicroservicesModule.for_root(WORKER, transport=reference, imports=(rabbit,))`.
Run one scheduler replica; Cron does not elect a leader or coordinate replicas.

This example uses broker-managed checkpoints, which are supported only for one
active process per consumer group. Stop the old process definitively before
starting its replacement; do not overlap old and new owners. A replicated
projector needs a shared external `CheckpointStore` with atomic fence
replacement and exact-owner save validation. The repository currently ships no
durable shared checkpoint store for this topology; its in-memory store is
process local.

RPC and stream requests follow their adapter's at-least-once and retention
contracts. Restart recovery for stream requests requires a durable adapter that
retains accepted uncheckpointed records. Set finite RPC deadlines and use a
stable business key or convergent worker operation. An accepted or
indeterminate RPC is not automatically resent. Persist projection updates and
unique `event_id` values in one transaction when durable history is required.
