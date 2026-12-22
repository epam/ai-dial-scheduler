from datetime import UTC, datetime
from unittest.mock import AsyncMock
import uuid

import pytest

from src.lib.db.enums import ScheduleRunStatus
from src.lib.exceptions.errors import (
    ScheduleAlreadyDeletedError,
    ScheduleNotFoundError,
    ScheduleRunNotFoundError,
)
from src.lib.schemas.ordering import RunOrdering
from src.lib.schemas.pagination import Page, Paginator


SCHEDULE_ID = "sched-svc-001"
RUN_ID = str(uuid.uuid4())
CONV_ID = "conversations/bkt/.scheduler/sched-svc-001/gpt-4o__hello__run-001"


def make_schedule(mocker):
    schedule = mocker.MagicMock()
    schedule.display_name = "Test Schedule"
    schedule.trigger = {"cron": {"fields": {"hour": 9}}}
    schedule.kwargs = {"target_type": "chat_completion", "url": "https://example.com"}
    return schedule


def make_run(
    mocker,
    run_id: str = RUN_ID,
    schedule_id: str = SCHEDULE_ID,
    conversation_id: str | None = None,
    resolved_budget: str | None = None,
):
    run = mocker.MagicMock()
    run.id = uuid.UUID(run_id)
    run.status = ScheduleRunStatus.SUCCESS
    run.created_at = datetime.now(UTC)
    run.end_time = datetime.now(UTC)
    run.result = {"status_code": 200}
    run.schedule_id = schedule_id
    run.conversation_id = conversation_id
    run.resolved_budget = resolved_budget
    return run


class TestScheduleRunServiceListRuns:
    async def test_returns_paginated_list(self, mocker):
        from src.lib.services.schedule_run_service import ScheduleRunService

        schedule_repo = AsyncMock()
        run_repo = AsyncMock()
        schedule = make_schedule(mocker)
        run = make_run(mocker)
        schedule_repo.get.return_value = (schedule, None)
        run_repo.list_for_schedule.return_value = (1, [run])

        service = ScheduleRunService(schedule_repo, run_repo)
        paginator = Paginator(limit=10, offset=0, base_path=f"/schedules/{SCHEDULE_ID}/runs")
        result = await service.list_runs(SCHEDULE_ID, "mock_user_id", paginator)

        assert isinstance(result, Page)
        assert result.count == 1
        assert len(result.results) == 1

    async def test_raises_schedule_not_found_when_missing(self, mocker):
        from src.lib.services.schedule_run_service import ScheduleRunService

        schedule_repo = AsyncMock()
        run_repo = AsyncMock()
        schedule_repo.get.return_value = None

        service = ScheduleRunService(schedule_repo, run_repo)
        paginator = Paginator(limit=10, offset=0, base_path=f"/schedules/{SCHEDULE_ID}/runs")

        with pytest.raises(ScheduleNotFoundError):
            await service.list_runs(SCHEDULE_ID, "mock_user_id", paginator)

    async def test_calls_repo_with_pagination_params(self, mocker):
        from src.lib.services.schedule_run_service import ScheduleRunService

        schedule_repo = AsyncMock()
        run_repo = AsyncMock()
        schedule = make_schedule(mocker)
        schedule_repo.get.return_value = (schedule, None)
        run_repo.list_for_schedule.return_value = (0, [])

        service = ScheduleRunService(schedule_repo, run_repo)
        paginator = Paginator(limit=5, offset=10, base_path=f"/schedules/{SCHEDULE_ID}/runs")
        await service.list_runs(SCHEDULE_ID, "mock_user_id", paginator)

        run_repo.list_for_schedule.assert_awaited_once_with(SCHEDULE_ID, limit=5, offset=10, ordering=RunOrdering())

    async def test_maps_created_at_to_start_time(self, mocker):
        from src.lib.services.schedule_run_service import ScheduleRunService

        schedule_repo = AsyncMock()
        run_repo = AsyncMock()
        schedule = make_schedule(mocker)
        run = make_run(mocker)
        expected_start = run.created_at
        schedule_repo.get.return_value = (schedule, None)
        run_repo.list_for_schedule.return_value = (1, [run])

        service = ScheduleRunService(schedule_repo, run_repo)
        paginator = Paginator(limit=10, offset=0, base_path=f"/schedules/{SCHEDULE_ID}/runs")
        result = await service.list_runs(SCHEDULE_ID, "mock_user_id", paginator)

        assert result.results[0].start_time == expected_start

    async def test_empty_list_returns_zero_count(self, mocker):
        from src.lib.services.schedule_run_service import ScheduleRunService

        schedule_repo = AsyncMock()
        run_repo = AsyncMock()
        schedule = make_schedule(mocker)
        schedule_repo.get.return_value = (schedule, None)
        run_repo.list_for_schedule.return_value = (0, [])

        service = ScheduleRunService(schedule_repo, run_repo)
        paginator = Paginator(limit=10, offset=0, base_path=f"/schedules/{SCHEDULE_ID}/runs")
        result = await service.list_runs(SCHEDULE_ID, "mock_user_id", paginator)

        assert result.count == 0
        assert result.results == []


