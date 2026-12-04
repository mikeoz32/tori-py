# Cron examples

- [`local.py`](local.py) runs one Tori app with a short interval task and
  request/lifecycle stream handlers.
- [`distributed_in_memory.py`](distributed_in_memory.py) composes three app
  roots: one Cron scheduler with a typed RPC client, a separate RPC worker, and
  an independent lifecycle projection consumer. The process-local broker and
  stream log are coordinated at shutdown and are not durable.
- [`test_examples.py`](test_examples.py) runs both boundaries with pytest.

Run from the repository root:

```text
uv run python -m examples.tori_py.cron.local
uv run python -m examples.tori_py.cron.distributed_in_memory
uv run pytest examples/tori_py/cron -q
```

For native RabbitMQ Streams and AMQP deployment composition, topology
requirements, single-instance checkpoint limits, and delivery semantics, see
the [Cron recipe](../../../docs/recipes/cron.md#rabbitmq-deployment).
