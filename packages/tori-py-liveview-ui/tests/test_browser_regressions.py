"""Presentation contracts exercised through the official Phoenix client."""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator

import pytest
import uvicorn
from playwright.sync_api import Page, Route, expect
from tori_py import NestApplication, module
from tori_py.starlette import StarletteAdapter, asgi
from tori_py_liveview import (
    JS,
    LiveViewModule,
    LiveViewOptions,
    MountContext,
    fragment,
    live_view,
)
from tori_py_liveview_ui import (
    LiveViewUiModule,
    Skin,
    Theme,
    UiLiveView,
    app_shell,
    artifact_panel,
    badge,
    button,
    card,
    chat_message,
    close_overlay,
    code_block,
    composer,
    confirm_dialog,
    copy_button,
    drawer,
    dropdown,
    markdown,
    menu_item,
    message_actions,
    modal,
    open_overlay,
    popover,
    stack,
    themed,
    toast,
    toast_region,
)

pytestmark = pytest.mark.browser


@live_view("/regressions")
class RegressionLive(UiLiveView):
    def __init__(self) -> None:
        self.notice_duration = 600000
        self.composer_version = "one"
        self.submissions = 0

    async def handle_event(self, event: str, value: object) -> None:
        match event:
            case "shorten-notice":
                self.notice_duration = 1000
            case "replace-composer":
                self.composer_version = "two"
            case "submit-probe":
                self.submissions += 1
            case _:
                await super().handle_event(event, value)

    def render(self):
        answer = markdown("Answer\n\n```python\nfirst()\n```\n\nEnd.")
        artifact = markdown(
            "Introduction\n\n```python\nfirst()\n```\n\n"
            "Explanation\n\n```python\nsecond()\n```"
        )
        palettes = fragment(
            themed(
                card(
                    fragment(
                        badge(tone, tone=tone)
                        for tone in ("info", "success", "warning", "danger")
                    )
                ),
                theme=theme,
                mode=mode,
                skin=Skin.MINIMAL,
            )
            for theme in (Theme.PAPER, Theme.SLATE, Theme.CONTRAST)
            for mode in ("light", "dark")
        )
        return stack(
            [
                button("Open parent", event=open_overlay("parent")),
                modal(
                    stack(
                        [
                            button("Open confirmation", event=open_overlay("child")),
                            code_block("nested()"),
                            dropdown(
                                "Nested actions",
                                [menu_item("Nested choice", event=JS())],
                                id="dialog-menu",
                            ),
                            popover(
                                "Nested popover",
                                button("Panel action", event=JS()),
                                id="dialog-popover",
                                panel_label="Nested panel",
                            ),
                            confirm_dialog(
                                "Child body",
                                title="Confirm",
                                id="child",
                                confirm_event=JS(),
                            ),
                        ]
                    ),
                    id="parent",
                    title="Parent",
                ),
                chat_message(answer, id="answer", actions=message_actions([])),
                chat_message(
                    "Displayed text",
                    id="exact",
                    copy_text="Original\n\n```py\nfirst()\n```",
                    actions=message_actions([]),
                ),
                artifact_panel(artifact, id="artifact", title="Artifact"),
                toast_region(
                    [
                        toast("Notice", id="notice", duration=self.notice_duration),
                        toast("Ready notice", id="ready-notice", duration=1000),
                    ]
                ),
                button("Outside"),
                button("Shorten notice", event="shorten-notice"),
                button("Replace composer", event="replace-composer"),
                composer(
                    id=f"probe-{self.composer_version}", submit_event="submit-probe"
                ),
                t'<output id="submissions">{self.submissions}</output>',
                palettes,
            ]
        )


@live_view("/ownership")
class OwnershipLive(UiLiveView):
    def render(self):
        return app_shell(
            dropdown(
                "Actions",
                [
                    menu_item("First choice", event=JS()),
                    menu_item("Last choice", event=JS()),
                ],
                id="own-menu",
            ),
            id="own-shell",
            header="Header",
            sidebar="Sidebar",
        )


@live_view("/dialog-stack")
class DialogStackLive(UiLiveView):
    def __init__(self) -> None:
        self.reversed = False

    async def handle_event(self, event: str, value: object) -> None:
        if event == "reorder-dialogs":
            self.reversed = not self.reversed
        else:
            await super().handle_event(event, value)

    def render(self):
        dialogs = [
            modal(
                stack(
                    [
                        button("Open B from A", event=open_overlay("dialog-b")),
                        button("Reorder dialogs", event="reorder-dialogs"),
                        t'<input id="field-a" aria-label="Field A">',
                    ]
                ),
                id="dialog-a",
                title="A",
            ),
            modal(
                stack(
                    [
                        button("Open A from B", event=open_overlay("dialog-a")),
                        button("Reorder dialogs", event="reorder-dialogs"),
                        t'<input id="field-b" aria-label="Field B">',
                    ]
                ),
                id="dialog-b",
                title="B",
            ),
        ]
        if self.reversed:
            dialogs.reverse()
        order = "reversed" if self.reversed else "original"
        content = stack(
            [
                button("Open A", event=open_overlay("dialog-a")),
                button("Open B", event=open_overlay("dialog-b")),
                t'<output id="dialog-order">{order}</output>',
                *dialogs,
            ]
        )
        return t'<div id="dialog-stack">{content}</div>'


