# Quickstart: Return the Failure Reason in the Runs List

**Feature**: [spec.md](./spec.md) | **Contract**: [runs-list-error-text.md](./contracts/runs-list-error-text.md)

Verifies the feature end to end against a running API service and database.

## Prerequisites

- API service running locally (see `README.md`), migrations applied (`uv run alembic upgrade head`).
- An `Api-Key` (or DIAL auth headers) for a user that owns a schedule.

## US1 — Failure reason in the runs list

1. Create a schedule whose target cannot succeed, e.g. a `rest` target pointing at a URL that returns
   `502`, or a `chat_completion` target with a non-existent model.
2. Trigger it: `POST /v1/schedules/{schedule_id}/run` and wait for the run to finish.
3. List runs:

   ```bash
   curl -s -H "Api-Key: $API_KEY" "http://localhost:5000/v1/schedules/$SCHEDULE_ID/runs" | jq '.results[] | {status, error_text}'
   ```

   Expected: the run has `"status": "error"` and a non-empty `error_text` describing the failure.
4. Compare with the detail:

   ```bash
   curl -s -H "Api-Key: $API_KEY" "http://localhost:5000/v1/schedules/$SCHEDULE_ID/runs/$RUN_ID" | jq '.result.error_text'
   ```

   Expected: the same text (or the full text, if the list value was cut at 1000 characters).

## US2 — No reason and no result payload for other runs

1. On a schedule with a successful run, list runs.
2. Expected: the successful run has `"error_text": null` and the list item has no `result` key.
3. An in-progress run (immediately after `POST .../run`) also reports `"error_text": null`.

## Automated

```bash
uv run pytest tests/unit/lib/schemas/test_run.py tests/unit/lib/services/test_schedule_run_service.py
TEST_DB_URL=... uv run pytest tests/integration/test_runs_error_text.py
```
