# Data Model: Return the Failure Reason in the Runs List

**Feature**: [spec.md](./spec.md) | **Plan**: [plan.md](./plan.md)

## 1. Persistence

No change. `ScheduleRun.result` (JSONB, nullable) already holds the failure reason of a failed run:

| Failure kind | Writer | Stored `result` |
|--------------|--------|-----------------|
| Target failure | `ScheduleRunRepository.mark_error` | `{"error_text": "<reason>"}` |
| Credentials failure | `ScheduleRunRepository.mark_credentials_error` | `{"stage": "credentials", "error_text": "<reason>", "credentials_response": {...}}` |

No migration, no backfill.

## 2. Constant — `src/lib/constants.py`

```python
# Maximum length of a run's failure reason in the runs list; the run detail returns it in full.
RUN_LIST_ERROR_TEXT_MAX_LENGTH = 1000
```

## 3. Schema — `src/lib/schemas/run.py`

`RunListItem` gains one optional field:

```python
class RunListItem(BaseModel):
    id: uuid.UUID
    status: ScheduleRunStatus
    start_time: datetime
    end_time: datetime | None
    conversation_id: str | None = None
    error_text: str | None = None
```

`RunResponse` is unchanged.

## 4. Service mapping — `src/lib/services/schedule_run_service.py`

A module-level helper derives the list value from an already-loaded row:

```python
def _list_error_text(run: ScheduleRun) -> str | None:
    if run.status != ScheduleRunStatus.ERROR or not isinstance(run.result, dict):
        return None
    error_text = run.result.get("error_text")
    if not isinstance(error_text, str) or not error_text.strip():
        return None
    return error_text.strip()[:RUN_LIST_ERROR_TEXT_MAX_LENGTH]
```

`list_runs` passes `error_text=_list_error_text(run)` when constructing each `RunListItem`. Signature,
ownership check, pagination and ordering are unchanged. `get_run` is unchanged.

## 5. Test cases (written RED first)

| # | Layer | File | Case |
|---|-------|------|------|
| 1 | Schema | `tests/unit/lib/schemas/test_run.py` | `RunListItem` without `error_text` defaults to `None` and dumps the key as `None` |
| 2 | Schema | same | `RunListItem(error_text="...")` keeps and dumps the value |
| 3 | Service | `tests/unit/lib/services/test_schedule_run_service.py` | Failed run with `{"error_text": "boom"}` → `"boom"` |
| 4 | Service | same | Credentials failure `{"stage", "error_text", "credentials_response"}` → only the reason |
| 5 | Service | same | Reason longer than 1000 chars → exactly the first 1000 chars |
| 6 | Service | same | Reason with surrounding whitespace → stripped |
| 7 | Service | same | Failed run with `result=None` / `{}` / non-dict / non-string / blank reason → `None` |
| 8 | Service | same | Successful run whose result contains `error_text` → `None` |
| 9 | Service | same | In-progress and missed runs → `None` |
| 10 | Service | same | Mixed page → reason only on the failed run |
| 11 | Service | same | `get_run` still returns the full, uncut `result` |
| 12 | Integration | `tests/integration/test_runs_error_text.py` | `GET /v1/schedules/{id}/runs` returns `error_text` for a failed run, `null` for a successful one, and no `result` key |
| 13 | Integration | same | Long reason is cut in the list and full in `GET /v1/schedules/{id}/runs/{run_id}` |
