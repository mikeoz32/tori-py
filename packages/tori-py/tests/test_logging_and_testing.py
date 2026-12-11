import asyncio
import logging
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, cast

import pytest
from tori_py import (
    ApplicationStateError,
    ClassProvider,
    FactoryProvider,
    Inject,
    ModuleSpec,
    NestApplication,
    Scope,
    ScopedResolver,
    ValueProvider,
    WorkScopeFactory,
    controller,
    get,
    injectable,
    module,
)
from tori_py.asgi import AsgiAdapter
from tori_py.core.errors import BootstrapError
from tori_py.core.modules import DeferredModule
from tori_py.core.protocols import Logger
from tori_py.http._observability import log_http_emergency
from tori_py.logging import (
    LoggingModule,
    PythonLogger,
    get_logger,
    use_application_logger,
    use_log_context,
)
from tori_py.starlette import StarletteAdapter
from tori_py.testing import TestingModule, http_client


def _log_fields(record: logging.LogRecord) -> dict[str, object]:
    return cast(dict[str, object], record.__dict__["tori_py"])


def test_logger_preserves_reserved_framework_fields(
    caplog: pytest.LogCaptureFixture,
) -> None:
    logger = PythonLogger(logging.getLogger("test-n3"), {"application": "app"})
    with use_log_context(request_id="request-1", module="framework-module"):
        with caplog.at_level(logging.INFO, logger="test-n3"):
            logger.bind(
                application="user",
                request_id="user",
                module="user-module",
                custom="value",
            ).info(
                "message",
                application="user",
                request_id="user",
                module="user-module",
            )
    fields = cast(dict[str, object], caplog.records[-1].__dict__["tori_py"])
    assert fields["application"] == "app"
    assert fields["request_id"] == "request-1"
    assert fields["module"] == "framework-module"
    assert fields["custom"] == "value"


def test_lazy_logger_routes_to_the_active_application_and_keeps_exception(
    caplog: pytest.LogCaptureFixture,
) -> None:
    logger = get_logger("tori_py.example")
    first = PythonLogger(logging.getLogger("app-one"), {"application": "one"})
    second = PythonLogger(logging.getLogger("app-two"), {"application": "two"})

    with caplog.at_level(logging.INFO):
        with use_application_logger(first):
            logger.info("first application")
        with use_application_logger(second):
            try:
                raise RuntimeError("example failure")
            except RuntimeError:
                logger.exception("second application")

    first_record, second_record = caplog.records
    assert first_record.name == "app-one"
    assert _log_fields(first_record)["application"] == "one"
    assert _log_fields(first_record)["logger"] == "tori_py.example"
    assert second_record.name == "app-two"
    assert _log_fields(second_record)["application"] == "two"
    assert second_record.exc_info is not None


def test_lazy_logger_falls_back_to_stdlib_outside_an_application(
    caplog: pytest.LogCaptureFixture,
) -> None:
    logger = get_logger("tori_py.outside")

    with caplog.at_level(logging.INFO, logger="tori_py.outside"):
        logger.info("outside application", custom="value")

    assert caplog.records[-1].name == "tori_py.outside"
    assert _log_fields(caplog.records[-1])["custom"] == "value"


def test_lazy_logger_keeps_reserved_fields_out_of_call_metadata(
    caplog: pytest.LogCaptureFixture,
) -> None:
    facade = get_logger("tori_py.reserved_test")
    active_logger = PythonLogger(
        logging.getLogger("test-reserved-fields"),
        {"application": "app"},
    )

    with caplog.at_level(logging.INFO, logger="test-reserved-fields"):
        with use_application_logger(active_logger):
            with use_log_context(request_id="request-1"):
                facade.info(
                    "reserved fields",
                    extra={"request_id": "caller-value", "custom": "accepted"},
                )

    fields = _log_fields(caplog.records[-1])
    assert fields["request_id"] == "request-1"
    assert fields["custom"] == "accepted"


@pytest.mark.asyncio
async def test_emergency_log_uses_app_logger_without_ambient_context(
    caplog: pytest.LogCaptureFixture,
) -> None:
    @module(imports=[LoggingModule.for_root(application="emergency-app")])
    class Root:
        pass

    application = await TestingModule.create(Root).compile()
    try:
        logger = await application.resolve(Logger)
        assert isinstance(logger, PythonLogger)
        with caplog.at_level(logging.ERROR):
            with use_application_logger(logger):
                with use_log_context(
                    request_id="private-request-id",
                    scope="request",
                ):
                    log_http_emergency(
                        get_logger("tori_py.emergency_test").bind(
                            private_context="must-not-appear"
                        ),
                        "tori_py.http.emergency_test",
                    )

        record = next(
            record
            for record in caplog.records
            if record.msg == "tori_py.http.emergency_test"
        )
        extra = {
            key
            for key in record.__dict__
            if key not in logging.makeLogRecord({}).__dict__
            and key not in {"asctime", "message"}
        }
        assert extra == {"event_id"}
        assert record.exc_info is None
    finally:
        await application.close()


