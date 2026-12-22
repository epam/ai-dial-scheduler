---

description: "Task list for DIAL Budget Support for Schedule Runs"
---

# Tasks: DIAL Budget Support for Schedule Runs

**Input**: Design documents from `/specs/046-dial-budget-support/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md),
[contracts/dial-budget.md](contracts/dial-budget.md), [quickstart.md](quickstart.md)

**Tests**: REQUIRED. Constitution III (Test-First) is non-negotiable. In every phase, write the test tasks first and
confirm they fail before starting the implementation tasks.

**Organization**: Tasks are grouped by user story. Story order follows the priorities in spec.md:
1. US1 (P1, MVP)
2. US4 (P1)
3. US2 (P2)
4. US3 (P2)

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependency on incomplete tasks)
- **[Story]**: The user story the task belongs to (US1–US4)

## Path Conventions

`api/` + `worker/` + `lib/` layout under `src/`; tests mirror `src/` under `tests/unit/`. Integration tests are in
`tests/integration/` and e2e HTTP files in `tests/e2e/`.

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Constants shared by every story. There are no new dependencies (plan: Technical Context).

- [X] T001 Add the constants to `src/lib/constants.py`, in a new block commented "DIAL budget: outbound header and user preferences location":
  - `DIAL_BUDGET_HEADER = "X-DIAL-BUDGET"`
  - `DEFAULT_USER_PREFERENCES_PATH = "/v1/files/{user_bucket}/.client_data/.user-config.json"`
  - `USER_PREFERENCES_SCHEDULER_KEY = "scheduler"`
  - `USER_PREFERENCES_BUDGET_KEY = "budget"`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Carry a resolved budget from the run context into every executor's outbound headers. US1, US2 and US4 all
depend on this.

**⚠️ CRITICAL**: No user story work can begin until this phase is complete.

### Tests (write first, must fail)

- [X] T002 [P] Add `resolved_budget` tests to `tests/unit/lib/schemas/test_run.py`:
  - `RunContext(run_id=..., schedule_id=...)` has `resolved_budget is None`;
  - setting `ctx.resolved_budget = "team-a"` after construction keeps the value.
- [X] T003 [P] Add tests for `build_target_headers(extra_headers, resolved_budget)` to `tests/unit/worker/executors/test_base.py`:
  - with `None` it returns an equal copy, including a custom `x-dial-budget`;
  - with `"team-a"` the result has exactly one budget key, `X-DIAL-BUDGET: team-a`, and keys `x-dial-budget` and `X-Dial-Budget` are removed;
  - other headers are kept;
  - the input dict is not mutated (compare with a deep copy).
- [X] T004 [P] In `tests/unit/worker/executors/test_rest.py`, add the following tests:
  - the outgoing request carries `X-DIAL-BUDGET: team-a` when `ctx.resolved_budget="team-a"`, and carries no budget header when it is `None`;
  - the OBO header still overrides an `extra_headers` entry with the same exact name.
- [X] T005 [P] Add the same three tests as T004 to `tests/unit/worker/executors/test_sse.py`.
- [X] T006 [P] In `tests/unit/worker/executors/test_chat_completion.py`, add tests that the SDK request carries `X-DIAL-BUDGET` when `ctx.resolved_budget` is set and doesn't when it is `None`, for both the streaming and non-streaming paths. Also assert the auth header derived from `api_key` is unchanged.
- [X] T007 [P] Add the same tests as T006 to `tests/unit/worker/executors/test_responses.py`.

### Implementation

- [X] T008 Add `resolved_budget: str | None = None` to `RunContext` in `src/lib/schemas/run.py`. Extend the class docstring: the field is set once per run by `execute_run`, and executors read it instead of `properties.dial`.
- [X] T009 Implement `build_target_headers(extra_headers: dict[str, str], resolved_budget: str | None) -> dict[str, str]` in `src/worker/executors/base.py`, following research R4:
  - when the budget is `None`, return `dict(extra_headers)`;
  - otherwise, drop every key whose `.lower()` equals `DIAL_BUDGET_HEADER.lower()`, then set `DIAL_BUDGET_HEADER`.

  Give it a Google-style docstring stating the precedence: OBO header first, then budget, then custom headers.
- [X] T010 [P] In `src/worker/executors/rest.py`, build headers as `{**build_target_headers(properties.extra_headers, ctx.resolved_budget), credentials.header_name: credentials.header_value.get_secret_value()}`.
- [X] T011 [P] In `src/worker/executors/sse.py`, build headers exactly as in T010.
- [X] T012 [P] In `src/worker/executors/chat_completion.py`, set `"extra_headers": build_target_headers(properties.extra_headers, ctx.resolved_budget)` in `create_kwargs`.
- [X] T013 [P] In `src/worker/executors/responses.py`, make the same change as T012.

**Checkpoint**: T002–T007 pass. An executor sends `X-DIAL-BUDGET` whenever `ctx.resolved_budget` is set.

---

## Phase 3: User Story 1 - Bill a schedule's runs to an explicit budget (Priority: P1) 🎯 MVP

**Goal**: A schedule with `properties.dial.budget = "<value>"` sends `X-DIAL-BUDGET: <value>` on every attempt of
every run, for all target types. Invalid values are rejected with a 422.

**Independent Test**: Create a REST schedule with `"dial": {"budget": "team-a"}` and run it on demand. The target
receives `X-DIAL-BUDGET: team-a` on every attempt, including retries. `""`, `"  "`, `" a"`, a 257-character value and
`"a\nb"` each get a 422 at `body.properties.dial.budget`.

### Tests (write first, must fail)

- [X] T014 [P] [US1] Add a `DialProperties` / `ScheduleProperties.dial` test class to `tests/unit/lib/schemas/test_schedule_schemas.py`:
  - `dial` omitted, `None`, `{}` and `{"budget": None}` all validate;
  - `model_dump(mode="json")` gives `"dial": None` for omitted/`None`, and `{"budget": None}` for `{}` (data-model §2);
  - accepted: `"team-a"`, `"a b"`, a 256-character `"x"*256`, `"!~"`;
  - rejected with an error located at `("dial", "budget")`: `""`, `"  "`, `" a"`, `"a "`, `"x"*257`, `"a\nb"`, `"a\tb"`, `"é"`, `123`;
  - `dial` is accepted for each `target_type` (`chat_completion`, `responses`, `rest`, `sse`) with otherwise valid properties;
  - `is_valid_budget()` returns `True`/`False` for the same sets and `False` for non-`str` values (`None`, `1`, `{}`).
- [X] T015 [P] [US1] Create `tests/unit/worker/test_budget.py` with tests for the schedule-only branches of `resolve_budget`. Patch `DialClient` and assert it is never constructed or called:
  - `properties.dial is None` → `BudgetResolution(budget=None, source=BudgetSource.NONE)`;
  - `dial.budget="team-a"` → `BudgetResolution(budget="team-a", source=BudgetSource.SCHEDULE)`.
- [X] T016 [P] [US1] In `tests/unit/worker/test_jobs.py`, add `execute_run` tests:
  - `resolve_budget` is awaited exactly once, after `_resolve_credentials` and before `execute_with_policy`;
  - `ctx.resolved_budget` equals the resolution's budget when `execute_with_policy` is called;
  - with a retry policy and a retryable failure, `resolve_budget` is still awaited once;
  - when `_resolve_credentials` raises `ScheduleRunError`, `resolve_budget` is not called.
- [X] T017 [P] [US1] In `tests/unit/api/v1/endpoints/test_schedules.py`, add tests:
  - POST and PUT with `properties.dial.budget="team-a"` return 200/201, and the stored `properties` echo `{"dial": {"budget": "team-a"}}`;
  - POST with `"dial": {"budget": " a"}` returns 422 at `["body", "properties", "dial", "budget"]` and persists nothing;
  - the OpenAPI schema for `ScheduleProperties.dial` has a non-empty description mentioning all three states;
  - the `with_budget` example is present.

### Implementation

- [X] T018 [US1] In `src/lib/schemas/schedule.py`, add the budget schema (plan Design Notes §1, research R2):
  - the module constant `_BUDGET_PATTERN = r"^[\x21-\x7E](?:[\x20-\x7E]{0,254}[\x21-\x7E])?$"` and its compiled form;
  - the public function `is_valid_budget(value: object) -> bool`;
  - the model `DialProperties(BaseModel)` with `budget: str | None = Field(default=None, pattern=_BUDGET_PATTERN, description=...)`;
  - `ScheduleProperties.dial: DialProperties | None = Field(default=None, description=_DIAL_DESCRIPTION)`.

  `_DIAL_DESCRIPTION` must cover all three states:
  - omit or null: no budget;
  - `{"budget": "x"}`: every run is billed to DIAL budget `x` through the `X-DIAL-BUDGET` header;
  - `{}` or `{"budget": null}`: each run reads the owner's DIAL user preference `scheduler.budget`, and if it is unset there is no budget.

  It must also say the field applies to all target types. Add no target-type validation rule.
- [X] T019 [US1] Create `src/worker/budget.py`, schedule branches only (data-model §3):
  - `class BudgetSource(StrEnum)` with members `SCHEDULE = "schedule"`, `USER_PREFERENCES = "user_preferences"`, `NONE = "none"`;
  - `class BudgetResolution(BaseModel)` with fields `budget: str | None` and `source: BudgetSource`;
  - `async def resolve_budget(ctx: RunContext, credentials: OboCredentials, properties: ScheduleProperties) -> BudgetResolution`:
    - returns `(None, NONE)` when `properties.dial is None`;
    - returns `(dial.budget, SCHEDULE)` when `dial.budget` is set;
    - otherwise, for now, returns `(None, NONE)`; US2 fills in this branch.
  - Google-style docstrings.
- [X] T020 [US1] In `execute_run` in `src/worker/jobs.py`, add `resolution = await resolve_budget(ctx, credentials, properties)` right after `credentials = await _resolve_credentials(ctx)`, then `ctx.resolved_budget = resolution.budget`, before `resolve_executor(...)` / `execute_with_policy(...)`. Update the `execute_run` docstring to mention budget resolution.
- [X] T021 [US1] Add a `with_budget` entry to `_SCHEDULE_EXAMPLES` in `src/api/v1/endpoints/schedules.py`: a REST or chat_completion schedule with `"dial": {"budget": "team-a"}`, summary "Bill runs to a DIAL budget".

**Checkpoint**: US1 is fully functional. Explicit budgets are validated and sent on every attempt by all four target
types.

---

## Phase 4: User Story 4 - Existing schedules keep working unchanged (Priority: P1)

**Goal**: Schedules without `dial`, including rows stored before this feature, behave exactly as before.

**Independent Test**: Run a schedule stored without a `dial` key. No bucket or preferences request is made, no budget
header is added, and an `extra_headers` `X-DIAL-BUDGET` is sent unchanged.

### Tests (write first; these guard behavior and may already pass after Phases 2–3)

- [X] T022 [P] [US4] In `tests/unit/lib/schemas/test_schedule_schemas.py`, test that a stored snapshot dict without a `dial` key (copy a realistic pre-feature `kwargs`, including `schedule_id`) validates through `ScheduleProperties(**snapshot)` with `dial is None`.
- [X] T023 [P] [US4] In `tests/unit/worker/test_jobs.py`, test `execute_run` with a snapshot without `dial`:
  - `ctx.resolved_budget is None` when `execute_with_policy` is called;
  - `DialClient.get_bucket` and `DialClient.get_user_preferences` are never awaited (patch both).
- [X] T024 [P] [US4] In `tests/unit/worker/executors/test_rest.py`, test that with `ctx.resolved_budget=None` and `extra_headers={"X-DIAL-BUDGET": "manual"}` the request carries `X-DIAL-BUDGET: manual` unchanged.

### Implementation

- [X] T025 [US4] Fix any failures from T022–T024 in `src/worker/jobs.py`, `src/worker/budget.py` or `src/lib/schemas/schedule.py`. No new behavior is expected. If nothing fails, record "no change needed" in the PR description.

**Checkpoint**: US1 and US4 together form the releasable MVP.

---

## Phase 5: User Story 2 - Use the owner's DIAL user-preference budget (Priority: P2)

**Goal**: For `dial: {}` / `dial.budget: null`, each run reads `scheduler.budget` from the owner's preferences file,
using the owner's OBO credentials:
- 404 or an unset value → no budget;
- an invalid value → no budget, with a warning;
- any other failure → the run fails at stage `budget`, without calling the target or consuming retries.

**Independent Test**: With `{"scheduler": {"budget": "team-b"}}` in the owner's preferences file, a `dial: {}` schedule
sends `X-DIAL-BUDGET: team-b`. After the file changes to `team-c`, the next run sends `team-c`. A 503 from the
preferences endpoint gives a run with `status=error` and `result.stage="budget"`, and the target is never called.

### Tests (write first, must fail)

- [X] T026 [P] [US2] In `tests/unit/lib/test_settings.py`, add tests:
  - `user_preferences_path` defaults to `DEFAULT_USER_PREFERENCES_PATH`;
  - env `USER_PREFERENCES_PATH=/x/{user_bucket}/y.json` is accepted;
  - `ValidationError` is raised for each of: `/v1/files/static.json` (no placeholder), `/v1/{user_bucket}/{other}` (extra field), `v1/{user_bucket}/a.json` (no leading `/`), `/v1/{user_bucket!r}/a.json`, `/v1/{}/a.json`.
- [X] T027 [P] [US2] In `tests/unit/lib/clients/test_dial_client.py`, add tests:
  - `get_user_preferences(credentials, "/v1/files/b/.client_data/.user-config.json")`:
    - sends GET to `{base_url}{path}` with the OBO header and no `X-DIAL-BUDGET`;
    - returns the dict on 200 with an object body;
    - returns `None` on 404;
    - raises `DialServiceError` with `status_code` and `response_body` on 403 and 500;
    - raises `DialServiceError` with `status_code=None` on `httpx.ConnectError`;
    - raises `DialServiceError` on a 200 with a non-JSON body and on a 200 with a JSON list body.
  - `get_bucket` now raises `DialServiceError` (not `ConversationCreationError`) with `status_code` on a non-2xx, and with `status_code=None` on a transport error or a missing `bucket`. Update the existing `get_bucket` tests accordingly.
- [X] T028 [P] [US2] Extend `tests/unit/worker/test_budget.py` with preference-branch tests for `dial={}` and for `dial={"budget": None}`, mocking `DialClient.get_bucket` / `get_user_preferences`:
  - prefs `{"scheduler": {"budget": "team-b"}}` → `("team-b", USER_PREFERENCES)`;
  - prefs `None` (404) → `(None, NONE)`;
  - prefs `{}`, `{"scheduler": None}`, `{"scheduler": {}}`, `{"scheduler": {"budget": None}}` → `(None, NONE)`;
  - prefs `{"scheduler": "x"}`, `{"scheduler": {"budget": 5}}`, `{"scheduler": {"budget": ""}}`, `{"scheduler": {"budget": " a"}}` → `(None, NONE)`, and `user_preferences_budget_invalid` is logged with `value_type` and without the value (use `structlog.testing.capture_logs`);
  - the path passed to `get_user_preferences` is `settings.user_preferences_path` formatted with the percent-encoded bucket (bucket `"a b/c"` → `a%20b%2Fc`);
  - a custom `user_preferences_path` set through settings is honored;
  - `get_bucket` raising `DialServiceError(status_code=500)` → `BudgetResolutionError` with `status_code=500`;
  - `get_user_preferences` raising `DialServiceError(status_code=503, response_body="x")` → `BudgetResolutionError` with `status_code=503` and `response_body="x"`;
  - the `DialClient` is built with `ctx.http_client` when set.
- [X] T029 [P] [US2] In `tests/unit/worker/test_jobs.py`, add budget-stage failure tests: when `resolve_budget` raises `BudgetResolutionError("…", status_code=503, response_body="down")`, `execute_run`:
  - persists through `ScheduleRunRepository.mark_stage_error` a `RunError(stage="budget", error_text="…", credentials_response=None, budget_response={"status": 503, "body": "down"})`;
  - logs `budget_resolve_failed` with `status_code=503`;
  - never calls `resolve_executor` / `execute_with_policy`;
  - raises `ScheduleRunError` once, with `_persist_error` not called (no double persist).

  Also update the existing credentials-stage tests for the `_persist_credentials_error` → `_persist_stage_error` and `mark_credentials_error` → `mark_stage_error` renames.
- [X] T030 [P] [US2] In `tests/unit/lib/repositories/test_schedule_run_repository.py`:
  - rename the `mark_credentials_error` tests to `mark_stage_error`;
  - add a test that a `RunError(stage="budget", budget_response={...})` is stored as `result` with `stage == "budget"`, `budget_response` set and `credentials_response is None`;
  - add a test that a credentials-stage `RunError` dump now includes `"budget_response": None` and is otherwise unchanged.
- [X] T031 [P] [US2] In `tests/unit/lib/schemas/test_run.py` (or a new `tests/unit/lib/schemas/test_credentials.py` if `RunError` has no tests yet), test that `RunError` accepts `stage="budget"`, defaults `budget_response` to `None`, and rejects `stage="other"`.
- [X] T032 [P] [US2] In `tests/unit/worker/test_conversation.py`, update any test that expects `get_bucket` to raise `ConversationCreationError` so it raises `DialServiceError` instead. Assert conversation creation is still best-effort: `_maybe_create_conversation` logs `conversation_create_failed` and the run outcome is unchanged.

### Implementation

- [X] T033 [US2] In `src/lib/settings.py`, add `user_preferences_path: str = DEFAULT_USER_PREFERENCES_PATH` to `Settings`, with a `@field_validator("user_preferences_path")` that uses `string.Formatter().parse` (research R9):
  - require a leading `/`;
  - require every replacement field name to be exactly `user_bucket`, with no conversion or format spec;
  - require at least one such field.

  Raise `ValueError` with a message that names `USER_PREFERENCES_PATH`.
- [X] T034 [P] [US2] In `src/lib/exceptions/errors.py`, change and add the error types:
  - extend `DialServiceError` with `__init__(self, message: str, status_code: int | None = None, response_body: object = None)`, storing both attributes, and document them;
  - add `class BudgetResolutionError(SchedulerError)` with the same attributes and constructor as `OboCredentialsError`. Its docstring says it fails the run at stage `budget` and never carries credentials.
- [X] T035 [P] [US2] In `src/lib/schemas/credentials.py`, change `RunError.stage` to `Literal["credentials", "budget", "target"]` and add `budget_response: dict[str, Any] | None = None`.
- [X] T036 [US2] In `src/lib/clients/dial_client.py`, update `get_bucket` and add `get_user_preferences`:
  - `get_bucket` raises `DialServiceError` everywhere it raised `ConversationCreationError`:
    - on an HTTP status error, pass `status_code` and `response_body=_safe_body(exc.response)`;
    - on a transport error, use `status_code=None`;
    - for a missing `bucket`, pass the response `status_code`.

    Update its docstring: it is shared by conversation creation and budget resolution.
  - Add `async def get_user_preferences(self, credentials: OboCredentials, path: str) -> dict[str, Any] | None` (plan Design Notes §4):
    - GET `{self._base_url}{path}` with the OBO header;
    - 404 → `None`;
    - other `HTTPStatusError` → `DialServiceError(status_code, body)`;
    - `httpx.HTTPError` → `DialServiceError`;
    - a 2xx whose parsed body is not a `dict` (including a non-JSON body) → `DialServiceError("user preferences is not a JSON object", status_code=response.status_code)`.

  Remove the `ConversationCreationError` import if it becomes unused.
- [X] T037 [US2] In `src/worker/budget.py`, implement the preference branch of `resolve_budget` (data-model §3, research R5):
  1. build `client = DialClient(ctx.http_client or HttpClientProvider().client, settings.dial_url)`;
  2. `bucket = await client.get_bucket(credentials)`;
  3. build the path as `settings.user_preferences_path.format(user_bucket=quote(bucket, safe=""))`;
  4. `prefs = await client.get_user_preferences(credentials, path)`;
  5. read `scheduler.budget` defensively: a non-dict `scheduler` counts as missing;
  6. if the value is `None` → `(None, NONE)`;
  7. if `is_valid_budget(value)` → `(value, USER_PREFERENCES)`;
  8. otherwise log a warning `user_preferences_budget_invalid` with `run_id`, `schedule_id` and `value_type=type(value).__name__`, and return `(None, NONE)`.

  Wrap any `DialServiceError` from steps 2–4 in `BudgetResolutionError(str(exc), status_code=exc.status_code, response_body=exc.response_body)`.
- [X] T038 [US2] Rename `mark_credentials_error` to `mark_stage_error` in `src/lib/repositories/schedule_run_repository.py`, with a docstring covering the `credentials` and `budget` stages. Update every caller (`grep -rn mark_credentials_error src tests`).
- [X] T039 [US2] In `src/worker/jobs.py`, add the budget-stage failure path:
  - rename `_persist_credentials_error` to `_persist_stage_error`, calling `mark_stage_error`;
  - add `async def _resolve_budget_or_fail(ctx, credentials, properties) -> BudgetResolution`. It calls `resolve_budget`. On `BudgetResolutionError` it:
    1. builds `RunError(stage="budget", error_text=str(exc), budget_response={"status": exc.status_code, "body": exc.response_body})`;
    2. logs a warning `budget_resolve_failed` with `run_id`, `schedule_id`, `reason=str(exc)` and `status_code`;
    3. awaits `_persist_stage_error`;
    4. raises `ScheduleRunError(str(exc), schedule_id=..., run_id=...) from exc`.

  Replace the direct `resolve_budget` call from T020 with `_resolve_budget_or_fail`.

**Checkpoint**: US2 works on its own. Preference budgets are resolved per run, and failures are persisted at stage
`budget`.

---

## Phase 6: User Story 3 - Audit which budget a run used (Priority: P2)

**Goal**: Each run stores and exposes `resolved_budget` through REST and MCP. After resolution, every log line carries
`resolved_budget`, and one `budget_resolved` event records the source.

**Independent Test**: Run schedules with an explicit budget, a preference budget and no budget. `GET …/runs` and
`GET …/runs/{id}` show `resolved_budget` as `"team-a"`, `"team-b"` and `null`. A run whose target failed still shows
its budget. The logs show `budget_resolved` with the right `source`, and later lines carry `resolved_budget`.

### Tests (write first, must fail)

- [X] T040 [P] [US3] Create `tests/unit/migrations/test_add_resolved_budget.py`, following the pattern of `tests/unit/migrations/test_add_is_deleted.py`:
  - `down_revision == "c8d6f7a9b0e1"`;
  - upgrade issues one `add_column("schedule_runs", Column("resolved_budget", String(256), nullable=True))`;
  - downgrade drops `resolved_budget` from `schedule_runs`.
- [X] T041 [P] [US3] In `tests/unit/lib/models/test_schedule_run.py`, test that `ScheduleRun.resolved_budget` defaults to `None` and that the column is a nullable `String(256)`.
- [X] T042 [P] [US3] In `tests/unit/lib/repositories/test_schedule_run_repository.py`, add tests for `set_resolved_budget(run_id, "team-a")`:
  - it writes the column, commits and returns the row;
  - it returns `None` for an unknown run id;
  - it doesn't change `status`, `end_time` or `result`.
- [X] T043 [P] [US3] In `tests/unit/worker/test_jobs.py`, add persistence and logging tests:
  - after successful resolution with budget `"team-a"`, `set_resolved_budget(run_id, "team-a")` is awaited before `execute_with_policy`;
  - with budget `None` it is not called;
  - when `set_resolved_budget` raises, `resolved_budget_persist_failed` is logged at error level and the run still executes and succeeds;
  - `budget_resolved` is logged once with `source` (`schedule`, `user_preferences` or `none`);
  - inside `execute_with_policy`, `structlog.contextvars.get_contextvars()["resolved_budget"]` equals the resolved value (including `None`);
  - on a budget-stage failure, `budget_resolved` is not logged.
- [X] T044 [P] [US3] In `tests/unit/lib/services/test_schedule_run_service.py`, test that `list_runs` items and `get_run` include `resolved_budget` from the row, both `"team-a"` and `None`.
- [X] T045 [P] [US3] In `tests/unit/api/v1/endpoints/test_schedules.py`, test that `POST /v1/schedules/{id}/run` returns `"resolved_budget": null`. In `tests/unit/api/v1/endpoints/test_runs.py`, add a test that the list and detail responses contain `resolved_budget`. Assert that the OpenAPI schemas of `RunListItem` and `RunResponse` include `resolved_budget` with type string or null.
- [X] T046 [P] [US3] Create `tests/integration/test_runs_resolved_budget.py`, against PostgreSQL with DIAL and the target mocked via respx, following the fixtures in `tests/integration/test_runs_conversation_id.py` and `tests/integration/test_schedule_run_now.py`. Cover:
  - an explicit-budget REST schedule run on demand: the target request has `X-DIAL-BUDGET: team-a`, and `GET …/runs/{id}` returns `"resolved_budget": "team-a"`;
  - the target returns 500 with no retry: the run is `error` and still has `resolved_budget`;
  - `dial: {}` with prefs `{"scheduler": {"budget": "team-b"}}` → header `team-b` and `resolved_budget: "team-b"`;
  - `dial: {}` with a prefs 404 → no header and `resolved_budget: null`;
  - `dial: {}` with a prefs 503 → run `error`, `result.stage == "budget"`, `result.budget_response.status == 503`, and the target route was never called;
  - a schedule row inserted with `kwargs` lacking `dial` → no `/v1/bucket` or preferences calls, and `resolved_budget: null`.

### Implementation

- [X] T047 [P] [US3] In `src/lib/models/schedule_run.py`, add `resolved_budget: Optional[str] = Field(default=None, sa_type=String(256), sa_column_kwargs={"nullable": True})` and document it in the class docstring. It is `NULL` when there was no budget, when the run failed before or during resolution, when persisting the value failed, or when the run predates the feature.
- [X] T048 [P] [US3] Hand-write the migration `migrations/versions/20261221_1200_<rev>_add_resolved_budget_to_schedule_runs.py` in the style of `20260826_1200_a1b2c3d4e5f6_add_conversation_id_to_schedule_runs.py`:
  - a new 12-hex revision id, `down_revision = "c8d6f7a9b0e1"`;
  - upgrade: `op.add_column("schedule_runs", sa.Column("resolved_budget", sa.String(256), nullable=True))`;
  - downgrade: `op.drop_column("schedule_runs", "resolved_budget")`;
  - a docstring noting there is no backfill and existing runs read as `NULL`.
- [X] T049 [US3] Add `async def set_resolved_budget(self, run_id: str, budget: str) -> ScheduleRun | None` to `src/lib/repositories/schedule_run_repository.py`, mirroring `set_conversation_id`, with a Google-style docstring.
- [X] T050 [US3] In `src/worker/jobs.py`, after a successful `_resolve_budget_or_fail`:
  1. `ctx.resolved_budget = resolution.budget`;
  2. `bind_contextvars(resolved_budget=resolution.budget)`;
  3. `logger.info("budget_resolved", run_id=..., schedule_id=..., source=resolution.source)`;
  4. if the budget is not `None`, await a new helper `_persist_resolved_budget(run_id, schedule_id, budget)`. It opens a session, calls `set_resolved_budget`, logs a warning `run_record_missing` when it returns `None`, and on any exception logs `resolved_budget_persist_failed` at error level and returns without raising.

  All of this happens before `execute_with_policy`. The existing `clear_contextvars()` calls in `_execute_scheduled_job_inner` and `BackgroundRunLauncher._execute` already remove the binding; confirm, and add nothing more.
- [X] T051 [P] [US3] Add `resolved_budget: str | None = None` to `RunListItem` and `RunResponse` in `src/lib/schemas/run.py`.
- [X] T052 [US3] In `src/lib/services/schedule_run_service.py`, map `resolved_budget=run.resolved_budget` in `list_runs` (`RunListItem`) and `get_run` (`RunResponse`).
- [X] T053 [US3] In the run-now handler in `src/api/v1/endpoints/schedules.py` (the `RunListItem(...)` built near the `conversation_id=run.conversation_id` line), map `resolved_budget=run.resolved_budget`.

**Checkpoint**: All four stories work. Run records and logs give a full audit trail of the budget used.

---

## Phase 7: Polish & Cross-Cutting Concerns

- [X] T054 [P] Update `documentation/properties.md`:
  - add `dial` to the structure example, and a `dial` bullet covering the three states, the format rule (1–256 printable ASCII, no surrounding whitespace), that it applies to all target types, the header precedence, and per-run resolution from `scheduler.budget`;
  - state that it persists inside `schedules.kwargs` with no migration.
- [X] T055 [P] Update `documentation/api_contract.md` following [contracts/dial-budget.md](contracts/dial-budget.md):
  - add the `properties.dial` request field to Insert/Update Schedule;
  - add `resolved_budget` to the run list, run details and run-now responses;
  - add the `{"stage": "budget", ...}` result shape next to the credentials-stage shape (around the "`result` distinguishes *why* it failed" section), noting the additive `budget_response` key on credentials-stage results.
- [X] T056 [P] Update `documentation/db_tables.md`: add `schedule_runs.resolved_budget VARCHAR(256) NULL`, with its meaning and the cases in which it is NULL.
- [X] T057 [P] Update `documentation/scheduled_job_execution.md`: add the budget resolution step between credentials and target execution, the `budget` failure stage, and the fact that the target is not called and retries are not consumed.
- [X] T058 [P] In `README.md`, add `USER_PREFERENCES_PATH` to both the API and worker env-var tables (the tables containing `DIAL_URL` near lines 327 and 372): default `/v1/files/{user_bucket}/.client_data/.user-config.json`, not required, must contain `{user_bucket}`.
- [X] T059 [P] Add a `CHANGELOG.md` entry under the unreleased section: "DIAL budget support: `properties.dial.budget`, user-preference budget, `X-DIAL-BUDGET` header, `resolved_budget` on runs, `USER_PREFERENCES_PATH` setting".
- [X] T060 [P] Create `tests/e2e/4.1-Schedule-with-budget.http`, in the style of `tests/e2e/3.1-Run-schedule-now.http` and using variables from `http-client.env.json`, covering [quickstart.md](quickstart.md) §2 steps 1, 3, 4 and 7:
  - create with an explicit budget;
  - run now;
  - get the run;
  - create with `dial: {}`;
  - a 422 case.
- [X] T061 Run `uv run alembic upgrade head`, then `uv run alembic revision --autogenerate -m "check"`. Confirm the generated revision is empty, then delete it.
- [X] T062 Run the quality gates and fix all findings: `uv run ruff check src tests`, `uv run ruff format src tests`, `uv run mypy src tests`, `uv run pytest --cov=src`.
- [X] T063 Following constitution "Project SDLC":
  1. spawn `code-review-agent` without the implementation context, pointing it at `specs/046-dial-budget-support/` and the branch diff;
  2. address its report, saved as `specs/046-dial-budget-support/review_report.md`;
  3. repeat until no issues remain;
  4. re-run T062.
- [ ] T064 Run the integration tests (`uv run pytest tests/integration`) and walk through the manual scenarios in [quickstart.md](quickstart.md) §2. The API must run on a port other than 5000 on this machine.

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: none.
- **Foundational (Phase 2)**: depends on T001. Blocks every story.
- **US1 (Phase 3)**: depends on Phase 2.
- **US4 (Phase 4)**: depends on US1 (it guards the resolver and the `execute_run` wiring added in T019–T020).
- **US2 (Phase 5)**: depends on US1 (it extends `src/worker/budget.py` and the `execute_run` wiring).
- **US3 (Phase 6)**:
  - depends on US1, for the resolution call in `execute_run`;
  - T050 also depends on US2's T039 (`_resolve_budget_or_fail`);
  - T040–T049 and T051–T053 can start once US1 is done.
- **Polish (Phase 7)**: depends on all the stories you choose to ship.

### Within Each Phase

- Write the tests first and confirm they fail (Constitution III).
- Schemas and models come before services; services before `jobs.py` wiring; wiring before API mapping.
- `src/worker/jobs.py` is edited by T020, T039 and T050 in that order, so never run them in parallel.
- `tests/unit/worker/test_jobs.py` is edited by T016, T023, T029 and T043 in that order.
- `src/lib/repositories/schedule_run_repository.py`: T038 comes before T049.
- `src/lib/schemas/run.py`: T008 comes before T051.

### Parallel Opportunities

- Phase 2: T002–T007 in parallel; T010–T013 in parallel after T009.
- US1: T014–T017 in parallel.
- US2: T026–T032 in parallel. T034 and T035 in parallel, then T036 → T037 → T038 → T039.
- US3: T040–T046 in parallel. T047, T048 and T051 in parallel.
- Polish: T054–T060 in parallel.

---

## Parallel Example: User Story 2

```text
# Tests first, all in different files:
T026 tests/unit/lib/test_settings.py
T027 tests/unit/lib/clients/test_dial_client.py
T028 tests/unit/worker/test_budget.py
T030 tests/unit/lib/repositories/test_schedule_run_repository.py
T031 tests/unit/lib/schemas/test_run.py
T032 tests/unit/worker/test_conversation.py

