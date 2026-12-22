from datetime import UTC, datetime
import re
from typing import Any, NamedTuple
from urllib.parse import unquote

from src.lib.clients.dial_client import DialClient
from src.lib.constants import (
    APPLICATION_DEPLOYMENT_PREFIX,
    CONVERSATION_FILE_NAME_MAX_BYTES,
    CONVERSATION_ID_PREFIX,
    CONVERSATION_NAME_SEPARATOR,
    CONVERSATION_TITLE_FALLBACK,
    SCHEDULER_CONVERSATION_FOLDER,
)
from src.lib.exceptions.errors import ConversationCreationError
from src.lib.schemas.conversation import (
    ConversationBuildInput,
    ConversationLocation,
    DialConversation,
    DialMessage,
    DialModel,
)
from src.lib.schemas.credentials import OboCredentials
from src.lib.schemas.run import RunContext
from src.lib.schemas.schedule import ScheduleProperties
from src.lib.settings import get_settings
from src.lib.utils.logging import logger
from src.worker.bucket import get_run_bucket
from src.worker.clients import HttpClientProvider


def _payload_temperature(properties: ScheduleProperties) -> float:
    """Return the temperature from the payload, or ``1`` when not provided."""
    value = properties.payload.get("temperature")
    return value if isinstance(value, (int, float)) else 1


def _assistant_message(result: dict[str, Any]) -> dict[str, Any]:
    """Return the assistant message dict from an assembled completion result."""
    completion = result.get("result", {})
    choices = completion.get("choices", []) if isinstance(completion, dict) else []
    if choices and isinstance(choices[0], dict):
        message = choices[0].get("message", {})
        if isinstance(message, dict):
            return message
    return {}


def _build_history_messages(
    properties: ScheduleProperties, model: DialModel, settings: dict[str, Any]
) -> list[DialMessage]:
    """Return all payload messages as DialMessage objects in original order."""
    return [
        DialMessage(
            role=msg["role"],
            content=msg.get("content", "") if isinstance(msg.get("content"), str) else "",
            model=model,
            settings=settings,
        )
        for msg in properties.payload.get("messages", [])
        if isinstance(msg, dict) and msg.get("role")
    ]


# C0 and C1 control characters, and the Unicode direction marks that can spoof how a name reads.
_CONTROL_CHARS = r"\x00-\x1f\x7f-\x9f"
_DIRECTION_MARKS = r"\u200e\u200f\u202a-\u202e\u2066-\u2069"
# DIAL Chat's set of characters forbidden in a conversation name (``DIAL_ENTITY_NAME_FORBIDDEN_CHARS_RE`` in
# ai-dial-chat), extended to every control character: DIAL Core refuses anything up to 0x1F in a path segment and
# DIAL Chat's title lookup refuses every control character.
_TITLE_FORBIDDEN_CHARS = re.compile(r'[:;,=/\\{}%&"' + _CONTROL_CHARS + _DIRECTION_MARKS + "]")
# What a deployment part may not carry: characters DIAL Core refuses in a path segment, ``\``, and ``%``, which
# DIAL Chat decodes a second time when it re-encodes a conversation path.
_SEGMENT_FORBIDDEN_CHARS = re.compile(r'[/\\%{}"' + _CONTROL_CHARS + _DIRECTION_MARKS + "]")
# Whitespace JavaScript's trim() removes and str.strip() keeps: U+FEFF, the byte-order mark.
_LEADING_WHITESPACE = re.compile(r"^[\s\ufeff]+")
_TRAILING_WHITESPACE = re.compile(r"[\s\ufeff]+$")


class _Title(NamedTuple):
    """A conversation title and how it was derived from the schedule's display name."""

    text: str
    truncated: bool
    fallback: bool


def _deployment_location(deployment_id: str) -> tuple[str, str]:
    """Split a deployment id into its folder prefix and its final name part.

    DIAL never percent-encodes a deployment id's separators into a single segment; it lets them
    stay real folders. ``applications/{bucket}/{app name}`` therefore contributes the folder path
    ``applications/{bucket}`` and the name part ``{app name}``. A model deployment id has no
    separator, so it yields an empty folder path and itself as the name part — one rule, no
    branching by deployment kind.

    Args:
        deployment_id: The deployment id configured on the schedule.

    Returns:
        ``(folder_path, name_part)``; ``folder_path`` is empty when the id has no separator.
    """
    prefix, separator, last = deployment_id.rpartition("/")
    return (prefix if separator else "", last)