@pytest.mark.asyncio
async def test_application_without_logging_module_gets_a_safe_default_logger(
    caplog: pytest.LogCaptureFixture,
) -> None:
    startup_logger = get_logger("tori_py.startup_test")

    @module()
    class Root:
        async def on_module_init(self) -> None:
            startup_logger.info("startup log")

    application = await NestApplication.create(Root)
    try:
        with caplog.at_level(logging.INFO):
            await application.start()

        record = next(
            record for record in caplog.records if record.msg == "startup log"
        )
        assert record.name == "tori_py.startup_test"
        assert str(_log_fields(record)["application"]).endswith(".Root")
    finally:
        await application.shutdown()


@pytest.mark.asyncio
async def test_configured_logger_provider_errors_are_not_treated_as_missing() -> None:
    def broken_logger() -> Logger:
        raise RuntimeError("configured logger failed")

    @module(providers=[FactoryProvider(Logger, broken_logger)])
    class Root:
        pass

    application = await NestApplication.create(Root)
    with pytest.raises(RuntimeError, match="configured logger failed"):
        await application.start()


@pytest.mark.asyncio
async def test_logger_construction_logs_use_the_per_application_fallback(
    caplog: pytest.LogCaptureFixture,
) -> None:
    startup_logger = get_logger("tori_py.logger_construction_test")
    events: list[str] = []

    def create_logger() -> Logger:
        events.append("logger")
        startup_logger.info("logger construction log")
        return PythonLogger(
            logging.getLogger("configured-logger-construction-test"),
            {"application": "configured-app"},
        )

    @module(providers=[FactoryProvider(Logger, create_logger)])
    class Root:
        def validate_graph(self, graph: object) -> None:
            del graph
            events.append("validated")

    application = await NestApplication.create(Root)
    with caplog.at_level(logging.INFO):
        await application.start()
    try:
        record = next(
            record
            for record in caplog.records
            if record.msg == "logger construction log"
        )
        assert record.name == "tori_py.logger_construction_test"
        assert str(_log_fields(record)["application"]).endswith(".Root")
        assert events == ["validated", "logger"]
    finally:
        await application.shutdown()


@pytest.mark.asyncio
async def test_root_visible_logger_provider_must_be_singleton() -> None:
    created = False

    def create_logger() -> Logger:
        nonlocal created
        created = True
        return PythonLogger()

    @module(
        providers=[
            FactoryProvider(Logger, create_logger, scope=Scope.TRANSIENT),
        ]
    )
    class Root:
        pass

    application = await NestApplication.create(Root)
    with pytest.raises(BootstrapError, match="Logger provider must use singleton"):
        await application.start()
    assert created is False


@pytest.mark.asyncio
async def test_logging_module_level_is_local_and_does_not_change_named_logger(
    caplog: pytest.LogCaptureFixture,
) -> None:
    logger_name = "test-logging-level-is-local"
    std_logger = logging.getLogger(logger_name)
    previous_level = std_logger.level
    std_logger.setLevel(logging.DEBUG)
    logging_module = LoggingModule.for_root(
        application="level-test",
        logger_name=logger_name,
        level=logging.INFO,
    )

    @module(imports=[logging_module])
    class Root:
        pass

    application = await TestingModule.create(Root).compile()
    try:
        service = await application.resolve(Logger)
        assert isinstance(service, PythonLogger)
        with caplog.at_level(logging.DEBUG):
            service.debug("below application minimum")
            service.info("at application minimum")
        assert [record.msg for record in caplog.records] == ["at application minimum"]
        assert std_logger.level == logging.DEBUG
        assert caplog.records[-1].pathname == __file__
        assert caplog.records[-1].funcName == (
            "test_logging_module_level_is_local_and_does_not_change_named_logger"
        )
    finally:
        await application.close()
        std_logger.setLevel(previous_level)