# Then independent implementation files:
T034 src/lib/exceptions/errors.py
T035 src/lib/schemas/credentials.py
```

## Parallel Example: User Story 3

```text
T040 tests/unit/migrations/test_add_resolved_budget.py
T041 tests/unit/lib/models/test_schedule_run.py
T044 tests/unit/lib/services/test_schedule_run_service.py
T046 tests/integration/test_runs_resolved_budget.py
# then
T047 src/lib/models/schedule_run.py
T048 migrations/versions/20261221_1200_<rev>_add_resolved_budget_to_schedule_runs.py
T051 src/lib/schemas/run.py
```

---

## Implementation Strategy

### MVP First (US1 + US4)

1. Phase 1 → Phase 2 → Phase 3 (US1) → Phase 4 (US4).
2. **Stop and validate**: explicit budgets are sent on every attempt for all target types, and existing schedules are
   untouched.
3. This slice can ship on its own: no migration and no new setting.

### Incremental Delivery

1. MVP (US1 + US4).
2. Add US2, which brings in the preference budget, the new setting and the `budget` failure stage.
3. Add US3, which brings in the `resolved_budget` column and migration, API exposure and log binding.
4. Polish: docs, e2e, quality gates, code-review loop and integration run.

### Notes

- Never log OBO header values or preference file contents. Log only the budget value, the source and `value_type`.
- No `print()`, no `assert` in `src/`, `__init__.py` files stay empty, and imports are absolute.
- Commit after each phase checkpoint.
