# Review Report: DIAL Budget Support for Schedule Runs

- **spec-dir**: `specs/046-dial-budget-support/`
- **Date**: 2026-12-21
- **Mode**: Fresh Review
- **Scope**: uncommitted changes on `046-dial-budget-support` (`git diff HEAD` plus untracked files). `dial/`,
  `CLAUDE.md` and `../../../../AppData/Roaming/JetBrains/PyCharm2026.3/scratches/scheduler/task-refined.md` are excluded.
- **Artifacts consulted**: spec.md, plan.md, data-model.md, contracts/dial-budget.md, tasks.md, CLAUDE.md
- **Checks run**: `uv run pytest tests/unit` (1752 passed), `uv run ruff check src tests` (clean),
  `uv run ruff format --check src tests` (clean), `uv run mypy src` (clean). Integration tests were not run
  because they need `TEST_DB_URL`.

## Summary

**Approved with minor suggestions.** The implementation follows the spec, plan and contract closely:
- Budget resolution flow, 404 and unset-preference handling, and the budget-stage failure path are correct. That
  path persists the error once, does not call the target, and does not consume the retry policy.
- Retries reuse one resolution. The contextvars are bound after resolution and cleared by both callers.
- Header replacement is case-insensitive.
- Persistence happens before the first attempt.

No blockers or majors were found. The remaining items are hardening, test-coverage gaps and documentation wording.

## Critical Issues

None.

## Improvements

### I1: Identity-header precedence is not case-insensitive (FR-016)
- **Severity**: minor (existing behaviour, not a regression from this change)
- **Status**: Open
- **Files**:
  - `src/worker/executors/rest.py:19`
  - `src/worker/executors/sse.py:20`
  - `src/worker/executors/base.py:23`
  - `src/worker/executors/chat_completion.py` / `responses.py` (`extra_headers`)
- **Problem**: FR-016 requires header names to be compared case-insensitively, with the owner's identity header
  always winning. The new helper does this correctly for the budget header only.
  - **REST/SSE**: these merge `{**custom, credentials.header_name: value}`. A custom `api-key` next to an OBO
    `Api-Key` keeps both keys, and httpx sends both. Verified:
    `httpx.Headers({'api-key':'a','Api-Key':'b'}).raw` holds two entries.
  - **Chat/responses**: the openai SDK merges `extra_headers` over its own auth headers. A custom `api-key` in
    `extra_headers` therefore overrides the OBO key rather than losing to it.

  The plan's tests only cover an identically spelled name, so this gap is not caught.
- **Fix**:
  - REST/SSE: drop every custom header whose lower-cased name equals `credentials.header_name.lower()` before
    adding the OBO header. One way is a small shared helper `_drop_header(headers, name)` used by
    `build_target_headers`, with the OBO name removed at the call site.
  - Chat/responses: filter out the SDK auth header names (`api-key`, `authorization`) from `extra_headers`.
  - Add one test per executor with a case-variant identity header. If this is out of scope for 046, narrow the
    FR-016 wording instead.

### I2: `DialProperties` silently accepts unknown keys, and a typo changes the billing behaviour
- **Severity**: minor
- **Status**: Open
- **File**: `src/lib/schemas/schedule.py:169` (class `DialProperties`)
- **Problem**: `DialProperties` uses Pydantic's default `extra="ignore"`. A typo such as
  `"dial": {"budgte": "team-a"}` validates as `{"budget": null}`. That opts the schedule in to the owner-preference
  lookup, so runs may be billed to a different budget than intended, or to none, with no error at create time.
  The empty-object form is meaningful here (contract §1), so a misspelled key silently switches between the
  explicit and preference modes.
- **Fix**: add `model_config = ConfigDict(extra="forbid")` to `DialProperties`, so unknown keys are rejected with
  422 at `body.properties.dial.<key>`. Stored data is unaffected, because `model_dump` only ever writes `budget`.
  Add a schema test for this.

