All endpoints except Insert Schedule are filtered by created_by, so only creator can read/update schedules.

## Insert Schedule
POST /schedules/

Request
```json
{
  "display_name": "",
  "service_id": "dial-native",
  "timezone": "str|None (IANA name, default \"UTC\")",
  "trigger": {
    "cron": {
      "fields": {
        "year": "str|int|None",
        "month": "str|int|None",
        "day": "str|int|None",
        "week": "str|int|None",
        "day_of_week": "str|int|None",
        "hour": "str|int|None",
        "minute": "str|int|None",
        "second": "str|int|None"
      },
      "start_date": "datetime|None",
      "end_date": "datetime|None"
    },
    "crons": "list of the cron objects above|None",
    "date": "datetime|None"
  },
  "properties": {
    "target_type": "chat_completion|responses|rest|sse",
    "method": "POST|PUT|GET|null",
    "url": "str|null",
    "payload": {},
    "extra_headers": {"tenant_id": "hcscd"},
    "api_version": "str",
    "create_conversation": "bool",
    "dial": {"budget": "str|null"}
  }
}
```

Response
```json
{
  "id": "str",
  "display_name": "",
  "service_id": "dial-native",
  "next_run_time": "datetime|None",
  "trigger": {},
  "timezone": "Europe/Berlin",
  "properties": {},
  "is_deleted": false,
  "created_by": "",
  "created_at": "datetime",
  "updated_at": "datetime"
}
```
**Display name.** `display_name` is required, must not be empty or whitespace only, may be at most 256
characters long and must not contain control characters (tab, newline, NUL, ...); a violation is
rejected with `422` at `body.display_name`, and nothing is created or changed. This is the rule DIAL
Chat applies to the schedules it creates. Every other character, including `: ; , = / \ { } % & "`
and Unicode direction marks, is accepted and returned exactly as submitted; only the title of a run's
conversation is derived from it (see [properties.md](./properties.md), `create_conversation`).
Schedules stored before this rule keep running; updating one requires a valid name.

**Trigger.** `trigger` carries exactly one of `cron`, `crons` or `date`; setting none or more than
one is rejected with `422`. `crons` is a list of 1 to 20 cron objects, each with the same shape as
`cron` (its own `fields`, `start_date` and `end_date`). The schedule fires whenever any entry fires
and stays one schedule with one id, one run history and one pause/resume/delete lifecycle. Entries that
fire at the same instant produce a single run, and `next_run_time` is the earliest upcoming fire time
across all entries. Times are local to the schedule's `timezone` (see below). Example, Monday 08:00 and
Friday 10:00:

```json
"trigger": {
  "crons": [
    {"fields": {"day_of_week": "mon", "hour": 8, "minute": 0}},
    {"fields": {"day_of_week": "fri", "hour": 10, "minute": 0}}
  ]
}
```

The trigger is returned with the same content as submitted; unused kinds appear as `null`, and
schedules created before `crons` existed may omit the key, so treat a missing `crons` as `null`.
`trigger_type` in list responses is `cron` for both `cron` and `crons`. Validation errors for a list
point at the offending entry, for example `body.trigger.crons.1.fields.hour`. Update replaces the whole
trigger, so a schedule can switch between `cron`, `crons` and `date`.

**Timezone.** `timezone` is an IANA Time Zone Database identifier such as `Europe/Berlin`. It is
optional; omitted or `null` means `"UTC"`. Every value of the browser's
`Intl.supportedValuesOf('timeZone')` is accepted, including legacy names such as `Europe/Kiev` or
`Asia/Calcutta`, as are current names (`Europe/Kyiv`) and `UTC`. Prefer Region/City names; in
`Etc/GMT±N` the sign is inverted (`Etc/GMT+2` is UTC−2). The value is case-sensitive and is returned
in every schedule response and list item exactly as submitted, never renamed. Schedules created
before this field existed report `"UTC"`.

- Cron fields in `cron` and in every `crons` entry are local wall-clock times in `timezone`, so a
  `"hour": 9` schedule in `Europe/Berlin` runs at 09:00 Berlin time all year (08:00Z in winter,
  07:00Z in summer).
