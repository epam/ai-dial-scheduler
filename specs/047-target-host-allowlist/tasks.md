---
description: "Task list for the Target Host Allowlist feature"
---

# Tasks: Target Host Allowlist

**Input**: Design documents from `specs/047-target-host-allowlist/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/configuration.md](contracts/configuration.md), [contracts/api.md](contracts/api.md), [quickstart.md](quickstart.md)

**Tests**: REQUIRED. Constitution Principle III mandates TDD. Every test task must be written first and confirmed **failing** (`uv run pytest <file>`) before its implementation task starts.

**Organization**: Tasks are grouped by user story (US1 = create/update rejection, US2 = run-time block, US3 = backward compatibility), so each story can be implemented and tested on its own.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependency on an incomplete task)
- **[Story]**: User story label (US1, US2, US3). Setup, Foundational, and Polish tasks have none.

## Conventions every task must follow

- `__init__.py` files stay empty. Use absolute imports only (`from src.lib... import ...`). No `assert` in `src/`. Log with `from src.lib.utils.logging import logger`, never `print()`.
- Google-style docstrings on public functions. Type hints everywhere. At most 3 parameters per function.
- `src/lib` must never import `src.api` or `src.worker`.
- Error messages name the rejected **host** only and never the configured allowlist.

---

## Phase 1: Setup

**Purpose**: Confirm a green baseline so later failures are attributable to this feature.

- [X] T001 Run `make lint` and `make test` on branch `047-target-host-allowlist` and record that both pass before any change (no files modified)

---

## Phase 2: Foundational (blocking prerequisites)

**Purpose**: The shared host matcher and the `ALLOWED_TARGET_HOSTS` setting. Both US1 and US2 depend on these.

**⚠️ CRITICAL**: No user story work can begin until this phase is complete.

### Tests (write first, confirm failing)

- [X] T002 [P] Create `tests/unit/lib/utils/test_target_hosts.py` covering:
  - (a) `parse_host_entry` normalisation, using the data-model §1 table: `API.Example.com.`→`api.example.com`, `bücher.de`→`xn--bcher-kva.de`, `*.Trusted.ORG`→`*.trusted.org`, `[::0001]`→`::1`, `10.0.0.5` unchanged.
  - (b) `parse_host_entry` raising `ValueError` for every invalid entry in `contracts/configuration.md`: `https://a.com`, `a.com/path`, `a.com:443`, `*`, `api.*.com`, `*a.com`, `a..com`, `*.10.0.0.1`, `-a.com`, `user@a.com`, plus `a b.com` and a 64-character label.
  - (c) `target_host(url)` returning the lower-case, punycode, trailing-dot-stripped, bracket-free host (`https://API.EXAMPLE.COM.:8443/x`→`api.example.com`, `http://[::1]:80/`→`::1`, `https://bücher.de/`→`xn--bcher-kva.de`).
  - (d) `is_target_url_allowed(url, settings)` for every row of the matching table in `contracts/configuration.md`, built with `allowed_target_hosts=["api.example.com", "*.trusted.org"]` and `dial_url="https://core.dial.local"`.
  - (e) An empty allowlist allows `http://169.254.169.254/latest`.
  - (f) IP entries match canonical forms (`::1` entry allows `http://[0:0:0:0:0:0:0:1]/`). A wildcard never matches an IP host.
  - (g) The DIAL origin is allowed regardless of path (`https://core.dial.local/openai/`); the DIAL host on another port or scheme is not (`https://core.dial.local:8080/openai/`).

  Use a tiny stand-in object (for example `types.SimpleNamespace(allowed_target_hosts=[...], dial_url=...)`) for `settings`, so the tests do not depend on env vars.
- [X] T003 [P] Extend `tests/unit/lib/test_settings.py` with a `TestAllowedTargetHosts` class, following the existing `monkeypatch.setenv` + `Settings()` style in that file:
  - default is `[]`
  - `ALLOWED_TARGET_HOSTS=""` → `[]`
  - comma-separated `"api.example.com, *.Trusted.org ,"` → `["api.example.com", "*.trusted.org"]`
  - JSON `'["api.example.com", "*.trusted.org"]'` → same list
  - `"api.*.com"` raises `pydantic.ValidationError` whose message contains `api.*.com`
  - `'["ok.com", "https://bad.com"]'` raises naming `https://bad.com`

