# API Reference

Tori Py API reference is organized by installed distribution and supported
import facade. Import application-facing symbols from these facades rather than
from implementation modules. A facade's `__all__` is the exact symbol inventory;
this page lists principal symbols and groups instead of duplicating every export.

The API layers are:

1. Root facades for normal application programming.
2. Focused facades where importing a driver, settings, testing, or conformance
   surface should be explicit.
3. Protocols, immutable plans, and compiler helpers for adapter authors.
4. Typed package errors from the same root facade where available.

An exported symbol is public, but public does not mean appropriate at every
layer. Most applications need modules, options, decorators, buses, repositories,
and publishers. Compiler plans, transport protocols, and envelope values are
primarily integration-author contracts.

## `tori-py-framework`

### `tori_py`

The main framework facade is driver-neutral and does not import an HTTP server.
Principal groups are:

- Application: `NestApplication`, `ApplicationAdapter`, `ApplicationBinder`,
  `ApplicationRuntime`, `NoopApplicationAdapter`.
- Modules and graph: `module`, `DeferredModule`, `ModuleSpec`, `ModuleId`,
  `CompiledGraph`, `ProviderRef`, `compile_graph`.
- Providers and scopes: `ValueProvider`, `ClassProvider`, `FactoryProvider`,
  `AliasProvider`, `Inject`, `Scope`, `injectable`, `Token`, `WorkScopeFactory`.
- Method interception: provider `proxy=True`, `use_method_interceptor`,
  `use_method_interceptors`, `MethodInterceptor`, `MethodInvocationContext`.
- Controllers and binding: `controller`, `get`, `post`, `put`, `patch`,
  `delete`, `head`, `options`, `route`, `status`, `no_body`, `Body`,
  `BodyStream`, `Path`, `Query`, `Header`, `Cookie`, `Context`.
- WebSockets: `websocket_gateway`, `Socket`, `WebSocketContext`, and
  `current_websocket_context`.
- Pipeline: `middleware`, `guards`, `pipes`, `interceptors`, `filters`, their
  singular and plural `use_*` decorators, `Guard`, `Pipe`, `Interceptor`,
  `ExceptionFilter`, `Middleware`, `ExecutionContext`, and `PipelineResult`.
- Discovery and reflection: `DiscoveryService`, `ModulesContainer`,
  `ProviderView`, `ModuleView`, `Reflector`, `metadata`.
- Portable responses: `HttpResponse`, `ResponseHeaderMetadata`, `header`.
- Options and errors: `ApplicationOptions`, `PipelineOptions`, `ToriPyError`,
  `BootstrapError`, `ResolutionError`, `ScopeError`, `ResourceError`,
  `LifecycleError`, `Diagnostic`, and `DIAGNOSTIC_CODES`.

### Focused framework facades

| Facade | Principal public API |
| --- | --- |
| `tori_py.http` | `HttpContext`, `HttpBodyStream`, `HttpException`, `HttpResponse`, `MsgspecValidationPipe`, `PipelineExecutor`, `RoutePlan`, `ParameterPlan`, `compile_controller_routes`, `compile_routes`, `bind_routes` |
| `tori_py.websocket` | `WebSocketContext`, `WebSocketPlan`, `WebSocketParameterPlan`, `WebSocketPipelineExecutor`, `compile_websocket_gateway`, `compile_websocket_routes`, `bind_websocket_routes` |
| `tori_py.settings` | `SettingsModule`, `SettingsOptions`, `SETTINGS_TOKEN`, `Secret`, `MsgspecCodec`, `MsgspecSettingsDecoder`, `BootstrapContext`, `load_settings`, `secret_paths` |
| `tori_py.starlette` | `StarletteAdapter`, `StarletteOptions`, `ASGIApplication`, `asgi`, `RequestContext`, `WebSocketRequestContext`, `current_request_context` |
| `tori_py.testing` | `TestingModule`, `TestingApplication`, `ProviderOverride`, `http_client` |
| `tori_py.logging` | `LoggingModule`, `PythonLogger`, `LogContext`, `current_log_context`, `use_log_context` |
| `tori_py.starlette.errors` | Driver-specific `problem_response`; prefer `HttpException` or portable `HttpResponse` when native Starlette access is unnecessary |
| `tori_py.cli` | Console entry point only; use the `tori-py run module:factory` command rather than parser or loader internals |

`tori_py.core` re-exports the framework-neutral core inventory, but normal
applications should prefer `tori_py`. HTTP, settings, Starlette, logging, and
testing remain explicit focused imports.

