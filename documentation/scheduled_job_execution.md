# Common rule
`run_id`,`schedule_id` and `result`/`exception` are used in schedule_run lifecycle management.

# Who executes a run
Two callers produce runs, and both go through the same execution core
(`src.worker.jobs.execute_run`), so their run records are indistinguishable:

- **The worker**, when a trigger fires. Uses the worker's shared HTTP client and
  `WORKER_HTTP_*` timeouts.
- **The API**, for `POST /schedules/{schedule_id}/run` (see `api_contract.md`). The run executes
  in the background inside the API process — never handed to the worker — using the API's
  app-state HTTP client and `API_HTTP_*` timeouts. The scheduler is not touched, so the
  schedule's `next_run_time` does not move.

Which client and default timeout a run uses is carried on its `RunContext`; everything below
applies identically to both.

# Target host check (runs first, before credentials)
When `ALLOWED_TARGET_HOSTS` is non-empty, the run's target URL host (from the stored snapshot) must
be on the list or have the `DIAL_URL` origin (same scheme, host and port). Otherwise the worker logs `target_host_blocked` (with
`schedule_id`, `run_id`, `host`, `decision=blocked`, `reason=host_not_allowed`) and records the run
as failed with `result.stage == "target_host"`. No request is made to DIAL or to the target, and
the retry policy is not consulted. A `Host` entry in `extra_headers` is blocked the same way
(`reason=host_header_override`), since it would route the call past the checked host. An empty
list skips the check. The shared HTTP client never
follows redirects, so a target cannot send a call on to another host.

# Credential resolution (runs before dispatch)
Before the target action is dispatched, the worker resolves per-user on-behalf-of (OBO)
credentials for the schedule's owner (`created_by`) and `service_id` via DIAL. If this fails
(owner not signed in to the external service, DIAL rejects the lookup, or the schedule/owner
cannot be resolved), the run is recorded as failed with `result.stage == "credentials"` and the
target action is never dispatched — this failure is terminal and does not consume the schedule's
retry policy. Only once credentials are resolved does execution proceed to budget resolution.

# Budget resolution (runs after credentials, before dispatch)
The run's DIAL budget is resolved once and reused by every attempt:
- no `properties.dial` — no budget, no lookup;
- `properties.dial.budget` set — that value, no lookup;
- `properties.dial` without a budget — the owner's bucket (`GET /v1/bucket`) and then the user
  preferences file (`USER_PREFERENCES_PATH`) are read with the owner's OBO credentials, and
  `scheduler.budget` is used. A 404 or an unset value means no budget; an invalid value is ignored
  with a `user_preferences_budget_invalid` warning. Both lookups together are bounded by
  `BUDGET_RESOLUTION_TIMEOUT_SECONDS` (10 s). The bucket is cached for the run, so a later
  conversation-location lookup does not call `/v1/bucket` again.

Any other lookup failure (non-404 status, transport error, a body that is not a JSON object, a
failed bucket lookup, or exceeding the timeout) records the run as failed with `result.stage == "budget"` and
`result.budget_response == {"status": ..., "body": ...}`; the target action is never dispatched and
the retry policy is not consumed.

On success `budget_resolved` is logged with its `source` (`schedule`, `user_preferences` or
`none`), `resolved_budget` is bound into the log context of every later line of the run, a
non-null value is stored in `schedule_runs.resolved_budget` (a storage failure is logged as
`resolved_budget_persist_failed` and the run continues), and every attempt sends it as the
`X-DIAL-BUDGET` header, replacing a same-named custom header.

# Successful jobs
If jub successful it should return standardized object with next fields:

- `run_id`: uuid4
- `schedule_id`: str
- `result`: json # accumulated list of values in case of streamed chat completion or sse, or direct response json

# Failed jobs
Scheduled job execution wrapped in `try/except` block and reraises standardized exception
that includes additional fields:

- `run_id`: uuid4
- `schedule_id`: str

A failed job's persisted `result` carries `stage == "target_host"` when the target host check
blocked it, `stage == "credentials"` when the failure happened
during credential resolution, or `stage == "budget"` when it happened during budget resolution
(see above); it has no `stage` key when the failure happened during
dispatch of the target action itself (the pre-existing behavior, subject to the schedule's retry
policy).
