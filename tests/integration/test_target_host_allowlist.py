"""Integration tests for the target host allowlist (feature 047).

Covers create/update rejection (US1), the persisted run-time block (US2) and unchanged
behaviour without an allowlist (US3). Requires TEST_DB_URL; all tests are skipped otherwise.
"""

from collections.abc import AsyncGenerator, Iterator
from typing import Any
from unittest.mock import MagicMock

from fastapi import FastAPI
import httpx
import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from src.api.dependencies.auth import get_user_id
from src.api.dependencies.db import get_db_session
from src.api.dependencies.scheduler import get_scheduler
from src.api.dependencies.sign_in import get_sign_in_service
from src.api.v1.endpoints.runs import router as runs_router
from src.api.v1.endpoints.schedules import router as schedules_router
from src.lib.db.engine import Database
from src.lib.db.enums import ScheduleRunStatus
from src.lib.exceptions.errors import ScheduleRunError
from src.lib.models.schedule import Schedule
from src.lib.models.schedule_run import ScheduleRun
from src.lib.schemas.run import RunContext
from src.worker.jobs import execute_run
from tests.integration.conftest import make_signed_in_service


pytestmark = pytest.mark.asyncio(loop_scope="module")


INTEGRATION_USER_ID = "mock_user_id"
BLOCKED_SCHEDULE_ID = "sched-target-host-blocked"
BLOCKED_ERROR_TEXT = "target host 'old.example.com' is not allowed by ALLOWED_TARGET_HOSTS"


def _allowlist_settings(hosts: list[str]) -> MagicMock:
    settings = MagicMock()
    settings.allowed_target_hosts = hosts
    settings.dial_url = "http://localhost:8080"
    return settings


@pytest.fixture(scope="module")
def test_app(engine: AsyncEngine) -> FastAPI:
    app = FastAPI(redirect_slashes=False)
    app.include_router(schedules_router, prefix="/v1")
    app.include_router(runs_router, prefix="/v1")

    async def override_db() -> Any:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session

    async def override_user_id() -> str:
        return INTEGRATION_USER_ID

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_user_id] = override_user_id
    app.dependency_overrides[get_sign_in_service] = make_signed_in_service
    return app


@pytest_asyncio.fixture(loop_scope="module")
async def client(test_app: FastAPI) -> AsyncGenerator[httpx.AsyncClient, None]:
    scheduler = MagicMock()
    test_app.dependency_overrides[get_scheduler] = lambda: scheduler
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=test_app),
        base_url="http://test",
        headers={"Api-Key": "test-key"},
    ) as c:
        yield c


@pytest_asyncio.fixture(autouse=True, loop_scope="module")
async def cleanup(engine: AsyncEngine) -> AsyncGenerator[None, None]:
    yield
    async with AsyncSession(engine, expire_on_commit=False) as session:
        await session.execute(sa.delete(ScheduleRun))
        await session.execute(sa.delete(Schedule))
        await session.commit()


@pytest.fixture
def api_allowlist(mocker) -> MagicMock:
    return mocker.patch("src.lib.schemas.schedule.get_settings", return_value=_allowlist_settings(["api.example.com"]))


@pytest.fixture
def worker_db(engine: AsyncEngine) -> Iterator[async_sessionmaker[AsyncSession]]:
    sessionmaker_factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    db = Database()
    db._engine = engine
    db._sessionmaker = sessionmaker_factory
    yield sessionmaker_factory
    db._engine = None
    db._sessionmaker = None


def _rest_request(url: str, display_name: str = "Target host schedule") -> dict[str, Any]:
    return {
        "display_name": display_name,
        "service_id": "dial-oauth",
        "trigger": {"cron": {"fields": {"hour": 9, "minute": 0}}},
        "properties": {"target_type": "rest", "method": "POST", "url": url},
    }


async def _schedule_count(engine: AsyncEngine, display_name: str) -> int:
    async with AsyncSession(engine, expire_on_commit=False) as session:
        result = await session.execute(
            sa.select(sa.func.count()).select_from(Schedule).where(sa.column("display_name") == display_name)
        )
        return int(result.scalar_one())