### Implementation

- [X] T004 Create `src/lib/utils/target_hosts.py` (makes T002 pass), per research R4/R5. It contains:
  - `parse_host_entry(entry: str) -> str`: trim; reject per the rules in data-model §1; IP literals (optionally bracketed) → `str(ipaddress.ip_address(...))`; wildcard `*.` + IDNA-encoded lower-case domain; exact names IDNA-encoded (`entry.encode("idna").decode("ascii")`), lower-cased, single trailing dot stripped; labels must match `^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$`. Raises `ValueError` with the reason.
  - `target_host(url: str) -> str`: `httpx.URL(url).raw_host.decode("ascii").lower()`, strip one trailing `.`, canonicalise if it is an IP.
  - `is_target_url_allowed(url: str, settings: Settings) -> bool`: return `True` first if `settings.allowed_target_hosts` is empty; then `True` if the host equals `target_host(settings.dial_url)`; then IP hosts match only exact entries; then exact match; then any `*.d` entry where `host.endswith("." + d)`.

  To avoid a circular import with `src/lib/settings.py` (which imports `parse_host_entry`), import `Settings` only under `if TYPE_CHECKING:`. Python 3.14 evaluates annotations lazily, so no string quoting is needed.
- [X] T005 Add `allowed_target_hosts: Annotated[list[str], NoDecode] = []` to `Settings` in `src/lib/settings.py` (makes T003 pass), with two validators:
  - `@field_validator("allowed_target_hosts", mode="before")`: if the value is a `str`, parse it with `json.loads` when it starts with `[`, otherwise split on `,`. Strip items and drop empty ones.
  - `@field_validator("allowed_target_hosts")` (after): map `parse_host_entry`. Re-raise each failure as `ValueError(f"ALLOWED_TARGET_HOSTS entry '{entry}' is invalid: {reason}")`.

  Import `NoDecode` from `pydantic_settings` and `parse_host_entry` from `src.lib.utils.target_hosts`. Add a Google-style docstring on the validators that matches the style of `validate_user_preferences_path`.

**Checkpoint**: `uv run pytest tests/unit/lib/utils/test_target_hosts.py tests/unit/lib/test_settings.py` is green, and `uv run mypy src` is clean.

---

## Phase 3: User Story 1 - Operator restricts which hosts schedules may call (Priority: P1) 🎯 MVP

**Goal**: Create and update requests whose resolved `properties.url` host is not allowed are rejected with 422 at `body.properties`. Nothing is stored or registered (FR-007, FR-008, FR-009).

**Independent Test**: With `ALLOWED_TARGET_HOSTS=api.example.com, *.trusted.org`, create schedules targeting `api.example.com`, `svc.trusted.org`, the DIAL default, and `evil.com`. The first three return 201 and the last returns 422 (quickstart §2).

### Tests for User Story 1 (write first, confirm failing)

- [X] T006 [P] [US1] Add a `TestScheduleRequestTargetHost` class to `tests/unit/lib/schemas/test_schedule_schemas.py`. Patch `src.lib.schemas.schedule.get_settings` (as the existing test at about line 319 does) to return an object with `dial_url="https://core.dial/"` and `allowed_target_hosts=["api.example.com", "*.trusted.org"]`. Cases:
  - (a) a `rest` request to `https://api.example.com/hook` validates
  - (b) `https://svc.trusted.org/x` validates
  - (c) a `chat_completion` request without `url` validates, and its url becomes `https://core.dial/openai/`
  - (d) an explicit `https://core.dial:8443/openai/` validates
  - (e) `https://evil.com/x` raises `ValidationError` with exactly one error whose `loc == ("properties",)` and whose `msg` contains `properties.url host 'evil.com' is not allowed by ALLOWED_TARGET_HOSTS`, and does not contain `api.example.com`
  - (f) building `ScheduleProperties(...)` directly with `https://evil.com/x` does **not** raise, which guards research R1 (the worker re-parse must keep working)
  - (g) with `allowed_target_hosts=[]`, `https://evil.com/x` validates
