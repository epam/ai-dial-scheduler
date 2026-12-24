# Implementation Plan: Target Host Allowlist

**Branch**: `047-target-host-allowlist` | **Date**: 2026-12-23 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/047-target-host-allowlist/spec.md`

## Summary

Add an `ALLOWED_TARGET_HOSTS` setting: a list of exact hosts, IPs, and leading `*.` wildcards, validated at startup. When the list is empty, behaviour is unchanged. When it is non-empty, a schedule target is allowed only if its host matches an entry or is the `DIAL_URL` host.

Enforcement happens at two points that share one pure matcher (`src/lib/utils/target_hosts.py`):

1. **Create/update**: a `ScheduleRequest` validator on `properties` rejects a disallowed resolved URL with FastAPI's standard 422 before anything is stored. It is deliberately not on `ScheduleProperties`, which the worker re-parses from stored snapshots.
2. **Run time**: `execute_run`, shared by the worker and on-demand runs, checks the snapshot URL before any outbound call. On failure it logs `target_host_blocked`, records the run as failed with a new `stage: "target_host"`, and never consults the retry policy.

The shared HTTP client is pinned to `follow_redirects=False`, so a target cannot redirect a call to another host. See [research.md](research.md) for the decisions and rejected alternatives.

## Technical Context

**Language/Version**: Python 3.14

**Primary Dependencies**: FastAPI (via aidial-sdk), Pydantic v2 / pydantic-settings 2.14 (`NoDecode`), httpx 0.28 (URL parsing and transport), OpenAI SDK (the chat_completion and responses executors), APScheduler. No new dependencies.

**Storage**: PostgreSQL via SQLModel. **No schema change**: the new run stage is stored in the existing JSONB `schedule_runs.result`.

**Testing**: pytest + pytest-asyncio (`asyncio_mode=auto`), pytest-mock. Integration tests need `TEST_DB_URL`.

**Target Platform**: Linux containers (API and worker services, same image, `SERVICE=api|worker`).

**Project Type**: Web service (REST API + MCP) with a background worker.

**Performance Goals**: Negligible overhead. The matcher does an O(entries) string comparison per create/update or run, and is skipped entirely when the list is empty.

**Constraints**: No DNS resolution. The checked host must be exactly the host the transport contacts, so the same parser (httpx) is used for both. No secrets or allowlist contents in error messages.

**Scale/Scope**: One new setting, one new utility module, about 4 touched source files, and docs in README plus `documentation/`.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle / Constraint | Assessment | Status |
|---|---|---|
| **SDLC** | specify → plan (this) → implement in a separate session with TDD, ruff, mypy, and code-review-agent loops | ✅ |
| **I. Reliability First** | Startup fails on misconfiguration. A blocked run is persisted as an error and never left `in_progress`. No blocking I/O is added: the matcher is pure CPU and does no DNS. | ✅ |
| **II. Observability** | `target_host_blocked` structured warning with schedule_id, run_id, host, decision, and reason. structlog adds the ISO timestamp. The existing `run_recorded_error` follows. The blocked run is persisted. | ✅ |
| **III. Test-First** | Unit tests for the matcher, settings, schema validator, `execute_run` block path, and HTTP client redirect invariant are written first. Integration test for create/update 422 and a persisted blocked run. | ✅ |
| **IV. Contract-Driven API** | Additive changes only: a new 422 case, a new `stage` value, and an updated `url` description in OpenAPI. Contracts are in `contracts/`. Docs `documentation/api_contract.md`, `properties.md`, and README env tables are updated. | ✅ |
| **V. Simplicity & YAGNI** | One pure module and a single check per enforcement point. Rejected: per-attempt re-check, per-redirect hooks, and a new exception/handler (see research). All functions have ≤ 3 params. | ✅ |
| Layering (`lib` must not import `api`/`worker`) | Matcher and settings live in `src/lib`. The worker imports from lib. | ✅ |
| No globals / app state | Uses the existing cached `get_settings()`. No new module state. | ✅ |
| `__init__.py` empty, no `assert`, `logger` only | Followed | ✅ |

**Post-design re-check**: ✅ No violations. Complexity Tracking is not needed.

## Project Structure

### Documentation (this feature)

```text
specs/047-target-host-allowlist/
├── plan.md               # This file
├── research.md           # Phase 0: decisions R1–R7
├── data-model.md         # Phase 1: setting, decision function, new run stage
├── quickstart.md         # Phase 1: validation guide
├── contracts/
│   ├── configuration.md  # ALLOWED_TARGET_HOSTS format, matching table, invalid entries
│   └── api.md            # New 422 case, new run stage
├── checklists/
│   └── requirements.md
└── tasks.md              # Phase 2 (/speckit-tasks, not created here)
```

### Source Code (repository root)

```text
src/
├── lib/
│   ├── settings.py                 # + allowed_target_hosts (NoDecode list; JSON or CSV; entries normalised and validated at startup)
│   ├── utils/
│   │   └── target_hosts.py         # NEW: parse_host_entry(), target_host(url), is_target_url_allowed(url, settings)
│   ├── schemas/
│   │   ├── schedule.py             # + ScheduleRequest field_validator("properties"); url description sentence
│   │   └── credentials.py          # RunError.stage += "target_host"
│   └── clients/
│       └── http_client.py          # follow_redirects=False made explicit
└── worker/
    └── jobs.py                     # execute_run: _ensure_target_host_allowed() before _resolve_credentials()

