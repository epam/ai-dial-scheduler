# Data Model: DIAL Budget Support for Schedule Runs

## 1. `DialProperties` (new Pydantic model, `src/lib/schemas/schedule.py`)

| Field | Type | Default | Rules |
|-------|------|---------|-------|
| `budget` | `str \| None` | `None` | When a string: 1–256 printable ASCII characters (`0x20`–`0x7E`), no leading or trailing whitespace (research R2). |

## 2. `ScheduleProperties` (extended)

| Field | Type | Default | Notes |
|-------|------|---------|-------|
| `dial` | `DialProperties \| None` | `None` | Allowed for every `target_type`. Has a description for OpenAPI and MCP (FR-005). |

What gets stored in `schedules.kwargs` (JSONB, no migration):

| Request | Stored | Meaning |
|---------|--------|---------|
| `dial` omitted | `"dial": null` | no budget |
| `"dial": null` | `"dial": null` | no budget |
| `"dial": {}` | `"dial": {"budget": null}` | use owner preference |
| `"dial": {"budget": null}` | `"dial": {"budget": null}` | use owner preference |
| `"dial": {"budget": "team-a"}` | `"dial": {"budget": "team-a"}` | explicit budget |
| row predates feature (no key) | — | no budget |

## 3. `BudgetResolution` (new internal model, `src/worker/budget.py`)

| Field | Type | Notes |
|-------|------|-------|
| `budget` | `str \| None` | The value sent as `X-DIAL-BUDGET`; `None` means no header. |
| `source` | `BudgetSource` (StrEnum) | `schedule` \| `user_preferences` \| `none`. Logged only, not persisted. |

### Resolution flow

```text
dial is None                  -> (None, none)                   no I/O
dial.budget is not None       -> (dial.budget, schedule)        no I/O
otherwise:
  bucket = GET /v1/bucket                                       error -> BudgetResolutionError
  prefs  = GET {user_preferences_path(bucket)}
           404                -> (None, none)
           2xx + JSON object  -> look up scheduler.budget
                                   valid str (R2) -> (value, user_preferences)
                                   missing / null -> (None, none)
                                   invalid        -> (None, none) + warning
           other status / transport / non-object body -> BudgetResolutionError
```

`source` is `user_preferences` only when the preference actually supplied a value.

## 4. `RunContext` (extended, `src/lib/schemas/run.py`)

| Field | Type | Default | Notes |
|-------|------|---------|-------|
| `resolved_budget` | `str \| None` | `None` | Set once by `execute_run` after resolution. Executors read it; they never read `properties.dial`. |

## 5. `RunError` (extended, `src/lib/schemas/credentials.py`)

| Field | Type | Change |
|-------|------|--------|
| `stage` | `Literal["credentials", "budget", "target"]` | `"budget"` added |
| `error_text` | `str` | unchanged |
| `credentials_response` | `dict \| None` | unchanged |
| `budget_response` | `dict \| None` | **new**. `{"status": int \| None, "body": Any}` for budget-stage failures, `null` otherwise. |

## 6. `ScheduleRun` (table `schedule_runs`, extended)

| Column | Type | Null | Default | Notes |
|--------|------|------|---------|-------|
| `resolved_budget` | `VARCHAR(256)` | yes | `NULL` | Written once, before the first attempt, only when the budget is not null. Existing rows stay `NULL`. No index. |

Migration: `migrations/versions/20261221_1200_<rev>_add_resolved_budget_to_schedule_runs.py`.
- `down_revision = "c8d6f7a9b0e1"`.
- Upgrade: `op.add_column("schedule_runs", sa.Column("resolved_budget", sa.String(256), nullable=True))`.
- Downgrade: drops the column.

### When `resolved_budget` is written

| Run outcome | `resolved_budget` |
|-------------|-------------------|
| No `dial`, or preference unset | `NULL` |
| Failed at the credentials stage | `NULL` (resolution never ran) |
| Failed at the budget stage | `NULL` |
| Resolved, then target succeeded or failed | resolved value |
| Resolved, persistence of the value failed | `NULL` (logged as `resolved_budget_persist_failed`; the run continues) |

## 7. API response models (extended, `src/lib/schemas/run.py`)

| Model | Field | Type |
|-------|-------|------|
| `RunListItem` | `resolved_budget` | `str \| None = None` |
| `RunResponse` | `resolved_budget` | `str \| None = None` |

## 8. Settings (extended, `src/lib/settings.py`)

| Setting | Env var | Type | Default | Validation |
|---------|---------|------|---------|------------|
| `user_preferences_path` | `USER_PREFERENCES_PATH` | `str` | `/v1/files/{user_bucket}/.client_data/.user-config.json` | Must start with `/`. Must contain only the `{user_bucket}` placeholder, at least once (research R9). |

## 9. Constants (`src/lib/constants.py`)

- `DIAL_BUDGET_HEADER = "X-DIAL-BUDGET"`
- `DEFAULT_USER_PREFERENCES_PATH = "/v1/files/{user_bucket}/.client_data/.user-config.json"`
- `USER_PREFERENCES_SCHEDULER_KEY = "scheduler"`
- `USER_PREFERENCES_BUDGET_KEY = "budget"`