class TestScheduleRunServiceGetRun:
    async def test_returns_run_response(self, mocker):
        from src.lib.services.schedule_run_service import ScheduleRunService

        schedule_repo = AsyncMock()
        run_repo = AsyncMock()
        schedule = make_schedule(mocker)
        run = make_run(mocker)
        schedule_repo.get.return_value = (schedule, None)
        run_repo.get_for_schedule.return_value = run

        service = ScheduleRunService(schedule_repo, run_repo)
        result = await service.get_run(SCHEDULE_ID, "mock_user_id", RUN_ID)

        assert result.id == run.id
        assert result.status == run.status

    async def test_raises_schedule_not_found_when_schedule_missing(self, mocker):
        from src.lib.services.schedule_run_service import ScheduleRunService

        schedule_repo = AsyncMock()
        run_repo = AsyncMock()
        schedule_repo.get.return_value = None

        service = ScheduleRunService(schedule_repo, run_repo)

        with pytest.raises(ScheduleNotFoundError):
            await service.get_run(SCHEDULE_ID, "mock_user_id", RUN_ID)

    async def test_raises_run_not_found_when_run_missing(self, mocker):
        from src.lib.services.schedule_run_service import ScheduleRunService

        schedule_repo = AsyncMock()
        run_repo = AsyncMock()
        schedule = make_schedule(mocker)
        schedule_repo.get.return_value = (schedule, None)
        run_repo.get_for_schedule.return_value = None

        service = ScheduleRunService(schedule_repo, run_repo)

        with pytest.raises(ScheduleRunNotFoundError):
            await service.get_run(SCHEDULE_ID, "mock_user_id", RUN_ID)

    async def test_embeds_schedule_summary(self, mocker):
        from src.lib.services.schedule_run_service import ScheduleRunService

        schedule_repo = AsyncMock()
        run_repo = AsyncMock()
        schedule = make_schedule(mocker)
        run = make_run(mocker)
        schedule_repo.get.return_value = (schedule, None)
        run_repo.get_for_schedule.return_value = run

        service = ScheduleRunService(schedule_repo, run_repo)
        result = await service.get_run(SCHEDULE_ID, "mock_user_id", RUN_ID)

        assert result.schedule.display_name == schedule.display_name
        assert result.schedule.trigger == schedule.trigger
        assert result.schedule.properties == schedule.kwargs

    async def test_run_not_found_when_repo_returns_none(self, mocker):
        from src.lib.services.schedule_run_service import ScheduleRunService

        schedule_repo = AsyncMock()
        run_repo = AsyncMock()
        schedule = make_schedule(mocker)
        schedule_repo.get.return_value = (schedule, None)
        run_repo.get_for_schedule.return_value = None

        service = ScheduleRunService(schedule_repo, run_repo)

        with pytest.raises(ScheduleRunNotFoundError):
            await service.get_run(SCHEDULE_ID, "mock_user_id", str(uuid.uuid4()))

    async def test_error_run_result_contains_error_text(self, mocker):
        from src.lib.services.schedule_run_service import ScheduleRunService

        schedule_repo = AsyncMock()
        run_repo = AsyncMock()
        schedule = make_schedule(mocker)
        run = make_run(mocker)
        run.status = ScheduleRunStatus.ERROR
        run.result = {"error_text": "timeout"}
        schedule_repo.get.return_value = (schedule, None)
        run_repo.get_for_schedule.return_value = run

        service = ScheduleRunService(schedule_repo, run_repo)
        result = await service.get_run(SCHEDULE_ID, "mock_user_id", RUN_ID)

        assert result.result == {"error_text": "timeout"}
        assert result.status == ScheduleRunStatus.ERROR

    async def test_in_progress_run_has_null_end_time_and_result(self, mocker):
        from src.lib.services.schedule_run_service import ScheduleRunService

        schedule_repo = AsyncMock()
        run_repo = AsyncMock()
        schedule = make_schedule(mocker)
        run = make_run(mocker)
        run.status = ScheduleRunStatus.IN_PROGRESS
        run.end_time = None
        run.result = None
        schedule_repo.get.return_value = (schedule, None)
        run_repo.get_for_schedule.return_value = run

        service = ScheduleRunService(schedule_repo, run_repo)
        result = await service.get_run(SCHEDULE_ID, "mock_user_id", RUN_ID)

        assert result.end_time is None
        assert result.result is None
        assert result.status == ScheduleRunStatus.IN_PROGRESS