@live_view("/initial-dialog")
class InitialDialogLive(UiLiveView):
    def __init__(self) -> None:
        self.kind = "modal"
        self.open = True
        self.revision = 0
        self.dismissals = 0

    async def mount(self, context: MountContext) -> None:
        self.kind = context.query_params.get("kind", "modal")

    async def handle_event(self, event: str, value: object) -> None:
        match event:
            case "refresh":
                self.revision += 1
            case "close-dialog":
                self.open = False
                self.dismissals += 1
            case "open-dialog":
                self.open = True
            case _:
                await super().handle_event(event, value)

    def render(self):
        content = button("Refresh dialog", event="refresh")
        if self.kind == "nested":
            content = fragment(
                [
                    content,
                    button("Open inner", event=open_overlay("inner")),
                    modal("Inner content", id="inner", title="Inner"),
                ]
            )
        if self.kind in ("confirm", "nested"):
            dialog = confirm_dialog(
                content,
                id="initial",
                title="Initially open",
                open=self.open,
                confirm_event="close-dialog",
                cancel_event="close-dialog",
            )
        else:
            render = drawer if self.kind == "drawer" else modal
            dialog = render(
                content,
                id="initial",
                title="Initially open",
                open=self.open,
                close_event="close-dialog",
            )
        return stack(
            [
                button("Open dialog", event="open-dialog"),
                dialog,
                t'<output id="revision">{self.revision}</output>',
                t'<output id="dismissals">{self.dismissals}</output>',
            ]
        )


@live_view("/copy-boundary")
class CopyBoundaryLive(UiLiveView):
    def __init__(self) -> None:
        self.activations = 0

    async def handle_event(self, event: str, value: object) -> None:
        if event == "activate":
            self.activations += 1
        else:
            await super().handle_event(event, value)

    def render(self):
        copy = copy_button(to="#copy-source")
        return fragment(
            [
                dropdown(
                    "Copy menu",
                    [menu_item("Choice", event=JS())],
                    id="copy-menu",
                ),
                t'<div id="copy-parent" phx-click="activate">'
                t'<p id="copy-source">Copy this content</p>{copy}'
                t'<button type="button">Activate parent</button></div>',
                t'<output id="activations">{self.activations}</output>',
            ]
        )