class TestCreateUpdateRejection:
    async def test_create_with_allowed_host_succeeds(self, client, api_allowlist):
        resp = await client.post("/v1/schedules/", json=_rest_request("https://api.example.com/hook"))

        assert resp.status_code == 201
        assert resp.json()["properties"]["url"] == "https://api.example.com/hook"

    async def test_create_with_disallowed_host_is_rejected_and_not_stored(self, client, engine, api_allowlist):
        resp = await client.post("/v1/schedules/", json=_rest_request("https://evil.com/x", "Evil schedule"))

        assert resp.status_code == 422
        detail = resp.json()["detail"]
        assert detail[0]["loc"] == ["body", "properties"]
        assert "properties.url host 'evil.com' is not allowed by ALLOWED_TARGET_HOSTS" in detail[0]["msg"]
        assert "api.example.com" not in detail[0]["msg"]
        assert await _schedule_count(engine, "Evil schedule") == 0

    async def test_update_to_disallowed_host_leaves_schedule_unchanged(self, client, api_allowlist):
        created = await client.post("/v1/schedules/", json=_rest_request("https://api.example.com/hook"))
        assert created.status_code == 201
        original = created.json()

        resp = await client.put(f"/v1/schedules/{original['id']}", json=_rest_request("https://evil.com/x"))

        assert resp.status_code == 422
        assert resp.json()["detail"][0]["loc"] == ["body", "properties"]
        current = (await client.get(f"/v1/schedules/{original['id']}")).json()
        assert current["properties"]["url"] == "https://api.example.com/hook"
        assert current["updated_at"] == original["updated_at"]

    async def test_chat_completion_with_default_url_is_allowed(self, client, api_allowlist):
        body = {
            "display_name": "Default URL schedule",
            "service_id": "dial-oauth",
            "trigger": {"cron": {"fields": {"hour": 9, "minute": 0}}},
            "properties": {
                "target_type": "chat_completion",
                "payload": {"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
                "api_version": "2025-01-01-preview",
            },
        }

        resp = await client.post("/v1/schedules/", json=body)

        assert resp.status_code == 201
        assert resp.json()["properties"]["url"] == "http://localhost:8080/openai/"


class TestRunTimeBlock:
    async def test_stored_schedule_to_disallowed_host_records_target_host_error(
        self, client, engine, worker_db, mocker
    ):
        snapshot = {"target_type": "rest", "method": "POST", "url": "https://old.example.com/x"}
        async with worker_db() as session:
            session.add(
                Schedule(
                    id=BLOCKED_SCHEDULE_ID,
                    display_name="Blocked schedule",
                    created_by=INTEGRATION_USER_ID,
                    service_id="dial-oauth",
                    trigger={"cron": {"fields": {"hour": 9}}},
                    kwargs=snapshot,
                )
            )
            run = ScheduleRun(
                status=ScheduleRunStatus.IN_PROGRESS.value,
                schedule_id=BLOCKED_SCHEDULE_ID,
                schedule_snapshot=snapshot,
            )
            session.add(run)
            await session.commit()
            await session.refresh(run)
        run_id = str(run.id)
        mocker.patch("src.worker.jobs.get_settings", return_value=_allowlist_settings(["api.example.com"]))
        dial_client = mocker.patch("src.worker.jobs.DialClient")

        with pytest.raises(ScheduleRunError, match="old.example.com"):
            await execute_run(RunContext(run_id=run_id, schedule_id=BLOCKED_SCHEDULE_ID), snapshot)

        dial_client.assert_not_called()
        async with worker_db() as session:
            row = await session.get(ScheduleRun, run.id)
        assert row is not None
        assert row.status == ScheduleRunStatus.ERROR.value
        assert row.result is not None
        assert row.result["stage"] == "target_host"
        resp = await client.get(f"/v1/schedules/{BLOCKED_SCHEDULE_ID}/runs")
        assert resp.status_code == 200
        items = resp.json()["results"]
        assert [item["error_text"] for item in items] == [BLOCKED_ERROR_TEXT]


class TestNoAllowlist:
    async def test_any_host_is_accepted_without_allowlist(self, client):
        created = await client.post("/v1/schedules/", json=_rest_request("https://anything.example.net/x"))
        assert created.status_code == 201

        resp = await client.put(f"/v1/schedules/{created.json()['id']}", json=_rest_request("http://10.1.2.3:9000/y"))

        assert resp.status_code == 200
        assert resp.json()["properties"]["url"] == "http://10.1.2.3:9000/y"