## `tori-py-cqrs-core`

### `tori_py_cqrs_core`

Principal public API:

- Messages and identity: `Message`, `Command`, `Query`, `Event`,
  `message_type_for`.
- Registration: `CommandHandler`, `QueryHandler`, `EventsHandler`, `handles`,
  `HandlerRegistry`, `HandlerRegistration`, `RegisteredHandler`.
- Buses and assembly: `CommandBus`, `QueryBus`, `EventBus`, `CqrsBuilder`,
  `CqrsBuses`, `BusHandles`.
- Transport and providers: `Transport`, `TransportConsumer`,
  `InMemoryTransport`, `TransportState`, `HandlerProvider`,
  `DefaultHandlerProvider`.
- Envelopes: `Envelope`, `ReplyEnvelope`, `DeliveryMetadata`,
  `DeliveryReceipt`, `DispatchContext`.
- Errors: `CqrsError`, validation and duplicate-handler errors,
  `MissingHandlerError`, `NestedCommandDispatchError`, capacity, timeout, and
  transport lifecycle errors.

The root facade is framework-neutral. Do not import a web adapter from core.

## `tori-py-cqrs-fastapi`

### `tori_py_cqrs_fastapi`

The complete facade is intentionally small: `FastAPIAdapter`,
`FastAPIHandlerProvider`, `FastAPIConfigurationError`, and the FastAPI
dependencies `get_command_bus`, `get_query_bus`, and `get_event_bus`.

Use this package with FastAPI. It is not a Tori Py framework adapter.

## `tori-py-cqrs`

### `tori_py_cqrs`

Principal public API:

- Composition: `CqrsModule`, `CqrsModuleOptions`, `TransportFactory`.
- Handlers: `command_handler`, `query_handler`, `event_handler`.
- Explicit escape-hatch bindings: `bind_command_handler`,
  `bind_query_handler`, `bind_event_handler`, `CqrsHandlerBinding`.
- Invocation extension: `CqrsInvocationContext`,
  `CqrsInvocationInterceptor`, `CqrsInterceptorBinding`,
  `CqrsInterceptorPhase`, `CqrsInvocationCompletion`, `CqrsScopeCompletion`,
  `use_cqrs_interceptors`.
- Errors: `ToriPyCqrsError`, configuration, lifecycle, pipeline, handler-exit,
  and cancellation variants.

Messages and buses remain owned by `tori_py_cqrs_core`; import them there.

## `tori-py-cqrs-event-sourcing-core`

### `tori_py_cqrs_event_sourcing_core`

Principal public API:

- Domain: `AggregateRoot`, `PendingEvent`, `RecordedEvent`, `StreamId`.
- Schemas and codecs: `EventSchema`, `EventSchemaRegistry`, `EventEncoder`,
  `EventDecoder`, `EventUpcaster`, `EventSourcingLimits`.
- Store contracts: `EventStore`, `EventStoreTransaction`, `AppendEvent`,
  `StoredEvent`, `CommitResult`, `InMemoryEventStore`.
- Repository and transaction: `EventSourcedRepository`,
  `EventSourcingUnitOfWork`.
- Outcomes: `ConfirmedCommit`, `ConfirmedNonCommit`, `IndeterminateCommit`,
  `UnitOfWorkOutcome`.
- Errors: `EventSourcingError` and typed aggregate, schema, codec, store,
  concurrency, duplicate-ID, Unit-of-Work, and indeterminate-commit errors.

The in-memory store is part of the public semantic reference, not a durable
adapter.

## `tori-py-cqrs-event-sourcing`

### `tori_py_cqrs_event_sourcing`

Principal public API:

- Composition: `CqrsEventSourcingModule`, `CqrsEventSourcingOptions`,
  `UnitOfWorkFactory`, `default_unit_of_work_factory`.
- Repository and transaction declarations: `aggregate_repository`,
  `use_event_sourcing`, `event_sourcing_transaction`.
- Synchronization: `CommandSynchronization`.
- Keyed tokens: `get_event_store_token`, `get_schema_registry_token`,
  `get_command_synchronization_token`, `get_transaction_interceptor_token`.
- Errors and outcome preservation: `CqrsEventSourcingError`,
  `CommandTransactionUnavailableError`, `CommandSynchronizationStateError`,
  `ConfirmedCommandFinalizationError`,
  `ConfirmedNonCommitFinalizationError`,
  `IndeterminateCommandFinalizationError`, `CommandCancellationError`, and
  `CommandFinalizationPhase`.

