# Implementation Plan: DIAL Budget Support for Schedule Runs

**Branch**: `046-dial-budget-support` | **Date**: 2026-12-21 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/046-dial-budget-support/spec.md`

## Summary

Add an optional `properties.dial` section with `budget: str | null` to schedules, for every target type.

**Resolving the budget.** `execute_run` resolves the budget once per run, after OBO credentials and before the first
attempt:
- from the schedule when `dial.budget` is set;
- from the owner's DIAL user-preferences file (`scheduler.budget`) when `dial` is present without a budget;
- otherwise there is no budget.

**Lookup failures.** "File not found" or an unset preference means no budget, and the run continues. Any other lookup
failure fails the run at a new `budget` stage before any target request is sent.

**Using the budget.** The resolved value:
- is passed to executors through `RunContext.resolved_budget`;
- is sent as `X-DIAL-BUDGET` on every attempt, replacing any same-named custom header case-insensitively;
- is bound into the structlog context;
- is stored in a new `schedule_runs.resolved_budget` column and returned on run responses.

The preferences path is configurable through `USER_PREFERENCES_PATH`.

## Technical Context

**Language/Version**: Python 3.14

**Primary Dependencies**: FastAPI, Pydantic v2, pydantic-settings, httpx, openai SDK (`AsyncAzureOpenAI`), httpx-sse,
structlog, SQLModel, Alembic, FastMCP (OpenAPI-generated tools). No new dependencies.

**Storage**: PostgreSQL. One new nullable column `schedule_runs.resolved_budget VARCHAR(256)` through one Alembic
migration. `schedules.kwargs` JSONB absorbs `dial` with no migration.

**Testing**: pytest, pytest-asyncio, pytest-mock, respx/httpx mocks as already used in `test_dial_client.py` and the
executor tests.

**Target Platform**: Linux containers (API service and worker, same image).

**Project Type**: web-service with background worker.

**Performance Goals**:
- Schedules without `dial`, or with an explicit budget, make zero additional outbound calls.
- Opted-in schedules make two lightweight GETs per run (bucket and preferences file), adding less than 1 s before the
  first attempt (SC-006).

**Constraints**:
- Backward compatible with stored schedules (no `dial` key), stored run results, and existing credentials-stage result
  shapes.
- A budget-stage failure must not send the target request or consume retries.
- Secrets are never logged.

**Scale/Scope**: about 14 source files, 1 migration, documentation, unit, integration and e2e tests.

## Constitution Check

| Gate | Status | Notes |
|------|--------|-------|
| I. Reliability First | Pass | All lookups are async. A lookup failure becomes a persisted, distinguishable run error instead of an unhandled exception. Budget values are validated against header rules so h11 can't raise an unexpected protocol error mid-run (R2). The value is persisted before the first attempt, so crashes and shutdown cancellations keep it (R7). No retries are added to the lookup, matching the credentials stage: the run is visible as failed and the next fire retries. |
| II. Observability | Pass | `budget_resolved`, `budget_resolve_failed`, `user_preferences_budget_invalid` and `resolved_budget_persist_failed` events. `resolved_budget` is bound into the context for every later log line (R8). The run record stores the outcome and stage. |
| III. Test-First | Pass | The test plan below is written before implementation. |
| IV. Contract-Driven API | Pass | Additive OpenAPI changes (request `properties.dial`, response `resolved_budget`), see [contracts/dial-budget.md](contracts/dial-budget.md). The API/worker boundary uses typed models (`ScheduleProperties`, `RunContext`, `RunError`). There is no ad-hoc dict passing. |
| V. Simplicity & YAGNI | Pass | One resolver function, one header helper, no cache, no new client class. Executors keep 3 parameters. The `DialClient` methods take at most 2 arguments besides `self`. |
| Technical constraints | Pass | No raw SQL. Hand-written, autogenerate-compatible migration. `__init__.py` untouched. Absolute imports. Settings come from env only. The HTTP client comes from `ctx.http_client` or the worker provider (no globals). |

Re-checked after Phase 1 design: still passes. Note: `src/lib/services/run_launcher.py` already imports
`src.worker.jobs`, which breaks the `lib/` layer rule. This feature adds no new cross-layer import: the resolver lives
in `src/worker/`.

## Project Structure

### Documentation (this feature)

```text
specs/046-dial-budget-support/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── checklists/requirements.md
├── contracts/
│   └── dial-budget.md
└── tasks.md                     # created by /speckit-tasks
```

### Source Code (repository root)

```text
migrations/versions/20261221_1200_<rev>_add_resolved_budget_to_schedule_runs.py

