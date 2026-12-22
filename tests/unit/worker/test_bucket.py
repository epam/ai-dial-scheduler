"""Unit tests for the per-run DIAL bucket cache."""

from pydantic import SecretStr
import pytest

from src.lib.exceptions.errors import DialServiceError
from src.lib.schemas.credentials import OboCredentials
from src.lib.schemas.run import RunContext
from src.worker.bucket import get_run_bucket


CREDS = OboCredentials(header_name="Api-Key", header_value=SecretStr("obo-token"))


@pytest.fixture
def client(mocker):
    client = mocker.MagicMock()
    client.get_bucket = mocker.AsyncMock(return_value="bkt-1")
    return client


class TestGetRunBucket:
    async def test_looks_up_and_caches_bucket(self, client):
        ctx = RunContext(run_id="r", schedule_id="s")

        assert await get_run_bucket(ctx, client, CREDS) == "bkt-1"

        assert ctx.user_bucket == "bkt-1"
        client.get_bucket.assert_awaited_once_with(CREDS)

    async def test_second_call_reuses_cached_bucket(self, client):
        ctx = RunContext(run_id="r", schedule_id="s")

        await get_run_bucket(ctx, client, CREDS)
        assert await get_run_bucket(ctx, client, CREDS) == "bkt-1"

        client.get_bucket.assert_awaited_once()

    async def test_preset_bucket_skips_lookup(self, client):
        ctx = RunContext(run_id="r", schedule_id="s", user_bucket="cached")

        assert await get_run_bucket(ctx, client, CREDS) == "cached"

        client.get_bucket.assert_not_awaited()

    async def test_failed_lookup_propagates_and_caches_nothing(self, client):
        client.get_bucket.side_effect = DialServiceError("bucket request failed", status_code=503)
        ctx = RunContext(run_id="r", schedule_id="s")

        with pytest.raises(DialServiceError):
            await get_run_bucket(ctx, client, CREDS)

        assert ctx.user_bucket is None