- [X] T007 [P] [US1] Create `tests/integration/test_target_host_allowlist.py`, copying the app/fixture setup pattern from `tests/integration/test_runs_error_text.py` (module-scoped FastAPI app with the schedules and runs routers and dependency overrides; skipped without `TEST_DB_URL`). Override settings by patching `src.lib.schemas.schedule.get_settings` to return a `MagicMock` with `allowed_target_hosts=["api.example.com"]` and `dial_url="http://localhost:8080"`. Tests:
  - (a) `POST /v1/schedules/` with a `rest` url `https://api.example.com/hook` → 201
  - (b) the same with `https://evil.com/x` → 422, `detail[0]["loc"] == ["body", "properties"]`, and no row exists in `schedules` for that display name
  - (c) create an allowed schedule, then `PUT` it to `https://evil.com/x` → 422, and `GET` returns the original url and `updated_at`
  - (d) a `chat_completion` without `url` → 201

### Implementation for User Story 1

- [X] T008 [US1] In `src/lib/schemas/schedule.py`, add `@field_validator("properties")` named `validate_target_host` to `ScheduleRequest` (makes T006 and T007 pass). It calls `is_target_url_allowed(v.target_url, get_settings())` and, when that returns false, raises `ValueError(f"properties.url host '{target_host(v.target_url)}' is not allowed by ALLOWED_TARGET_HOSTS")`. Add a short docstring explaining why it lives on `ScheduleRequest` and not on `ScheduleProperties` (the worker re-parses stored snapshots; see research R1). Do NOT touch the `ScheduleProperties.validate_url` validator.
- [X] T009 [US1] In `src/lib/schemas/schedule.py`, append this sentence to the `ScheduleProperties.url` `Field(description=...)`: "If the deployment sets `ALLOWED_TARGET_HOSTS`, the URL's host must be on that list or have the DIAL Core origin (same scheme, host and port); otherwise the request is rejected with 422." (contracts/api.md §1). Check that no existing OpenAPI snapshot test breaks, or update it if one asserts the description.

**Checkpoint**: US1 is fully functional. `uv run pytest tests/unit/lib/schemas tests/integration/test_target_host_allowlist.py` is green.

---

## Phase 4: User Story 2 - Worker blocks calls to hosts that are no longer allowed (Priority: P1)

**Goal**: Every run, scheduled or on-demand, checks its snapshot URL before any outbound call. A blocked run sends nothing, is persisted as `stage: "target_host"`, logs `target_host_blocked`, and is never retried. Redirects are never followed (FR-010 to FR-013).

**Independent Test**: Store a schedule to `https://old.example.com/x`, set `ALLOWED_TARGET_HOSTS=api.example.com`, and trigger a run. The run is `error` with `error_text` "target host 'old.example.com' is not allowed by ALLOWED_TARGET_HOSTS", and no credentials, budget, or target call happens (quickstart §3).

### Tests for User Story 2 (write first, confirm failing)

- [X] T010 [P] [US2] In `tests/unit/worker/test_jobs.py`:
  - (1) In the autouse `mock_credentials` fixture, add `allowed_target_hosts=[]` and `dial_url="http://localhost:8080"` to the `get_settings` `MagicMock`. Without this, a bare `MagicMock` attribute is truthy and would block every existing test.
  - (2) Add a `TestExecuteRunTargetHostBlocked` class, using `_rest_snapshot(url="https://old.example.com/x")` (the helper already accepts `url` via `**kwargs`), with `get_settings` patched to `allowed_target_hosts=["api.example.com"]`:
    - `execute_run` raises `ScheduleRunError`
    - `mock_run_repo.mark_stage_error` is awaited once with `RunError(stage="target_host", error_text="target host 'old.example.com' is not allowed by ALLOWED_TARGET_HOSTS")`
    - `DialClient.get_obo_credentials`, `resolve_budget`, `execute_with_policy`, and `resolve_executor` are never called
    - `structlog.testing.capture_logs()` contains one `target_host_blocked` entry at `warning` level with `schedule_id`, `run_id`, `host="old.example.com"`, `decision="blocked"`, and `reason="host_not_allowed"`
  - (3) An allowed host (`https://api.example.com/x`) proceeds to `execute_with_policy` exactly as before.
  - (4) A blocked schedule that has a `retry` policy still makes zero executor calls.
