"""Unit tests for run schemas — conversation_id (feature 036) and error_text (feature 045) fields."""

from datetime import UTC, datetime
import uuid

from src.lib.db.enums import ScheduleRunStatus


class TestRunListItemConversationId:
    """RunListItem serialises conversation_id correctly (data-model §6 cases 3, 4, 5)."""

    def test_serialises_set_conversation_id(self):
        from src.lib.schemas.run import RunListItem

        item = RunListItem(
            id=uuid.uuid4(),
            status=ScheduleRunStatus.SUCCESS,
            start_time=datetime.now(UTC),
            end_time=datetime.now(UTC),
            conversation_id="conversations/bkt/.scheduler/sched-1/gpt-4o__hello__run-1",
        )
        assert item.conversation_id == "conversations/bkt/.scheduler/sched-1/gpt-4o__hello__run-1"

    def test_serialises_none_when_not_set(self):
        from src.lib.schemas.run import RunListItem

        item = RunListItem(
            id=uuid.uuid4(),
            status=ScheduleRunStatus.SUCCESS,
            start_time=datetime.now(UTC),
            end_time=datetime.now(UTC),
        )
        assert item.conversation_id is None

    def test_serialises_none_when_explicitly_none(self):
        from src.lib.schemas.run import RunListItem

        item = RunListItem(
            id=uuid.uuid4(),
            status=ScheduleRunStatus.SUCCESS,
            start_time=datetime.now(UTC),
            end_time=None,
            conversation_id=None,
        )
        assert item.conversation_id is None

    def test_no_validation_error_when_conversation_id_missing(self):
        """Backward compatibility: constructing without conversation_id is valid."""
        from src.lib.schemas.run import RunListItem

        item = RunListItem(
            id=uuid.uuid4(),
            status=ScheduleRunStatus.SUCCESS,
            start_time=datetime.now(UTC),
            end_time=None,
        )
        assert item.conversation_id is None

    def test_model_dump_includes_conversation_id_field(self):
        from src.lib.schemas.run import RunListItem

        item = RunListItem(
            id=uuid.uuid4(),
            status=ScheduleRunStatus.SUCCESS,
            start_time=datetime.now(UTC),
            end_time=None,
            conversation_id="conversations/bkt/.scheduler/sched/model__name__run",
        )
        dumped = item.model_dump()
        assert "conversation_id" in dumped
        assert dumped["conversation_id"] == "conversations/bkt/.scheduler/sched/model__name__run"

    def test_model_dump_conversation_id_is_none_when_not_set(self):
        from src.lib.schemas.run import RunListItem

        item = RunListItem(
            id=uuid.uuid4(),
            status=ScheduleRunStatus.SUCCESS,
            start_time=datetime.now(UTC),
            end_time=None,
        )
        dumped = item.model_dump()
        assert "conversation_id" in dumped
        assert dumped["conversation_id"] is None


class TestRunResponseConversationId:
    """RunResponse serialises conversation_id correctly (data-model §6 cases 3, 4, 5)."""

    def _schedule(self):
        from src.lib.schemas.run import RunScheduleSummary

        return RunScheduleSummary(
            display_name="Test",
            trigger={"cron": {"fields": {"hour": 9}}},
            properties={"target_type": "chat_completion"},
        )

    def test_serialises_set_conversation_id(self):
        from src.lib.schemas.run import RunResponse

        resp = RunResponse(
            id=uuid.uuid4(),
            status=ScheduleRunStatus.SUCCESS,
            start_time=datetime.now(UTC),
            end_time=datetime.now(UTC),
            result={"status_code": 200},
            conversation_id="conversations/bkt/.scheduler/sched-1/gpt-4o__hello__run-1",
            schedule=self._schedule(),
        )
        assert resp.conversation_id == "conversations/bkt/.scheduler/sched-1/gpt-4o__hello__run-1"

    def test_serialises_none_when_not_set(self):
        from src.lib.schemas.run import RunResponse

        resp = RunResponse(
            id=uuid.uuid4(),
            status=ScheduleRunStatus.SUCCESS,
            start_time=datetime.now(UTC),
            end_time=None,
            result=None,
            schedule=self._schedule(),
        )
        assert resp.conversation_id is None

    def test_no_validation_error_when_conversation_id_missing(self):
        """Backward compatibility: constructing without conversation_id is valid."""
        from src.lib.schemas.run import RunResponse

        resp = RunResponse(
            id=uuid.uuid4(),
            status=ScheduleRunStatus.SUCCESS,
            start_time=datetime.now(UTC),
            end_time=None,
            result=None,
            schedule=self._schedule(),
        )
        assert resp.conversation_id is None

    def test_model_dump_includes_conversation_id_field(self):
        from src.lib.schemas.run import RunResponse

        resp = RunResponse(
            id=uuid.uuid4(),
            status=ScheduleRunStatus.SUCCESS,
            start_time=datetime.now(UTC),
            end_time=None,
            result=None,
            conversation_id="conversations/bkt/.scheduler/sched/model__name__run",
            schedule=self._schedule(),
        )
        dumped = resp.model_dump()
        assert "conversation_id" in dumped
        assert dumped["conversation_id"] == "conversations/bkt/.scheduler/sched/model__name__run"

    def test_model_dump_conversation_id_is_none_when_not_set(self):
        from src.lib.schemas.run import RunResponse

        resp = RunResponse(
            id=uuid.uuid4(),
            status=ScheduleRunStatus.SUCCESS,
            start_time=datetime.now(UTC),
            end_time=None,
            result=None,
            schedule=self._schedule(),
        )
        dumped = resp.model_dump()
        assert "conversation_id" in dumped
        assert dumped["conversation_id"] is None


