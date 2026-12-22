"""Unit tests for per-run DIAL budget resolution (feature 046)."""

import asyncio

import httpx
from pydantic import SecretStr
import pytest
import structlog.testing

from src.lib.db.enums import HttpMethod, TargetType
from src.lib.exceptions.errors import BudgetResolutionError, DialServiceError
from src.lib.schemas.credentials import OboCredentials
from src.lib.schemas.run import RunContext
from src.lib.schemas.schedule import ScheduleProperties
from src.worker.budget import BudgetResolution, BudgetSource, resolve_budget


CTX = RunContext(run_id="run-b-1", schedule_id="sched-b-1")
CREDS = OboCredentials(header_name="Api-Key", header_value=SecretStr("obo-token"))


@pytest.fixture(autouse=True)
def _fresh_run_bucket():
    """resolve_budget caches the bucket on the run context; start every test without one."""
    CTX.user_bucket = None


def make_properties(**kwargs) -> ScheduleProperties:
    return ScheduleProperties(target_type=TargetType.REST, method=HttpMethod.POST, url="https://e.com", **kwargs)


@pytest.fixture
def dial_client_cls(mocker):
    return mocker.patch("src.worker.budget.DialClient")


class TestResolveBudgetScheduleBranches:
    async def test_no_dial_section_means_no_budget_and_no_io(self, dial_client_cls):
        resolution = await resolve_budget(CTX, CREDS, make_properties())

        assert resolution == BudgetResolution(budget=None, source=BudgetSource.NONE)
        dial_client_cls.assert_not_called()

    async def test_explicit_budget_comes_from_schedule_without_io(self, dial_client_cls):
        resolution = await resolve_budget(CTX, CREDS, make_properties(dial={"budget": "team-a"}))

        assert resolution == BudgetResolution(budget="team-a", source=BudgetSource.SCHEDULE)
        dial_client_cls.assert_not_called()


_DEFAULT_PATH = "/v1/files/{user_bucket}/.client_data/.user-config.json"


@pytest.fixture
def settings(mocker):
    settings = mocker.MagicMock(dial_url="https://dial.example.com", user_preferences_path=_DEFAULT_PATH)
    mocker.patch("src.worker.budget.get_settings", return_value=settings)
    return settings


@pytest.fixture
def provider(mocker):
    return mocker.patch("src.worker.budget.HttpClientProvider")


@pytest.fixture
def prefs_client(mocker, dial_client_cls, settings, provider):
    client = mocker.MagicMock()
    client.get_bucket = mocker.AsyncMock(return_value="bkt-1")
    client.get_user_preferences = mocker.AsyncMock(return_value=None)
    dial_client_cls.return_value = client
    return client


_OPT_IN_STATES = [{}, {"budget": None}]


