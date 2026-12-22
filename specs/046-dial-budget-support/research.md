# Research: DIAL Budget Support for Schedule Runs

No `NEEDS CLARIFICATION` items were left in the Technical Context. Each entry below records a design decision taken
while mapping the spec onto the current code.

## R1. Shape of `properties.dial`

- **Decision**:
  - Add a new model `DialProperties(BaseModel)` with `budget: str | None = None`.
  - Add `ScheduleProperties.dial: DialProperties | None = None`.
- **Rationale**:
  - `ScheduleService` stores `request.properties.model_dump(mode="json")` in `schedules.kwargs`.
    - An omitted `dial` is stored as `"dial": null`.
    - `{}` is stored as `{"dial": {"budget": null}}`.
    - Both keep their meaning under FR-002.
  - Rows written before this feature have no `dial` key. Pydantic defaults it to `None`, so they behave as "no
    budget" (User Story 4).
  - The worker re-validates the snapshot through `ScheduleProperties(**snapshot)`, so the same model drives both API
    validation and run-time behavior.
- **Alternatives considered**:
  - A flat `properties.budget` field. Rejected: the task fixes the `dial.budget` shape.
  - A sentinel such as `"budget": "@user"` instead of `{}`. Rejected: the task defines the empty-object opt-in.

## R2. Budget value validation

- **Decision**: validate `budget` against `^[\x21-\x7E](?:[\x20-\x7E]{0,254}[\x21-\x7E])?$`:
  - printable ASCII;
  - inner spaces allowed;
  - no leading or trailing whitespace;
  - 1–256 characters.

  The error message names the rule.
- **Rationale**:
  - FR-003 asks to reject empty or whitespace-only values and values that can't be an HTTP header value.
  - h11 (used by httpx) rejects CR/LF and control characters with a `LocalProtocolError`. That error is not an
    `httpx.TransportError`, so it would escape the executors as an *unexpected* error. Rejecting such values up front
    avoids this.
  - Rejecting surrounding whitespace, instead of silently trimming, keeps the stored value equal to the value sent.
- **Alternatives considered**: trim then validate. Rejected: the stored value and the header value would differ from
  what the caller sent, which confuses auditing.

## R3. Where resolution runs

- **Decision**:
  - A new module `src/worker/budget.py` exposes `resolve_budget(ctx, credentials, properties) -> BudgetResolution`.
  - `execute_run` in `src/worker/jobs.py` calls it right after `_resolve_credentials` and before
    `execute_with_policy`.
- **Rationale**:
  - `execute_run` is the one path shared by scheduled runs (worker) and on-demand runs (`BackgroundRunLauncher` in the
    API process), which covers FR-008.
  - Running before `execute_with_policy` means one resolution per run, reused by every attempt (FR-006).
  - Placing the module next to `src/worker/conversation.py` follows the existing pattern for run-time DIAL helper
    calls made with OBO credentials.
- **Alternatives considered**:
  - Resolve inside `execute_with_policy`. Rejected: that mixes retry logic with an unrelated lookup, and a failure
    there must not consume retries.
  - Resolve when the schedule is saved. Rejected: SC-004 requires per-run freshness.

## R4. Passing the value to executors

- **Decision**:
  - Add `resolved_budget: str | None = None` to `RunContext`.
  - Add a pure helper `build_target_headers(extra_headers, resolved_budget) -> dict[str, str]` in
    `src/worker/executors/base.py`.
  - All four executors build their headers through the helper:
    - REST and SSE then add the OBO header on top, as today.
    - Chat completion and responses pass the helper's result as SDK `extra_headers`. The SDK still emits the auth
      header from `api_key`.
- **Rationale**:
  - `RunContext` already carries values resolved once per run for executors (`effective_timeout`,
    `effective_idle_timeout`), so this follows the existing pattern.
  - Executor signatures keep 3 parameters (constitution: at most 3).
  - One helper gives one implementation of the FR-016 precedence and case-insensitive replacement.
- **Helper rules**:
  - If `resolved_budget` is `None`, return a copy of `extra_headers` unchanged.
  - Otherwise, drop every key where `key.lower() == "x-dial-budget"` and set `X-DIAL-BUDGET`.
- **Alternatives considered**: mutate `properties.extra_headers`. Rejected: properties are the stored definition, and
  mutating them hides the value's origin.
- **Out of scope**: the OBO header overrides custom headers with a case-*sensitive* dict merge in REST/SSE. This
  predates the feature and is unchanged; FR-016's case-insensitive comparison is applied to the budget header only.

## R5. Reading the user preferences file

- **Decision**:
  1. `bucket = DialClient.get_bucket(credentials)`, the existing call.
  2. `DialClient.get_user_preferences(credentials, path) -> dict[str, Any] | None`:
     - path built as `settings.user_preferences_path.format(user_bucket=quote(bucket, safe=""))`;
     - `GET {dial_url}{path}` with the OBO header;
     - returns `None` on 404;
     - returns the parsed object on 2xx with a JSON object body;
     - raises `DialServiceError` otherwise.
  3. `resolve_budget` reads `prefs.get("scheduler", {}).get("budget")` defensively. If the value fails R2 validation
     or is not a string, it is treated as unset and a `user_preferences_budget_invalid` warning is logged.
- **Rationale**:
  - Using the owner's OBO credentials meets FR-011; this is the same mechanism conversation creation uses.
  - Percent-encoding the bucket segment matches `_encode_resource_path` and covers the bucket edge case.
  - The template part is operator-controlled configuration and is used as-is.
  - Applying the R2 rule to preference values too keeps a malformed preference from failing the target call with an
    unexpected protocol error (see R2). This tightens FR-013's "non-empty string" consistently.