- `start_date`, `end_date` and `date` without an offset are local times in `timezone`; with an offset
  or `Z` they are absolute instants.
- Clocks going forward: a local time that does not exist that day fires once, shifted forward by the
  length of the gap (02:30 becomes 03:30 in `Europe/Berlin`).
- Clocks going back: a specific local time that occurs twice fires once, at its first occurrence.
  Entries whose `hour` matches all 24 hours (`*`, `*/1`, `0-23`) fire on every real hour, including
  both passes of the repeated hour. Multi-entry (`crons`) schedules follow the same rules per entry.
- `next_run_time` and every other timestamp stay absolute UTC instants; convert them for display.
- Update replaces the whole schedule: omitting `timezone` on PUT resets it to `"UTC"`, so always send
  it.
- An unknown or wrongly cased name, a UTC offset such as `+02:00`, or an empty string is rejected with
  `422` at `body.timezone`, and nothing is created or changed:
  `unknown timezone 'europe/berlin'; expected an IANA identifier such as 'Europe/Berlin'`.

ID is generated uuid4 converted to string, same value used for schedules.id table and as job id in scheduler.add_job
Table populated with created_by = user `sub` claim from /v1/info dial endpoint (resolved via
`USER_ID_PATH_LIST`, default `["sub", "userClaims.sub.0", "project"]`).

`service_id` is **required**. It identifies the DIAL external service whose on-behalf-of (OBO)
credentials authenticate every execution of this schedule — `dial-native`, a DIAL-native service
backed by platform-wide offline credentials. Before each run, the worker fetches OBO credentials
for the schedule's owner (`created_by`) and `service_id`; if the owner has not enabled offline
access, or an administrator has not approved this application for the service, the run fails with
a credentials-stage error (see Run Details below) and the target request is never sent. Schedules
that predate this field were backfilled with `service_id = "dial-oauth"`, then moved to
`"dial-native"`.

For `target_type: chat_completion`, send `properties.create_conversation: true` unless the caller
asked for runs not to be saved — each successful run is then stored as a DIAL conversation titled
after `display_name` (characters DIAL Chat forbids in names become spaces) and readable in DIAL Chat.
See [properties.md](./properties.md).

