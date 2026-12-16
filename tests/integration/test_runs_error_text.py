"""Integration tests for error_text in GET /v1/schedules/{id}/runs (feature 045).

Covers data-model §5 cases 12 and 13 and FR-002 – FR-006, SC-002 – SC-004.
Requires TEST_DB_URL to be set; all tests are skipped otherwise.
"""

from collections.abc import AsyncGenerator
from typing import Any
from unittest.mock import MagicMock

from fastapi import FastAPI
import httpx
import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from src.api.dependencies.auth import get_user_id
from src.api.dependencies.db import get_db_session
from src.api.dependencies.scheduler import get_scheduler
from src.api.dependencies.sign_in import get_sign_in_service
from src.api.v1.endpoints.runs import router as runs_router
from src.api.v1.endpoints.schedules import router as schedules_router
from src.lib.constants import RUN_LIST_ERROR_TEXT_MAX_LENGTH
from src.lib.db.enums import ScheduleRunStatus
from src.lib.models.schedule import Schedule
from src.lib.models.schedule_run import ScheduleRun
from tests.integration.conftest import make_signed_in_service


pytestmark = pytest.mark.asyncio(loop_scope="module")


INTEGRATION_USER_ID = "mock_user_id"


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
    # Schedule creation runs the sign-in precondition, which would otherwise reach for the
    # DIAL client in app.state — absent here, since this app is built without the lifespan.
    app.dependency_overrides[get_sign_in_service] = make_signed_in_service
    return app


@pytest.fixture
def mock_scheduler() -> MagicMock:
    return MagicMock()


@pytest_asyncio.fixture(loop_scope="module")
async def client(test_app: FastAPI, mock_scheduler: MagicMock) -> AsyncGenerator[httpx.AsyncClient, None]:
    test_app.dependency_overrides[get_scheduler] = lambda: mock_scheduler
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


CRON_REQUEST: dict[str, Any] = {
    "display_name": "QS failing run",
    "service_id": "dial-oauth",
    "trigger": {"cron": {"fields": {"hour": 9, "minute": 0}}},
    "properties": {
        "target_type": "chat_completion",
        "url": "https://core.dial/openai/",
        "payload": {"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
        "api_version": "2025-01-01-preview",
    },
}


async def create_schedule(client: httpx.AsyncClient) -> str:
    resp = await client.post("/v1/schedules/", json=CRON_REQUEST)
    assert resp.status_code == 201
    return resp.json()["id"]


async def seed_run(
    engine: AsyncEngine,
    schedule_id: str,
    status: ScheduleRunStatus,
    result: dict[str, Any] | None,
) -> ScheduleRun:
    """Seed a run record with the given status and stored result."""
    async with AsyncSession(engine, expire_on_commit=False) as session:
        run = ScheduleRun(
            status=status.value,
            end_time=None,
            result=result,
            schedule_id=schedule_id,
            schedule_snapshot={"target_type": "chat_completion"},
        )
        session.add(run)
        await session.commit()
        await session.refresh(run)
        return run


async def list_items_by_id(client: httpx.AsyncClient, schedule_id: str) -> dict[str, dict[str, Any]]:
    response = await client.get(f"/v1/schedules/{schedule_id}/runs")
    assert response.status_code == 200
    return {item["id"]: item for item in response.json()["results"]}


class TestListRunsErrorText:
    """GET /v1/schedules/{id}/runs — error_text field (cases 12, 13)."""

    async def test_list_returns_the_reason_of_a_failed_run(
        self, client: httpx.AsyncClient, engine: AsyncEngine
    ) -> None:
        """Case 12 (failed): the stored reason is returned (SC-002)."""
        schedule_id = await create_schedule(client)
        run = await seed_run(engine, schedule_id, ScheduleRunStatus.ERROR, {"error_text": "502 Bad Gateway"})

        items = await list_items_by_id(client, schedule_id)

        assert items[str(run.id)]["error_text"] == "502 Bad Gateway"

    async def test_list_returns_only_the_reason_of_a_credentials_failure(
        self, client: httpx.AsyncClient, engine: AsyncEngine
    ) -> None:
        """FR-005: stage and credentials_response stay out of the list."""
        schedule_id = await create_schedule(client)
        run = await seed_run(
            engine,
            schedule_id,
            ScheduleRunStatus.ERROR,
            {"stage": "credentials", "error_text": "not signed in", "credentials_response": {"status": 403}},
        )

        item = (await list_items_by_id(client, schedule_id))[str(run.id)]

        assert item["error_text"] == "not signed in"
        assert "result" not in item
        assert "stage" not in item
        assert "credentials_response" not in item

    async def test_list_reports_null_and_no_result_for_other_runs(
        self, client: httpx.AsyncClient, engine: AsyncEngine
    ) -> None:
        """Case 12 (null): successful, in-progress and reason-less failed runs report null (SC-003, SC-004)."""
        schedule_id = await create_schedule(client)
        succeeded = await seed_run(
            engine, schedule_id, ScheduleRunStatus.SUCCESS, {"status_code": 200, "body": {"large": "x" * 5000}}
        )
        in_progress = await seed_run(engine, schedule_id, ScheduleRunStatus.IN_PROGRESS, None)
        failed_without_reason = await seed_run(engine, schedule_id, ScheduleRunStatus.ERROR, None)

        items = await list_items_by_id(client, schedule_id)

        for run in (succeeded, in_progress, failed_without_reason):
            assert items[str(run.id)]["error_text"] is None
            assert "result" not in items[str(run.id)]

    async def test_long_reason_is_cut_in_the_list_and_full_in_the_detail(
        self, client: httpx.AsyncClient, engine: AsyncEngine
    ) -> None:
        """Case 13: FR-004 cut in the list, FR-006 full reason in the run detail."""
        schedule_id = await create_schedule(client)
        long_reason = "e" * (RUN_LIST_ERROR_TEXT_MAX_LENGTH + 250)
        run = await seed_run(engine, schedule_id, ScheduleRunStatus.ERROR, {"error_text": long_reason})

        items = await list_items_by_id(client, schedule_id)
        detail = await client.get(f"/v1/schedules/{schedule_id}/runs/{run.id}")

        assert items[str(run.id)]["error_text"] == long_reason[:RUN_LIST_ERROR_TEXT_MAX_LENGTH]
        assert detail.status_code == 200
        assert detail.json()["result"]["error_text"] == long_reason
