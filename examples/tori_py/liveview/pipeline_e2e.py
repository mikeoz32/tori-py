from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator
from urllib.parse import urlsplit

import pytest
import uvicorn
from playwright.sync_api import Page, WebSocket, expect

from examples.tori_py.liveview import pipeline_app


@pytest.fixture(scope="module")
def pipeline_url() -> Iterator[str]:
    listener = socket.socket()
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    listener.close()
    server = uvicorn.Server(
        uvicorn.Config(
            pipeline_app.application,
            host="127.0.0.1",
            port=port,
            log_level="warning",
            lifespan="on",
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and thread.is_alive() and time.monotonic() < deadline:
        time.sleep(0.01)
    if not server.started:
        server.should_exit = True
        thread.join(timeout=5)
        pytest.fail("pipeline example server did not start")

    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        if thread.is_alive():
            pytest.fail("pipeline example server did not stop")


def test_liveview_guards_pipes_context_and_patch_transports(
    page: Page,
    pipeline_url: str,
    request: pytest.FixtureRequest,
) -> None:
    pipeline_app.PIPELINE_TRACE.clear()

    def leave_liveview() -> None:
        if not page.is_closed():
            page.goto("about:blank")

    request.addfinalizer(leave_liveview)
    live_sockets: list[WebSocket] = []

    def capture_live_socket(websocket: WebSocket) -> None:
        if urlsplit(websocket.url).path == "/_tori/live/websocket":
            live_sockets.append(websocket)

    def assert_same_socket_is_open() -> None:
        assert len(live_sockets) == 1
        assert not live_sockets[0].is_closed()

    page.on("websocket", capture_live_socket)

    denied_http = page.request.get(f"{pipeline_url}/pipeline?q=private&deny=http_mount")
    assert denied_http.status == 403

    page.goto(f"{pipeline_url}/pipeline?q=hello")
    root = page.locator("[data-phx-session]")
    params = page.get_by_test_id("params")
    count = page.get_by_test_id("count")
    last_action = page.get_by_test_id("last-action")
    expect(root).to_have_class("phx-connected")
    expect(params).to_have_text("show|HELLO|params-piped")
    assert_same_socket_is_open()

    # A callback-local guard rejects this event; a later event still uses the
    # same channel and updates the page.
    page.get_by_role("button", name="Denied admin action").click()
    expect(root).to_have_class("phx-connected")
    assert_same_socket_is_open()
    expect(count).to_have_text("0")
    page.get_by_role("button", name="Increment").click()
    assert_same_socket_is_open()
    expect(count).to_have_text("1")
    expect(last_action).to_have_text("show")

    # The page filter catches only the deliberately named demo exception.
    page.get_by_role("button", name="Filtered demo error").click()
    expect(root).to_have_class("phx-connected")
    assert_same_socket_is_open()
    page.get_by_role("button", name="Increment").click()
    assert_same_socket_is_open()
    expect(count).to_have_text("2")

    # Pipes run on ordinary page arguments and on a targeted component handler.
    page.get_by_role("button", name="Pipe event value").click()
    expect(page.get_by_test_id("note")).to_have_text("hello-event-piped")
    page.get_by_role("button", name="Pipe component value").click()
    expect(page.get_by_test_id("component-label")).to_have_text(
        "component-component-piped"
    )

    # Browser live_patch and server push_patch both pass through handle_params.
    page.get_by_role("link", name="Client patch to edit").click()
    assert_same_socket_is_open()
    expect(params).to_have_text("edit|CLIENT|params-piped")
    page.get_by_role("link", name="Denied client patch").click()
    assert_same_socket_is_open()
    assert page.url == f"{pipeline_url}/pipeline/edit?q=client"
    page.get_by_role("button", name="Increment").click()
    assert_same_socket_is_open()
    expect(params).to_have_text("edit|CLIENT|params-piped")
    expect(last_action).to_have_text("edit")
    expect(root).to_have_class("phx-connected")

    page.get_by_role("button", name="Server patch to edit").click()
    assert_same_socket_is_open()
    expect(params).to_have_text("edit|SERVER|params-piped")
    page.get_by_role("button", name="Denied server patch").click()
    assert_same_socket_is_open()
    assert page.url == f"{pipeline_url}/pipeline/edit?q=server"
    page.get_by_role("button", name="Increment").click()
    assert_same_socket_is_open()
    expect(params).to_have_text("edit|SERVER|params-piped")
    expect(last_action).to_have_text("edit")
    expect(root).to_have_class("phx-connected")

    trace = pipeline_app.PIPELINE_TRACE
    assert any(
        entry["call_kind"] == "handle_params"
        and entry["call_origin"] == "http_mount"
        and entry["transport"] == "http"
        and entry["metadata_transport"] == "http"
        and entry["action"] == "show"
        and entry["params"].get("q") == "hello"
        for entry in trace
    )
    assert any(
        entry["call_kind"] == "handle_params"
        and entry["call_origin"] == "join"
        and entry["transport"] == "websocket"
        and entry["action"] == "show"
        and entry["params"].get("q") == "hello"
        for entry in trace
    )
    stages = pipeline_app.PIPELINE_STAGES
    assert "middleware:before:handle_event" in stages
    assert "middleware:after:handle_event" in stages
    assert "interceptor:before:handle_event" in stages
    assert "interceptor:after:handle_event" in stages
    assert "filter:handled:filtered-error" in stages
    assert any(
        entry["call_kind"] == "handle_params"
        and entry["call_origin"] == "live_patch"
        and entry["transport"] == "websocket"
        and entry["metadata_transport"] == "websocket"
        and entry["action"] == "edit"
        for entry in trace
    )
    assert any(
        entry["call_kind"] == "handle_params"
        and entry["call_origin"] == "server_patch"
        and entry["transport"] == "websocket"
        and entry["action"] == "edit"
        for entry in trace
    )
    assert any(
        entry["call_kind"] == "handle_event"
        and entry["event"] == "increment"
        and entry["transport"] == "websocket"
        and entry["connection_id"] is not None
        for entry in trace
    )
    event_connections = {
        (entry["event"], entry["connection_id"])
        for entry in trace
        if entry["call_kind"] == "handle_event"
        and entry["event"] in {"admin-action", "increment"}
    }
    assert len({connection for _, connection in event_connections}) == 1, (
        event_connections
    )
    assert any(
        entry["call_kind"] == "handle_event"
        and entry["event"] == "set-label"
        and entry["target"] is not None
        and entry["component_type"] is pipeline_app.LabelComponent
        and entry["component_id"] == "example"
        for entry in trace
    )
    assert "middleware:before:handle_params" in stages
    assert "middleware:after:handle_params" in stages
    assert "interceptor:before:handle_params" in stages
    assert "interceptor:after:handle_params" in stages