Aggregate and EventStore contracts remain in the core event-sourcing facade.

## `tori-py-sqlalchemy`

### `tori_py_sqlalchemy`

Principal public API:

- Composition: `SqlAlchemyModule`, `SqlAlchemyOptions`,
  `SqlAlchemySessionOptions`, `SqlAlchemyOptionsFactory`.
- Operations: `EntityManager`, `ExecuteParams`.
- Repositories: `Repository`, `repository`, `inject_repository`.
- Keyed tokens: `get_engine_token`, `get_session_factory_token`,
  `get_entity_manager_token`, `get_repository_token`.
- Errors: `SqlAlchemyIntegrationError`, `SqlAlchemyConfigurationError`,
  `TransactionContextError`.

SQLAlchemy's own mapped classes, statements, loader options, engine types, and
exceptions remain SQLAlchemy APIs.

## `tori-py-openapi`

### `tori_py_openapi`

Principal public API:

- Composition and options: `OpenApiModule`, `OpenApiOptions`, `OpenApiInfo`,
  `OpenApiServer`, `BearerSecurityScheme`, `SwaggerUiOptions`.
- Metadata: `api_tags`, `api_operation`, `api_parameter`, `api_response`,
  `api_security`, `api_public`, `api_exclude`.
- Errors: `OpenApiError`, `OpenApiConfigurationError`,
  `OpenApiMetadataError`, `OpenApiSchemaError`.

Only HTTP bearer security schemes are modeled in this release. Use
`api_security(name)` with its default `scopes=()`; non-empty scope arrays are
reserved for a future OAuth2 or OpenID Connect API.

The package intentionally exposes metadata and module composition, not a second
HTTP router or runtime response validator.

## `tori-py-microservices`

### `tori_py_microservices`

This large facade serves applications and transport authors. Principal groups
are:

- Server composition: `MicroservicesModule`, `MicroservicesOptions`,
  `MicroservicesRoot`, `ServiceIdentity`, `ServiceRuntime`.
- Handlers and contexts: `rpc`, `event_handler`, `Payload`, `Context`, `Header`,
  `Headers`, `Inject`, `RpcContext`, `EventContext`, `EventDispatchMode`.
- Clients and contracts: `ClientsModule`, `ServiceCluster`, `ServiceProxy`,
  `ServiceClusterOptions`, `service_contract`, `rpc_call`,
  `ProtocolServiceProxy`.
- Event publication: `EventDispatcher`, `PublicationReceipt`.
- Portable transport: `ClientTransport`, `ServerTransport`, their factories,
  `TransportStatus`, `EncodedDelivery`, `Publication`, `EventSubscription`.
- In-memory reference: `InMemoryBroker`, `InMemoryClientTransport`,
  `InMemoryServerTransport`.
- Wire and limits: `MessageCodec`, `MsgspecJsonMessageCodec`, `MessageLimits`,
  `RpcRequestEnvelope`, `RpcResponseEnvelope`, `EventEnvelope`, `ReplyRoute`,
  `RpcTarget`, `EventIdentity`, and the `require_*` and `validate_*` helpers.
- Pipeline and extension plans: `PipelinePlan`, `MessagePipelineExecutor`,
  `MessageInvocation`, `InvocationCompletion`, `SettlementRecommendation`,
  `MessageContext`, `RpcHandlerPlan`, `EventHandlerPlan`, `ServiceHandlerRegistry`,
  and the `compile_*` handler and contract compilers.
- Client call metadata: `CallTimeout`, `CallHeaders`, `CorrelationId`,
  `CausationId`, `RpcCallPlan`, `ServiceContractPlan`, `create_service_proxy`.