src/lib/
├── constants.py                           # DIAL_BUDGET_HEADER, DEFAULT_USER_PREFERENCES_PATH, prefs keys
├── settings.py                            # user_preferences_path + validator
├── exceptions/errors.py                   # DialServiceError(status_code, response_body), BudgetResolutionError
├── schemas/
│   ├── schedule.py                        # DialProperties, ScheduleProperties.dial (+ description)
│   ├── run.py                             # RunContext.resolved_budget, RunListItem/RunResponse.resolved_budget
│   └── credentials.py                     # RunError.stage += "budget", budget_response
├── models/schedule_run.py                 # resolved_budget column
├── clients/dial_client.py                 # get_bucket -> DialServiceError; get_user_preferences()
├── repositories/schedule_run_repository.py# set_resolved_budget(); mark_credentials_error -> mark_stage_error
└── services/schedule_run_service.py       # map resolved_budget
src/api/v1/endpoints/schedules.py          # run-now response maps resolved_budget; OpenAPI example "with_budget"
src/worker/
├── budget.py                              # NEW: BudgetSource, BudgetResolution, resolve_budget()
├── jobs.py                                # resolve → persist → bind → execute; budget-stage failure path
└── executors/
    ├── base.py                            # build_target_headers()
    ├── chat_completion.py                 # use helper for SDK extra_headers
    ├── responses.py                       # use helper for SDK extra_headers
    ├── rest.py                            # use helper, then OBO header
    └── sse.py                             # use helper, then OBO header

tests/unit/lib/schemas/test_schedule_schemas.py
tests/unit/lib/schemas/test_run.py
tests/unit/lib/test_settings.py
tests/unit/lib/clients/test_dial_client.py
tests/unit/lib/repositories/test_schedule_run_repository.py
tests/unit/lib/services/test_schedule_run_service.py
tests/unit/lib/models/test_schedule_run.py
tests/unit/migrations/test_add_resolved_budget.py
tests/unit/worker/test_budget.py           # NEW
tests/unit/worker/test_jobs.py
tests/unit/worker/test_conversation.py     # adjust for get_bucket exception type
tests/unit/worker/executors/test_base.py
tests/unit/worker/executors/test_{chat_completion,responses,rest,sse}.py
tests/unit/api/v1/endpoints/test_schedules.py
tests/integration/test_runs_resolved_budget.py   # NEW
tests/e2e/4.1-Schedule-with-budget.http          # NEW