Runs are independent: each one sends the saved `payload` unchanged, with no history from earlier
runs, and each successful run with `create_conversation` produces a separate conversation. A daily
schedule therefore shows up in DIAL Chat as one conversation per day, all titled after
`display_name` in the schedule's `.scheduler/{schedule_id}/` folder. See
[Run isolation](./properties.md#run-isolation).

**DIAL budget.** `properties.dial` (optional, any `target_type`) selects the DIAL budget runs are
billed to, sent as the `X-DIAL-BUDGET` header on every attempt:
- omitted or `null` — no budget;
- `{"budget": "<value>"}` — every run is billed to `<value>`;
- `{}` or `{"budget": null}` — each run reads the owner's DIAL user preference `scheduler.budget`
  when it starts; if that is unset the run has no budget.

`budget` must be 1–256 printable ASCII characters with no leading or trailing whitespace; any other
value is rejected with `422` at `body.properties.dial.budget` and nothing is persisted. `GET`
responses return `dial` as stored (`null` or `{"budget": <value or null>}`); schedules created
before this field have no `dial` key. See [properties.md](./properties.md).

When the deployment sets `ALLOWED_TARGET_HOSTS` (see the README), the host of the resolved
`properties.url` must be on that list or have the `DIAL_URL` origin (same scheme, host and port). Otherwise create and update are
rejected with `422` at `body.properties`, with a message such as `properties.url host 'evil.com' is
not allowed by ALLOWED_TARGET_HOSTS`; the message names the host only and never the configured
list. Nothing is created, and on update the stored schedule and its job are unchanged. A
`chat_completion` or `responses` schedule that omits `url` gets the DIAL default, which is always
allowed. Get, list, pause, resume and delete keep working for schedules whose host is no longer
allowed; their runs fail with the `target_host` stage described under Run Details. While the
allowlist is set, `properties.extra_headers` must not contain `Host` (any letter case), since it
would route the call to another host; such a request is rejected with `422` at `body.properties`.

Creating a schedule for a `service_id` the caller is not currently signed in to is rejected with
**403** before any row is written — see [Sign-In Status](#sign-in-status) below. This is a
separate, earlier check than the run-time OBO failure described above: a **403** here means the
caller must sign in before retrying; a run-time credentials-stage error later means the run itself
was attempted and failed.

## Update Schedule
PUT /schedules/{schedule_id}

Request
```json
{
  "display_name": "",
  "service_id": "dial-native",
  "timezone": "str|None (IANA name, default \"UTC\")",
  "trigger": {
    "cron": {
      "fields": {
        "year": "str|int|None",
        "month": "str|int|None",
        "day": "str|int|None",
        "week": "str|int|None",
        "day_of_week": "str|int|None",
        "hour": "str|int|None",
        "minute": "str|int|None",
        "second": "str|int|None"
      },
      "start_date": "datetime|None",
      "end_date": "datetime|None"
    },
    "date": "datetime|None"
  },
  "properties": {
    "target_type": "chat_completion|responses|rest|sse",
    "method": "POST|PUT|GET|null",
    "url": "str|null",
    "payload": {},
    "extra_headers": {"tenant_id": "hcscd"},
    "api_version": "str",
    "create_conversation": "bool",
    "dial": {"budget": "str|null"}
  }
}
```

Response
```json
{
  "id": "str",
  "display_name": "",
  "service_id": "dial-native",
  "next_run_time": "datetime|None",
  "trigger": {},
  "timezone": "Europe/Berlin",
  "properties": {},
  "is_deleted": false,
  "created_by": "",
  "created_at": "datetime",
  "updated_at": "datetime"
}
```

`is_deleted` is read-only. If it is present in the request body it is **ignored** (not rejected),
and PUT never changes it. A soft-deleted schedule cannot be updated at all — PUT returns 409.

The sign-in precondition described under [Insert Schedule](#insert-schedule) applies here too: if
the caller is not signed in to the (possibly changed) `service_id`, the update is rejected with
**403** and the existing schedule is left unchanged.

## List Schedules
GET /schedules/

```json
{
  "count": 242,
  "limit": 20,
  "offset": 40,
  "results": [
    {
      "id": "str",
      "display_name": "",
      "service_id": "dial-native",
      "model": "str|None",
      "next_run_time": "datetime|None",
      "trigger_type": "cron|date",
      "timezone": "Europe/Berlin",
      "is_deleted": false,
      "created_by":"user_id",
      "created_at": "datetime",
      "updated_at": "datetime"
    }
  ],
  "next": "/schedules?limit=20&offset=60",
  "previous": "/schedules?limit=20&offset=20"
}
```

`model` is the deployment taken from `properties.payload.model`. It is **absent (null) whenever
the payload has no model** — REST and SSE targets, most obviously — so it must not be treated as a
property every schedule has.

Filtered by model via the optional `model` query parameter, matched as a case-insensitive
substring: `?model=gpt-4` returns both `gpt-4o` and `gpt-4.1-mini`. Schedules without a model never
match, so the filter also narrows the list to model-backed targets. `%` and `_` in the term match
literally. It composes with the other filters using AND, `count` reflects it, and `next`/`previous`
carry it (URL-encoded) so paging cannot silently drop it.

Filtered by deletion state via the optional `is_deleted` query parameter (boolean, default
`false`): `false` returns only live schedules, `true` returns only soft-deleted ones. There is no
"all" value, so a page never mixes the two. Hard-deleted schedules are absent under both values.
`count` reflects the filter, and `next`/`previous` echo `is_deleted=true` when it is set. A
non-boolean value returns 422.


## Schedule Details
GET /schedules/{schedule_id}


```json
{
  "id": "str",
  "display_name": "",
  "service_id": "dial-native",
  "next_run_time": "datetime|None",
  "trigger": {},
  "timezone": "Europe/Berlin",
  "properties": {},
  "is_deleted": false,
  "created_by": "",
  "created_at": "datetime",
  "updated_at": "datetime"
}
```

A soft-deleted schedule is still returned here (200) with `"is_deleted": true` and
`"next_run_time": null`, so its state and its run history stay reachable to its owner.


## Delete Schedule
DELETE /schedules/{schedule_id}

Returns **204** with an empty body. The outcome depends on run history, chosen by the system with
no caller-supplied option:
- **no runs exist** — the scheduler job is unregistered and the schedules row is deleted outright.
  Afterwards the schedule returns 404 and is absent from every list.
- **any run exists** (any status, including `in_progress`) — the scheduler job is unregistered and
  the row is kept with `is_deleted = true`. All run records survive unchanged and stay readable via
  `GET /schedules/{schedule_id}/runs`; `schedule_runs.schedule_id` is `ON DELETE RESTRICT`, so run
  history cannot be lost.

Either way the schedule can never fire again, and there is **no way to restore** a deleted or
soft-deleted schedule.

Errors (the body is a bare JSON string carrying the message, e.g. `"Schedule not found: {id}"`, not
an object):
- **404** — unknown schedule, another user's schedule, or one already hard-deleted.
- **409** — the schedule is already soft-deleted. Re-deleting, updating, pausing, or resuming a
  soft-deleted schedule is always rejected with 409.
- **502** — the scheduler could not unregister the job. Nothing was written to the database; the
  schedule is still live and the request is safe to retry.

The job is unregistered *before* the database write, so a 204 guarantees the schedule cannot fire.
If the database write fails afterwards the caller gets an error and the schedule is left live-looking
but non-firing; retrying the DELETE completes the operation.


## Pause/Resume schedule
POST /schedules/{schedule_id}/pause
POST /schedules/{schedule_id}/resume

Both return 409 for a soft-deleted schedule.


## Run schedule now

POST /schedules/{schedule_id}/run

Runs the schedule once, immediately, without waiting for its trigger. There is **no request
body** — only the stored definition is executed, so a caller cannot override the target, the
payload or the headers of a run.

Returns **202** with the newly created run:

```json
{
  "id": "uuid",
  "status": "in_progress",
  "start_time": "datetime",
  "end_time": null,
  "conversation_id": null,
  "error_text": null,
  "resolved_budget": null
}
```

`resolved_budget` is always `null` here: the run has only just been created.

The response is sent as soon as the run row exists; execution continues in the background
**inside the API service** — the worker is not involved. Poll
`GET /schedules/{schedule_id}/runs/{run_id}` for the outcome: `status`, `end_time` and `result`
are filled in on completion, and `conversation_id` is set when the schedule is a
`chat_completion` that opted into `properties.create_conversation` (same rule as a scheduled
run; see [properties.md](./properties.md)).

The run is recorded exactly like a scheduled fire: same `in_progress` → `success`/`error`
transitions, same `schedule_snapshot`, same retry policy and timeout, and the same
`stage: "credentials"` result shape when the owner's on-behalf-of credentials cannot be
obtained, and the same `stage: "budget"` shape when the owner's DIAL user preferences cannot be read. Unlike create/update there is **no synchronous sign-in check** — a credentials
failure is reported on the run, not on this request, which only says whether the run was
accepted.

**The schedule's own timetable is untouched**: `next_run_time` does not move and the next
scheduled fire still happens as planned. A schedule that already has a run `in_progress` can
still be triggered — concurrent runs are allowed.

Errors (body is a bare JSON string, as elsewhere):
- **404** — unknown schedule, another user's schedule, or one already hard-deleted.
- **409** — the schedule is soft-deleted and can never run again.

Exposed over MCP as the `run_schedule_now` tool.


## Schedule run list

GET /schedules/{schedule_id}/runs

```json
{
  "count": 242,
  "limit": 20,
  "offset": 40,
  "results": [
    {
      "id": "uuid",
      "status": "success|error|in_progress|missed",
      "start_time": "datetime",
      "end_time": "datetime|none",
      "conversation_id": "string|none",
      "error_text": "string|none",
      "resolved_budget": "string|none"
    }
  ],
  "next": "/schedules/{schedule_id}/runs?limit=20&offset=60",
  "previous": "/schedules/{schedule_id}/runs?limit=20&offset=20"
}
```

`error_text` is the failure reason of an `error` run — its stored `result.error_text`, stripped and
cut to 1000 characters — and `null` for every other run. The list never includes a run's `result`;
use the run detail below for the full result, including the uncut reason.

## Run details

GET /schedules/{schedule_id}/runs/{run_id}

```json
{
  "id": "uuid",
  "status": "success|error|in_progress|missed",
  "start_time": "datetime",
  "end_time": "datetime|none",
  "result": {},
  "schedule": {
    "display_name": "",
    "trigger": {},
    "properties": {}
  },
  "conversation_id": "str|null",
  "resolved_budget": "str|null"
}
```

`resolved_budget` (list items and details) is the DIAL budget sent as `X-DIAL-BUDGET` with this
run's target requests. It is `null` when the run had no budget, failed before or during budget
resolution, or predates the feature. It is recorded before the first attempt, so a run whose
target failed still shows it.

For a failed run, `result` distinguishes *why* it failed via a `stage` key:
- `{"stage": "credentials", "error_text": "...", "credentials_response": {...}}` — the worker
  could not obtain on-behalf-of credentials for the schedule's owner/`service_id` before dispatch
  (e.g. the owner has not signed in to the external service); `credentials_response` carries the
  DIAL lookup response. The target endpoint was never called and no retries were attempted.
  The result also carries `"budget_response": null` (an additive key).
- `{"stage": "budget", "error_text": "...", "credentials_response": null, "budget_response":
  {"status": 503, "body": "..."}}` — the schedule has `properties.dial` without a budget and the
  owner's DIAL user preferences could not be read (a status other than 404, a transport failure —
  `status` is then `null` —, a body that is not a JSON object, or a failed bucket lookup). The
  target endpoint was never called and no retries were attempted.
- `{"stage": "target_host", "error_text": "target host 'evil.com' is not allowed by
  ALLOWED_TARGET_HOSTS", "credentials_response": null, "budget_response": null}` — the schedule's
  target host was not allowed by `ALLOWED_TARGET_HOSTS` when the run started. No request was sent
  to DIAL or to the target, no retries were attempted, and `resolved_budget` and `conversation_id`
  are `null`.
- `{"error_text": "..."}` (no `stage` key) — the target request itself failed after credentials
  were successfully obtained; this is the pre-existing shape and follows the schedule's retry
  policy.

## Sign-In Status

GET /sign-in/status?service_id=dial-native

```json
{
  "service_id": "dial-native",
  "signed_in": false,
  "state": "signed_in|not_signed_in|unknown",
  "detail": "human-readable reason, safe to relay verbatim"
}
```

Read-only: it changes no sign-in state and no scheduler state. `service_id` is **required**;
this is the same check the create/update precondition above runs.

`state` is the field to branch on. `signed_in` is a convenience boolean derived from
`state == "signed_in"` — do not use it to distinguish `not_signed_in` from `unknown`. `unknown`
means DIAL could not be reached to determine the answer; it is never reported as `not_signed_in`,
since telling a user to sign in again would not fix an outage.

Since DIAL exposes no dedicated sign-in status endpoint, the answer is determined by attempting
the same on-behalf-of (OBO) credentials lookup the worker performs at run time (see [Insert
Schedule](#insert-schedule) and the credentials-stage run error above): a `403` client error from
DIAL means the user must sign in; a server error or transport failure is the `unknown` case.

This endpoint is exposed over MCP as the `get_sign_in_status` tool, so an assistant can
front-load the sign-in check before collecting every schedule field rather than discovering the
problem only after a create/update is rejected.
