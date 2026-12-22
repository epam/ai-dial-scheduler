from typing import Any

import httpx
from openai import APIStatusError, AsyncAzureOpenAI, OpenAIError

from src.lib.constants import USER_AGENT_HEADER
from src.lib.exceptions.errors import ScheduleRunError
from src.lib.schemas.credentials import OboCredentials
from src.lib.schemas.run import RunContext
from src.lib.schemas.schedule import ScheduleProperties
from src.lib.utils.dial import strip_bearer_prefix
from src.lib.utils.logging import logger
from src.lib.utils.user_agent import get_user_agent
from src.worker.clients import HttpClientProvider
from src.worker.executors.base import build_target_headers, build_timeout, iterate_with_idle_timeout, sdk_extra_headers


class ResponsesExecutor:
    async def execute(
        self, ctx: RunContext, credentials: OboCredentials, properties: ScheduleProperties
    ) -> dict[str, Any]:
        # AsyncAzureOpenAI emits the auth header from api_key; pass the per-user OBO value,
        # stripping a leading "Bearer " (OAUTH-type services) so only the raw token is sent.
        api_key = strip_bearer_prefix(credentials.header_value.get_secret_value())
        try:
            # The Responses API is invoked against the base URL (e.g. ".../openai/v1/") with the
            # model supplied in the payload — unlike chat completion's per-deployment URL path.
            # The SDK appends "/responses" to base_url, so properties.target_url must be that base URL.
            http_client = ctx.http_client or HttpClientProvider().client
            client = AsyncAzureOpenAI(
                base_url=properties.target_url,
                api_key=api_key,
                api_version=properties.api_version,
                http_client=http_client,
                # The SDK sets its own User-Agent per request, overriding the http client's default.
                default_headers={USER_AGENT_HEADER: get_user_agent()},
            )
            # ``stream`` is controlled by DIAL via the payload flag (defaults to False). When
            # streaming, ``.stream()`` assembles a single Response via ``get_final_response()``;
            # otherwise ``.create()`` returns one directly. Either way the stored result shape
            # is identical.
            create_kwargs: dict[str, Any] = {
                **properties.payload,
                "extra_headers": build_target_headers(sdk_extra_headers(credentials, properties), ctx.resolved_budget),
            }
            create_kwargs.pop("stream", None)
            timeout = build_timeout(http_client, ctx.effective_timeout)
            if timeout is not None:
                create_kwargs["timeout"] = timeout
            if properties.is_streaming:
                async with client.responses.stream(**create_kwargs) as stream:
                    # Inactivity is bounded per event: the read phase cannot detect a target
                    # that has stopped making progress while heartbeat pings keep arriving.
                    async for stream_event in iterate_with_idle_timeout(aiter(stream), ctx.effective_idle_timeout, ctx):
                        # Event type discriminator only — never the streamed content, which may be sensitive.
                        logger.debug("stream_event", run_id=ctx.run_id, event_type=getattr(stream_event, "type", None))
                    result = await stream.get_final_response()
            else:
                result = await client.responses.create(**create_kwargs)
            return {"result": result.model_dump()}
        except APIStatusError as exc:
            raise ScheduleRunError(
                str(exc), schedule_id=ctx.schedule_id, run_id=ctx.run_id, status_code=exc.status_code
            ) from exc
        # Deliberately narrow: SDK/transport failures and payload-shape errors (``payload`` is
        # free-form, so a bad key raises TypeError and a bad value ValueError) are remote/user
        # faults and become run errors. Anything else is a bug in this service and must escape
        # to the job boundary, which logs it at error level with a traceback.
        except (OpenAIError, httpx.TransportError, TypeError, ValueError) as exc:
            raise ScheduleRunError(str(exc), schedule_id=ctx.schedule_id, run_id=ctx.run_id) from exc