def _deployment_name_part(deployment_id: str) -> str:
    """Return the deployment's part of the conversation file name.

    It is the final segment of the id configured on the schedule (its folder segments live in the path
    instead), never an application's resolved reference. A deployment id is not user text and may carry
    characters a title may not (``:`` in ``anthropic.claude-v1:0``), so only what a stored path segment
    cannot hold is replaced, by ``_``. Real deployment ids contain none of it.
    """
    _, deployment_name = _deployment_location(deployment_id)
    return _SEGMENT_FORBIDDEN_CHARS.sub("_", deployment_name)


def _truncate_utf8(value: str, max_bytes: int) -> str:
    """Cut ``value`` to at most ``max_bytes`` UTF-8 bytes without splitting a character."""
    encoded = value.encode("utf-8")
    if len(encoded) <= max_bytes:
        return value
    # Only the last character can be cut in half; "ignore" drops that partial byte sequence.
    return encoded[:max_bytes].decode("utf-8", errors="ignore")


def _trim_end(value: str) -> str:
    """Strip trailing whitespace the way JavaScript's ``trimEnd()`` does."""
    return _TRAILING_WHITESPACE.sub("", value)


def _clean_title(text: str, max_bytes: int) -> tuple[str, bool]:
    """Apply DIAL Chat's title rule to ``text``; return the title and whether it had to be cut.

    Forbidden characters become spaces, the result is trimmed, cut to ``max_bytes``, and stripped of
    trailing dots and then trailing whitespace -- the steps and their order of ``prepareEntityName`` in
    ai-dial-chat, so a scheduler title reads and validates like one DIAL Chat wrote.
    """
    cleaned = _trim_end(_LEADING_WHITESPACE.sub("", _TITLE_FORBIDDEN_CHARS.sub(" ", text)))
    cut = _truncate_utf8(cleaned, max_bytes)
    return _trim_end(cut.rstrip(".")), cut != cleaned


def _title_report(location: ConversationLocation) -> _Title:
    """Derive the conversation title for ``location`` and record how it differs from the display name."""
    used_bytes = (
        len(_deployment_name_part(location.deployment_id).encode("utf-8"))
        + len(location.run_id.encode("utf-8"))
        + 2 * len(CONVERSATION_NAME_SEPARATOR)
    )
    budget = max(0, CONVERSATION_FILE_NAME_MAX_BYTES - used_bytes)
    title, truncated = _clean_title(location.display_name, budget)
    # With no bytes left the fallback cannot fit either, so the name is reported as cut, not replaced.
    if title or budget == 0:
        return _Title(title, truncated, fallback=False)
    fallback_title, _ = _clean_title(CONVERSATION_TITLE_FALLBACK, budget)
    return _Title(fallback_title, truncated, fallback=True)


def conversation_title(location: ConversationLocation) -> str:
    """Return the title of the run's conversation: its file-name title and its stored ``name``.

    The schedule's display name is free text, but the title is part of a DIAL storage path that DIAL Core
    and DIAL Chat must both accept. So it follows DIAL Chat's own rule for conversation names: characters
    DIAL Chat forbids (``: ; , = / \\ { } % & "``, control characters, Unicode direction marks) become
    spaces, the result is trimmed and cut so the whole file name fits
    ``CONVERSATION_FILE_NAME_MAX_BYTES``, trailing dots are dropped, and ``CONVERSATION_TITLE_FALLBACK``
    stands in for a name with nothing usable left. The schedule's own display name is never changed.

    Args:
        location: The run's conversation location (display name, deployment and run id).

    Returns:
        The title; empty only when the deployment part leaves no bytes for it.
    """
    return _title_report(location).text


def _conversation_leaf(location: ConversationLocation) -> str:
    """Return the final storage path segment ``{deployment-name}__{title}__{run-id}``.

    This is the conversation's address: the run id keeps every run of a schedule at its own path, and
    the deployment part keeps two schedules targeting different deployments apart. Nothing is
    percent-escaped -- DIAL Chat decodes a conversation path once more before re-encoding it, so an
    escape stored in a name would make the conversation unaddressable -- and every part is free of
    characters a stored path segment cannot carry.
    """
    segments = (_deployment_name_part(location.deployment_id), conversation_title(location), location.run_id)
    return CONVERSATION_NAME_SEPARATOR.join(segments)