documentation/properties.md
documentation/api_contract.md
documentation/db_tables.md
documentation/scheduled_job_execution.md
README.md
CHANGELOG.md
```

**Structure Decision**: The existing `api/` + `worker/` + `lib/` layout.
- Schemas, persistence, the DIAL client, settings and API mapping live in `lib/`.
- Run-time resolution and header injection live in `worker/`, next to `conversation.py` and the executors. They run
  in both processes through the shared `execute_run`.

## Design Notes

1. **Schema** (`src/lib/schemas/schedule.py`):
   ```python
   _BUDGET_PATTERN = r"^[\x21-\x7E](?:[\x20-\x7E]{0,254}[\x21-\x7E])?$"

   class DialProperties(BaseModel):
       budget: str | None = Field(default=None, pattern=_BUDGET_PATTERN, description=...)

   class ScheduleProperties(BaseModel):
       ...
       dial: DialProperties | None = Field(default=None, description=_DIAL_DESCRIPTION)
   ```
   `_DIAL_DESCRIPTION` covers the three states (FR-005):
   - omit or null: no budget;
   - `{"budget": "x"}`: always bill to `x`;
   - `{}`: use the owner's DIAL preference `scheduler.budget` at each run.

   Expose `is_valid_budget(value: object) -> bool`, which compiles the same pattern, so the resolver validates
   preference values with the identical rule (R2, R5). No target-type rule is needed: `dial` is valid everywhere
   (FR-004).
2. **Settings and constants**:
   - `user_preferences_path: str = DEFAULT_USER_PREFERENCES_PATH`.
   - `@field_validator` parses the value with `string.Formatter().parse` and requires a leading `/` and the field set
     `{"user_bucket"}` exactly (R9).
3. **Errors**:
   - `DialServiceError.__init__(message, status_code=None, response_body=None)`; existing calls are unchanged.
   - New `BudgetResolutionError(SchedulerError)`, with the same attributes as `OboCredentialsError`.
4. **`DialClient`**:
   - `get_bucket`: raise `DialServiceError` with status and body. Update the docstring: it is now shared by
     conversation creation and budget resolution.
   - `get_user_preferences(credentials, path) -> dict[str, Any] | None`:
     - GET `{base_url}{path}` with the OBO header;
     - 404 → `None`;
     - other non-2xx → `DialServiceError(status, body)`;
     - `httpx.HTTPError` → `DialServiceError`;
     - 2xx body not a JSON object → `DialServiceError("user preferences is not a JSON object", status)`.

     The caller builds the path, so the client stays free of settings.
5. **Resolver** (`src/worker/budget.py`):
   ```python
   class BudgetSource(StrEnum): SCHEDULE = "schedule"; USER_PREFERENCES = "user_preferences"; NONE = "none"
   class BudgetResolution(BaseModel): budget: str | None; source: BudgetSource

   async def resolve_budget(ctx: RunContext, credentials: OboCredentials, properties: ScheduleProperties) -> BudgetResolution
   ```
   - Flow as in [data-model.md §3](data-model.md).
   - Uses `DialClient(ctx.http_client or HttpClientProvider().client, settings.dial_url)`, like `_resolve_credentials`.
   - The path is `settings.user_preferences_path.format(user_bucket=quote(bucket, safe=""))`.
   - Wraps `DialServiceError` into `BudgetResolutionError`, keeping the message, status and body.
   - Logs `user_preferences_budget_invalid` with `value_type` only.
6. **`execute_run`** (`src/worker/jobs.py`), after `credentials = await _resolve_credentials(ctx)`:
   ```python
   resolution = await _resolve_budget_or_fail(ctx, credentials, properties)  # persists stage "budget" + raises ScheduleRunError
   ctx.resolved_budget = resolution.budget
   bind_contextvars(resolved_budget=resolution.budget)
   logger.info("budget_resolved", run_id=..., schedule_id=..., source=resolution.source)
   if resolution.budget is not None:
       await _persist_resolved_budget(run_id, schedule_id, resolution.budget)  # logs + swallows on failure
   ```
   - `_resolve_budget_or_fail` mirrors the credentials-stage path: it builds the `RunError`, calls
     `_persist_stage_error`, logs `budget_resolve_failed`, and raises `ScheduleRunError`.
   - The existing `except ScheduleRunError: raise` keeps it from being double-persisted.
   - Rename `_persist_credentials_error` → `_persist_stage_error`.
7. **Header helper** (`src/worker/executors/base.py`):
   ```python
   def build_target_headers(extra_headers: dict[str, str], resolved_budget: str | None) -> dict[str, str]
   ```
   - REST/SSE: `headers = {**build_target_headers(properties.extra_headers, ctx.resolved_budget), obo_name: obo_value}`.
   - Chat/responses: `"extra_headers": build_target_headers(properties.extra_headers, ctx.resolved_budget)`.
8. **Persistence**:
   - `ScheduleRun.resolved_budget: Optional[str] = Field(default=None, sa_type=String(256), nullable=True)`. Update the
     model docstring.
   - Repository `set_resolved_budget(run_id, budget) -> ScheduleRun | None`, same pattern as `set_conversation_id`.
   - Migration written by hand in the style of `add_conversation_id_to_schedule_runs`. Confirm afterwards that
     `alembic revision --autogenerate` produces no diff.
9. **API**:
   - Add `resolved_budget` to `RunListItem` and `RunResponse`.
   - `ScheduleRunService.list_runs`, `get_run` and `schedules.py` run-now map `run.resolved_budget`.
   - Add a `with_budget` OpenAPI example to `_SCHEDULE_EXAMPLES` (it also documents the MCP tool).
10. **Docs**: the deliverables listed at the end of the contract.

## Test Plan (written first)

- **Schema**:
  - `dial` omitted, `null`, `{}` and `{"budget": null}` all validate and dump as in data-model §2;
  - valid budgets are accepted: `"team-a"`, `"a b"`, a 256-character value;
  - these are rejected at `properties.dial.budget`: `""`, `"  "`, `" a"`, `"a "`, a 257-character value, `"a\nb"`,
    `"é"`, `123`;
  - `dial` is accepted for `rest`, `sse`, `responses` and `chat_completion`;
  - the OpenAPI schema exposes the descriptions.
- **Settings**:
  - the default is valid;
  - a custom `/x/{user_bucket}/y.json` is accepted;
  - these are rejected: a value without the placeholder, an extra `{other}` placeholder, a missing leading `/`,
    `{user_bucket!r}`.
- **DialClient**:
  - `get_user_preferences` returns the object on 200, `None` on 404, and raises `DialServiceError` with status and
    body on 500, 403, transport errors, a non-JSON body, and a JSON list body;
  - it sends the OBO header and no `X-DIAL-BUDGET`;
  - `get_bucket` raises `DialServiceError` carrying the status.
- **Resolver** (`test_budget.py`, one test per row of contract §3 plus):
  - `dial=None` → `(None, none)` with no HTTP calls;
  - explicit budget → `(value, schedule)` with no HTTP calls;
  - the bucket is percent-encoded in the path (`a b/c` → `a%20b%2Fc`);
  - a custom `user_preferences_path` is honored;
  - an invalid preference value logs a warning without the value;
  - a bucket failure → `BudgetResolutionError`.
- **Jobs**:
  - the resolver is called after credentials and before `execute_with_policy`, exactly once even with retries;
  - `ctx.resolved_budget` is set;
  - `set_resolved_budget` is called only when the budget is not null;
  - a persistence failure is logged and the run continues;
  - a budget-stage failure persists `stage="budget"` with `budget_response`, never calls the executor, and raises
    `ScheduleRunError` once (no double persist);
  - `budget_resolved` is logged with `source`;
  - the contextvars contain `resolved_budget` during execution and are cleared after;
  - a credentials-stage failure doesn't call the resolver.
- **Header helper**:
  - no budget → copy unchanged, including a custom `x-dial-budget`;
  - budget → a single `X-DIAL-BUDGET` that replaces `x-dial-budget` / `X-Dial-Budget`;
  - the input dict isn't mutated.
- **Executors** (each of the 4):
  - the request carries `X-DIAL-BUDGET` when `ctx.resolved_budget` is set and doesn't when it is `None`;
  - REST/SSE: the OBO header still overrides an identically named custom header;
  - chat/responses: the SDK auth header is unchanged.
- **Repository and model**: `set_resolved_budget` writes the column, returns `None` for a missing run, and doesn't
  touch the status or result; `mark_stage_error` stores budget-stage errors.
- **Migration** (`test_add_resolved_budget.py`): the revision chains to `c8d6f7a9b0e1`; upgrade adds a nullable
  `String(256)` column; downgrade drops it.
- **Service and endpoint**: list, detail and run-now responses include `resolved_budget`; the OpenAPI schema has the
  field.
- **Conversation**: the existing tests still pass after the `get_bucket` exception change (creation stays best-effort).
- **Integration** (`test_runs_resolved_budget.py`, PostgreSQL, DIAL mocked with respx):
  - explicit budget: the target request has the header and `GET …/runs/{id}` returns `resolved_budget`;
  - preference budget, preference 404, and preference 503 (run `error`, `result.stage == "budget"`, target not called);
  - a pre-existing schedule without `dial` makes no bucket or preferences calls;
  - an on-demand run behaves the same as a scheduled one.

## Complexity Tracking

No violations. `resolve_budget` and the executors take exactly 3 parameters, which is at the constitution's limit but
not over it.
