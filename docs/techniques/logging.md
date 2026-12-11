# Logging And Correlation

ToriPy exposes a driver-neutral `Logger` protocol and an opt-in
`LoggingModule`. The default `PythonLogger` delegates to the standard-library
`logging` package and stores structured fields in a `tori_py` attribute on each
`LogRecord`. Tori-owned module loggers use a lazy `get_logger()` facade. During
application startup and shutdown, HTTP and WebSocket handling, and native ASGI
requests, that facade sends records through the active application's exact
root-visible `Logger` service. If the application has no `Logger` provider,
ToriPy supplies a per-application `PythonLogger` for its own logs.

## Register The Logger

Import one configured logging module into the application graph:

```python
from tori_py import Logger, module
from tori_py.logging import LoggingModule


logging_module = LoggingModule.for_root(
    application="orders-api",
    logger_name="orders-api",
)


@module(imports=[logging_module])
class AppModule:
    pass
```

`LoggingModule.for_root()` exports `Logger`. It is global by default, but normal
module visibility still applies if `global_=False`. Its provider is a singleton
`PythonLogger` with the configured `application` field. `logger_name` selects a
Python logger. `level` is a per-application minimum applied before emission;
ToriPy does not call `Logger.setLevel()` because named Python loggers are shared
process-wide. The selected stdlib logger and its handlers still apply their own
thresholds, so logger names and their level settings are not isolated between
applications that share a name.
The root-visible `Logger` provider must be a singleton so framework facades and
injected application services use the same instance; startup rejects another
scope.

While ToriPy constructs the configured `Logger` provider and its dependencies,
the per-application fallback handles any logs they emit. After resolution,
startup, requests, and shutdown use the configured instance. This keeps
construction diagnostics visible and prevents one application's startup from
inheriting another application's logger context.

The module does not install handlers, choose stdout or stderr, configure
propagation, define retention, or install a text or JSON formatter. Configure
Python logging in the process entry point or deployment logging layer before
application startup. ToriPy does not replace `logging.Logger`, configure root
handlers, or intercept third-party loggers. Starlette, Uvicorn, and other
libraries that use `logging.getLogger()` keep their normal stdlib behavior.
Formatters must tolerate records that do not contain the `tori_py` attribute.

## Structured Records

The protocol supports `debug`, `info`, `warning`, `error`, `exception`, and
immutable binding:

```python
class OrderService:
    def __init__(self, logger: Logger) -> None:
        self._logger = logger.bind(component="order-service")

    def accepted(self, order_id: str) -> None:
        self._logger.info("Order accepted", order_id=order_id)
```

Application code can also keep a module-level facade. It retains only its
namespace and resolves the active app logger when each record is emitted:

```python
from tori_py.logging import get_logger


logger = get_logger(__name__)


def accept_order(order_id: str) -> None:
    logger.info("Order accepted", order_id=order_id)
```

Within an application boundary, this record goes through the same `Logger`
instance that application services receive from DI. Outside a Tori application
context, the facade falls back to the stdlib logger with that namespace and
keeps custom fields together in `record.tori_py`.

For that call, `record.getMessage()` is `Order accepted` and
`record.tori_py` is a mapping such as:

```python
{
    "application": "orders-api",
    "component": "order-service",
    "order_id": "order-123",
    "request_id": "request-456",
    "scope": "request",
}
```

`bind()` returns a new logger and does not mutate the original. Fields are
combined in this order:

1. ambient correlation context;
2. fields already bound to the logger;
3. fields on the individual log call.

Later application fields replace earlier application fields, except for
framework-reserved names. The reserved names are:

```text
application
module
provider
route
scope
request_id
resource_state
```

`bind()` and log calls silently discard user values for those names, so
application code cannot overwrite framework correlation. Use names such as
`component`, `operation`, `entity_id`, or `tenant_id` for application data.

`Logger` is runtime-checkable. Custom logger providers that predate the
`exception()` method must implement it to satisfy the current protocol. Its
default `exc_info=None` means “use the active exception,” like
`logging.Logger.exception()`; an explicitly supplied `exc_info` is preserved.
Custom providers should pass `exc_info` and `stacklevel` through to their
backend so traceback data and the application's call site survive the logging
pipeline.