### I3: Integration coverage misses two items listed in the plan
- **Severity**: minor
- **Status**: Open
- **File**: `tests/integration/test_runs_resolved_budget.py` (around lines 180 and 234)
- **Problem**: The plan's integration list has two cases that are not covered:
  - **On-demand parity (FR-008)**: "an on-demand run behaves the same as a scheduled one". Every test calls
    `execute_run` directly, so `BackgroundRunLauncher._execute` is never exercised end-to-end with a budget. Its
    `clear_contextvars` and `ScheduleRunError` swallowing are not checked against a budget-stage failure.
  - **Helper calls (FR-017)**: no test asserts that helper requests carry no `X-DIAL-BUDGET`. These are the OBO
    credentials, bucket and preferences requests, which `FakeDial.calls` already records. The unit `DialClient`
    tests that the plan says check "no `X-DIAL-BUDGET`" are not needed for correctness today, because helpers
    never receive the budget. An integration assertion would still guard against a future regression, for
    example someone moving budget injection into a shared client.
- **Fix**:
  - In `test_header_sent_and_budget_exposed` and `test_preference_budget_is_used`, add:
    ```python
    for request in fake_dial.calls:
        if str(request.url) != TARGET_URL:
            assert "x-dial-budget" not in request.headers
    ```
  - Add one test that drives `BackgroundRunLauncher(http_client, timeouts).launch(...)` and then `drain()`, for an
    explicit budget and for a 503 preference outage.

## Minor Suggestions

### M1: Budget lookups use the run's long read timeout (SC-006)
- **Severity**: nit
- **Status**: Open
- **File**: `src/worker/budget.py:91`
- **Problem**: `DialClient(ctx.http_client or HttpClientProvider().client, ...)` uses the run's HTTP client, whose
  read timeout is sized for long LLM calls. If DIAL hangs during the bucket or preferences GET, the run start
  stalls for that whole timeout. This matches how `_resolve_credentials` works, so it is consistent, but it is
  worth knowing.
- **Fix (optional)**: pass a short per-request `timeout=` on the two helper GETs, or accept the risk and document
  it.

### M2: Percent-encoding does not neutralise `.` and `..`
- **Severity**: nit
- **Status**: Open
- **File**: `src/worker/budget.py:94`
- **Problem**: `quote(bucket, safe="")` leaves `.` unescaped. httpx removes dot segments when it normalises a path,
  so a bucket of `..` would change the address structure. The spec edge case "can't change the address structure"
  covers exactly this. Buckets are issued by DIAL, so the risk is theoretical.
- **Fix (optional)**: reject a bucket that is empty, `.` or `..` by raising
  `DialServiceError("invalid bucket", ...)`, which then fails the run at stage `budget`. Add a test.

### M3: Wording in `documentation/api_contract.md`
- **Severity**: nit
- **Status**: Open
- **File**: `documentation/api_contract.md:341`
- **Problem**: The sentence reads "the same `stage: "credentials"` / `stage: "budget"` result shapes when the
  owner's on-behalf-of credentials cannot be obtained". The budget stage is not a credentials failure.
- **Fix**: change it to "... result shapes when the owner's on-behalf-of credentials or DIAL budget cannot be
  obtained."

### M4: Deployment-order note missing from CHANGELOG
- **Severity**: nit
- **Status**: Open
- **File**: `CHANGELOG.md` (the 046 entry under `[Unreleased]`)
- **Problem**: The entry does not mention ordering during a rollout:
  - Migration `d9e7a8b0c1f2` must be applied before the new API and worker start, because `ScheduleRun` now
    selects `resolved_budget`.
  - During a mixed rollout, a pre-046 worker ignores `properties.dial`, because `ScheduleProperties` keeps the
    default `extra="ignore"`. Those runs go out without a budget and nothing reports it.
- **Fix (optional)**: add one sentence to the CHANGELOG entry.

## Intent Alignment

- **FR-001 to FR-005**: implemented. Pattern, length and printable-ASCII rules are enforced. `dial` is accepted for
  all target types. The OpenAPI descriptions cover the three states, and the `with_budget` example is added.
  - Unknown keys inside `dial` are not rejected (I2). The spec is silent on this; it is a hardening suggestion.
- **FR-006 to FR-008**: implemented. Resolution runs once, after credentials and before
  `execute_with_policy`. `ctx.resolved_budget` is reused by every attempt. Scheduled and on-demand runs share
  `execute_run`.