- Errors: `MicroservicesError`, invocation and authorization errors, transport
  outcome errors, RPC client errors, wire errors, and RabbitMQ errors. Every
  class is listed in [Errors and Diagnostics](errors-and-diagnostics.md#microservices).

The base facade also re-exports the RabbitMQ types listed below. Options are
described in the [microservices configuration reference](../techniques/microservices/configuration.md),
and the [generated reference](generated/microservices.md) lists every symbol.

### `tori_py_microservices.rabbitmq`

The explicit RabbitMQ facade provides `RabbitMqModule`, `RabbitMqOptions`,
`RabbitMqTransport`, client/server transport factories, connection/status
types including `RabbitMqDeliveryMetadata`, `RabbitMqPublisher`, topology
declaration values (`ExchangeDeclaration`, `QueueDeclaration`,
`BindingDeclaration`, `RabbitMqTopology`) and compilers (`compile_rpc_topology`,
`compile_event_topology`, `compile_reply_topology`, `event_exchange_topology`,
`merge_topologies`), keyed token helpers, and `require_aio_pika`.

RabbitMQ is installed with `tori-py-microservices[rabbitmq]`. Importing the base
facade or RabbitMQ facade does not open a connection.

### `tori_py_microservices.testing`

`assert_transport_conformance` is the public conformance helper for transport
implementations. It complements, rather than replaces, real-broker failure
tests.

## `tori-py-persistent-streams-core`

### `tori_py_persistent_streams_core`

Principal public API:

- Records and streams: `AppendRequest`, `StoredRecord`, `StreamDefinition`,
  `StreamLimits`, `PublishReceipt`, `PublishOutcome`, `RecordPage`.
- Start and progress: `StartPosition` (`Beginning`, `End`, `ExactOffset`,
  `Timestamp`, `RelativeTime`), `ResumeCursor`, `CursorKind`, `AvailableBounds`,
  `StartModeCapabilities`.
- Consumption: `Subscription`, `ConsumerRunner`, `RecordHandler`,
  `PartitionLease`, `OwnershipToken`, `CheckpointKey`, `CheckpointStrategy`,
  `ExternalCheckpointStrategy`, `CheckpointStore`.
- Log contracts: `PersistentLog`, `PersistentStreamAdapter`,
  `InMemoryPersistentLog`, `InMemoryCheckpointStore`.
- Routing: `PartitionRouter`, `Sha256PartitionRouter`,
  `DEFAULT_PARTITION_ROUTER`.
- Errors: `PersistentStreamsError` and typed validation, retention, ownership,
  checkpoint, poison-record, lifecycle, and adapter-contract errors.

### `tori_py_persistent_streams_core.testing`

`run_conformance_suite`, the individual `conformance_*` cases,
`AdapterFactory`, and `TrimCapablePersistentLog` are public adapter-author test
contracts. Conformance proves portable semantics, not broker durability,
clustering, or outage behavior.

## `tori-py-persistent-streams`

### `tori_py_persistent_streams`

Principal public API:

- Composition: `PersistentStreamsModule`, `PersistentStreamsOptions`,
  `PersistentStreamsRuntimeOptions`, `StreamBinding`, `PublisherRegistration`.
- Handler mapping: `stream_handler`, `StreamPayload`, `StreamRecordContext`,
  `StreamHeaders`, `StreamHeader`, `StreamPartition`, `StreamOffset`,
  `StreamInject`, `StreamContext`.
- Publishing: `StreamPublisher`, `ConfiguredStreamPublisher`, `stream_publish`,
  `stream_publisher_token`, `PublishReceipt`, `PublishOutcome`.
- Adapter and runtime: `StreamAdapterFactory`, `StreamCodec`,
  `PartitionKeyResolver`, `PublishingIdSource`, `StreamRuntime`,
  `PartitionStatus`.
- Runtime state: `StreamRuntimeState`, `PartitionStatus`.
- Extension plans and compilers: `StreamHandlerPlan`, `StreamParameterPlan`,
  `StreamPipelinePlan`, `StreamHandlerRegistry`, `StreamPipelineExecutor`,
  `StreamHandlerMetadata`, `StreamPublishMetadata`,
  `compile_controller_stream_handlers`, and `compile_discovered_stream_handlers`.
- Errors: `ToriPyPersistentStreamsError`, configuration, compilation,
  invocation, runtime, and publication-saturation errors.

### `tori_py_persistent_streams.testing`

`InMemoryPersistentStreamsModule` and `InMemoryStreamAdapterFactory` provide
normal Tori Py composition for tests and examples. They are not durable storage.

## `tori-py-persistent-streams-rabbitmq`

### `tori_py_persistent_streams_rabbitmq`

The lazy root facade provides:

- Composition and options: `RabbitMqPersistentStreamsModule`,
  `RabbitMqPersistentStreamsOptions`, `RabbitMqConnectionOptions`,
  `RabbitMqTlsOptions`, `DeclarationMode`, `SaslMechanism`.
- Adapter: `RabbitMqStreamAdapterFactory`, `RabbitMqPersistentLog`,
  `RabbitMqPartitionLease`, `TopologyPreflight`,
  `RABBITMQ_START_MODE_CAPABILITIES`.
- Envelope interoperability: `RecordEnvelope`, `EnvelopeLimits`, `CONTENT_TYPE`,
  `encode_envelope`, `decode_envelope`, `encode_amqp_message`, and
  `decode_amqp_message`.
- Facade errors: `RabbitMqPersistentStreamsError`, `TopologyConflictError`,
  `EnvelopeError`.

The lazy facade performs no broker I/O on import. Its public surface does not
remove the adapter's provisional deployment restrictions.

## `tori-py-cron`

### `tori_py_cron`

Principal public API:

- Schedule metadata: `Cron`, `Interval`, and `OverlapPolicy`.
- Composition and clocks: `CronModule`, `Clock`, and the default `UtcClock`.
- Stream contracts: `cron_stream_bindings`, `CRON_REQUEST_STREAM`,
  `CRON_EVENT_STREAM`, `TaskRunRequested`, `TaskRunEvent`, and `TaskRunState`.
- Errors: `CronError`, `CronConfigurationError`, `CronCompilationError`, and
  `CronExecutionError`.

Register decorated providers explicitly and compose one `CronModule` with the
application's single Persistent Streams root. See the
[Cron recipe](../recipes/cron.md) for runtime and adapter guarantees.

## `tori-py-liveview`

### `tori_py_liveview`

Principal public API:

- Composition: `LiveViewModule`, `LiveViewOptions`.
- Page and component lifecycle: `LiveView`, `LiveComponent`, `MountContext`,
  `live_view`, `LiveView.send_info`, `LiveView.handle_info`.
- Per-call execution metadata: `LiveViewCallContext`, a typed `ExecutionContext`
  for page and component `handle_event` calls and page `handle_params` calls.
- Components: `LiveView.live_component` and, for nested components,
  `LiveComponent.live_component`.
- Child LiveViews: `LiveView.live_render` and
  `LiveViewModule.for_root(embedded=...)`.
- Client hooks and updates: `LiveView.push_event`, `LiveView.send_update`,
  `LiveComponent.push_event`, `LiveComponent.send_update`, and mapping replies
  returned from `handle_event`.
- Flash: `LiveView.flash`, `LiveView.put_flash`, and `LiveView.clear_flash`;
  `LiveComponent.put_flash` and `LiveComponent.clear_flash` forward to the
  owning page, which renders the flash.
- Async work: `AsyncResult`, `start_async`, `assign_async`, `cancel_async`, and
  `handle_async` on `LiveView` and `LiveComponent`.
- Connect params: `MountContext.connect_params`, `tracked_static`, and
  `static_changed`.
- Rendering: `Rendered`, `SafeHtml`, `html`, `fragment`, `classes`, `attrs`,
  `rendered`, `raw`.
- Client JS commands: `JS`.
- Errors: `LiveViewError`, `LiveViewConfigurationError`, `UnknownEventError`,
  `UnknownInfoError`, `UnknownAsyncError`.

The package interoperates with official Phoenix and Phoenix LiveView clients
through Channels joins/replies, Phoenix render trees with changed-only diffs,
stateful component CIDs, targeted events, heartbeats, title updates,
browser-owned keyed streams, and reconnect joins. Route-aware `push_patch` and `push_navigate` preserve live
sessions when possible and fall back to full reloads when required.
Server-initiated updates use the bounded connection-local
`send_info` queue and serialized `handle_info` callback to emit Phoenix `diff`
pushes. The client bootstrap registers `globalThis.ToriLiveHooks` as the
`LiveSocket` hooks object; pushed events and event replies travel under the
render-tree `e` and `r` keys. Flash follows navigation through signed Phoenix
flash tokens and the `__phoenix_flash__` cookie, async work settles on the
connection task, and `globalThis.ToriLiveParams` reaches connected mounts as
connect params. Components may render nested components, and pages render
child LiveViews with `live_render`. Uploads and sticky child LiveViews are not
part of the current server surface. Guide:
[LiveView](../techniques/liveview/index.md); generated reference:
[LiveView API](generated/liveview.md).

## `tori-py-liveview-ui`

### `tori_py_liveview_ui`

The public facade is flat and grouped in families:

- Layout: `app_shell`, `card`, `center`, `container`, `divider`, `grid`,
  `page_header`, `row`, `scroll_area`, `section`, `spacer`, `split`, `stack`,
  `toolbar`.
- Content and icons: `blockquote`, `code`, `code_block`, `description_list`,
  `heading`, `icon`, `image`, `item_list`, `kbd`, `link`, `prose`, `text`.
- Actions: `button`, `button_group`, `copy_button`, `icon_button`,
  `link_button`, `mode_toggle`.
- Data display: `avatar`, `avatar_group`, `badge`, `empty_state`, `list_group`,
  `list_item`, `meter`, `progress`, `sparkline`, `stat`, `status_dot`, `table`,
  `table_row`, `TableColumn`, `tag`, `timeline`, `timeline_item`, `tooltip`.
- Feedback: `alert`, `banner`, `busy`, `connection_status`, `flash_group`,
  `skeleton`, `spinner`, `toast`, `toast_region`.
- Disclosure: `accordion`, `collapsible`, `tabs`.
- Forms: `checkbox`, `checkbox_group`, `combobox`, `field`, `field_error`,
  `fieldset`, `form`, `form_actions`, `hidden`, `input`, `multi_select`,
  `radio_group`, `search`, `segmented`, `select`, `slider`, `switch`,
  `textarea`.
- Navigation: `breadcrumbs`, `nav`, `nav_item`, `navbar`, `pagination`,
  `skip_link`, `steps`, `tab_links`.
- Overlays: `close_overlay`, `confirm_dialog`, `drawer`, `dropdown`,
  `menu_item`, `modal`, `open_overlay`, `popover`.
- Chat and AI: `agent_step`, `agent_steps`, `artifact_panel`, `attachment`,
  `chat`, `chat_empty`, `chat_log`, `chat_message`, `citation`, `composer`,
  `conversation_list`, `markdown`, `message_actions`, `reasoning`,
  `response_branch`, `sources`, `suggestions`, `token_usage`, `tool_call`,
  `typing_indicator`.
- Composition and documents: `LiveViewUiModule`, `UiLiveView`,
  `STYLESHEET_PATH`, `SCRIPT_PATH`, `stylesheet_link`, `script_tag`.

The components are stateless Python 3.14 Template helpers with closed options.
They reuse LiveView's escaping, Phoenix render-tree, `phx-*` binding, `JS`
command, hook, and component-target contracts. The package ships one local
content-addressed stylesheet and one local content-addressed script of
`ToriUi`-prefixed Phoenix hooks; it does not add a client runtime, validation
engine, or state model. `markdown` needs the optional `markdown` extra.
`UiLiveView.ui_theme()` selects a `Theme`, `ui_mode()` its `auto`, `light`, or
`dark` palette, and `ui_skin()` a `Skin`. `Theme`, `Palette`, and `Skin` are
typed definitions whose CSS the package generates; `LiveViewUiModule.for_root()`
registers the ones an application defines. Guide:
[LiveView UI](../techniques/liveview-ui/index.md); generated reference:
[LiveView UI API](generated/liveview-ui.md).

## `tori-py-liveview-kit`

### `tori_py_liveview_kit`

- Page: `ChatLiveView`.
- Events: `TextDelta`, `ReasoningDelta`, `ToolCall`, `ToolResult`, `Citation`,
  `Usage`, `Error`, and their union `ChatEvent`.
- Conversation: `UserMessage`, `AssistantMessage`, `Message`, `TextPart`,
  `ReasoningPart`, `ToolPart`, `MessagePart`, `ReplyStatus`.
- Launcher: `create_app`, `run_app`.

`ChatLiveView` turns one async generator, `respond(messages)`, into a
conversation: it keeps the history, streams the reply in batches, and stops,
reports, and retries it. The model generator runs in a task its connection
owns and reports only through the events it yields. `initial_messages`,
`reply_finished`, and `describe_error` are the hooks for storing conversations
and wording failures. `create_app` and `run_app` assemble LiveView and LiveView
UI with development defaults. The package contains no model client, provider
SDK, tool loop, or conversation store, and ships no stylesheet or script of its
own. Guide: [LiveView Kit](../techniques/liveview-kit/index.md); generated
reference: [LiveView Kit API](generated/liveview-kit.md).

## Reading generated reference

When a generated symbol page is available, read it together with the owning
guide:

- Signatures and attributes answer what can be called.
- Package and recipe guides answer when it is appropriate.
- Architecture and package operations guides define hard lifecycle and broker
  guarantees.
- [Errors and Diagnostics](errors-and-diagnostics.md) explains failure handling.
- [Examples](examples.md) identifies tested, runnable compositions.

Do not construct behavior from an implementation module merely because Python
allows importing it. If a required contract is absent from the supported
facades, treat it as unavailable and request a public API rather than depending
on a private path.