@pytest.mark.asyncio
async def test_work_scope_rebinds_application_logger_without_request_context(
    caplog: pytest.LogCaptureFixture,
) -> None:
    work_logger = get_logger("tori_py.work_scope_test")

    class Worker:
        def __init__(self, scopes: WorkScopeFactory) -> None:
            self.scopes = scopes

        async def run(self) -> None:
            async def operation(resolver: ScopedResolver) -> None:
                del resolver
                work_logger.info("work scope log")

            await self.scopes.run(operation)

    @module(
        imports=[LoggingModule.for_root(application="work-app")],
        providers=[ClassProvider(Worker)],
    )
    class Root:
        pass

    application = await TestingModule.create(Root).compile()
    try:
        worker = await application.resolve(Worker)
        assert isinstance(worker, Worker)
        with caplog.at_level(logging.INFO):
            with use_log_context(request_id="caller-request"):
                await worker.run()

        record = next(
            record for record in caplog.records if record.msg == "work scope log"
        )
        fields = _log_fields(record)
        assert fields["application"] == "work-app"
        assert fields["logger"] == "tori_py.work_scope_test"
        assert "request_id" not in fields
    finally:
        await application.close()


@pytest.mark.asyncio
async def test_http_logs_use_the_exact_logger_of_each_application(
    caplog: pytest.LogCaptureFixture,
) -> None:
    request_logger = get_logger("tori_py.logging_test")

    @controller()
    class LoggingController:
        @get("/log")
        async def log(self, logger: Annotated[Logger, Inject(Logger)]) -> str:
            request_logger.info("request log")
            logger.info("injected application log")
            return "ok"

    first_logger_module = LoggingModule.for_root(
        application="first-app",
        logger_name="test-shared-app-logger",
    )
    second_logger_module = LoggingModule.for_root(
        application="second-app",
        logger_name="test-shared-app-logger",
    )

    @module(imports=[first_logger_module], controllers=[LoggingController])
    class FirstRoot:
        pass

    @module(imports=[second_logger_module], controllers=[LoggingController])
    class SecondRoot:
        pass

    first = await TestingModule.create(FirstRoot).compile(adapter=StarletteAdapter())
    second = await TestingModule.create(SecondRoot).compile(adapter=StarletteAdapter())
    try:
        with caplog.at_level(logging.INFO):
            async with first.http_client() as first_client:
                async with second.http_client() as second_client:
                    first_response, second_response = await asyncio.gather(
                        first_client.get("/log"),
                        second_client.get("/log"),
                    )

        assert first_response.status_code == 200
        assert second_response.status_code == 200
        records = [
            record
            for record in caplog.records
            if record.msg in {"request log", "injected application log"}
        ]
        assert len(records) == 4
        assert {
            (record.msg, _log_fields(record)["application"]) for record in records
        } == {
            ("request log", "first-app"),
            ("request log", "second-app"),
            ("injected application log", "first-app"),
            ("injected application log", "second-app"),
        }
        assert all(record.name == "test-shared-app-logger" for record in records)
        assert all(
            _log_fields(record)["logger"] == "tori_py.logging_test"
            for record in records
            if record.msg == "request log"
        )
        assert all("request_id" in _log_fields(record) for record in records)
    finally:
        await first.close()
        await second.close()


@pytest.mark.asyncio
async def test_native_asgi_boundary_uses_the_application_logger(
    caplog: pytest.LogCaptureFixture,
    call_http,
) -> None:
    request_logger = get_logger("tori_py.native_asgi_test")

    @controller()
    class LoggingController:
        @get("/log")
        async def log(self) -> str:
            request_logger.info("native request log")
            return "ok"

    @module(
        imports=[
            LoggingModule.for_root(
                application="native-app",
                logger_name="test-native-app-logger",
            )
        ],
        controllers=[LoggingController],
    )
    class Root:
        pass

    application = await TestingModule.create(Root).compile(adapter=AsgiAdapter())
    try:
        with caplog.at_level(logging.INFO):
            response = await call_http(
                application.get_adapter(AsgiAdapter).app,
                path="/log",
            )

        assert response[0]["status"] == 200
        record = next(
            record for record in caplog.records if record.msg == "native request log"
        )
        assert record.name == "test-native-app-logger"
        fields = _log_fields(record)
        assert fields["application"] == "native-app"
        assert "request_id" in fields
    finally:
        await application.close()


@pytest.mark.asyncio
async def test_logging_module_is_global_and_resolves_through_visibility() -> None:
    logging_module = LoggingModule.for_root(application="test")

    @module(imports=[logging_module])
    class Root:
        pass

    application = await TestingModule.create(Root).compile()
    logger = await application.resolve(Logger)
    assert isinstance(logger, PythonLogger)
    await application.close()


