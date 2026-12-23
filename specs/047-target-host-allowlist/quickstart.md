# Quickstart: Validating the Target Host Allowlist

How to prove the feature works end to end. For exact shapes, see [contracts/configuration.md](contracts/configuration.md), [contracts/api.md](contracts/api.md), and [data-model.md](data-model.md).

## Prerequisites

- `uv sync` done; Postgres reachable for integration tests (`TEST_DB_URL`).
- Port 5000 may already be taken on dev machines, so run the API with `PORT=5050` or similar.

## 1. Automated checks (CI gates)

```bash
make lint      # ruff check + ruff format --check + mypy
make test      # unit tests
uv run pytest tests/integration -k target_host   # needs TEST_DB_URL
```

Expected: all green. The new unit tests cover:
- `tests/unit/lib/utils/test_target_hosts.py`: every row of the matching table and every invalid entry in `contracts/configuration.md`.
- `tests/unit/lib/test_settings.py`: JSON and comma-separated input, empty input, and startup failure on a malformed entry.
- `tests/unit/lib/schemas/test_schedule_schemas.py`: `ScheduleRequest` accepts allowed, DIAL, and default URLs and rejects others with `loc == ("properties",)`. `ScheduleProperties` alone never applies the allowlist.
- `tests/unit/worker/test_jobs.py`: a blocked run persists `stage: "target_host"`, logs `target_host_blocked`, and never calls credentials, budget, or the executor. An allowed run is unchanged.
- `tests/unit/lib/clients/test_http_client.py`: the client has `follow_redirects is False`, and a 3xx response is not followed.

## 2. Manual: create/update rejection (User Story 1)

Sections 2 and 3 are scripted in [`tests/e2e/5.1-Target-host-allowlist.http`](../../tests/e2e/5.1-Target-host-allowlist.http). It runs in two phases, with an api and worker restart between them.

```bash
ALLOWED_TARGET_HOSTS="api.example.com, *.trusted.org" PORT=5050 uv run python entrypoint_api.py
```

Then `POST /v1/schedules/` with:

| `properties.url` | Expected |
|------------------|----------|
| `https://api.example.com/hook` (rest) | 201 |
| `https://svc.trusted.org/x` (rest) | 201 |
| omitted (chat_completion) | 201, `url` = `{DIAL_URL}/openai/` |
| `https://evil.com/x` (rest) | 422, `loc: ["body","properties"]`, message names `evil.com` and not the allowlist |

Then `PUT` an allowed schedule to `https://evil.com/x`. Expect 422, and `GET` returns the unchanged schedule.

## 3. Manual: worker block (User Story 2)

1. With `ALLOWED_TARGET_HOSTS` empty, create a `rest` schedule targeting `https://old.example.com/x`.
2. Restart the API and worker with `ALLOWED_TARGET_HOSTS=api.example.com`.
3. `POST /v1/schedules/{id}/run` (or wait for the trigger).
4. `GET /v1/schedules/{id}/runs` shows `status: "error"` and `error_text: "target host 'old.example.com' is not allowed by ALLOWED_TARGET_HOSTS"`.
5. The logs contain `target_host_blocked` with `schedule_id`, `run_id`, `host`, `decision=blocked`, and `reason=host_not_allowed`, and contain no `credentials_fetch_start` or `attempt_start` for that run.

## 4. Manual: backward compatibility (User Story 3)

Unset `ALLOWED_TARGET_HOSTS` and rerun the existing e2e files in `tests/e2e/` (`1.x`, `3.1`, `4.1`). Behaviour is unchanged.

## 5. Manual: misconfiguration

```bash
ALLOWED_TARGET_HOSTS="api.*.com" uv run python entrypoint_api.py
```

Expected: the process exits at startup with a validation error naming `api.*.com`. Repeat with `uv run python entrypoint_worker.py`.