- [X] T011 [P] [US2] In `tests/unit/lib/schemas/test_run.py` (where `RunError` is already tested), assert that `RunError(stage="target_host", error_text="x").model_dump()` equals `{"stage": "target_host", "error_text": "x", "credentials_response": None, "budget_response": None}`.
- [X] T012 [P] [US2] In `tests/unit/lib/clients/test_http_client.py`, add:
  - (a) `create_http_client(WorkerHttpSettings()).follow_redirects is False`, and the same for `ApiHttpSettings()`
  - (b) with an `httpx.MockTransport` that returns `302 Location: https://evil.com/` for the first host and records every request, `await client.get("https://api.example.com/x")` makes exactly one request and returns status 302, with no request to `evil.com`
- [X] T013 [P] [US2] In `tests/unit/worker/executors/test_rest.py`, add one test: a target answering 302 makes `RestExecutor.execute` raise `ScheduleRunError` after a single transport request (httpx `raise_for_status` raises for 3xx). Use the existing executor-test fixtures in that folder.
- [X] T014 [P] [US2] Add to `tests/integration/test_target_host_allowlist.py`: insert a `Schedule` row directly (bypassing API validation) with a `rest` url `https://old.example.com/x`, create an in-progress run, and call `src.worker.jobs.execute_run` with `src.worker.jobs.get_settings` patched to `allowed_target_hosts=["api.example.com"]`. Expect `ScheduleRunError`. The DB row has `status == "error"` and `result["stage"] == "target_host"`, and `GET /v1/schedules/{id}/runs` returns that item's `error_text` as "target host 'old.example.com' is not allowed by ALLOWED_TARGET_HOSTS". Follow the run-execution setup in `tests/integration/test_schedule_run_lifecycle.py` or `test_worker_dispatch.py`.

### Implementation for User Story 2

- [X] T015 [P] [US2] In `src/lib/schemas/credentials.py`, extend `RunError.stage` to `Literal["credentials", "budget", "target", "target_host"]` (makes T011 pass).
- [X] T016 [P] [US2] In `src/lib/clients/http_client.py`, pass `follow_redirects=False` to `httpx.AsyncClient(...)` in `create_http_client`. Add one docstring line: targets must not be able to redirect a call to a host outside `ALLOWED_TARGET_HOSTS` (research R6). This makes T012 pass. Do not change either SDK executor; they already pass this client.
- [X] T017 [US2] In `src/worker/jobs.py`, add `async def _ensure_target_host_allowed(ctx: RunContext, properties: ScheduleProperties) -> None` (makes T010 and T014 pass). If `is_target_url_allowed(properties.target_url, get_settings())` is false:
  - compute `host = target_host(properties.target_url)`
  - `logger.warning("target_host_blocked", run_id=ctx.run_id, schedule_id=ctx.schedule_id, host=host, decision="blocked", reason="host_not_allowed")`
  - build `RunError(stage="target_host", error_text=f"target host '{host}' is not allowed by ALLOWED_TARGET_HOSTS")`
  - `await _persist_stage_error(ctx.run_id, ctx.schedule_id, error)`
  - `raise ScheduleRunError(error.error_text, schedule_id=ctx.schedule_id, run_id=ctx.run_id)`

  Call it in `execute_run` immediately after the `ScheduleProperties(**snapshot)` block and **before** `_resolve_credentials(ctx)`. Update the `execute_run` docstring to mention the check. The function sits inside the existing `try`, so the outer `except ScheduleRunError: raise` re-raises it unchanged. On-demand runs (`src/lib/services/run_launcher.py`) need no change because they call `execute_run`.

**Checkpoint**: US2 is fully functional. `uv run pytest tests/unit/worker tests/unit/lib tests/integration/test_target_host_allowlist.py` is green.

---

## Phase 5: User Story 3 - Existing deployments keep working unchanged (Priority: P2)

**Goal**: With `ALLOWED_TARGET_HOSTS` unset or empty, behaviour is identical to the previous release (FR-002, SC-003).

**Independent Test**: The full existing suite passes with no changes to its expectations, and the empty-allowlist cases below pass.

### Tests for User Story 3

- [X] T018 [P] [US3] Add to `tests/integration/test_target_host_allowlist.py`: with the real settings (no patch, so `ALLOWED_TARGET_HOSTS` is unset), creating a `rest` schedule to `https://anything.example.net/x` → 201, and updating it to `http://10.1.2.3:9000/y` → 200.
- [X] T019 [US3] Run `make test` and `uv run pytest tests/integration` (with `TEST_DB_URL`). Confirm that no pre-existing test needed an expectation change other than the `allowed_target_hosts=[]` fixture addition in T010(1). If any other existing test had to change, treat it as a backward-compatibility regression and fix the implementation, not the test.

