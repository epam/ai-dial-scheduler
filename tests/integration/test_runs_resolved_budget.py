"""Integration tests for DIAL budget resolution and the persisted resolved_budget (feature 046).

Runs ``execute_run`` against a real PostgreSQL database, with DIAL (OBO credentials, bucket, user
preferences) and the REST target replaced by an ``httpx.MockTransport`` on the run's HTTP client,
then reads the run back through ``GET /v1/schedules/{id}/runs/{run_id}``.

Requires TEST_DB_URL to be set; all tests are skipped otherwise.
"""

from collections.abc import AsyncGenerator, Callable
from typing import Any
import uuid

from fastapi import FastAPI
import httpx
import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
import structlog.testing

from src.api.dependencies.auth import get_user_id
from src.api.dependencies.db import get_db_session
from src.api.v1.endpoints.runs import router as runs_router
from src.lib.constants import DEFAULT_USER_PREFERENCES_PATH
from src.lib.db.engine import Database
from src.lib.exceptions.errors import ScheduleRunError
from src.lib.models.schedule import Schedule
from src.lib.models.schedule_run import ScheduleRun
from src.lib.repositories.schedule_run_repository import ScheduleRunRepository
from src.lib.schemas.run import RunContext
from src.worker.jobs import execute_run


pytestmark = pytest.mark.asyncio(loop_scope="module")


OWNER = "mock_user_id"
DIAL_URL = "https://dial.test"
TARGET_URL = "https://target.test/api"
PREFS_PATH = "/v1/files/bkt-1/.client_data/.user-config.json"
BASE_KWARGS: dict[str, Any] = {
    "target_type": "rest",
    "method": "POST",
    "url": TARGET_URL,
    "payload": {},
    "extra_headers": {},
}


class FakeDial:
    """Routes DIAL and target requests; records what each route received."""

    def __init__(self) -> None:
        self.prefs_response: httpx.Response = httpx.Response(404)
        self.target_status = 200
        self.calls: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        path = request.url.path
        if path == "/v1/ops/external-service/obo-credentials":
            return httpx.Response(200, json={"header_name": "Api-Key", "header_value": "obo-token"})
        if path == "/v1/bucket":
            return httpx.Response(200, json={"bucket": "bkt-1"})
        if path == PREFS_PATH:
            return self.prefs_response
        if str(request.url) == TARGET_URL:
            return httpx.Response(self.target_status, json={"ok": self.target_status < 400})
        return httpx.Response(599, text=f"unexpected request {request.url}")

    def requests_to(self, predicate: Callable[[httpx.Request], bool]) -> list[httpx.Request]:
        return [request for request in self.calls if predicate(request)]

    def target_requests(self) -> list[httpx.Request]:
        return self.requests_to(lambda request: str(request.url) == TARGET_URL)

    def budget_lookups(self) -> list[httpx.Request]:
        return self.requests_to(lambda request: request.url.path in ("/v1/bucket", PREFS_PATH))


@pytest.fixture
def fake_dial() -> FakeDial:
    return FakeDial()


@pytest_asyncio.fixture(loop_scope="module")
async def http_client(fake_dial: FakeDial) -> AsyncGenerator[httpx.AsyncClient, None]:
    async with httpx.AsyncClient(transport=httpx.MockTransport(fake_dial.handler)) as client:
        yield client


@pytest.fixture(autouse=True)
def settings(mocker) -> None:
    stub = mocker.MagicMock(
        scheduler_app_id="dial_scheduler",
        dial_url=DIAL_URL,
        dial_api_key=mocker.MagicMock(get_secret_value=lambda: "svc-key"),
        user_preferences_path=DEFAULT_USER_PREFERENCES_PATH,
        allowed_target_hosts=[],
    )
    mocker.patch("src.worker.jobs.get_settings", return_value=stub)
    mocker.patch("src.worker.budget.get_settings", return_value=stub)


@pytest.fixture(autouse=True)
def database(engine: AsyncEngine):
    db = Database()
    db._engine = engine
    db._sessionmaker = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    yield
    db._engine = None
    db._sessionmaker = None


@pytest.fixture
def test_app(engine: AsyncEngine) -> FastAPI:
    app = FastAPI(redirect_slashes=False)
    app.include_router(runs_router, prefix="/v1")

    async def override_db() -> Any:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session

    async def override_user_id() -> str:
        return OWNER

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_user_id] = override_user_id
    return app


@pytest_asyncio.fixture(loop_scope="module")
async def api(test_app: FastAPI) -> AsyncGenerator[httpx.AsyncClient, None]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=test_app), base_url="http://test") as client:
        yield client


@pytest_asyncio.fixture(autouse=True, loop_scope="module")
async def cleanup(engine: AsyncEngine) -> AsyncGenerator[None, None]:
    yield
    async with AsyncSession(engine, expire_on_commit=False) as session:
        await session.execute(sa.delete(ScheduleRun))
        await session.execute(sa.delete(Schedule))
        await session.commit()


async def _run(engine: AsyncEngine, http_client: httpx.AsyncClient, kwargs: dict[str, Any]) -> tuple[str, str]:
    """Insert a schedule with ``kwargs`` and execute one run of it; returns (schedule_id, run_id)."""
    schedule_id = f"budget-{uuid.uuid4()}"
    async with AsyncSession(engine, expire_on_commit=False) as session:
        session.add(
            Schedule(
                id=schedule_id,
                display_name="Budget target",
                created_by=OWNER,
                service_id="dial-native",
                trigger={"cron": {"fields": {"hour": 2, "minute": 0}}},
                kwargs=dict(kwargs),
            )
        )
        await session.commit()
        run = await ScheduleRunRepository(session).create_in_progress(schedule_id, dict(kwargs))
        run_id = str(run.id)

    with structlog.testing.capture_logs():
        try:
            await execute_run(RunContext(run_id=run_id, schedule_id=schedule_id, http_client=http_client), kwargs)
        except ScheduleRunError:
            pass
    return schedule_id, run_id