class TestRunContextConversationLocation:
    def test_defaults_to_none(self):
        from src.lib.schemas.run import RunContext

        assert RunContext(run_id="r-1", schedule_id="s-1").conversation_location is None

    def test_accepts_a_location(self):
        from src.lib.schemas.conversation import ConversationLocation
        from src.lib.schemas.run import RunContext

        location = ConversationLocation(
            deployment_id="gpt-4o", bucket="bkt", schedule_id="s-1", run_id="r-1", display_name="Daily"
        )
        ctx = RunContext(run_id="r-1", schedule_id="s-1", conversation_location=location)
        assert ctx.conversation_location == location


class TestRunListItemErrorText:
    """RunListItem carries an optional error_text (feature 045, data-model §5 cases 1, 2)."""

    def test_defaults_to_none_and_dumps_the_key(self):
        from src.lib.schemas.run import RunListItem

        item = RunListItem(
            id=uuid.uuid4(),
            status=ScheduleRunStatus.SUCCESS,
            start_time=datetime.now(UTC),
            end_time=None,
        )

        assert item.error_text is None
        assert item.model_dump()["error_text"] is None

    def test_keeps_and_dumps_a_set_error_text(self):
        from src.lib.schemas.run import RunListItem

        item = RunListItem(
            id=uuid.uuid4(),
            status=ScheduleRunStatus.ERROR,
            start_time=datetime.now(UTC),
            end_time=datetime.now(UTC),
            error_text="boom",
        )

        assert item.error_text == "boom"
        assert item.model_dump()["error_text"] == "boom"


class TestRunContextResolvedBudget:
    """RunContext carries the budget resolved once per run (feature 046)."""

    def test_defaults_to_none(self):
        from src.lib.schemas.run import RunContext

        ctx = RunContext(run_id="run-1", schedule_id="sched-1")
        assert ctx.resolved_budget is None

    def test_value_set_after_construction_is_kept(self):
        from src.lib.schemas.run import RunContext

        ctx = RunContext(run_id="run-1", schedule_id="sched-1")
        ctx.resolved_budget = "team-a"
        assert ctx.resolved_budget == "team-a"


class TestRunErrorBudgetStage:
    def test_accepts_budget_stage_with_response(self):
        from src.lib.schemas.credentials import RunError

        error = RunError(stage="budget", error_text="down", budget_response={"status": 503, "body": "x"})
        assert error.budget_response == {"status": 503, "body": "x"}

    def test_budget_response_defaults_to_none(self):
        from src.lib.schemas.credentials import RunError

        assert RunError(stage="credentials", error_text="x").budget_response is None

    def test_rejects_unknown_stage(self):
        from pydantic import ValidationError
        import pytest

        from src.lib.schemas.credentials import RunError

        with pytest.raises(ValidationError):
            RunError(stage="other", error_text="x")


class TestRunErrorTargetHostStage:
    def test_accepts_target_host_stage(self):
        from src.lib.schemas.credentials import RunError

        assert RunError(stage="target_host", error_text="x").model_dump() == {
            "stage": "target_host",
            "error_text": "x",
            "credentials_response": None,
            "budget_response": None,
        }