class TestScheduleRunServiceConversationIdMapping:
    """Tests that list_runs and get_run map conversation_id through correctly (cases 16, 17)."""

    async def test_list_runs_maps_set_conversation_id(self, mocker):
        """Case 16 (set): list_runs maps run.conversation_id into RunListItem."""
        from src.lib.services.schedule_run_service import ScheduleRunService

        schedule_repo = AsyncMock()
        run_repo = AsyncMock()
        schedule = make_schedule(mocker)
        run = make_run(mocker, conversation_id=CONV_ID)
        schedule_repo.get.return_value = (schedule, None)
        run_repo.list_for_schedule.return_value = (1, [run])

        service = ScheduleRunService(schedule_repo, run_repo)
        paginator = Paginator(limit=10, offset=0, base_path=f"/schedules/{SCHEDULE_ID}/runs")
        result = await service.list_runs(SCHEDULE_ID, "mock_user_id", paginator)

        assert result.results[0].conversation_id == CONV_ID

    async def test_list_runs_maps_none_conversation_id(self, mocker):
        """Case 16 (null): list_runs maps run.conversation_id=None into RunListItem."""
        from src.lib.services.schedule_run_service import ScheduleRunService

        schedule_repo = AsyncMock()
        run_repo = AsyncMock()
        schedule = make_schedule(mocker)
        run = make_run(mocker, conversation_id=None)
        schedule_repo.get.return_value = (schedule, None)
        run_repo.list_for_schedule.return_value = (1, [run])

        service = ScheduleRunService(schedule_repo, run_repo)
        paginator = Paginator(limit=10, offset=0, base_path=f"/schedules/{SCHEDULE_ID}/runs")
        result = await service.list_runs(SCHEDULE_ID, "mock_user_id", paginator)

        assert result.results[0].conversation_id is None

    async def test_list_runs_maps_mixed_page(self, mocker):
        """Case 16: page with both set and null conversation_ids maps correctly."""
        from src.lib.services.schedule_run_service import ScheduleRunService

        schedule_repo = AsyncMock()
        run_repo = AsyncMock()
        schedule = make_schedule(mocker)
        run_with = make_run(mocker, conversation_id=CONV_ID)
        run_without = make_run(mocker, conversation_id=None)
        schedule_repo.get.return_value = (schedule, None)
        run_repo.list_for_schedule.return_value = (2, [run_with, run_without])

        service = ScheduleRunService(schedule_repo, run_repo)
        paginator = Paginator(limit=10, offset=0, base_path=f"/schedules/{SCHEDULE_ID}/runs")
        result = await service.list_runs(SCHEDULE_ID, "mock_user_id", paginator)

        assert result.results[0].conversation_id == CONV_ID
        assert result.results[1].conversation_id is None

    async def test_get_run_maps_set_conversation_id(self, mocker):
        """Case 17 (set): get_run maps run.conversation_id into RunResponse."""
        from src.lib.services.schedule_run_service import ScheduleRunService

        schedule_repo = AsyncMock()
        run_repo = AsyncMock()
        schedule = make_schedule(mocker)
        run = make_run(mocker, conversation_id=CONV_ID)
        schedule_repo.get.return_value = (schedule, None)
        run_repo.get_for_schedule.return_value = run

        service = ScheduleRunService(schedule_repo, run_repo)
        result = await service.get_run(SCHEDULE_ID, "mock_user_id", RUN_ID)

        assert result.conversation_id == CONV_ID

    async def test_get_run_maps_none_conversation_id(self, mocker):
        """Case 17 (null): get_run maps run.conversation_id=None into RunResponse."""
        from src.lib.services.schedule_run_service import ScheduleRunService

        schedule_repo = AsyncMock()
        run_repo = AsyncMock()
        schedule = make_schedule(mocker)
        run = make_run(mocker, conversation_id=None)
        schedule_repo.get.return_value = (schedule, None)
        run_repo.get_for_schedule.return_value = run

        service = ScheduleRunService(schedule_repo, run_repo)
        result = await service.get_run(SCHEDULE_ID, "mock_user_id", RUN_ID)

        assert result.conversation_id is None