def conversation_resource_path(location: ConversationLocation) -> str:
    """Return the conversation storage path (``{bucket}/{folder...}/{name}``).

    This is the resource path DIAL uses to store and address the conversation, without the
    ``conversations/`` prefix. It carries raw, unescaped characters; ``DialClient`` percent-encodes
    each segment when it builds the request URL. The deployment id's own folder segments are nested
    under the schedule folder, and the final segment is the conversation name. The document's
    ``id`` and ``folderId`` are derived from it.
    """
    deployment_folder, _ = _deployment_location(location.deployment_id)
    segments = [location.bucket, SCHEDULER_CONVERSATION_FOLDER, location.schedule_id]
    if deployment_folder:
        segments.append(deployment_folder)
    segments.append(_conversation_leaf(location))
    return "/".join(segments)


def deployment_kind(deployment_id: str) -> str:
    """Return ``"application"`` for an ``applications/...`` deployment id, otherwise ``"model"``."""
    return "application" if deployment_id.startswith(APPLICATION_DEPLOYMENT_PREFIX) else "model"


def conversation_id_for(location: ConversationLocation) -> str:
    """Return the addressable conversation id (``conversations/{resource path}``) for a location.

    The single source for the ``X-CONVERSATION-ID`` header value, the stored document ``id`` and
    the PUT target, so the three can never drift apart.

    Args:
        location: The run's resolved conversation location.

    Returns:
        The conversation id, raw (not percent-encoded).
    """
    return f"{CONVERSATION_ID_PREFIX}{conversation_resource_path(location)}"


def build_conversation(
    properties: ScheduleProperties, result: dict[str, Any], build_input: ConversationBuildInput
) -> DialConversation:
    """Build a DIAL conversation from a completed run.

    The full message history from the schedule payload is included (system prompt goes
    into ``DialConversation.prompt``; all other messages become ``DialMessage`` entries).
    The assembled assistant response is appended last. The document's ``name`` is the conversation
    title (see ``conversation_title``); the three-part ``{deployment}__{title}__{run-id}`` form is the
    storage path leaf.

    Args:
        properties: The run's schedule properties (source of messages, temperature).
        result: The stored run result (assembled completion under ``result``).
        build_input: Resolved deployment id (path-facing) and model id (document-facing),
            storage bucket, and run/schedule ids.

    Returns:
        The assembled conversation document.
    """
    model = DialModel(id=build_input.model_id)
    temperature = _payload_temperature(properties)
    settings: dict[str, Any] = {"prompt": "", "selectedAddons": [], "temperature": temperature}

    history = _build_history_messages(properties, model, settings)

    assistant = _assistant_message(result)
    custom_content = assistant.get("custom_content")
    response_id = assistant.get("responseId") or assistant.get("id")
    assistant_message = DialMessage(
        role="assistant",
        content=assistant.get("content") or "",
        model=model,
        custom_content=custom_content if isinstance(custom_content, dict) else None,
        responseId=response_id if isinstance(response_id, str) else None,
        settings=settings,
    )

    # The same title as in the path leaf: DIAL Chat shows the leaf's title, and keeping the stored name
    # equal to it means the list and the opened conversation never disagree. It carries no deployment or
    # run id; runs stay distinguishable through the storage path, which keeps the three-part leaf.
    name = conversation_title(build_input)
    conversation_id = conversation_id_for(build_input)
    folder_id = conversation_id.rsplit("/", 1)[0]

    return DialConversation(
        id=conversation_id,
        name=name,
        model=model,
        temperature=temperature,
        folderId=folder_id,
        messages=[*history, assistant_message],
        updatedAt=int(datetime.now(UTC).timestamp() * 1000),
    )


