# Implementation Plan: Return the Failure Reason in the Runs List

**Branch**: `045-run-list-error-text` | **Date**: 2026-10-19 | **Spec**: [spec.md](./spec.md)
**Input**: Feature specification from `specs/045-run-list-error-text/spec.md`

## Summary

Expose a failed run's already-stored failure reason in the runs list so clients stop calling the
run detail endpoint once per failed run. The reason is written by the worker into
`schedule_runs.result` as `error_text` for both target failures (`mark_error`) and credentials
failures (`mark_credentials_error`), and `ScheduleRunRepository.list_for_schedule` already loads the
full `ScheduleRun` rows — `result` included — for every page. The change is therefore read-side only:
a nullable `error_text` field on `RunListItem`, filled in `ScheduleRunService.list_runs` from
`run.result["error_text"]` when the run is `error` and the value is a non-blank string, cut to
`RUN_LIST_ERROR_TEXT_MAX_LENGTH` (1000) characters. No migration, no repository change, no endpoint
code change, and `RunResponse` (run detail) is untouched.

## Technical Context

**Language/Version**: Python 3.14
**Primary Dependencies**: No new dependencies — Pydantic v2, FastAPI, SQLModel already in use.
**Storage**: None. Reads the existing `schedule_runs.result` JSONB column already selected by
`list_for_schedule`. No schema change, no backfill; historical failed runs already carry `error_text`.
**Testing**: pytest + pytest-asyncio (`asyncio_mode = "auto"`), pytest-mock. TDD per Constitution III.
**Target Platform**: Linux container — API service (the worker is not touched).
**Project Type**: Web service (API + APScheduler worker sharing `lib/`).
**Performance Goals**: SC-001 — 0 extra detail requests per failed run; SC-004 — per-item growth of
the list response bounded by 1000 characters. No extra database query: `result` is already loaded.
**Constraints**: List-only exposure (FR-005, FR-006); the full `result` must never be added to
`RunListItem` because a successful run's result can be the target's entire response body.
**Scale/Scope**: Very small — `src/lib/constants.py`, `src/lib/schemas/run.py`,
`src/lib/services/schedule_run_service.py`, plus mirrored unit tests and one integration test file.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-checked after Phase 1 design.*

| Principle | Pre-Design | Post-Design | Notes |
|-----------|-----------|-------------|-------|
| I. Reliability First | ✅ | ✅ | Pure in-memory mapping of already-loaded rows; defensive against a missing/`None` result, a result that is not a dict, and a non-string or blank `error_text` — none of them can fail the list request. No new I/O. |
| II. Observability (NON-NEGOTIABLE) | ✅ | ✅ | No scheduling decision is added or changed (no enqueue/dequeue/delay/retry/discard), so no new log events are required; the existing `Listing runs` log is unchanged. The failure reason itself is not logged. |
| III. Test-First (NON-NEGOTIABLE) | ✅ | ✅ | data-model.md §4 enumerates the test cases (schema, service mapping, integration) written RED-first before implementation. |
| IV. Contract-Driven API | ✅ | ✅ | One contract file under `contracts/`; an additive nullable response field — non-breaking, no major version bump. FastAPI's generated OpenAPI picks it up through the existing `response_model`. |
| V. Simplicity & YAGNI | ✅ | ✅ | One field, one module-level helper, one constant. No new endpoint, query parameter, column, or repository method. `list_runs` keeps its signature. |

No violations. Complexity Tracking table is empty (below).

## Patterns.md Issues Flagged

- **Never expose the full `result` in the list.** For a successful run `result` holds the target's
  response (`{"status_code", "body"}` for REST, the full completion for `chat_completion`/`responses`).
  Only the single `error_text` string is projected (FR-005, SC-004).
- **Only for `error` runs.** `error_text` is read only when `run.status == ScheduleRunStatus.ERROR`, so a
  successful run whose target response happens to contain an `error_text` key is never misreported.
- **Cut in the list only.** The 1000-character limit applies to `RunListItem.error_text`; `RunResponse`
  keeps returning `result` verbatim, so the full reason stays one request away (FR-006).
- **Don't change the "run now" response.** `POST /schedules/{id}/run` also returns `RunListItem`; it
  reports a just-started run, so it keeps constructing the item without `error_text` (default `None`).

## Project Structure

### Documentation (this feature)

```text
specs/045-run-list-error-text/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   └── runs-list-error-text.md
├── checklists/
│   └── requirements.md
└── tasks.md
```

### Source Code (files this feature touches)

```text
src/
├── lib/
│   ├── constants.py                            # + RUN_LIST_ERROR_TEXT_MAX_LENGTH = 1000
│   ├── schemas/
│   │   └── run.py                              # + error_text: str | None = None on RunListItem
│   └── services/
│       └── schedule_run_service.py             # + _list_error_text(run); map it in list_runs
└── api/
    └── v1/endpoints/                           # NO code change (field flows via response_model)

tests/
├── unit/lib/schemas/test_run.py                # RunListItem error_text default/serialisation
├── unit/lib/services/test_schedule_run_service.py  # list_runs mapping cases
└── integration/test_runs_error_text.py         # GET /v1/schedules/{id}/runs end to end
```

## Complexity Tracking

*No Constitution Check violations — nothing to justify.*

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| — | — | — |