@pytest.mark.asyncio
async def test_testing_module_overrides_public_provider_and_seals() -> None:
    @module(
        providers=[
            ValueProvider("public", "original"),
            ValueProvider("private", "secret"),
        ],
        exports=["public"],
    )
    class Root:
        pass

    builder = TestingModule.create(Root)
    builder.override_provider("public", module=Root).use_value("replacement")
    application = await builder.compile()
    assert await application.resolve("public") == "replacement"
    with pytest.raises(BootstrapError, match="sealed"):
        builder.override_provider("public", module=Root)
    await application.close()

    private_builder = TestingModule.create(Root)
    private_builder.override_provider("private", module=Root).use_value("no")
    with pytest.raises(BootstrapError, match="private"):
        await private_builder.compile()


@pytest.mark.asyncio
async def test_module_override_happens_before_deferred_materialization() -> None:
    materialized: list[str] = []

    @module(providers=[ValueProvider("value", "replacement")], exports=["value"])
    class Replacement:
        pass

    class Dynamic:
        pass

    def materialize():
        materialized.append("original")
        return ValueModuleSpec

    ValueModuleSpec = ModuleSpec(
        providers=[ValueProvider("value", "original")], exports=["value"]
    )
    descriptor = DeferredModule(Dynamic, "default", materialize)

    @module(imports=[descriptor])
    class Root:
        pass

    builder = TestingModule.create(Root)
    builder.replace_module(descriptor, Replacement)
    application = await builder.compile()
    assert materialized == []
    assert await application.resolve("value") == "replacement"
    await application.close()


@pytest.mark.asyncio
async def test_testing_application_resolves_dynamic_module_identity() -> None:
    class Dynamic:
        pass

    descriptor = DeferredModule(
        Dynamic,
        "configured",
        lambda: ModuleSpec(
            providers=[ValueProvider("value", "configured")],
            exports=["value"],
        ),
    )

    @module(imports=[descriptor])
    class Root:
        pass

    application = await TestingModule.create(Root).compile()
    value = await application.resolve("value", module=(Dynamic, "configured"))
    assert value == "configured"
    await application.close()


@pytest.mark.asyncio
async def test_http_client_requires_a_starlette_adapter() -> None:
    @module()
    class Root:
        pass

    application = await TestingModule.create(Root).compile()
    try:
        with pytest.raises(ApplicationStateError, match="does not use"):
            async with application.http_client():
                raise AssertionError("unreachable")
    finally:
        await application.close()


@pytest.mark.asyncio
async def test_http_client_reports_missing_optional_dependency(monkeypatch) -> None:
    @module()
    class Root:
        pass

    application = await TestingModule.create(Root).compile(adapter=StarletteAdapter())
    monkeypatch.setitem(sys.modules, "httpx", None)
    try:
        with pytest.raises(BootstrapError, match=r"tori-py-framework\[testing\]"):
            async with application.http_client():
                raise AssertionError("unreachable")
    finally:
        await application.close()


@pytest.mark.asyncio
async def test_http_client_rejects_unstarted_and_stopped_applications() -> None:
    @module()
    class Root:
        pass

    application = await NestApplication.create(Root, adapter=StarletteAdapter())
    with pytest.raises(ApplicationStateError, match="started application"):
        async with http_client(application):
            raise AssertionError("unreachable")

    await application.start()
    await application.shutdown()
    with pytest.raises(ApplicationStateError, match="started application"):
        async with http_client(application):
            raise AssertionError("unreachable")


@pytest.mark.asyncio
async def test_exported_injectable_shorthand_can_be_overridden() -> None:
    @injectable()
    class Service:
        pass

    replacement = object()

    @module(providers=[Service], exports=[Service])
    class Root:
        pass

    builder = TestingModule.create(Root)
    builder.override_provider(Service, module=Root).use_value(replacement)
    application = await builder.compile()

    assert await application.resolve(Service, module=Root) is replacement
    await application.close()


@pytest.mark.asyncio
async def test_unknown_override_target_is_rejected() -> None:
    @module(providers=[ValueProvider("value", "original")], exports=["value"])
    class Root:
        pass

    @module()
    class Missing:
        pass

    builder = TestingModule.create(Root)
    builder.override_provider("value", module=Missing).use_value("replacement")
    adapter = StarletteAdapter()
    with pytest.raises(BootstrapError, match="not present"):
        await builder.compile(adapter=adapter)
    application = await TestingModule.create(Root).compile(adapter=adapter)
    await application.close()


@pytest.mark.asyncio
async def test_testing_application_uses_production_resource_shutdown() -> None:
    events: list[str] = []

    @asynccontextmanager
    async def resource() -> AsyncIterator[str]:
        events.append("enter")
        yield "value"
        events.append("exit")

    from tori_py import FactoryProvider

    @module(providers=[FactoryProvider("resource", resource)])
    class Root:
        pass

    application = await TestingModule.create(Root).compile()
    assert await application.resolve("resource") == "value"
    await application.close()
    assert events == ["enter", "exit"]