- **FR-009 to FR-014**: implemented as specified:
  - the default path, the startup validator using `string.Formatter().parse`, and OBO credentials for both GETs;
  - the treatment of 404, missing, null and invalid values;
  - failures on a non-404 status, a transport error, a non-object body, or a bucket failure;
  - `stage="budget"` with `budget_response`, no target call, and no retries.
- **FR-015 to FR-017**: the budget header is injected for all four executors and replaces case-variants. Helpers
  never receive it. The case-insensitive identity-header precedence part of FR-016 is not fully met (I1, an
  existing gap).
- **FR-018 to FR-020**: implemented as specified:
  - `resolved_budget` is bound in contextvars, including an explicit `None`;
  - `budget_resolved` is logged once with `source`;
  - `budget_resolve_failed` carries `reason` and `status_code`;
  - `user_preferences_budget_invalid` logs only `value_type`;
  - no credentials or preference-file contents are logged or persisted. A non-object 2xx body is not stored in
    `budget_response`.
- **FR-021 to FR-023**: implemented: the nullable `VARCHAR(256)` column, migration `d9e7a8b0c1f2` chained to
  `c8d6f7a9b0e1`, persistence before the first attempt that logs and swallows failures, and `resolved_budget` on
  the list, detail and run-now responses.
- **FR-024**: properties.md, api_contract.md, db_tables.md, scheduled_job_execution.md, both README env tables and
  CHANGELOG are updated and accurate, apart from M3.
- **Backward compatibility**:
  - Stored schedules without `dial` validate to `dial=None`, which makes no lookups and adds no header.
  - Stored run results are unchanged. Credentials-stage results only gain an additive `budget_response: null`.
  - The `get_bucket` exception change is safe for conversation creation, because `_maybe_create_conversation`
    catches `Exception`. A test was added for this.

## Checklist Pass

- **Correctness & logic**: passed. The budget-stage path is not double-persisted: `except ScheduleRunError: raise`
  bypasses `_persist_error`, which the tests check. Retries reuse one resolution. Contextvars are cleared in both
  `_execute_scheduled_job_inner` and `BackgroundRunLauncher._execute`.
- **Type safety**: passed (mypy is clean).
- **Code style & conventions**: passed. ruff check and format are clean, Google-style docstrings are present,
  there is no `print` or `assert` in `src`, and `__init__.py` files are untouched.
- **Architecture & design**: passed. The resolver is in `src/worker/` and the client stays free of settings.
  Functions take at most 3 parameters. The HTTP client is taken from `ctx` or the worker provider, with no globals.
- **Database & ORM**: passed. No raw SQL, the migration is hand-written and autogenerate-compatible, and the
  repository method follows the existing `set_conversation_id` pattern.
- **Project structure**: passed. Tests mirror `src/`.
- **Testing**: mostly passed. Unit coverage is thorough. Two integration gaps remain (I3).
- **Security**: passed. Budgets are not secret per the spec. OBO tokens and preference contents are never logged.

## Resolution (round 1)

| ID | Disposition |
|----|-------------|
| I1 | Not changed. Pre-existing OBO-header merge behaviour, explicitly out of scope per research R4 ("FR-016's case-insensitive comparison is applied to the budget header only"). Candidate for a follow-up. |
| I2 | Fixed: `DialProperties` uses `extra="forbid"`; test `test_unknown_key_in_dial_is_rejected`. |
| I3 | Fixed: integration test asserts the OBO, bucket and preferences calls carry no `X-DIAL-BUDGET`; new `TestOnDemandLauncher` runs through `BackgroundRunLauncher`. |
| M1 | Not changed. Lookups share the run's client like the OBO lookup; connect timeout still bounds an unreachable DIAL. |
| M2 | Not changed. Buckets are DIAL-issued identifiers; no `.`/`..` values occur. |
| M3 | Fixed in `documentation/api_contract.md`. |
| M4 | Fixed: upgrade note added to the CHANGELOG entry. |

After the fixes: ruff, `mypy src` clean; 2000 tests pass (unit + integration against PostgreSQL).