@pytest.mark.parametrize("dial", _OPT_IN_STATES)
class TestResolveBudgetFromUserPreferences:
    async def test_valid_preference_is_used(self, prefs_client, dial):
        prefs_client.get_user_preferences.return_value = {"scheduler": {"budget": "team-b"}}

        resolution = await resolve_budget(CTX, CREDS, make_properties(dial=dial))

        assert resolution == BudgetResolution(budget="team-b", source=BudgetSource.USER_PREFERENCES)
        prefs_client.get_bucket.assert_awaited_once_with(CREDS)

    async def test_missing_file_means_no_budget(self, prefs_client, dial):
        prefs_client.get_user_preferences.return_value = None

        resolution = await resolve_budget(CTX, CREDS, make_properties(dial=dial))

        assert resolution == BudgetResolution(budget=None, source=BudgetSource.NONE)

    @pytest.mark.parametrize("prefs", [{}, {"scheduler": None}, {"scheduler": {}}, {"scheduler": {"budget": None}}])
    async def test_unset_preference_means_no_budget_without_warning(self, prefs_client, dial, prefs):
        prefs_client.get_user_preferences.return_value = prefs

        with structlog.testing.capture_logs() as logs:
            resolution = await resolve_budget(CTX, CREDS, make_properties(dial=dial))

        assert resolution == BudgetResolution(budget=None, source=BudgetSource.NONE)
        assert not [log for log in logs if log["event"] == "user_preferences_budget_invalid"]

    @pytest.mark.parametrize(
        ("prefs", "value_type"),
        [
            ({"scheduler": "x"}, "str"),
            ({"scheduler": {"budget": 5}}, "int"),
            ({"scheduler": {"budget": ""}}, "str"),
            ({"scheduler": {"budget": " a"}}, "str"),
        ],
    )
    async def test_invalid_preference_is_ignored_with_warning(self, prefs_client, dial, prefs, value_type):
        prefs_client.get_user_preferences.return_value = prefs

        with structlog.testing.capture_logs() as logs:
            resolution = await resolve_budget(CTX, CREDS, make_properties(dial=dial))

        assert resolution == BudgetResolution(budget=None, source=BudgetSource.NONE)
        warnings = [log for log in logs if log["event"] == "user_preferences_budget_invalid"]
        assert len(warnings) == 1
        assert warnings[0]["log_level"] == "warning"
        assert warnings[0]["run_id"] == CTX.run_id
        assert warnings[0]["schedule_id"] == CTX.schedule_id
        assert warnings[0]["value_type"] == value_type
        assert "value" not in warnings[0]

    async def test_bucket_is_percent_encoded_in_path(self, prefs_client, dial):
        prefs_client.get_bucket.return_value = "a b/c"

        await resolve_budget(CTX, CREDS, make_properties(dial=dial))

        prefs_client.get_user_preferences.assert_awaited_once_with(
            CREDS, "/v1/files/a%20b%2Fc/.client_data/.user-config.json"
        )

    async def test_custom_path_setting_is_honored(self, prefs_client, settings, dial):
        settings.user_preferences_path = "/v1/files/{user_bucket}/custom/prefs.json"

        await resolve_budget(CTX, CREDS, make_properties(dial=dial))

        prefs_client.get_user_preferences.assert_awaited_once_with(CREDS, "/v1/files/bkt-1/custom/prefs.json")

    async def test_bucket_failure_raises_budget_resolution_error(self, prefs_client, dial):
        prefs_client.get_bucket.side_effect = DialServiceError("bucket request failed", status_code=500)

        with pytest.raises(BudgetResolutionError) as excinfo:
            await resolve_budget(CTX, CREDS, make_properties(dial=dial))

        assert excinfo.value.status_code == 500
        prefs_client.get_user_preferences.assert_not_awaited()

    async def test_preferences_failure_raises_budget_resolution_error(self, prefs_client, dial):
        prefs_client.get_user_preferences.side_effect = DialServiceError(
            "user preferences request failed", status_code=503, response_body="x"
        )

        with pytest.raises(BudgetResolutionError) as excinfo:
            await resolve_budget(CTX, CREDS, make_properties(dial=dial))

        assert str(excinfo.value) == "user preferences request failed"
        assert excinfo.value.status_code == 503
        assert excinfo.value.response_body == "x"

    async def test_uses_run_http_client_when_set(self, prefs_client, dial_client_cls, provider, mocker, dial):
        http_client = mocker.MagicMock(spec=httpx.AsyncClient)
        ctx = RunContext(run_id="run-b-1", schedule_id="sched-b-1", http_client=http_client)

        await resolve_budget(ctx, CREDS, make_properties(dial=dial))

        dial_client_cls.assert_called_once_with(http_client, "https://dial.example.com")
        provider.assert_not_called()

    async def test_falls_back_to_worker_http_client(self, prefs_client, dial_client_cls, provider, dial):
        await resolve_budget(CTX, CREDS, make_properties(dial=dial))

        dial_client_cls.assert_called_once_with(provider.return_value.client, "https://dial.example.com")

    async def test_looked_up_bucket_is_cached_on_run_context(self, prefs_client, dial):
        ctx = RunContext(run_id="run-b-1", schedule_id="sched-b-1")

        await resolve_budget(ctx, CREDS, make_properties(dial=dial))

        assert ctx.user_bucket == "bkt-1"

    async def test_cached_bucket_is_reused_without_lookup(self, prefs_client, dial):
        ctx = RunContext(run_id="run-b-1", schedule_id="sched-b-1", user_bucket="cached")

        await resolve_budget(ctx, CREDS, make_properties(dial=dial))

        prefs_client.get_bucket.assert_not_awaited()
        prefs_client.get_user_preferences.assert_awaited_once_with(
            CREDS, "/v1/files/cached/.client_data/.user-config.json"
        )

    async def test_slow_lookups_time_out_as_budget_resolution_error(self, prefs_client, mocker, dial):
        mocker.patch("src.worker.budget.BUDGET_RESOLUTION_TIMEOUT_SECONDS", 0.01)

        async def _hang(*_args):
            await asyncio.sleep(10)

        prefs_client.get_user_preferences.side_effect = _hang

        with pytest.raises(BudgetResolutionError, match="timed out after 0.01s") as excinfo:
            await resolve_budget(CTX, CREDS, make_properties(dial=dial))

        assert excinfo.value.status_code is None
        assert excinfo.value.response_body is None
