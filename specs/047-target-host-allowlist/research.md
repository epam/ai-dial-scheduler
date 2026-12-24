# Research: Target Host Allowlist

All Technical Context unknowns are resolved below. Each entry lists the decision, the rationale, and the alternatives considered.

## R1. Where the create/update check lives

**Decision**: Add a `field_validator("properties")` (mode `after`) to `ScheduleRequest`, not to `ScheduleProperties`.

**Rationale**: `ScheduleProperties` is not only a request schema. The worker rebuilds it from every stored snapshot (`ScheduleProperties(**snapshot)` in `src/worker/jobs.py`). If the check were there, a tightened allowlist would make old snapshots fail as `invalid_schedule_properties`. The failure would be a generic validation dump instead of the dedicated reason that FR-011 requires, and it would arrive before the structured log that FR-013 requires. `ScheduleRequest` is only built from create/update bodies, by both the REST endpoints and the MCP tools generated from them. A check on it therefore covers exactly FR-007 and FR-008. Pydantic turns the `ValueError` into FastAPI's standard 422 response before the service layer runs, so nothing is stored or registered. Because the URL has already been resolved by `apply_default_url` at that point, a schedule that omits `url` is checked against its DIAL default, which is always allowed.

**Alternatives considered**:
- *Validator on `ScheduleProperties.url`*: would give the tidiest error location (`body.properties.url`), but breaks the worker re-parse as described above. Rejected.
- *Check in `ScheduleService.create/update` with a new domain exception mapped to 422*: adds an exception class, a handler, and a second 422 error shape alongside FastAPI's native one, for no benefit. Rejected.
- *Pydantic validation context flag to switch the check off in the worker*: FastAPI does not pass a validation context when parsing request bodies, so the flag would need custom body parsing. Rejected.

**Consequence**: the 422 error location is `body.properties`. The message names the field and the host, for example `properties.url host 'evil.com' is not allowed by ALLOWED_TARGET_HOSTS`. This satisfies FR-009: the field is identified, and the allowlist itself is not echoed.

## R2. Where the worker check lives, and "before each call"

**Decision**: Check once per run in `execute_run` (`src/worker/jobs.py`), right after the snapshot is parsed and before credential resolution. On failure, persist a stage error (`stage: "target_host"`) and raise `ScheduleRunError`.

**Rationale**:
- `execute_run` is the single entry point for every target call: scheduled runs in the worker, and on-demand runs that `BackgroundRunLauncher` executes in the API process. One check covers both.
- Checking before credentials means a blocked run makes no outbound request at all: no OBO lookup, budget lookup, or conversation-location lookup. A security block should cost nothing and leave no traces in DIAL.
- The allowlist and the target URL cannot change during a run. Settings are built once per process (`get_settings` is `lru_cache`d), and the URL comes from the run's immutable snapshot. Every attempt, retries and the OpenAI SDK's internal retries included, goes to that same URL, and redirects are not followed (R6). A per-attempt re-check would therefore always repeat the first answer. Checking once before the first attempt does satisfy FR-010's "before every outgoing call, including each retry attempt": no call of the run can happen without passing it.
- Raising before `execute_with_policy` means the retry policy is never consulted, so FR-011's "no retries" holds by construction. This is the same pattern the credentials and budget stage failures already use.

**Alternatives considered**:
- *Check inside the `execute_with_policy` attempt loop*: technically "before each attempt", but it runs after credentials, budget, and conversation lookups have already called DIAL. Compared with the run-start check, it adds DIAL traffic and a second terminal-error path in the retry orchestrator, and it cannot ever produce a different answer. Rejected.
- *Both places*: duplicates the same deterministic check (against DRY and Principle V). Rejected.
- *Check in each executor*: four copies, and it runs after the DIAL lookups. Rejected.

## R3. How a blocked run is recorded

**Decision**: Add a new value `"target_host"` to `RunError.stage` (`src/lib/schemas/credentials.py`) and store it via the existing `ScheduleRunRepository.mark_stage_error`. Stored result: `{"stage": "target_host", "error_text": "target host 'evil.com' is not allowed by ALLOWED_TARGET_HOSTS", "credentials_response": null, "budget_response": null}`.

**Rationale**: The run API already tells failure kinds apart with `result.stage` (`credentials`, `budget`, or no stage for target failures), and the runs list exposes `result.error_text` as `error_text` (feature 045). A new stage value makes the block machine-distinguishable (SC-005) and needs no schema or DB change, because `result` is JSONB. Adding a value to an enumerated output field is an additive change, so the API major version stays the same.

**Alternatives considered**:
- *Plain `mark_error` with `{"error_text": ...}`*: that shape means "the target request itself failed", which is false here, because no request was sent. Rejected.
- *A new `ScheduleRunStatus`*: the run did fail, and the error status plus a reason is the established model. A new status would ripple into filters and docs. Rejected.

## R4. Host normalisation and matching