class TestScheduleRunServiceCreateOnDemandRun:
    async def test_creates_in_progress_run_from_the_saved_definition(self, mocker):
        """Only the stored payload is used, so the run is indistinguishable from a scheduled fire."""
        from src.lib.services.schedule_run_service import ScheduleRunService

        schedule_repo = AsyncMock()
        run_repo = AsyncMock()
        schedule = make_schedule(mocker)
        schedule.is_deleted = False
        schedule_repo.get.return_value = (schedule, None)
        run_repo.create_in_progress.return_value = make_run(mocker)

        service = ScheduleRunService(schedule_repo, run_repo)
        await service.create_on_demand_run(SCHEDULE_ID, "mock_user_id")

        run_repo.create_in_progress.assert_awaited_once_with(schedule_id=SCHEDULE_ID, schedule_snapshot=schedule.kwargs)

    async def test_returns_the_created_run(self, mocker):
        from src.lib.services.schedule_run_service import ScheduleRunService

        schedule_repo = AsyncMock()
        run_repo = AsyncMock()
        schedule = make_schedule(mocker)
        schedule.is_deleted = False
        schedule_repo.get.return_value = (schedule, None)
        created = make_run(mocker)
        run_repo.create_in_progress.return_value = created

        service = ScheduleRunService(schedule_repo, run_repo)
        result = await service.create_on_demand_run(SCHEDULE_ID, "mock_user_id")

        assert result is created

    async def test_scopes_the_lookup_to_the_caller(self, mocker):
        from src.lib.services.schedule_run_service import ScheduleRunService

        schedule_repo = AsyncMock()
        run_repo = AsyncMock()
        schedule = make_schedule(mocker)
        schedule.is_deleted = False
        schedule_repo.get.return_value = (schedule, None)
        run_repo.create_in_progress.return_value = make_run(mocker)

        service = ScheduleRunService(schedule_repo, run_repo)
        await service.create_on_demand_run(SCHEDULE_ID, "alice@example.com")

        schedule_repo.get.assert_awaited_once_with(SCHEDULE_ID, "alice@example.com")

    async def test_unknown_or_unowned_schedule_raises_not_found(self):
        from src.lib.services.schedule_run_service import ScheduleRunService

        schedule_repo = AsyncMock()
        run_repo = AsyncMock()
        schedule_repo.get.return_value = None

        service = ScheduleRunService(schedule_repo, run_repo)
        with pytest.raises(ScheduleNotFoundError):
            await service.create_on_demand_run(SCHEDULE_ID, "mock_user_id")

        run_repo.create_in_progress.assert_not_awaited()

    async def test_soft_deleted_schedule_raises_already_deleted(self, mocker):
        from src.lib.services.schedule_run_service import ScheduleRunService

        schedule_repo = AsyncMock()
        run_repo = AsyncMock()
        schedule = make_schedule(mocker)
        schedule.is_deleted = True
        schedule_repo.get.return_value = (schedule, None)

        service = ScheduleRunService(schedule_repo, run_repo)
        with pytest.raises(ScheduleAlreadyDeletedError):
            await service.create_on_demand_run(SCHEDULE_ID, "mock_user_id")

        run_repo.create_in_progress.assert_not_awaited()

    async def test_an_in_progress_run_does_not_block_another(self, mocker):
        """Concurrent runs are allowed: the service never inspects existing run state."""
        from src.lib.services.schedule_run_service import ScheduleRunService

        schedule_repo = AsyncMock()
        run_repo = AsyncMock()
        schedule = make_schedule(mocker)
        schedule.is_deleted = False
        schedule_repo.get.return_value = (schedule, None)
        run_repo.create_in_progress.return_value = make_run(mocker)

        service = ScheduleRunService(schedule_repo, run_repo)
        await service.create_on_demand_run(SCHEDULE_ID, "mock_user_id")
        await service.create_on_demand_run(SCHEDULE_ID, "mock_user_id")

        assert run_repo.create_in_progress.await_count == 2
        run_repo.list_for_schedule.assert_not_awaited()
        run_repo.count_for_schedule.assert_not_awaited()