**Checkpoint**: All three stories work independently.

---

## Phase 6: Polish & Cross-Cutting Concerns

- [X] T020 [P] In `README.md`, add an `ALLOWED_TARGET_HOSTS` row to **both** the API env table (near the `DIAL_URL`/`USER_PREFERENCES_PATH` rows at about line 342) and the worker env table (at about line 388). Use the description in `contracts/configuration.md` and state that the same value must be set on both services.
- [X] T021 [P] In `documentation/api_contract.md`:
  - (a) in the create/update section, add the 422 rule: `body.properties`, host named, allowlist not echoed, DIAL host and default URL always allowed (contracts/api.md §1)
  - (b) in Run Details' "For a failed run, `result` distinguishes *why*…" list (about line 428), add the `{"stage": "target_host", ...}` shape and its meaning (contracts/api.md §2)
- [X] T022 [P] In `documentation/properties.md`, extend the `url` bullet (about line 26) with the allowlist rule and point to the README setting.
- [X] T023 [P] In `documentation/scheduled_job_execution.md`, add the target-host check as the first step of run execution, before credential resolution, if that document lists the run stages. Skip this task if it has no such list.
- [X] T024 Run `uv run ruff check src tests --fix`, `uv run ruff format src tests`, and `uv run mypy src tests`, and fix every remaining finding.
- [X] T025 Spawn `code-review-agent` without the main agent's context to review the diff against `main`. Save its report to `specs/047-target-host-allowlist/code-review.md`, address every finding, and re-run the agent until no issues remain (constitution SDLC).
- [X] T026 Run the quickstart validation in `specs/047-target-host-allowlist/quickstart.md` §1 (`make lint`, `make test`, integration tests) and the §5 misconfiguration check with `uv run python entrypoint_api.py` and `uv run python entrypoint_worker.py`. Use a port other than 5000, which is taken on dev machines.

---

## Dependencies & Execution Order

### Phase dependencies

- **Setup (T001)** → **Foundational (T002–T005)** → user stories → **Polish (T020–T026)**
- **US1 (T006–T009)** and **US2 (T010–T017)** both depend only on Foundational and can proceed in parallel.
- **US3 (T018–T019)** depends on US1 and US2, because it verifies that they did not regress the default behaviour.

### Within each phase

- Tests before implementation: T002/T003 → T004/T005; T006/T007 → T008; T010–T014 → T015–T017.
- T004 before T005 (settings imports `parse_host_entry`).
- T008 and T009 edit the same file, so do them in sequence.
- T017 depends on T015 (the new `RunError` stage) and on T004.

### Story dependency graph

```text
T001 ─► T002,T003 ─► T004 ─► T005 ─┬─► US1: T006,T007 ─► T008 ─► T009 ─┐
                                   └─► US2: T010–T014 ─► T015,T016 ─► T017 ─┴─► US3: T018 ─► T019 ─► Polish T020–T026
```

## Parallel Examples

```text
# Foundational tests together:
T002 tests/unit/lib/utils/test_target_hosts.py
T003 tests/unit/lib/test_settings.py

# US1 tests together:
T006 tests/unit/lib/schemas/test_schedule_schemas.py
T007 tests/integration/test_target_host_allowlist.py

# US2 tests together (different files):
T010 tests/unit/worker/test_jobs.py
T011 tests/unit/lib/schemas/test_run.py
T012 tests/unit/lib/clients/test_http_client.py
T013 tests/unit/worker/executors/test_rest.py
# (T014 shares a file with T007/T018, so coordinate if run concurrently)

# US2 implementation together:
T015 src/lib/schemas/credentials.py
T016 src/lib/clients/http_client.py

# Docs together:
T020 README.md   T021 documentation/api_contract.md   T022 documentation/properties.md   T023 documentation/scheduled_job_execution.md
```

## Implementation Strategy

- **MVP**: Phase 1 + Phase 2 + **US1**. Operators can already stop new or edited schedules from targeting disallowed hosts.
- **Security-complete**: add **US2**. Existing and API-bypassing schedules are blocked at run time, and redirects can't escape the check. Ship US1 and US2 together in production: US1 alone leaves already-stored schedules unprotected.
- **Release gate**: **US3** regression confirmation, then Polish (docs, lint, the code-review loop, and the quickstart).