tests/
├── unit/
│   ├── lib/
│   │   ├── utils/test_target_hosts.py        # NEW
│   │   ├── test_settings.py                  # + allowed_target_hosts parsing/validation
│   │   ├── schemas/test_schedule_schemas.py  # + request validator cases
│   │   └── clients/test_http_client.py       # + redirect invariant
│   └── worker/test_jobs.py                   # + blocked/allowed run paths
└── integration/
    └── test_target_host_allowlist.py         # NEW: 422 on create/update, persisted target_host run

README.md                                     # ALLOWED_TARGET_HOSTS row in API and worker env tables
documentation/api_contract.md                 # 422 case on create/update; stage "target_host" in run results
documentation/properties.md                   # url: allowlist note
```

**Structure Decision**: Use the existing single-repo `src/{api,worker,lib}` layout. All new logic is in `src/lib` so both services share it. The only worker change is one call in `execute_run`. Because `BackgroundRunLauncher` also uses `execute_run`, on-demand runs inside the API process are covered by the same check.

## Implementation Notes (for /speckit-tasks)

1. **Matcher** (`target_hosts.py`):
   - `parse_host_entry(entry) -> str` normalises or raises `ValueError` (used by settings).
   - `target_host(url) -> str` uses `httpx.URL(url).raw_host.decode("ascii").lower().rstrip(".")` (strip a single trailing dot), with IP canonicalisation.
   - `is_target_url_allowed(url, settings) -> bool`. The empty-list short-circuit comes first, then the DIAL host, then IP/exact/wildcard.
2. **Settings**: `allowed_target_hosts: Annotated[list[str], NoDecode] = []`. The `before` validator splits a string (JSON when it starts with `[`, otherwise comma-separated) and drops blanks. The `after` validator maps `parse_host_entry`. Error text: `ALLOWED_TARGET_HOSTS entry '<entry>' is invalid: <why>`.
3. **Request validator**: `ScheduleRequest.validate_target_host(properties)`. When the URL is not allowed, raise `ValueError(f"properties.url host '{host}' is not allowed by ALLOWED_TARGET_HOSTS")`.
4. **Worker**: `_ensure_target_host_allowed(ctx, properties)` in `jobs.py` logs `target_host_blocked`, calls `_persist_stage_error(RunError(stage="target_host", error_text=...))`, and raises `ScheduleRunError`. Call it right after `ScheduleProperties(**snapshot)` and before `_resolve_credentials`.
5. **HTTP client**: add `follow_redirects=False` to `create_http_client`. Tests assert the attribute, and that a mocked 302 from a REST target yields one request and a run error.
6. **Docs**: README env tables (API and worker sections), `documentation/api_contract.md` (create/update 422 paragraph; the stage list under Run Details), `documentation/properties.md` (`url`).

## Complexity Tracking

No constitution violations to justify.