class TestScheduleRunServiceListErrorText:
    """list_runs projects a failed run's stored reason into RunListItem.error_text (feature 045)."""

    @staticmethod
    def _run(mocker, status: ScheduleRunStatus, result: object):
        run = make_run(mocker, run_id=str(uuid.uuid4()))
        run.status = status
        run.result = result
        return run

    @staticmethod
    async def _list(mocker, *runs):
        from src.lib.services.schedule_run_service import ScheduleRunService

        schedule_repo = AsyncMock()
        run_repo = AsyncMock()
        schedule_repo.get.return_value = (make_schedule(mocker), None)
        run_repo.list_for_schedule.return_value = (len(runs), list(runs))

        service = ScheduleRunService(schedule_repo, run_repo)
        paginator = Paginator(limit=10, offset=0, base_path=f"/schedules/{SCHEDULE_ID}/runs")
        page = await service.list_runs(SCHEDULE_ID, "mock_user_id", paginator)
        return page.results

    async def test_maps_target_failure_reason(self, mocker):
        """Case 3: a target failure's error_text is returned."""
        run = self._run(mocker, ScheduleRunStatus.ERROR, {"error_text": "boom"})

        [item] = await self._list(mocker, run)

        assert item.error_text == "boom"

    async def test_maps_only_the_reason_of_a_credentials_failure(self, mocker):
        """Case 4: stage and credentials_response are not exposed."""
        run = self._run(
            mocker,
            ScheduleRunStatus.ERROR,
            {
                "stage": "credentials",
                "error_text": "obo credentials request failed",
                "credentials_response": {"status": 403, "body": "forbidden"},
            },
        )

        [item] = await self._list(mocker, run)

        dumped = item.model_dump()
        assert item.error_text == "obo credentials request failed"
        assert "result" not in dumped
        assert "stage" not in dumped
        assert "credentials_response" not in dumped

    def test_list_limit_is_1000_characters(self):
        """The documented list limit (contract, research R4)."""
        from src.lib.constants import RUN_LIST_ERROR_TEXT_MAX_LENGTH

        assert RUN_LIST_ERROR_TEXT_MAX_LENGTH == 1000

    async def test_cuts_a_long_reason_to_the_list_limit(self, mocker):
        """Case 5: a reason longer than RUN_LIST_ERROR_TEXT_MAX_LENGTH is cut to it."""
        from src.lib.constants import RUN_LIST_ERROR_TEXT_MAX_LENGTH

        long_reason = "x" * (RUN_LIST_ERROR_TEXT_MAX_LENGTH + 500)
        run = self._run(mocker, ScheduleRunStatus.ERROR, {"error_text": long_reason})

        [item] = await self._list(mocker, run)

        assert item.error_text == long_reason[:RUN_LIST_ERROR_TEXT_MAX_LENGTH]

    async def test_strips_surrounding_whitespace(self, mocker):
        """Case 6: surrounding whitespace is stripped."""
        run = self._run(mocker, ScheduleRunStatus.ERROR, {"error_text": "  timed out\n"})

        [item] = await self._list(mocker, run)

        assert item.error_text == "timed out"

    @pytest.mark.parametrize(
        "result",
        [
            None,
            {},
            ["error_text"],
            "boom",
            {"error_text": None},
            {"error_text": 42},
            {"error_text": ""},
            {"error_text": "  "},
        ],
    )
    async def test_failed_run_without_a_textual_reason_maps_to_none(self, mocker, result):
        """Case 7: missing, non-dict, non-string or blank reasons map to None."""
        run = self._run(mocker, ScheduleRunStatus.ERROR, result)

        [item] = await self._list(mocker, run)

        assert item.error_text is None

    async def test_successful_run_never_reports_a_reason(self, mocker):
        """Case 8: a successful result that happens to contain error_text is not a failure reason."""
        run = self._run(mocker, ScheduleRunStatus.SUCCESS, {"status_code": 200, "error_text": "not a failure"})

        [item] = await self._list(mocker, run)

        assert item.error_text is None
        assert "result" not in item.model_dump()

    @pytest.mark.parametrize("status", [ScheduleRunStatus.IN_PROGRESS, ScheduleRunStatus.MISSED])
    async def test_unfinished_and_missed_runs_report_no_reason(self, mocker, status):
        """Case 9: in-progress and missed runs map to None."""
        run = self._run(mocker, status, {"error_text": "stale"})

        [item] = await self._list(mocker, run)

        assert item.error_text is None

    async def test_mixed_page_reports_the_reason_only_on_the_failed_run(self, mocker):
        """Case 10: a page mixing failed and successful runs."""
        failed = self._run(mocker, ScheduleRunStatus.ERROR, {"error_text": "boom"})
        succeeded = self._run(mocker, ScheduleRunStatus.SUCCESS, {"status_code": 200})

        items = await self._list(mocker, failed, succeeded)

        assert [item.error_text for item in items] == ["boom", None]

    async def test_get_run_still_returns_the_full_uncut_result(self, mocker):
        """Case 11: the run detail is unchanged and keeps the full reason."""
        from src.lib.constants import RUN_LIST_ERROR_TEXT_MAX_LENGTH
        from src.lib.services.schedule_run_service import ScheduleRunService

        long_reason = "y" * (RUN_LIST_ERROR_TEXT_MAX_LENGTH + 1)
        run = self._run(mocker, ScheduleRunStatus.ERROR, {"error_text": long_reason})
        schedule_repo = AsyncMock()
        run_repo = AsyncMock()
        schedule_repo.get.return_value = (make_schedule(mocker), None)
        run_repo.get_for_schedule.return_value = run

        detail = await ScheduleRunService(schedule_repo, run_repo).get_run(SCHEDULE_ID, "mock_user_id", str(run.id))

        assert detail.result == {"error_text": long_reason}


