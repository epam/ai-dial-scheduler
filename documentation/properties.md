API field `properties`, reflected by `schedules.kwargs` and equal to the actual
kwargs passed to `scheduler.add_job()`.

Represents the task run configuration and has the following structure:
{
    "target_type": "chat_completion|responses|rest|sse",
    "method": "POST|PUT|GET|null",
    "url": "http://example.com/some",
    "payload": {"model": "gpt-4", "messages": [{"role": "user", "content": "some"}]},
    "extra_headers": {"tenant_id": "hcscd"},
    "api_version": "str|null",
    "create_conversation": "bool",
    "timeout": "number|null",
    "idle_timeout": "number|null",
    "retry": {"interval_sequence": [2, 5], "retryable_errors": [500, 502]},
    "dial": {"budget": "str|null"} | null
}

The structure is restricted by the API, which is the only place where changes may
occur; it is not enforced by the database.

- `target_type` — type: enum, one of the values listed above. Used for execution-logic branching.
  `responses` behaves like `chat_completion` (same validation rules) but invokes the DIAL/OpenAI
  Responses API (a single `input`/`instructions` request) instead of the Chat Completions API.
- `method` — type: nullable enum, one of the values listed above. Not used for chat completion or responses.
- `url` — type: nullable str in the API, always a str once stored. Required for rest and sse. For
  chat completion and responses it is optional: when omitted or null the API sets it to
  `{DIAL_URL}/openai/` (chat completion) or `{DIAL_URL}/openai/v1` (responses) before storing.
  For these two types the value is a base URL passed to the SDK as-is; the SDK
  appends the endpoint path (`/chat/completions` or `/responses`). The exact base depends on the
  DIAL deployment — typically `.../openai/` for a DIAL Core proxy or
  `.../openai/deployments/{name}` when pointing at a specific deployment. The model/deployment is
  not encoded in the URL path — it is supplied via `payload.model`.
  If the deployment sets `ALLOWED_TARGET_HOSTS` (see the README), the URL's host must be on that
  list or have the `DIAL_URL` origin (same scheme, host and port): create/update is rejected with 422 otherwise, and a stored
  schedule whose host is no longer allowed fails each run with `result.stage == "target_host"`.
  Redirects returned by a target are never followed.
- `payload` — type: json. For chat completion and responses, the "stream" field is extracted if
  present, defaulting to false. When `stream` is true the executor uses the streaming SDK call and
  assembles the final result; otherwise (the default) it uses the non-streaming `.create()` call.
  Either way the stored result shape is identical. For both chat completion and responses,
  `payload.model` is required — it identifies the deployment, since the base URL carries no
  deployment path segment.
- `extra_headers` — type: dict[str, str]. The injected per-user auth header (resolved from the
  schedule's `service_id` via DIAL's on-behalf-of credentials, applied as `header_name:
  header_value`) always overrides any same-named entry in `extra_headers` — callers cannot use
  `extra_headers` to override or bypass the authenticated identity a schedule runs as. The match
  ignores case, and for `chat_completion`/`responses` caller `api-key` and `Authorization` entries
  are dropped too, since the SDK sends the OBO value itself. A
  `User-Agent` entry (any casing) is ignored: every run is sent with
  `User-Agent: ai-dial-scheduler/<version>` so scheduler traffic stays identifiable. For
  `chat_completion` with `create_conversation: true` the scheduler's own `X-CONVERSATION-ID` takes
  precedence over an `X-CONVERSATION-ID` entry (any casing); otherwise such an entry is sent as is.