- **Alternatives considered**:
  - Cache the bucket per owner. Rejected: YAGNI. Two lightweight GETs per opted-in run are within SC-006, and caching
    adds invalidation concerns.
    Per-run caching is used instead (`RunContext.user_bucket`): a `dial: {}` run that also creates a conversation
    would otherwise call `/v1/bucket` twice, exceeding SC-006, and a cache that lives only for one run cannot go stale.
  - Read the file with the service API key. Rejected: violates FR-011.

## R6. Error types and the `budget` failure stage

- **Decision**:
  - `DialServiceError` gains optional `status_code` and `response_body` attributes, with `None` defaults so existing
    raises are unchanged.
  - `get_bucket` now raises `DialServiceError` instead of `ConversationCreationError`.
  - `resolve_budget` turns any `DialServiceError` into `BudgetResolutionError(message, status_code, response_body)`.
  - `execute_run` catches `BudgetResolutionError`:
    1. persists `RunError(stage="budget", error_text=..., budget_response={"status", "body"})`;
    2. logs `budget_resolve_failed`;
    3. raises `ScheduleRunError`.

    The executor is never called.
  - `RunError.stage` becomes `Literal["credentials", "budget", "target"]` and gains `budget_response: dict | None`.
  - `ScheduleRunRepository.mark_credentials_error` is renamed to `mark_stage_error`. Its body is already
    stage-agnostic.
- **Rationale**:
  - `get_bucket` is now shared by conversation creation and budget resolution, so a conversation-specific exception
    no longer fits. Conversation creation already catches `Exception` at `_maybe_create_conversation`, so its
    behavior is unchanged.
  - A separate `budget_response` key leaves the documented credentials-stage shape unchanged. The new key is
    additive and `null` there.
- **Alternatives considered**:
  - Reuse `credentials_response` for the budget stage. Rejected: misleading key name.
  - Persist with `exclude_none=True`. Rejected: it would remove the existing `credentials_response: null` key from
    credentials-stage results, which is a contract change.

## R7. Persisting `resolved_budget`

- **Decision**:
  - New nullable column `schedule_runs.resolved_budget VARCHAR(256)`, added by a hand-written Alembic migration
    chained to `c8d6f7a9b0e1`. No backfill.
  - New repository method `set_resolved_budget(run_id, budget)`, called only when the resolved budget is not `None`,
    right after resolution and before the first attempt.
  - A failed write is logged at error level as `resolved_budget_persist_failed`, and the run continues.
- **Rationale**:
  - Writing before the first attempt meets FR-022: failed runs keep the value.
  - Skipping the write when there is no budget keeps runs without a `dial` section free of any extra I/O (SC-003).
  - Continuing on a write failure follows the `conversation_id` precedent: losing an audit field must not block the
    user's run, and the value is still in the logs.
  - 256 matches the R2 limit, and both sources pass R2, so the column can't overflow.
- **Alternatives considered**: write the value together with the terminal status in `mark_success` / `mark_error`.
  Rejected:
  - a crash or shutdown mid-run would lose it;
  - the cancel path in `BackgroundRunLauncher.drain` doesn't know the value.

## R8. Logging

- **Decision**:
  - After successful resolution, `execute_run` calls `bind_contextvars(resolved_budget=resolution.budget)` and logs
    `budget_resolved` with `source` (`schedule` | `user_preferences` | `none`).
  - The binding is removed by the existing `clear_contextvars()` in both entry points.
- **Rationale**:
  - Both processors (`src/lib/utils/logging.py`) include `structlog.contextvars.merge_contextvars`, so every later log
    line, including those in `retry.py` and the executors, carries `resolved_budget` with no per-call change (FR-018).
  - A `None` value is rendered as JSON `null`, which is the explicit empty value FR-018 asks for.
- **Alternatives considered**: add `resolved_budget=` to each log call. Rejected: this misses calls and duplicates
  code.

## R9. Configuration of the preferences path

- **Decision**:
  - New setting `user_preferences_path: str` on `Settings` (env `USER_PREFERENCES_PATH`), default
    `DEFAULT_USER_PREFERENCES_PATH = "/v1/files/{user_bucket}/.client_data/.user-config.json"` in `constants.py`.
  - A `field_validator` uses `string.Formatter().parse` to require:
    - the value starts with `/`;
    - the only replacement field is `user_bucket`;
    - `user_bucket` appears at least once.
- **Rationale**:
  - Both processes call `get_settings()` at startup (`src/api/app.py`, `src/worker/app.py`), so a bad value fails at
    boot (FR-010).
  - Allowing only `user_bucket` prevents a `KeyError` from `str.format` at run time.
  - The base URL stays `settings.dial_url`.
- **Alternatives considered**: a full-URL setting. Rejected: the task allows overriding only the path.

## R10. API and MCP exposure

- **Decision**:
  - Add `resolved_budget: str | None = None` to `RunListItem` and `RunResponse`.
  - Map it in `ScheduleRunService.list_runs` / `get_run` and in the `POST /schedules/{id}/run` response, where it is
    always `null` at creation.
  - The MCP tools are generated from the OpenAPI contract (`build_mcp_server`), so they pick up the field
    automatically.
  - `ScheduleProperties.dial` gets a `Field(description=...)` explaining the three states (FR-005).
- **Rationale**: an additive, optional response field means no contract major bump (constitution IV).
