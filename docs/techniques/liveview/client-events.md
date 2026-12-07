# Hooks and Server Events

Phoenix hooks run your JavaScript when an element is added, updated, or removed.
A hook can push events to the page and receive a reply, and the page can push
events to the browser. Pages and components can also update other components
without passing new assigns through a render.

## Web Components and Client Startup

Libraries can register Web Components before the first LiveView join. After
loading the pinned official Phoenix APIs, the bootstrap dispatches
`tori-live:ready` on `window`. A library can call `LiveView.createHook(element,
callbacks)` from its element's `connectedCallback()`; the element needs a stable
ID, and hook APIs such as `pushEvent` become available after `mounted`.

A library that loads asynchronously can set `globalThis.ToriLiveReady` to a
promise before the bootstrap runs. The bootstrap waits for that promise before
creating and connecting LiveSocket; a rejection reports initialization failure
without connecting. Libraries should chain an existing readiness promise rather
than overwrite it. Without a readiness promise, startup is synchronous as before.
The UI package uses this contract for its local Lit modules; ordinary
application hooks continue using `ToriLiveHooks`.

## Register Hooks

The client bootstrap passes `globalThis.ToriLiveHooks` to the official
`LiveSocket` as its `hooks` option. Define that object before the client script
runs, for example from `render_document()`, and attach a hook to an element with
`phx-hook` and a stable `id`:

```python
from collections.abc import Mapping
from string.templatelib import Template

from tori_py_liveview import LiveView, UnknownEventError, live_view

_HOOKS = """<script>
globalThis.ToriLiveHooks = {
  Clock: {
    mounted() {
      this.pushEvent("ping", {sent: Date.now()}, (reply) => {
        this.el.dataset.latency = String(Date.now() - reply.sent);
      });
      this.handleEvent("tick", ({at}) => { this.el.textContent = at; });
    },
  },
};
</script>"""


@live_view("/clock")
class ClockLive(LiveView):
    async def handle_event(
        self, event: str, value: object
    ) -> Mapping[str, object] | None:
        match event, value:
            case "ping", {"sent": int(sent)}:
                self.push_event("tick", {"at": "12:00"})
                return {"sent": sent}
            case _:
                raise UnknownEventError(event)

    def render(self) -> Template:
        return t'<time id="clock" phx-hook="Clock"></time>'

    def render_document(self, live_root: str, client_script: str) -> str:
        return super().render_document(_HOOKS + live_root, client_script)
```

The hook object is application JavaScript: the server never writes into it, and
it must not include data from users or storage.

## Events from Hooks and Replies

`this.pushEvent(event, payload, callback)` in a hook reaches `handle_event()`
like any `phx-*` binding, so validate its value the same way. When
`handle_event()` returns a mapping, it becomes the reply: the client calls the
hook's callback with it after applying the render. A reply must be a JSON
object. Returning `None`, the default, sends no reply. Component handlers may
return a reply too.

`this.pushEventTo(selector, event, payload)` targets a component when the
selector matches an element inside it, as `phx-target` does.

### Guard and transform each event

LiveView `handle_event()` methods use Tori's normal per-call pipeline. Decorate
the callback with `use_guards()` or `use_pipes()` from `tori_py` to run the
configured enhancer for each matching event. The callback receives a typed
`LiveViewCallContext` through Tori's `ExecutionContext` protocol:

```python
from tori_py import ExecutionContext, use_guards
from tori_py_liveview import LiveViewCallContext


class EventAccessGuard:
    async def can_activate(self, context: ExecutionContext) -> bool:
        if isinstance(context, LiveViewCallContext):
            if context.call_kind == "handle_event":
                return context.event != "admin-action"
        return True
```

`LiveViewCallContext` has `execution_kind == "liveview"`, typed fields for the
event, value, target, component, route, and action, and an immutable `metadata`
mapping with the native request/socket details. The `transport` field says
`http` or `websocket`; a WebSocket event's `request_id` is its Phoenix message
ref when present. `use_pipes()` on a page or component `handle_event()` can
transform its typed `event` or `value` arguments before the handler runs. A
targeted component event runs bindings from the page, component class, and
method, while application-wide pipeline bindings run for every callback.

If a guard denies an event, the handler does not run. Tori replies to that one
event with `{status: "error", response: {reason: "forbidden"}}`, discards
effects queued for that callback, and keeps the socket open so later events can
still run. Component enhancer classes must be registered as providers visible
from the LiveView module; page and page-method enhancer classes use the normal
class-provider fallback.

## Push Events to the Browser

`push_event(event, payload=None, *, dispatch="after")` queues an event that
travels with the next render. The client delivers it to hooks that called
`this.handleEvent(event, ...)` and dispatches it on `window` as `phx:<event>`:

```javascript
window.addEventListener("phx:tick", (event) => console.log(event.detail.at));
```

The payload must be a JSON object; mappings with string keys, lists, strings,
numbers, booleans, and `None` are accepted. `dispatch="before"` dispatches the
event before the client applies the render's DOM changes instead of after.

Pushed events are discarded when the handler raises `UnknownEventError` or
navigates away, and the HTTP render sends none. Components forward
`push_event()` to their page.

## Update Components

`send_update(component_type, component_id, assigns)` passes assigns to a
component from a page or component handler, or from `handle_info()`, without
the page tracking them:

<!-- docs-test: skip -->

```python
async def handle_info(self, name: str, value: object) -> None:
    if name == "progress":
        self.send_update(ProgressComponent, "upload", {"percent": value})
```

Queued updates call the component's `update(assigns)` in order before the next
render, only for components the previous render produced; other identities are
ignored. The page's `live_component()` call in that render then calls
`update()` again with the page's own assigns. Keep values that only
`send_update()` changes under keys the page does not pass, and leave them
unchanged when `update()` receives assigns without them.