async def _get_run(api: httpx.AsyncClient, schedule_id: str, run_id: str) -> dict[str, Any]:
    response = await api.get(f"/v1/schedules/{schedule_id}/runs/{run_id}")
    assert response.status_code == 200
    return response.json()


class TestExplicitBudget:
    async def test_header_sent_and_budget_exposed(self, engine, http_client, fake_dial, api) -> None:
        schedule_id, run_id = await _run(engine, http_client, {**BASE_KWARGS, "dial": {"budget": "team-a"}})

        [target] = fake_dial.target_requests()
        assert target.headers["X-DIAL-BUDGET"] == "team-a"
        assert fake_dial.budget_lookups() == []
        body = await _get_run(api, schedule_id, run_id)
        assert body["status"] == "success"
        assert body["resolved_budget"] == "team-a"

    async def test_failed_target_still_records_budget(self, engine, http_client, fake_dial, api) -> None:
        fake_dial.target_status = 500

        schedule_id, run_id = await _run(engine, http_client, {**BASE_KWARGS, "dial": {"budget": "team-a"}})

        body = await _get_run(api, schedule_id, run_id)
        assert body["status"] == "error"
        assert body["resolved_budget"] == "team-a"


class TestUserPreferenceBudget:
    async def test_preference_budget_is_used(self, engine, http_client, fake_dial, api) -> None:
        fake_dial.prefs_response = httpx.Response(200, json={"scheduler": {"budget": "team-b"}})

        schedule_id, run_id = await _run(engine, http_client, {**BASE_KWARGS, "dial": {}})

        [target] = fake_dial.target_requests()
        assert target.headers["X-DIAL-BUDGET"] == "team-b"
        assert (await _get_run(api, schedule_id, run_id))["resolved_budget"] == "team-b"
        helper_calls = fake_dial.requests_to(lambda request: str(request.url) != TARGET_URL)
        assert {request.url.path for request in helper_calls} == {
            "/v1/ops/external-service/obo-credentials",
            "/v1/bucket",
            PREFS_PATH,
        }
        assert all("X-DIAL-BUDGET" not in request.headers for request in helper_calls)

    async def test_missing_preferences_file_means_no_budget(self, engine, http_client, fake_dial, api) -> None:
        fake_dial.prefs_response = httpx.Response(404)

        schedule_id, run_id = await _run(engine, http_client, {**BASE_KWARGS, "dial": {}})

        [target] = fake_dial.target_requests()
        assert "X-DIAL-BUDGET" not in target.headers
        body = await _get_run(api, schedule_id, run_id)
        assert body["status"] == "success"
        assert body["resolved_budget"] is None

    async def test_preferences_outage_fails_run_at_budget_stage(self, engine, http_client, fake_dial, api) -> None:
        fake_dial.prefs_response = httpx.Response(503, text="Service Unavailable")

        schedule_id, run_id = await _run(engine, http_client, {**BASE_KWARGS, "dial": {}})

        assert fake_dial.target_requests() == []
        body = await _get_run(api, schedule_id, run_id)
        assert body["status"] == "error"
        assert body["resolved_budget"] is None
        assert body["result"]["stage"] == "budget"
        assert body["result"]["budget_response"] == {"status": 503, "body": "Service Unavailable"}


class TestPreFeatureSchedule:
    async def test_no_dial_key_makes_no_lookups(self, engine, http_client, fake_dial, api) -> None:
        schedule_id, run_id = await _run(engine, http_client, BASE_KWARGS)

        assert fake_dial.budget_lookups() == []
        [target] = fake_dial.target_requests()
        assert "X-DIAL-BUDGET" not in target.headers
        assert (await _get_run(api, schedule_id, run_id))["resolved_budget"] is None


class TestOnDemandLauncher:
    async def test_background_launcher_run_records_budget(self, engine, http_client, fake_dial, api) -> None:
        from src.lib.schemas.run import RunTimeouts
        from src.lib.services.run_launcher import BackgroundRunLauncher

        kwargs = {**BASE_KWARGS, "dial": {"budget": "team-a"}}
        schedule_id = f"budget-{uuid.uuid4()}"
        async with AsyncSession(engine, expire_on_commit=False) as session:
            session.add(
                Schedule(
                    id=schedule_id,
                    display_name="Budget target",
                    created_by=OWNER,
                    service_id="dial-native",
                    trigger={"cron": {"fields": {"hour": 2, "minute": 0}}},
                    kwargs=dict(kwargs),
                )
            )
            await session.commit()
            run = await ScheduleRunRepository(session).create_in_progress(schedule_id, dict(kwargs))
        launcher = BackgroundRunLauncher(
            http_client, RunTimeouts(max_duration=30, streaming_max_duration=60, idle_timeout=10)
        )

        with structlog.testing.capture_logs():
            launcher.launch(str(run.id), schedule_id, kwargs)
            await launcher.drain()

        [target] = fake_dial.target_requests()
        assert target.headers["X-DIAL-BUDGET"] == "team-a"
        body = await _get_run(api, schedule_id, str(run.id))
        assert body["status"] == "success"
        assert body["resolved_budget"] == "team-a"