async def resolve_conversation_location(
    ctx: RunContext, credentials: OboCredentials, properties: ScheduleProperties
) -> ConversationLocation:
    """Resolve where a run's conversation will live, before the target request is sent.

    Combines the schedule's display name (recorded on ``ctx`` by credential resolution, so the
    schedule is not read again) with the owner's bucket, so the conversation id can be sent as
    ``X-CONVERSATION-ID`` on every attempt and the conversation saved at that same location after
    the run. Raises ``ConversationCreationError`` when any input is missing, or ``DialServiceError``
    from the bucket lookup; the caller treats both as non-fatal.

    Args:
        ctx: The run context (run/schedule ids and the schedule's display name).
        credentials: The run owner's on-behalf-of credentials.
        properties: The run's schedule properties (source of ``payload.model``).

    Returns:
        The run's conversation location.

    Raises:
        ConversationCreationError: On an unusable ``payload.model`` or a display name that was not
            recorded.
        DialServiceError: On a failed bucket lookup.
    """
    raw_deployment = properties.payload.get("model")
    # payload is dict[str, Any] and this value is path-facing, so a non-string would otherwise
    # surface as an opaque AttributeError/TypeError instead of naming the offending field.
    if not isinstance(raw_deployment, str) or not raw_deployment:
        raise ConversationCreationError("payload.model must be a non-empty string to create a conversation")

    # DIAL hands out application deployment ids in their URL form, already percent-encoded
    # ("applications/{bucket}/Planning%20Assistant__0.0.1"). Everything downstream -- the name parts
    # and the resource path -- works on raw names and is escaped once by DialClient, so the id is
    # decoded back to its raw form here. Skipping this escapes the id twice: the application lookup
    # asks for "Planning%2520Assistant__0.0.1" and 404s, and the conversation is stored under the
    # literal escapes instead of its name. Model deployment ids carry no escapes, so this is a no-op
    # for them.
    deployment = unquote(raw_deployment)

    if ctx.schedule_display_name is None:
        raise ConversationCreationError(f"schedule display name not loaded: {ctx.schedule_id}")

    client = DialClient(ctx.http_client or HttpClientProvider().client, get_settings().dial_url)
    bucket = await get_run_bucket(ctx, client, credentials)
    location = ConversationLocation(
        deployment_id=deployment,
        bucket=bucket,
        schedule_id=ctx.schedule_id,
        run_id=ctx.run_id,
        display_name=ctx.schedule_display_name,
    )
    title = _title_report(location)
    if title.text != location.display_name:
        # Flags only: the display name and the title are user text and stay out of the logs.
        logger.info(
            "conversation_title_sanitized",
            run_id=ctx.run_id,
            schedule_id=ctx.schedule_id,
            truncated=title.truncated,
            fallback=title.fallback,
        )
    return location


async def create_run_conversation(
    ctx: RunContext, credentials: OboCredentials, properties: ScheduleProperties, result: dict[str, Any]
) -> str:
    """Create a DIAL conversation for a completed chat completion run.

    Saves the conversation at the location resolved before the run (``ctx.conversation_location``),
    so its id matches the ``X-CONVERSATION-ID`` the target request carried. For applications the
    underlying model reference is resolved here, since it is only recorded inside the document; the
    storage path stays keyed on the deployment configured on the schedule. Raises
    ``ConversationCreationError`` on any failure; the caller treats this as non-fatal.

    Args:
        ctx: The run context carrying the resolved conversation location.
        credentials: The run owner's on-behalf-of credentials.
        properties: The run's schedule properties.
        result: The stored run result.

    Returns:
        The addressable DIAL conversation id (``conversations/...``) of the created conversation.
    """
    location = ctx.conversation_location
    if location is None:
        # Callers skip conversation creation without a location; this guards direct use.
        raise ConversationCreationError("conversation location not resolved")

    client = DialClient(ctx.http_client or HttpClientProvider().client, get_settings().dial_url)
    kind = deployment_kind(location.deployment_id)
    logger.info("conversation_create_start", run_id=ctx.run_id, schedule_id=ctx.schedule_id, deployment_kind=kind)

    # Applications are still resolved to their underlying model reference: the reference is what
    # the conversation document records as its model, so the chat UI reopens the conversation
    # exactly as before. It is excluded from the storage path only -- see _conversation_leaf.
    if kind == "application":
        details = await client.get_application(credentials, location.deployment_id)
        model_id = details.reference
    else:
        model_id = location.deployment_id

    build_input = ConversationBuildInput(**location.model_dump(), model_id=model_id)
    conversation = build_conversation(properties, result, build_input)
    # Derived from the document rather than recomputed, so the PUT target and the stored id can
    # never drift apart.
    resource_path = conversation.id.removeprefix(CONVERSATION_ID_PREFIX)
    await client.put_conversation(credentials=credentials, path=resource_path, conversation=conversation)
    logger.info("conversation_create_succeeded", run_id=ctx.run_id, schedule_id=ctx.schedule_id)
    return conversation.id
