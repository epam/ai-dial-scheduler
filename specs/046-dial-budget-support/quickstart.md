# Quickstart: Validating DIAL Budget Support

Prerequisites:
- `uv sync`.
- A running PostgreSQL for integration tests (`TEST_DB_URL`).
- A DIAL environment where the scheduler app is installed and the test user is signed in to the schedule's service.
- The API can't bind its default port 5000 on this machine, so run it on another port.

Contract details: [contracts/dial-budget.md](contracts/dial-budget.md). Fields and states:
[data-model.md](data-model.md).

## 1. Automated checks

```
uv run alembic upgrade head
uv run pytest tests/unit/lib/schemas/test_schedule_schemas.py tests/unit/lib/schemas/test_run.py \
              tests/unit/lib/test_settings.py tests/unit/lib/clients/test_dial_client.py \
              tests/unit/lib/repositories/test_schedule_run_repository.py \
              tests/unit/lib/services/test_schedule_run_service.py \
              tests/unit/worker/test_budget.py tests/unit/worker/test_jobs.py \
              tests/unit/worker/executors tests/unit/migrations/test_add_resolved_budget.py
uv run pytest tests/integration/test_runs_resolved_budget.py tests/integration/test_schedule_run_lifecycle.py
uv run ruff check src tests && uv run ruff format --check src tests && uv run mypy src
uv run pytest --cov=src
```

Expected: everything passes. The existing conversation, credentials-stage and retry tests pass unchanged, apart from
the `mark_credentials_error` → `mark_stage_error` rename.

## 2. End-to-end scenarios (manual, `tests/e2e/4.1-Schedule-with-budget.http`)

Point the target at a request inspector (a REST target to an echo endpoint) or at DIAL with request logging, so the
outbound headers can be checked.

1. **Explicit budget (US1)**:
   - Create a REST schedule with `"dial": {"budget": "team-a"}` and run it with `POST /v1/schedules/{id}/run`.
   - The echo shows `X-DIAL-BUDGET: team-a`.
   - `GET …/runs/{run_id}` returns `"resolved_budget": "team-a"`.
2. **Retries reuse the value (US1)**:
   - Point the target at an endpoint returning 503, with `retry.retryable_errors: [503]`.
   - Every attempt in the echo log carries the same header.
   - The failed run still shows `resolved_budget`.
3. **Validation (US1)**: create a schedule with each of these values for `dial.budget`; each returns 422 at
   `body.properties.dial.budget` and creates nothing:
   - `""`
   - `"  "`
   - `" team"`
   - a 257-character string
   - `"a\nb"`
4. **Preference budget (US2)**:
   - Upload `{"scheduler": {"budget": "team-b"}}` to `files/{bucket}/.client_data/.user-config.json` as the test user.
   - Create a schedule with `"dial": {}` and run it. The header is `team-b`, and `resolved_budget` is `"team-b"`.
   - Change the file to `team-c` and run again. The header is now `team-c`.
5. **Preference unset (US2)**:
   - Delete the file (or remove `scheduler.budget`) and run again.
   - No `X-DIAL-BUDGET` header is sent, `resolved_budget` is `null`, and the run succeeds.
6. **Preference lookup failure (US2)**:
   - Start the API with `USER_PREFERENCES_PATH=/v1/files/{user_bucket}/..%2F..%2Fforbidden` (or any path DIAL answers
     with 400/403).
   - Run the `dial: {}` schedule.
   - The run is `error` with `result.stage == "budget"` and `budget_response.status` set, and the echo endpoint
     received no request.
7. **Header clash**:
   - Put `"extra_headers": {"x-dial-budget": "manual"}` on the explicit-budget schedule. The echo shows a single
     header with `team-a`.
   - Remove `dial` from the schedule. The echo shows `x-dial-budget: manual`.
8. **Logs (US3)**:
   - Filter the API/worker logs by `run_id`.
   - `budget_resolved` appears with the right `source`.
   - Every later line of the run carries `resolved_budget`.
9. **Regression (US4)**:
   - A schedule without `dial`, or created before the release, runs exactly as before.
   - No bucket or preferences request appears in the DIAL logs, and `resolved_budget` is `null`.
10. **Configuration**: start either service with `USER_PREFERENCES_PATH=/v1/files/static.json` or
    `/v1/{user_bucket}/{other}`. Startup fails with a settings validation error.
11. **Migration**: `uv run alembic downgrade -1` followed by `upgrade head` succeeds, and existing runs read back with
    `resolved_budget: null`.
