from src.lib.clients.dial_client import DialClient
from src.lib.schemas.credentials import OboCredentials
from src.lib.schemas.run import RunContext


async def get_run_bucket(ctx: RunContext, client: DialClient, credentials: OboCredentials) -> str:
    """Return the run owner's DIAL bucket, looking it up at most once per run.

    Budget resolution and conversation location both need the bucket; caching it on the run's
    context avoids a second ``/v1/bucket`` call. The cache lives only as long as the run, so it
    never goes stale across runs.

    Args:
        ctx: The run's context; ``user_bucket`` is read and set.
        client: The DIAL client used when the bucket is not cached yet.
        credentials: The owner's on-behalf-of credentials.

    Returns:
        The owner's bucket id.

    Raises:
        DialServiceError: The bucket lookup failed.
    """
    if ctx.user_bucket is None:
        ctx.user_bucket = await client.get_bucket(credentials)
    return ctx.user_bucket