**Decision**: Add a pure module `src/lib/utils/target_hosts.py`.
- **URL host extraction**: `httpx.URL(url).raw_host` decoded as ASCII, lower-cased, with one trailing `.` stripped. httpx is the transport every executor uses (REST and SSE directly; the OpenAI SDK through the shared `httpx.AsyncClient`). So the host that is checked is byte-for-byte the host that is contacted, including IDNA/punycode encoding of internationalised names (`bücher.de` → `xn--bcher-kva.de`) and IPv6 without brackets.
- **IP literals**: if the host parses as an `ipaddress.ip_address`, compare canonical forms (`::0001` == `::1`). Wildcards never match IPs.
- **Exact entry**: equality after normalisation.
- **Wildcard entry `*.d`**: `host.endswith("." + d)`. This matches any subdomain depth, never the apex `d` itself, and never a non-label suffix (`badd`), because the leading dot is part of the comparison.
- **DIAL origin**: the origin of `DIAL_URL` (scheme, normalised host, effective port) is always allowed (FR-004). Paths are ignored, but the port is not: only one DIAL origin is ever needed, so the implicit exemption does not open other ports on the DIAL host (PR #36 review). Listing the DIAL host explicitly allows any port, like any other entry.
- **Empty allowlist**: every host is allowed (FR-002). This is the first branch, so default deployments run none of the matching code.

**Rationale**: `urllib.parse` does not IDNA-encode, and it parses some malformed authorities differently from httpx. If the checker and the client used different URL parsers, an attacker could find inputs the two read differently and get past the check. Using the client's own parser closes that gap.

**Alternatives considered**: `urllib.parse.urlsplit().hostname` (rejected for the parser mismatch above); `fnmatch`-style globbing (rejected: `*` would match dots and arbitrary positions, which is far broader than the spec's leading-wildcard rule).

## R5. Setting format and startup validation

**Decision**: Add `allowed_target_hosts: Annotated[list[str], NoDecode] = []` on `Settings`. A `mode="before"` validator accepts either a JSON array (`["a.com","*.b.org"]`, the format of the existing `USER_ID_PATH_LIST`) or a comma-separated string (`a.com, *.b.org`). Whitespace and empty items are dropped. A `mode="after"` validator normalises each entry with `parse_host_entry`, which raises `ValueError` on any malformed entry. Pydantic-settings is 2.14.2, so `NoDecode` is available.

**Malformed entry rules** (FR-014): an entry is rejected if it contains a scheme (`://`), a path (`/`), a port, a userinfo `@`, or whitespace inside it; if it is a bare `*`; if `*` appears anywhere other than a leading `*.`; if it has an empty label (`a..b`, `.a`); or if a label is not `[a-z0-9-]{1,63}` without leading or trailing hyphens. IP literals are valid as exact entries (IPv6 with or without brackets). `*.<ip>` is rejected. Non-ASCII names are IDNA-encoded so they compare with the punycode host from R4.

**Rationale**: Both services call `get_settings()` at startup (the API lifespan and the worker entrypoint), so a bad entry stops the process with a pydantic error naming it, which gives SC-006. This follows the existing `USER_PREFERENCES_PATH` precedent. Accepting comma-separated values matches the spec's edge case about trailing commas and how operators usually write host lists in Helm values. JSON stays accepted so the format is consistent with other list settings.

**Alternatives considered**: JSON only (rejected: the spec explicitly accepts trailing commas and spaces, and a plain comma list is much less error-prone in env vars); validating lazily on first use (rejected: it would fail a run, not the deployment).

## R6. Redirects (FR-012)

**Finding**: No worker path follows redirects today. `create_http_client` builds an `httpx.AsyncClient` without `follow_redirects`, and httpx defaults it to `False`. The OpenAI SDK sets `follow_redirects=True` only on its own `_DefaultAsyncHttpxClient`. When given an `http_client`, as both SDK executors are, it forwards `follow_redirects` only when a request option sets it, and the executors never do. `aconnect_sse` uses the client as is.

**Decision**: Make the invariant explicit by passing `follow_redirects=False` in `create_http_client`, and lock it in with unit tests: the factory's client does not follow redirects, and a 3xx from a REST target ends the attempt rather than causing a second request. A redirect to *any* host is therefore not followed. That is stricter than "not to a disallowed host" and much simpler than a per-hop allowlist check.

**Alternatives considered**: an httpx event hook that re-checks each redirect hop against the allowlist (rejected under YAGNI: nothing follows redirects, and enabling them would be a separate, deliberate feature).

## R7. Observability (FR-013, Principle II)

**Decision**: Emit `logger.warning("target_host_blocked", schedule_id=..., run_id=..., host=..., decision="blocked", reason="host_not_allowed")`. Warning level matches the other run-stage failures (credentials, budget), since the cause is user or config data, not a scheduler fault. structlog's `TimeStamper(fmt="iso")` supplies the ISO-8601 timestamp, and `schedule_id`/`run_id` are also bound in context vars. The existing `run_recorded_error` log follows from `_persist_stage_error`. The API-side 422 needs no extra log: FastAPI request logging and the error response already capture it, and the user is told directly.