The structured mapping is not automatically serialized. A production formatter
or log shipper must read `record.tori_py`, merge it into the chosen event schema,
and define behavior for ordinary records where the attribute is absent.

## Correlation Context

`use_log_context()` stores immutable ambient fields in a `ContextVar`, merges
nested contexts, and restores the previous context in `finally`:

```python
from tori_py.logging import current_log_context, use_log_context


with use_log_context(operation="rebuild-index"):
    fields = current_log_context().fields
```

`use_application_logger()` is the matching context manager for integrations
that explicitly enter or leave a Tori application boundary. Most application
code should use the facade or injected `Logger`; ToriPy binds the active service
around its own lifecycle and transport boundaries. `WorkScopeFactory.run()`
starts with a clean context, then rebinds only that application's logger, so
module loggers still use the app pipeline while request correlation stays
cleared.

This primitive is useful for framework integrations and bounded application
operations. Context variables follow normal Python async-task propagation: a
new task usually receives a copy of its creator's current context. Do not create
detached tasks from a request and assume request correlation or request-scoped
dependencies will remain valid. `WorkScopeFactory.run()` deliberately executes
with a fresh context for background work; establish new operation correlation
inside that operation.

## HTTP Request IDs

For each HTTP request, ToriPy establishes ambient fields for the
application identity, `scope="request"`, and `request_id`. The context remains
available through request-scope cleanup and through a native Starlette response's
transmission and `BackgroundTask`. It is reset after the complete ASGI response
and request cleanup.

Each WebSocket connection handled by a `@websocket_gateway` establishes the same
ambient fields with `scope="websocket"` and `request_id` set to the connection
ID. The connection ID follows the same `X-Request-ID` validation as HTTP, read
from the handshake headers, and falls back to a generated ID. The context is
reset when the connection handler finishes.

The inbound `X-Request-ID` policy is:

- exactly one value matching `[A-Za-z0-9._-]{1,128}` is accepted;
- a missing ID produces a generated UUID;
- an invalid, non-ASCII, oversized, or duplicate ID is replaced;
- the warning does not echo rejected input;
- the selected ID is exposed through HTTP context and response `X-Request-ID`;
- framework response handling overwrites an application-supplied `X-Request-ID`.

A request ID is untrusted observability metadata. It is not an identity,
credential, idempotency key, or authorization signal. If a reverse proxy needs
authoritative IDs, it must remove client values and inject one trusted value
before forwarding.

The current automatic `PythonLogger` context contains request-level
`application`, `request_id`, and `scope` fields. The other reserved names support
framework or integration context, but application code must not assume that
every record automatically contains module, provider, route, or resource-state
fields.

## Failure Diagnostics

Ordinary application logs use an injected `Logger` or the `get_logger()`
facade. Tori-owned lifecycle and transport diagnostics use the same app logger
pipeline when an application context is active. Standalone diagnostics use the
facade's stdlib fallback; configure Python logging through the process log
policy.

When response transmission or emergency error rendering has already failed,
ToriPy emits a sanitized event containing a fixed event code and a newly
generated event ID. That boundary deliberately omits request values, the caller
request ID, exception text, representations, and traceback. Other lifecycle
logs may contain operational exception information, so production access to
logs still needs normal controls. The emergency event remains on the active app
logger pipeline, but its temporary logging context contains only the generated
event ID.

`Secret[T]` does not automatically sanitize application log calls. Never bind a
settings object, credential, authorization header, cookie, request body, or
arbitrary object representation without an application-owned allowlist and
redaction policy.

## Operational Checklist

- Configure handlers and formatting before application startup.
- Emit structured output to stdout/stderr in containers and let the platform handle rotation.
- Preserve `tori_py` fields in the formatter or shipper.
- Configure Uvicorn access logs separately; `LoggingModule` does not replace them.
- Keep request IDs searchable but never trust them for security decisions.
- Use stable application event names and bounded scalar fields rather than payload dumps.
- Alert on startup failure, `lifecycle.lingering_task`, `resource.lingering_resource`, and repeated sanitized HTTP emergency events.
- Add tracing, metrics, sampling, and OpenTelemetry through application-owned integrations; ToriPy does not install them.
