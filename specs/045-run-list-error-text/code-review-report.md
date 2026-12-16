# Review Report

- **spec-dir**: `specs/045-run-list-error-text`
- **Date**: 2026-10-19
- **Run mode**: Verification (second run; first run was a Fresh Review on the same date)
- **Branch**: `045-run-list-error-text` (uncommitted working tree vs `origin/development`)
- **Artifacts consulted**: `spec.md`, `plan.md`, `tasks.md`, `data-model.md`, `research.md`,
  `contracts/runs-list-error-text.md`, `quickstart.md`, `checklists/requirements.md`; project rules in
  `CLAUDE.md` and `.specify/memory/constitution.md`.
- **Files reviewed**: `src/lib/constants.py`, `src/lib/schemas/run.py`,
  `src/lib/services/schedule_run_service.py`, `tests/unit/lib/schemas/test_run.py`,
  `tests/unit/lib/services/test_schedule_run_service.py`, `tests/integration/test_runs_error_text.py`,
  `CHANGELOG.md`, `documentation/api_contract.md`. Context read (unchanged): `src/lib/models/schedule_run.py`,
  `src/lib/db/enums.py`, `src/api/v1/endpoints/schedules.py` (`run_schedule_now`),
  `src/api/v1/endpoints/runs.py`, `tests/integration/test_runs_conversation_id.py`.
- **Quality gates**: not re-run by the reviewer (no `uv` on the review host); reported green by the
  implementer after the fixes (ruff check, ruff format --check, mypy src, full pytest incl. integration).

## Summary

**Approved.** All six issues recorded in the fresh review (I1, M1–M5) are resolved. The fixes stay
within the files already in the change set, and the rewritten helper keeps exactly the same behaviour,
so no new issue came out of them. The production code still matches `plan.md` / `data-model.md`.

## Verification Summary

| ID | Severity | Status | Resolution |
|----|----------|--------|------------|
| I1 | Improvement | Resolved | Run-now example in `api_contract.md` now includes `"error_text": null`. |
| M1 | Minor | Resolved | Helper strips once into `stripped`. |
| M2 | Minor | Resolved | Credentials-failure unit test asserts `credentials_response` is absent. |
| M3 | Minor | Resolved | Constant pin moved to its own test `test_list_limit_is_1000_characters`. |
| M4 | Minor | Resolved | CHANGELOG entry now mentions the run-now response and the generated MCP tools. |
| M5 | Minor | Resolved | `tasks.md` T001–T014 ticked; only T015 (this review loop) remains open. |

## Critical Issues

None.

## Improvements

### I1 — Run-now response example in the API contract omits the new `error_text` field
- **Status**: Resolved
- **File**: `documentation/api_contract.md:248-257` ("Run schedule now" JSON example); response built at
  `src/api/v1/endpoints/schedules.py:336-342`
- **Problem (original)**: `POST /schedules/{schedule_id}/run` returns `RunListItem`, so its 202 body
  always includes `"error_text": null`, but the contract example showed only
  `id/status/start_time/end_time/conversation_id` (Constitution "Development Workflow": contract must be
  updated when an API interface changes).
- **Fix (suggested)**: add `"error_text": null` to the example.
- **Resolution**: The example now ends with `"conversation_id": null, "error_text": null`
  (`documentation/api_contract.md:250-257`). The optional explanatory sentence was not added. It is not
  needed, because the run-list section right below defines the field, and the CHANGELOG states it is
  always `null` on run-now.

## Minor Suggestions

### M1 — `error_text.strip()` is computed twice
- **Status**: Resolved
- **File**: `src/lib/services/schedule_run_service.py:13-27`
- **Resolution**: The helper now does `stripped = error_text.strip()` and returns
  `stripped[:RUN_LIST_ERROR_TEXT_MAX_LENGTH] if stripped else None`. Behaviour is unchanged: non-string → `None`,
  blank → `None`, otherwise stripped and cut. All `None` branches are still covered by
  `test_failed_run_without_a_textual_reason_maps_to_none`.

### M2 — Unit test for the credentials failure does not assert `credentials_response` is absent
- **Status**: Resolved
- **File**: `tests/unit/lib/services/test_schedule_run_service.py:452-471`
- **Resolution**: The test dumps the item once and asserts `result`, `stage` and `credentials_response`
  are all absent (line 471).

### M3 — Behaviour test also pins the constant's value
- **Status**: Resolved
- **File**: `tests/unit/lib/services/test_schedule_run_service.py:473-487`
- **Resolution**: The new `test_list_limit_is_1000_characters` (line 473) pins the value.
  `test_cuts_a_long_reason_to_the_list_limit` now checks only the truncation behaviour.

### M4 — CHANGELOG entry does not mention the other surfaces that gain the field
- **Status**: Resolved
- **File**: `CHANGELOG.md:9-15`
- **Resolution**: The entry now adds that the field is on `RunListItem`, so the
  `POST /v1/schedules/{schedule_id}/run` response (always `null` there) and the MCP tools generated
  from both operations gain it too.

### M5 — `tasks.md` checkboxes not ticked
- **Status**: Resolved
- **File**: `specs/045-run-list-error-text/tasks.md`
- **Resolution**: T001–T014 are now `- [x]`. T015 (the review loop itself) stays `- [ ]`, which is
  correct until this report is closed.

## Intent Alignment

No change since the fresh review. The implementation still satisfies FR-001–FR-007 and SC-002–SC-004
exactly as described in `spec.md` / `plan.md`. It adds only a nullable `error_text` to `RunListItem`,
derived from `result["error_text"]` of `error` runs, stripped and cut to 1000 characters. The run detail
is unchanged, and there is no migration, repository or endpoint code change. The documentation gaps
noted earlier (I1, M4) are closed, so docs, contract and code now agree on every surface that
returns `RunListItem`.

## Checklist Pass

| Area | Result |
|------|--------|
| 1. Correctness & Logic | Pass — M1 refactor keeps the same behaviour; no `assert` in production code; no I/O added. |
| 2. Type Safety | Pass — helper fully annotated; `isinstance` narrowing intact. |
| 3. Code Style & Conventions | Pass. |
| 4. Architecture & Design | Pass — mapping in the service layer, constant in `src/lib/constants.py`, no speculative abstraction. |
| 5. Database & ORM | Pass — no model or query change; no migration required. |
| 6. Project Structure | Pass. |
| 7. Testing | Pass — data-model §5 cases 1–13 covered; M2/M3 closed. |
| 8. Security | Pass — failure reason not logged; visible only to the schedule owner, as in the run detail. |
| Observability (Constitution II) | Pass — no scheduling decision added or changed. |
| Contract-Driven API (Constitution IV) | Pass — both `RunListItem` surfaces (run list, run-now) documented; additive, non-breaking. |