class TestScheduleRunServiceResolvedBudgetMapping:
    """list_runs and get_run expose resolved_budget from the row (feature 046)."""

    @pytest.mark.parametrize("budget", ["team-a", None])
    async def test_list_runs_maps_resolved_budget(self, mocker, budget):
        from src.lib.services.schedule_run_service import ScheduleRunService

        schedule_repo = AsyncMock()
        run_repo = AsyncMock()
        schedule_repo.get.return_value = (make_schedule(mocker), None)
        run_repo.list_for_schedule.return_value = (1, [make_run(mocker, resolved_budget=budget)])

        service = ScheduleRunService(schedule_repo, run_repo)
        paginator = Paginator(limit=10, offset=0, base_path=f"/schedules/{SCHEDULE_ID}/runs")
        result = await service.list_runs(SCHEDULE_ID, "mock_user_id", paginator)

        assert result.results[0].resolved_budget == budget

    @pytest.mark.parametrize("budget", ["team-a", None])
    async def test_get_run_maps_resolved_budget(self, mocker, budget):
        from src.lib.services.schedule_run_service import ScheduleRunService

        schedule_repo = AsyncMock()
        run_repo = AsyncMock()
        schedule_repo.get.return_value = (make_schedule(mocker), None)
        run_repo.get_for_schedule.return_value = make_run(mocker, resolved_budget=budget)

        result = await ScheduleRunService(schedule_repo, run_repo).get_run(SCHEDULE_ID, "mock_user_id", RUN_ID)

        assert result.resolved_budget == budget
