# Tasks: Return the Failure Reason in the Runs List

**Spec**: [spec.md](./spec.md) | **Plan**: [plan.md](./plan.md) | **Data model**: [data-model.md](./data-model.md)
**Contract**: [runs-list-error-text.md](./contracts/runs-list-error-text.md)

Feature adds one optional, nullable `error_text` field to `RunListItem`, filled in
`ScheduleRunService.list_runs` from the already-loaded `result` of failed runs and cut to 1000
characters. No migration, no repository change, no endpoint code change.

**Legend**: `[P]` = parallelisable (different files, no incomplete dependency). `[US1]`/`[US2]` =
user-story phase label. Every task names its exact file path. TDD is NON-NEGOTIABLE (Constitution
Principle III): within each user-story phase, test tasks are written and confirmed RED before
implementation.

---

## Phase 1: Setup (baseline)

- [x] T001 Run and record the baseline quality gates, all must be green: `uv run ruff check src tests`, `uv run ruff format --check src tests`, `uv run mypy src`, `uv run pytest`.

**Checkpoint**: baseline gates green.

---

## Phase 2: Foundational (Blocking Prerequisites)

- [x] T002 [P] In `tests/unit/lib/schemas/test_run.py`, add `TestRunListItemErrorText`: `RunListItem` without `error_text` defaults to `None` and `model_dump()` contains the key as `None`; `RunListItem(error_text="boom")` keeps and dumps `"boom"` (data-model.md §5 cases 1, 2). Confirm RED.
- [x] T003 Add `RUN_LIST_ERROR_TEXT_MAX_LENGTH = 1000` with a one-line comment to `src/lib/constants.py` (data-model.md §2).
- [x] T004 Add `error_text: str | None = None` to `RunListItem` in `src/lib/schemas/run.py`, after `conversation_id` (data-model.md §3). Makes T002 GREEN. `RunResponse` is not changed.

**Checkpoint**: schema field and constant in place; baseline gates still green.

---

## Phase 3: User Story 1 — See why a run failed directly in the runs list (Priority: P1)

**Goal**: A failed run's stored reason is returned in the runs list, cut to 1000 characters, while the
run detail keeps the full reason.

**Independent Test**: Seed a failed run with a known `result.error_text`, `GET /v1/schedules/{id}/runs`,
and confirm the item's `error_text` equals the reason (quickstart.md US1; SC-001, SC-002).

### Tests for User Story 1 — TDD, write FIRST, verify RED before implementing

- [x] T005 [P] [US1] In `tests/unit/lib/services/test_schedule_run_service.py`, add `TestScheduleRunServiceListErrorText` covering: target failure `{"error_text": "boom"}` → `"boom"`; credentials failure → only the reason; a 1500-char reason → exactly its first 1000 chars; a reason with surrounding whitespace → stripped; `get_run` on the same long-reason run still returns the full, uncut `result` (data-model.md §5 cases 3, 4, 5, 6, 11). Confirm RED.
- [x] T006 [P] [US1] Create `tests/integration/test_runs_error_text.py` (mirroring the fixtures of `tests/integration/test_runs_conversation_id.py`): a seeded failed run is listed with its `error_text`; a long reason is cut in the list and full in `GET /v1/schedules/{id}/runs/{run_id}` (data-model.md §5 cases 12-failed-half, 13). Confirm RED (requires `TEST_DB_URL`).

### Implementation for User Story 1

- [x] T007 [US1] In `src/lib/services/schedule_run_service.py`, add the module-level helper `_list_error_text(run: ScheduleRun) -> str | None` (data-model.md §4) and pass `error_text=_list_error_text(run)` to the `RunListItem(...)` built in `list_runs`. No signature/ownership/pagination/ordering change; `get_run` untouched. Makes T005 and T006 GREEN.
- [x] T008 [US1] Confirm no code change is needed in `src/api/v1/endpoints/runs.py` or `src/api/v1/endpoints/schedules.py` — `response_model=Page[RunListItem]` picks up the field, and `run_schedule_now` keeps building `RunListItem` without `error_text`.

**Checkpoint**: US1 acceptance scenarios 1.1/1.2/1.3 satisfied; all US1 tests GREEN.

---

## Phase 4: User Story 2 — Runs without a failure reason stay unambiguous and light (Priority: P1)

**Goal**: Every run without a recorded failure reason reports `error_text: null`, and no run's
`result` payload appears in the list.

**Independent Test**: List a schedule with a successful run (large result), an in-progress run and a
failed run without a reason; each reports `error_text: null` and no item has a `result` key
(quickstart.md US2; SC-003, SC-004).

### Tests for User Story 2 — TDD, write FIRST, verify RED before implementing

- [x] T009 [P] [US2] In `tests/unit/lib/services/test_schedule_run_service.py` (`TestScheduleRunServiceListErrorText`), add: failed run with `result=None`, `{}`, a non-dict result, a non-string `error_text`, a blank `error_text` → `None`; successful run whose result contains `error_text` → `None`; in-progress and missed runs → `None`; mixed page → reason only on the failed run (data-model.md §5 cases 7, 8, 9, 10).
- [x] T010 [P] [US2] In `tests/integration/test_runs_error_text.py`, add: a successful run with a result is listed with `error_text: null` and without a `result` key; a failed run without a reason is listed with `error_text: null` (data-model.md §5 case 12-null-half).

### Implementation for User Story 2

- [x] T011 [US2] Verify T009/T010 pass against the T007 helper; adjust `_list_error_text` only if a case fails. No new production code is expected.

**Checkpoint**: US2 acceptance scenarios 2.1/2.2/2.3 satisfied; all tests GREEN.

---

## Phase 5: Polish & Cross-Cutting

- [x] T012 [P] Update `documentation/api_contract.md` "Schedule run list": add `conversation_id` and `error_text` to the item example and a note on the 1000-character limit and the run detail as the source of the full reason.
- [x] T013 [P] Add an `### Added` entry under `## [Unreleased]` in `CHANGELOG.md` for `error_text` on the runs list. *(Dropped when ported to `ai-dial-scheduler`: `CHANGELOG.md` covers releases up to 0.3.1 only; later release notes are generated from the commit history.)*
- [x] T014 Run all quality gates and fix any finding: `uv run ruff check src tests`, `uv run ruff format --check src tests`, `uv run mypy src`, `uv run pytest --cov=src`, and the integration suite with `TEST_DB_URL` set.
- [x] T015 Run `code-review-agent` with `spec-dir=specs/045-run-list-error-text`, address `code-review-report.md`, and re-run it until every issue is resolved.

---

## Dependencies

- T001 → T002–T004 → (T005, T006) → T007 → T008 → (T009, T010) → T011 → (T012, T013) → T014 → T015.
- US2 has no production code of its own: it is satisfied by the US1 helper and only adds coverage.
