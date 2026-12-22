import asyncio
from enum import StrEnum
from typing import Any
from urllib.parse import quote

from pydantic import BaseModel

from src.lib.clients.dial_client import DialClient
from src.lib.constants import (
    BUDGET_RESOLUTION_TIMEOUT_SECONDS,
    USER_PREFERENCES_BUDGET_KEY,
    USER_PREFERENCES_SCHEDULER_KEY,
)
from src.lib.exceptions.errors import BudgetResolutionError, DialServiceError
from src.lib.schemas.credentials import OboCredentials
from src.lib.schemas.run import RunContext
from src.lib.schemas.schedule import ScheduleProperties, is_valid_budget
from src.lib.settings import get_settings
from src.lib.utils.logging import logger
from src.worker.bucket import get_run_bucket
from src.worker.clients import HttpClientProvider


class BudgetSource(StrEnum):
    """Where a run's DIAL budget came from; logged only, never persisted."""

    SCHEDULE = "schedule"
    USER_PREFERENCES = "user_preferences"
    NONE = "none"


class BudgetResolution(BaseModel):
    """Outcome of resolving a run's DIAL budget.

    Attributes:
        budget: The value sent as the DIAL budget header, or ``None`` for no header.
        source: Where ``budget`` came from.
    """

    budget: str | None
    source: BudgetSource


_NO_BUDGET = BudgetResolution(budget=None, source=BudgetSource.NONE)


async def resolve_budget(
    ctx: RunContext, credentials: OboCredentials, properties: ScheduleProperties
) -> BudgetResolution:
    """Resolve the DIAL budget for one run of a schedule.

    - No ``dial`` section: no budget, no I/O.
    - ``dial.budget`` set: that value, no I/O.
    - Otherwise the owner's DIAL user preference ``scheduler.budget`` is read with the owner's
      credentials, bounded by ``BUDGET_RESOLUTION_TIMEOUT_SECONDS`` overall. The bucket is cached on
      ``ctx`` so conversation location reuses it. A missing file or unset value means no budget; an
      invalid value is ignored with a warning (the value itself is never logged).

    Args:
        ctx: The run's context; its ``http_client`` is used when set.
        credentials: The owner's on-behalf-of credentials.
        properties: The stored schedule properties.

    Returns:
        The resolved budget and its source.

    Raises:
        BudgetResolutionError: The bucket or preferences lookup failed for any other reason, or the
            lookups exceeded ``BUDGET_RESOLUTION_TIMEOUT_SECONDS``.
    """
    dial = properties.dial
    if dial is None:
        return _NO_BUDGET
    if dial.budget is not None:
        return BudgetResolution(budget=dial.budget, source=BudgetSource.SCHEDULE)

    preferences = await _read_user_preferences(ctx, credentials)
    if preferences is None:
        return _NO_BUDGET

    scheduler_section = preferences.get(USER_PREFERENCES_SCHEDULER_KEY)
    if scheduler_section is None:
        return _NO_BUDGET
    if not isinstance(scheduler_section, dict):
        _warn_invalid(ctx, scheduler_section)
        return _NO_BUDGET

    value = scheduler_section.get(USER_PREFERENCES_BUDGET_KEY)
    if value is None:
        return _NO_BUDGET
    if not is_valid_budget(value):
        _warn_invalid(ctx, value)
        return _NO_BUDGET
    return BudgetResolution(budget=value, source=BudgetSource.USER_PREFERENCES)


async def _read_user_preferences(ctx: RunContext, credentials: OboCredentials) -> dict[str, Any] | None:
    settings = get_settings()
    client = DialClient(ctx.http_client or HttpClientProvider().client, settings.dial_url)
    try:
        async with asyncio.timeout(BUDGET_RESOLUTION_TIMEOUT_SECONDS):
            bucket = await get_run_bucket(ctx, client, credentials)
            path = settings.user_preferences_path.format(user_bucket=quote(bucket, safe=""))
            return await client.get_user_preferences(credentials, path)
    except DialServiceError as exc:
        raise BudgetResolutionError(str(exc), status_code=exc.status_code, response_body=exc.response_body) from exc
    except TimeoutError as exc:
        raise BudgetResolutionError(f"budget resolution timed out after {BUDGET_RESOLUTION_TIMEOUT_SECONDS}s") from exc


def _warn_invalid(ctx: RunContext, value: object) -> None:
    logger.warning(
        "user_preferences_budget_invalid",
        run_id=ctx.run_id,
        schedule_id=ctx.schedule_id,
        value_type=type(value).__name__,
    )