- `api_version` — type: nullable str. Required for chat completion and responses.
- `create_conversation` — type: bool, defaults to `false`. Only allowed for `target_type`
  `chat_completion`; setting it `true` for `responses`/`rest`/`sse` is rejected with a validation error. When
  `true`, a successful run's prompt and assembled response are saved as a DIAL conversation under
  the run owner's storage bucket, titled after the schedule's `display_name` (see the title rule below). The conversation's
  location is resolved once before the run (bounded to 10 seconds), and every attempt sends its id as
  `X-CONVERSATION-ID` (percent-encoded outside printable ASCII), so the run call and the saved
  conversation share one DIAL session. The header goes to the schedule's `url` whatever it points at,
  so a non-DIAL target receives the owner's bucket id and the conversation title. If the location cannot
  be resolved (e.g. the bucket lookup fails or times out), the header is omitted and the conversation
  is not saved for that run; if only the encoded id exceeds 4096 bytes, the header is omitted but the
  conversation is still saved. Failure to create the conversation is
  non-fatal and does not affect the run outcome. Recommended value for
  `chat_completion` schedules is `true` — the field's OpenAPI description says so, so MCP clients
  creating a schedule opt in unless the caller asked for runs not to be saved.
  Each successful run gets its own conversation; runs never share or extend one. The conversation
  holds the schedule's `payload.messages` followed by that run's assistant response only. It is
  stored at `{bucket}/.scheduler/{schedule_id}/[{deployment folders}/]{deployment}__{title}__{run_id}`,
  so all conversations of one schedule sit in the same folder, carry the same title, and differ
  only by the `run_id` in their path. See [Run isolation](#run-isolation).

  The **title** is the schedule's `display_name` made safe with DIAL Chat's own rule for conversation
  names, so DIAL Core stores the conversation and DIAL Chat can open and share it: every character
  DIAL Chat forbids in names — `: ; , = / \ { } % & "`, control characters and Unicode direction
  marks — becomes a space; the result is trimmed, cut on a character boundary so the whole file name
  fits 218 UTF-8 bytes (the limit of DIAL Core's file-system storage), and stripped of trailing dots
  and then trailing whitespace. A name with nothing usable left (`{}`, `..`) gets the title
  `Scheduled task`. Examples: `Report / Q4` → `Report   Q4`, `Sales: weekly {draft}` →
  `Sales  weekly  draft`. The title is also the conversation's stored name; the schedule's own
  `display_name` is never changed. In the `{deployment}` part only `/ \ % { } "`, control characters
  and direction marks are replaced, by `_` (real deployment ids contain none). Conversations saved
  before this rule keep their paths.
- `timeout` — type: nullable number, seconds, must be positive. The absolute ceiling on a single
  attempt, measured from the moment the request is built. It never resets while the attempt runs,
  so it is sized as a backstop against a run that never ends rather than as a routine bound. When
  omitted, the executing process supplies it: `*_HTTP_STREAMING_MAX_DURATION_SECONDS` (default
  3600) for a streaming target, `*_HTTP_MAX_DURATION_SECONDS` (default 600) otherwise. The longer
  ceiling is reserved for streaming because only a stream gives a progress signal that
  `idle_timeout` can watch; a non-streaming call is indistinguishable from a hung one at the
  transport layer, so total duration is its only instrument and must stay tighter.
  Enforced by the retry orchestrator via `asyncio.wait_for`.
- `idle_timeout` — type: nullable number, seconds, must be positive. The maximum gap between two
  consecutive stream events. It resets on every event, so it bounds inactivity rather than total
  duration, and must not exceed `timeout` when both are set. Applies to streaming targets only
  (`sse`, or `chat_completion`/`responses` with `payload.stream` true); it is accepted but inert
  for the rest. When omitted, the executing process's `*_HTTP_IDLE_TIMEOUT_SECONDS` applies
  (default 60).
  It is **not** an HTTP read timeout: it counts parsed events, because the DIAL SDK emits SSE
  heartbeat pings precisely when a response is idle and a transport-level bound would be reset by
  the very silence it is meant to detect.
- `retry` — type: nullable object. `interval_sequence` is a non-empty list of positive integer
  seconds whose length is the number of retries; `retryable_errors` is a non-empty list of HTTP
  status codes (100–599). A failed attempt is retried only when its status code is in that list.
  Timeouts of either kind carry no status code and are therefore always terminal.
- `dial` — type: nullable object, allowed for every `target_type`. Selects the DIAL budget each run
  is billed to:
  - omitted or `null` — no budget; no lookup is made;
  - `{"budget": "<value>"}` — every run is billed to `<value>`;
  - `{}` or `{"budget": null}` — at the start of each run the owner's DIAL user preferences file
    (`USER_PREFERENCES_PATH`, default `/v1/files/{user_bucket}/.client_data/.user-config.json`) is
    read with the owner's on-behalf-of credentials and `scheduler.budget` is used. A missing file or
    unset value means no budget; an invalid value is ignored with a warning; any other lookup
    failure fails the run at stage `budget` before the target is called.

  `budget` must be 1–256 printable ASCII characters (`0x20`–`0x7E`) with no leading or trailing
  whitespace; preference values are held to the same rule. The resolved budget is sent as
  `X-DIAL-BUDGET` on every attempt and replaces any `extra_headers` entry with that name in any
  letter case; the per-user auth header still takes precedence over both. It is resolved once per
  run, so a preference change applies from the next run. `dial` persists inside `schedules.kwargs`
  with no migration; schedules stored before it existed have no `dial` key and run without a budget.

Neither timeout is retryable, and neither requires a database migration — both persist inside the
existing `schedules.kwargs` JSONB. A ceiling expiry logs as `attempt_timed_out` and an idle expiry
as `attempt_idle_timed_out`, so the two are distinguishable without reading the error text.

Has a corresponding Pydantic model and is validated before each run start.

## Run isolation

Runs are stateless. Every run, whether fired by the trigger or started on demand, sends the stored
`payload` exactly as saved. Nothing from earlier runs is added to it: previous responses are not
appended to `payload.messages`, and no `previous_response_id` is injected for `responses` targets.
A schedule that fires daily for a week therefore makes seven independent requests with identical
input, and the target sees no memory of what it answered the day before.

A run's response is kept only in its own run record (`schedule_runs.result`) and, when
`create_conversation` is `true`, in its own DIAL conversation. Continuing that conversation in DIAL
Chat continues that run alone and does not affect later runs.

Two consequences follow:

- A `previous_response_id` set by the caller in `payload` is the same on every run, so each run
  branches from that one fixed response rather than from the previous run.
- A target application that keeps its own per-user state may still carry context between runs. That
  is the application's behaviour, outside the scheduler's control.

There is currently no mode in which runs of one schedule accumulate history in a single
conversation.