@pytest.fixture(scope="module")
def regression_url() -> Iterator[str]:
    @module(
        imports=[
            LiveViewModule.for_root(
                LiveViewOptions(secret="r" * 32),
                pages=[
                    RegressionLive,
                    OwnershipLive,
                    DialogStackLive,
                    InitialDialogLive,
                    CopyBoundaryLive,
                ],
            ),
            LiveViewUiModule.for_root(),
        ]
    )
    class Root:
        pass

    async def create() -> NestApplication:
        return await NestApplication.create(Root, adapter=StarletteAdapter())

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    listener.close()
    server = uvicorn.Server(
        uvicorn.Config(
            asgi(create),
            host="127.0.0.1",
            port=port,
            log_level="warning",
            timeout_graceful_shutdown=3,
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and thread.is_alive() and time.monotonic() < deadline:
        time.sleep(0.01)
    try:
        assert server.started
        yield f"http://127.0.0.1:{port}/regressions"
    finally:
        server.should_exit = True
        thread.join(timeout=45)
        assert not thread.is_alive()


@pytest.fixture
def regression_page(page: Page, regression_url: str) -> Iterator[Page]:
    errors: list[str] = []
    page.route("**/favicon.ico", lambda route: route.fulfill(status=204, body=""))
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on(
        "console",
        lambda message: (
            errors.append(message.text) if message.type == "error" else None
        ),
    )
    page.goto(regression_url)
    expect(page.locator("[data-phx-session]")).to_have_class("phx-connected")
    yield page
    assert errors == []


@pytest.fixture
def unmounted_page(page: Page, regression_url: str) -> Iterator[Page]:
    page.clock.install()
    page.add_init_script("""globalThis.ToriLiveReady = new Promise(resolve => {
      window.finishApplicationSetup = resolve;
    });""")
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.route("**/favicon.ico", lambda route: route.fulfill(status=204, body=""))
    page.goto(regression_url)
    page.wait_for_function("Boolean(customElements.get('tori-ui-composer'))")
    yield page
    assert errors == []


@pytest.mark.parametrize("action", ["Cancel", "Confirm"])
def test_closing_a_nested_dialog_keeps_its_parent_open(
    regression_page: Page, action: str
) -> None:
    page = regression_page
    page.get_by_role("button", name="Open parent", exact=True).click()
    page.get_by_role("button", name="Open confirmation", exact=True).click()
    expect(page.locator("#child")).to_be_visible()
    page.locator("#child").get_by_role("button", name=action, exact=True).click()
    expect(page.locator("#child")).not_to_be_visible()
    expect(page.locator("#parent")).to_be_visible()


@pytest.mark.parametrize("target", ["answer", "artifact", "exact"])
def test_copy_uses_the_whole_content_without_its_controls(
    regression_page: Page, target: str
) -> None:
    page = regression_page
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    copy = page.locator(
        f"#{target} > .tori-ui-chat-message__main > .tori-ui-message-actions "
        ".tori-ui-copy-button"
        if target != "artifact"
        else "#artifact .tori-ui-artifact__actions .tori-ui-copy-button"
    )
    copy.click()
    expect(copy).to_have_attribute("data-tori-ui-copied", "")
    text = page.evaluate("navigator.clipboard.readText()").replace("\r\n", "\n")
    if target == "exact":
        assert text == "Original\n\n```py\nfirst()\n```"
    else:
        assert "first()" in text
        assert "Copy" not in text and "PYTHON" not in text and "python" not in text
        if target == "artifact":
            assert (
                "Introduction" in text and "Explanation" in text and "second()" in text
            )
        else:
            assert "Answer" in text and "End." in text


def test_clipboard_fallback_works_inside_a_modal(regression_page: Page) -> None:
    page = regression_page
    page.evaluate("""() => {
      Object.defineProperty(navigator, 'clipboard', {value: undefined});
      window.copiedSelection = null;
      document.addEventListener('copy', () => {
        window.copiedSelection = document.activeElement.value;
      });
    }""")
    page.get_by_role("button", name="Open parent", exact=True).click()
    copy = page.locator("#parent .tori-ui-code-block .tori-ui-copy-button")
    copy.click()
    expect(copy).to_have_attribute("data-tori-ui-copied", "")
    expect(copy).to_be_focused()
    assert page.evaluate("window.copiedSelection") == "nested()"


def test_toast_waits_until_both_hover_and_focus_leave(regression_page: Page) -> None:
    page = regression_page
    page.clock.install()
    notice = page.locator("#notice")
    dismiss = notice.get_by_role("button", name="Dismiss")
    notice.hover()
    dismiss.focus()
    page.mouse.move(0, 0)
    page.clock.fast_forward(600001)
    expect(notice).to_be_visible()
    notice.hover()
    page.get_by_role("button", name="Outside", exact=True).focus()
    page.clock.fast_forward(600001)
    expect(notice).to_be_visible()
    page.mouse.move(0, 0)
    page.clock.fast_forward(600001)
    expect(notice).not_to_be_visible()


def test_rendered_badge_text_meets_the_palette_contrast_contract(
    regression_page: Page,
) -> None:
    ratios = regression_page.locator(".tori-ui-badge").evaluate_all("""badges => {
      const ctx = document.createElement('canvas').getContext('2d');
      const rgb = color => {
        ctx.fillStyle = color;
        ctx.fillRect(0, 0, 1, 1);
        return [...ctx.getImageData(0, 0, 1, 1).data].slice(0, 3).map(c => c/255);
      };
      const luminance = rgb => rgb
        .map(c => c <= .04045 ? c/12.92 : ((c+.055)/1.055)**2.4)
        .reduce((value, channel, index) =>
          value + channel * [.2126, .7152, .0722][index], 0);
      return badges.map(badge => {
        const fg=luminance(rgb(getComputedStyle(badge).color));
        const background = getComputedStyle(badge.closest('.tori-ui-card'));
        const bg=luminance(rgb(background.backgroundColor));
        return (Math.max(fg,bg)+.05)/(Math.min(fg,bg)+.05);
      });
    }""")
    assert len(ratios) == 24
    assert min(ratios) >= 4.5


def test_server_can_replace_a_composer_without_losing_or_duplicating_submission(
    regression_page: Page,
) -> None:
    page = regression_page
    page.locator("#probe-one-input").fill("Old draft")
    page.get_by_role("button", name="Replace composer", exact=True).click()
    expect(page.locator("#probe-one-component")).to_have_count(0)
    field = page.locator("#probe-two-input")
    field.fill("New message")
    field.press("Enter")
    expect(page.locator("#submissions")).to_have_text("1")
    expect(field).to_have_value("")


def test_server_can_change_an_existing_toast_duration(regression_page: Page) -> None:
    page = regression_page
    page.clock.install()
    page.mouse.move(0, 0)
    page.get_by_role("button", name="Shorten notice", exact=True).click()
    notice = page.locator("#notice")
    expect(notice).to_have_attribute("data-tori-ui-duration", "1000")
    notice.evaluate("element => element.updateComplete")
    page.clock.fast_forward(1300)
    expect(notice).not_to_be_visible()


def test_detached_toast_cancels_its_timer_and_reconnects_once(
    regression_page: Page,
) -> None:
    page = regression_page
    page.clock.install()
    page.mouse.move(0, 0)
    page.evaluate("""async () => {
      const notice = document.querySelector('#notice');
      notice.setAttribute('data-tori-ui-duration', '1000');
      await notice.updateComplete;
      window.noticeClicks = 0;
      notice.addEventListener('click', event => {
        if (event.target.closest('.tori-ui-toast__dismiss')) window.noticeClicks++;
      });
      window.savedNotice = notice;
      window.noticeParent = notice.parentElement;
      notice.remove();
    }""")
    page.clock.fast_forward(5000)
    assert page.evaluate("window.noticeClicks") == 0
    page.evaluate("""async () => {
      window.noticeParent.append(window.savedNotice);
      await window.savedNotice.updateComplete;
    }""")
    page.clock.fast_forward(1300)
    assert page.evaluate("window.noticeClicks") == 1


def test_moving_a_toast_preserves_its_countdown(regression_page: Page) -> None:
    page = regression_page
    page.clock.install()
    page.mouse.move(0, 0)
    notice = page.locator("#notice")
    notice.evaluate("""async element => {
      element.setAttribute('data-tori-ui-duration', '1000');
      await element.updateComplete;
    }""")
    page.clock.fast_forward(600)
    notice.evaluate("element => element.parentElement.append(element)")
    page.clock.fast_forward(700)
    expect(notice).not_to_be_visible()


def test_slow_component_modules_finish_loading_before_the_page_is_used(
    page: Page,
    regression_url: str,
) -> None:
    pending: list[Route] = []
    connections: list[str] = []
    page.route("**/components/index.js", lambda route: pending.append(route))
    page.on("websocket", lambda socket: connections.append(socket.url))
    page.goto(regression_url, wait_until="commit")
    expect(page.locator("[data-phx-session]")).to_be_attached()
    page.wait_for_function("globalThis.ToriLiveReady !== undefined")
    assert connections == []
    assert len(pending) == 1
    pending[0].continue_()
    expect(page.locator("[data-phx-session]")).to_have_class("phx-connected")
    page.get_by_role("button", name="Open parent", exact=True).click()
    expect(page.locator("#parent")).to_be_visible()
    assert len(connections) == 1


def test_application_readiness_is_preserved_when_ui_registers_components(
    page: Page,
    regression_url: str,
) -> None:
    connections: list[str] = []
    page.add_init_script("""globalThis.ToriLiveReady = new Promise(resolve => {
      window.finishApplicationSetup = resolve;
    });""")
    page.on("websocket", lambda socket: connections.append(socket.url))
    page.goto(regression_url)
    page.wait_for_function("Boolean(customElements.get('tori-ui-composer'))")
    assert connections == []
    page.evaluate("window.finishApplicationSetup()")
    expect(page.locator("[data-phx-session]")).to_have_class("phx-connected")
    page.locator("#probe-one-input").fill("After initialization")
    page.locator("#probe-one-input").press("Enter")
    expect(page.locator("#submissions")).to_have_text("1")
    assert len(connections) == 1


def test_failed_component_modules_do_not_join_a_partially_initialized_page(
    page: Page,
    regression_url: str,
) -> None:
    connections: list[str] = []
    errors: list[str] = []
    page.on("websocket", lambda socket: connections.append(socket.url))
    page.on(
        "console",
        lambda message: (
            errors.append(message.text) if message.type == "error" else None
        ),
    )
    page.route("**/components/index.js", lambda route: route.abort("failed"))
    page.goto(regression_url)
    rejected = page.evaluate("""() => globalThis.ToriLiveReady.then(
      () => false, () => true,
    )""")
    assert rejected is True
    assert connections == []
    assert any("components could not be loaded" in error for error in errors)


@pytest.mark.parametrize("submit", ["enter", "button"])
def test_composer_blocks_native_submission_until_its_hook_mounts(
    unmounted_page: Page, submit: str
) -> None:
    page = unmounted_page
    posts: list[str | None] = []

    def capture_post(route: Route) -> None:
        if route.request.method == "POST":
            posts.append(route.request.post_data)
            route.fulfill(status=204, body="")
        else:
            route.continue_()

    page.route("**/regressions", capture_post)
    field = page.locator("#probe-one-input")
    field.fill("Draft before mounting")
    if submit == "enter":
        field.press("Enter")
    else:
        page.locator("#probe-one button[type=submit]").click()
    expect(field).to_have_value("Draft before mounting")
    assert posts == []
    assert page.evaluate("globalThis.liveSocket === undefined")

    field.focus()
    page.evaluate("window.finishApplicationSetup()")
    expect(page.locator("[data-phx-session]")).to_have_class("phx-connected")
    expect(field).to_have_value("Draft before mounting")
    field.press("Enter")
    expect(page.locator("#submissions")).to_have_text("1")
    expect(field).to_have_value("")
    assert posts == []


def test_toast_countdown_waits_for_its_hook_and_expires_once(
    unmounted_page: Page,
) -> None:
    page = unmounted_page
    notice = page.locator("#ready-notice")
    notice.evaluate("""element => {
      window.dismissals = 0;
      element.addEventListener('click', event => {
        if (event.target.closest('.tori-ui-toast__dismiss')) window.dismissals++;
      });
    }""")
    page.clock.fast_forward(5000)
    expect(notice).to_be_visible()
    assert page.evaluate("window.dismissals") == 0

    page.evaluate("window.finishApplicationSetup()")
    expect(page.locator("[data-phx-session]")).to_have_class("phx-connected")
    notice.evaluate("element => element.updateComplete")
    page.clock.fast_forward(1300)
    expect(notice).not_to_be_visible()
    page.get_by_role("button", name="Shorten notice", exact=True).click()
    page.clock.fast_forward(3000)
    assert page.evaluate("window.dismissals") == 1


def test_copy_feedback_resets_on_removal_and_works_after_reconnection(
    regression_page: Page,
) -> None:
    page = regression_page
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    page.clock.install()
    copy = page.locator("#answer .tori-ui-copy-button").first
    copy.click()
    expect(copy).to_have_attribute("data-tori-ui-copied", "")
    page.evaluate("""async () => {
      window.savedCopy = document.querySelector('#answer tori-ui-copy');
      window.copyParent = savedCopy.parentElement;
      savedCopy.remove();
      await Promise.resolve();
    }""")
    page.evaluate("window.copyParent.append(window.savedCopy)")
    expect(copy).not_to_have_attribute("data-tori-ui-copied", "")
    expect(copy.locator('[role="status"]')).to_have_text("")
    copy.click()
    expect(copy).to_have_attribute("data-tori-ui-copied", "")
    page.clock.fast_forward(2100)
    expect(copy).not_to_have_attribute("data-tori-ui-copied", "")
    expect(copy.locator('[role="status"]')).to_have_text("")


@pytest.mark.parametrize(
    ("module_path", "source"),
    [
        ("index.js", 'throw new Error("Entry evaluation failed");'),
        ("index.js", "const invalid = ;"),
        ("base.js", 'throw new Error("Dependency evaluation failed");'),
    ],
)
def test_module_execution_failures_reject_initialization(
    page: Page, regression_url: str, module_path: str, source: str
) -> None:
    connections: list[str] = []
    errors: list[str] = []
    page.on("websocket", lambda socket: connections.append(socket.url))
    page.on("pageerror", lambda error: errors.append(str(error)))

    def fail_module(route: Route) -> None:
        original = route.fetch()
        route.fulfill(response=original, body=source + "\n" + original.text())

    page.route(f"**/components/{module_path}", fail_module)
    page.goto(regression_url)
    page.evaluate("""() => {
      globalThis.ToriLiveReady.then(
        () => window.initialization = 'resolved',
        error => window.initialization = error.message,
      );
    }""")
    page.wait_for_function(
        "window.initialization === 'Tori UI components could not be loaded'"
    )
    assert connections == []
    assert errors == []


@pytest.mark.parametrize("nested", [False, True])
def test_moving_an_open_dialog_restores_modality_and_focus(
    regression_page: Page, nested: bool
) -> None:
    page = regression_page
    page.get_by_role("button", name="Open parent", exact=True).click()
    if nested:
        page.get_by_role("button", name="Open confirmation", exact=True).click()
    dialog = page.locator("#child" if nested else "#parent")
    focused = (
        dialog.get_by_role("button", name="Confirm", exact=True)
        if nested
        else dialog.locator(".tori-ui-copy-button")
    )
    focused.focus()
    page.evaluate("""async () => {
      window.closeEvents = 0;
      for (const dialog of document.querySelectorAll('dialog')) {
        dialog.addEventListener('close', () => window.closeEvents++);
      }
      const wrapper = document.querySelector('#parent-component');
      wrapper.parentElement.append(wrapper);
      await Promise.all([...wrapper.querySelectorAll('tori-ui-dialog'), wrapper]
        .map(element => element.updateComplete));
    }""")
    expect(page.locator("#parent:modal")).to_be_visible()
    if nested:
        expect(page.locator("#child:modal")).to_be_visible()
    expect(focused).to_be_focused()
    page.get_by_role("button", name="Outside", exact=True).evaluate(
        "element => element.focus()"
    )
    expect(focused).to_be_focused()
    assert page.evaluate("window.closeEvents") == 0
    dialog.press("Escape")
    expect(dialog).not_to_be_visible()
    if nested:
        expect(page.locator("#parent:modal")).to_be_visible()
    expect(
        page.get_by_role(
            "button", name="Open confirmation" if nested else "Open parent", exact=True
        )
    ).to_be_focused()


def test_popup_and_shell_execute_commands_through_their_own_hooks(
    page: Page, regression_url: str
) -> None:
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.route("**/favicon.ico", lambda route: route.fulfill(status=204, body=""))
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(regression_url.removesuffix("/regressions") + "/ownership")
    expect(page.locator("[data-phx-session]")).to_have_class("phx-connected")
    page.evaluate("delete globalThis.liveSocket")
    trigger = page.get_by_role("button", name="Actions", exact=True)
    trigger.click()
    first = page.get_by_role("menuitem", name="First choice", exact=True)
    last = page.get_by_role("menuitem", name="Last choice", exact=True)
    expect(first).to_be_focused()
    first.press("End")
    expect(last).to_be_focused()
    last.press("Home")
    expect(first).to_be_focused()
    first.press("Escape")
    expect(trigger).to_have_attribute("aria-expanded", "false")
    expect(trigger).to_be_focused()
    page.get_by_role("button", name="Menu", exact=True).click()
    shell = page.locator("#own-shell")
    expect(shell).to_have_class("tori-ui-app-shell tori-ui-app-shell--sidebar-open")
    page.evaluate('window.dispatchEvent(new CustomEvent("phx:navigate"))')
    expect(shell).to_have_class("tori-ui-app-shell")
    assert errors == []


@pytest.mark.parametrize("action", ["escape", "selection", "focusout"])
def test_popup_local_commands_work_without_a_server_connection(
    page: Page, regression_url: str, action: str
) -> None:
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(regression_url.removesuffix("/regressions") + "/ownership")
    expect(page.locator("[data-phx-session]")).to_have_class("phx-connected")
    trigger = page.get_by_role("button", name="Actions", exact=True)
    trigger.click()
    first = page.get_by_role("menuitem", name="First choice", exact=True)
    expect(first).to_be_focused()
    page.evaluate("globalThis.liveSocket.disconnect()")
    page.wait_for_function("!document.querySelector('#own-menu').phoenix.ready")
    if action == "escape":
        first.press("Escape")
    elif action == "selection":
        first.click()
    else:
        page.locator("#own-shell-main").focus()
    expect(trigger).to_have_attribute("aria-expanded", "false")
    assert errors == []


def test_shell_local_commands_work_without_a_server_connection(
    page: Page, regression_url: str
) -> None:
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(regression_url.removesuffix("/regressions") + "/ownership")
    expect(page.locator("[data-phx-session]")).to_have_class("phx-connected")
    page.get_by_role("button", name="Menu", exact=True).click()
    shell = page.locator("#own-shell")
    expect(shell).to_have_class("tori-ui-app-shell tori-ui-app-shell--sidebar-open")
    page.evaluate("globalThis.liveSocket.disconnect()")
    page.wait_for_function("!document.querySelector('#own-shell').phoenix.ready")
    page.evaluate('window.dispatchEvent(new CustomEvent("phx:navigate"))')
    expect(shell).to_have_class("tori-ui-app-shell")


@pytest.mark.parametrize("first", ["a", "b"])
@pytest.mark.parametrize("move", ["container", "lower", "upper", "server"])
@pytest.mark.parametrize("opening", ["phoenix", "native"])
def test_dialog_stack_preserves_open_order_across_moves(
    page: Page, regression_url: str, first: str, move: str, opening: str
) -> None:
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(regression_url.removesuffix("/regressions") + "/dialog-stack")
    expect(page.locator("[data-phx-session]")).to_have_class("phx-connected")
    last = "b" if first == "a" else "a"
    initial_opener = page.get_by_role(
        "button", name=f"Open {first.upper()}", exact=True
    )
    if opening == "phoenix":
        initial_opener.click()
    else:
        initial_opener.focus()
        page.locator(f"#dialog-{first}").evaluate("dialog => dialog.showModal()")
    opener = page.get_by_role(
        "button", name=f"Open {last.upper()} from {first.upper()}", exact=True
    )
    if opening == "phoenix":
        opener.click()
    else:
        opener.focus()
        page.locator(f"#dialog-{last}").evaluate("dialog => dialog.showModal()")
    focused = page.locator(f"#field-{last}")
    focused.focus()
    target = (
        "#dialog-stack"
        if move == "container"
        else f"#dialog-{first if move == 'lower' else last}-component"
    )
    page.evaluate("""() => {
      window.stackCloseEvents = 0;
      document.addEventListener('close', () => window.stackCloseEvents++, true);
    }""")
    for attempt in range(2):
        if move == "server":
            page.locator(f"#dialog-{last}").get_by_role(
                "button", name="Reorder dialogs", exact=True
            ).evaluate("button => button.click()")
            expect(page.locator("#dialog-order")).to_have_text(
                "reversed" if attempt == 0 else "original"
            )
        else:
            page.locator(target).evaluate("""async element => {
          const parent = element.parentElement;
          parent.append(document.createElement('span'));
          parent.append(element);
          await Promise.all([...document.querySelectorAll('tori-ui-dialog')]
            .map(dialog => dialog.updateComplete));
        }""")
        expect(page.locator("#dialog-a:modal")).to_be_visible()
        expect(page.locator("#dialog-b:modal")).to_be_visible()
        expect(focused).to_be_focused()
        page.locator(f"#field-{first}").evaluate("element => element.focus()")
        expect(focused).to_be_focused()
        assert page.evaluate("window.stackCloseEvents") == 0
    page.locator(f"#dialog-{last}").press("Escape")
    expect(page.locator(f"#dialog-{last}")).not_to_be_visible()
    expect(page.locator(f"#dialog-{first}:modal")).to_be_visible()
    expect(opener).to_be_focused()
    page.locator(f"#dialog-{first}").press("Escape")
    expect(page.locator(f"#dialog-{first}")).not_to_be_visible()
    expect(initial_opener).to_be_focused()
    assert errors == []


@pytest.mark.parametrize("close", ["native", "phoenix"])
def test_moved_dialog_respects_application_focus_after_closing(
    regression_page: Page, close: str
) -> None:
    page = regression_page
    page.get_by_role("button", name="Open parent", exact=True).click()
    page.locator("#parent-component").evaluate("""async element => {
      element.parentElement.append(element);
      await element.updateComplete;
    }""")
    command = close_overlay("parent").focus(to="#focus-after-close").encode()
    page.evaluate(
        """async ({close, command}) => {
          const dialog = document.querySelector('#parent');
          const chosen = [...document.querySelectorAll('button')]
            .find(button => button.textContent === 'Outside');
          chosen.id = 'focus-after-close';
          const closed = new Promise(resolve => {
            dialog.addEventListener('close', resolve, {once:true});
          });
          if (close === 'native') {
            dialog.close();
            chosen.focus();
          } else {
            globalThis.liveSocket.execJS(dialog, command);
          }
          await closed;
        }""",
        {"close": close, "command": command},
    )
    expect(page.locator("#focus-after-close")).to_be_focused()


@pytest.mark.parametrize("kind", ["modal", "drawer", "confirm"])
@pytest.mark.parametrize("hold_startup", [False, True])
def test_initial_open_dialog_survives_the_first_phoenix_patch(
    page: Page, regression_url: str, kind: str, hold_startup: bool
) -> None:
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    if hold_startup:
        page.add_init_script("""globalThis.ToriLiveReady = new Promise(resolve => {
          window.finishSetup = resolve;
        });""")
    page.goto(
        regression_url.removesuffix("/regressions") + f"/initial-dialog?kind={kind}"
    )
    if hold_startup:
        page.wait_for_function("Boolean(customElements.get('tori-ui-dialog'))")
        page.locator("#initial-component").evaluate("element => element.updateComplete")
        expect(page.locator("#initial:modal")).to_have_count(0)
        page.get_by_role("button", name="Open dialog", exact=True).focus()
        expect(
            page.get_by_role("button", name="Open dialog", exact=True)
        ).to_be_focused()
        page.evaluate("finishSetup()")
    expect(page.locator("[data-phx-session]")).to_have_class("phx-connected")
    expect(page.locator("#initial:modal")).to_be_visible()
    expect(page.locator("#initial")).to_have_attribute("open", "")
    for revision in range(1, 3):
        page.get_by_role("button", name="Refresh dialog", exact=True).click()
        expect(page.locator("#revision")).to_have_text(str(revision))
        expect(page.locator("#initial:modal")).to_be_visible()
    page.locator("#initial").press("Escape")
    expect(page.locator("#dismissals")).to_have_text("1")
    expect(page.locator("#initial:modal")).to_have_count(0)
    page.get_by_role("button", name="Open dialog", exact=True).click()
    expect(page.locator("#initial:modal")).to_be_visible()
    assert errors == []


@pytest.mark.parametrize("submit", ["enter", "button"])
def test_composer_keeps_its_draft_when_socket_closes_before_hook_notification(
    regression_page: Page, submit: str
) -> None:
    page = regression_page
    field = page.locator("#probe-one-input")
    field.fill("Draft during disconnect")
    page.evaluate(
        """submit => {
          globalThis.liveSocket.disconnect();
          if (submit === 'enter') {
            document.querySelector('#probe-one-input').dispatchEvent(
              new KeyboardEvent('keydown', {
                key:'Enter', bubbles:true, cancelable:true,
              }),
            );
          } else {
            document.querySelector('#probe-one button[type=submit]').click();
          }
        }""",
        submit,
    )
    page.wait_for_function(
        "!document.querySelector('#probe-one-component').phoenix.connected"
    )
    expect(field).to_have_value("Draft during disconnect")
    expect(page.locator("#submissions")).to_have_text("0")
    page.evaluate("globalThis.liveSocket.connect()")
    expect(page.locator("[data-phx-session]")).to_have_class("phx-connected")
    field.press("Enter")
    expect(page.locator("#submissions")).to_have_text("1")
    expect(field).to_have_value("")


def test_toast_expiry_waits_for_connectivity_before_hook_notification(
    unmounted_page: Page,
) -> None:
    page = unmounted_page
    page.mouse.move(0, 0)
    page.evaluate("window.finishApplicationSetup()")
    expect(page.locator("[data-phx-session]")).to_have_class("phx-connected")
    notice = page.locator("#ready-notice")
    notice.evaluate("""async element => {
      await element.updateComplete;
      window.dismissals = 0;
      element.addEventListener('click', event => {
        if (event.target.closest('.tori-ui-toast__dismiss')) window.dismissals++;
      });
    }""")
    page.clock.fast_forward(900)
    page.evaluate("globalThis.liveSocket.disconnect()")
    page.clock.fast_forward(150)
    expect(notice).to_be_visible()
    assert page.evaluate("window.dismissals") == 0
    page.clock.fast_forward(5000)
    page.evaluate("globalThis.liveSocket.connect()")
    expect(page.locator("[data-phx-session]")).to_have_class("phx-connected")
    page.clock.fast_forward(1300)
    expect(notice).not_to_be_visible()
    assert page.evaluate("window.dismissals") == 1


@pytest.mark.parametrize("inner_opened", [False, True])
@pytest.mark.parametrize("dismiss", ["escape", "backdrop"])
def test_confirmation_dismisses_itself_instead_of_its_nested_modal(
    page: Page, regression_url: str, inner_opened: bool, dismiss: str
) -> None:
    page.goto(
        regression_url.removesuffix("/regressions") + "/initial-dialog?kind=nested"
    )
    expect(page.locator("[data-phx-session]")).to_have_class("phx-connected")
    expect(page.locator("#initial:modal")).to_be_visible()
    if inner_opened:
        page.get_by_role("button", name="Open inner", exact=True).click()
        expect(page.locator("#inner:modal")).to_be_visible()
        page.locator("#inner").press("Escape")
        expect(page.locator("#inner")).not_to_be_visible()
        expect(page.locator("#dismissals")).to_have_text("0")
    if dismiss == "escape":
        page.locator("#initial").press("Escape")
    else:
        page.mouse.click(1, 1)
    expect(page.locator("#dismissals")).to_have_text("1")
    expect(page.locator("#initial:modal")).to_have_count(0)


def test_copy_has_its_own_phoenix_click_boundary_and_keeps_click_away(
    page: Page, regression_url: str
) -> None:
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    page.goto(regression_url.removesuffix("/regressions") + "/copy-boundary")
    expect(page.locator("[data-phx-session]")).to_have_class("phx-connected")
    menu = page.get_by_role("button", name="Copy menu", exact=True)
    menu.click()
    expect(menu).to_have_attribute("aria-expanded", "true")
    copy = page.get_by_role("button", name="Copy", exact=True)
    copy.click()
    expect(copy).to_have_attribute("data-tori-ui-copied", "")
    expect(menu).to_have_attribute("aria-expanded", "false")
    assert page.evaluate("navigator.clipboard.readText()") == "Copy this content"
    page.get_by_role("button", name="Activate parent", exact=True).click()
    expect(page.locator("#activations")).to_have_text("1")


@pytest.mark.parametrize("popup", ["menu", "popover"])
@pytest.mark.parametrize("offline", [False, True])
def test_escape_closes_only_the_popup_before_its_parent_dialog(
    regression_page: Page, popup: str, offline: bool
) -> None:
    page = regression_page
    opener = page.get_by_role("button", name="Open parent", exact=True)
    opener.click()
    trigger = page.get_by_role(
        "button",
        name="Nested actions" if popup == "menu" else "Nested popover",
        exact=True,
    )
    trigger.click()
    expect(trigger).to_have_attribute("aria-expanded", "true")
    target = (
        page.get_by_role("menuitem", name="Nested choice", exact=True)
        if popup == "menu"
        else page.locator("#dialog-popover-panel")
    )
    expect(target).to_be_focused()
    if offline:
        page.evaluate("globalThis.liveSocket.disconnect()")
        page.wait_for_function(
            "!document.querySelector('#parent-component').phoenix.ready"
        )
    page.evaluate("""() => {
      window.dialogClosures = 0;
      document.querySelector('#parent').addEventListener('close', () => {
        window.dialogClosures++;
      });
    }""")
    target.press("Escape")
    expect(trigger).to_have_attribute("aria-expanded", "false")
    expect(trigger).to_be_focused()
    expect(page.locator("#parent:modal")).to_be_visible()
    assert page.evaluate("window.dialogClosures") == 0
    trigger.press("Escape")
    expect(page.locator("#parent")).not_to_be_visible()
    expect(opener).to_be_focused()
    assert page.evaluate("window.dialogClosures") == 1
