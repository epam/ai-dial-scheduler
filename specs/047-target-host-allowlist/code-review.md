# Code Review: 047 Target Host Allowlist

- **spec-dir**: `specs/047-target-host-allowlist/`
- **Date**: 2026-12-23
- **Mode**: Fresh Review
- **Scope**: uncommitted working tree on `047-target-host-allowlist` vs `main` (`git diff` plus untracked
  `src/lib/utils/target_hosts.py`, `tests/unit/lib/utils/test_target_hosts.py`,
  `tests/integration/test_target_host_allowlist.py`)
- **Artifacts consulted**: spec.md, plan.md, research.md, data-model.md, contracts/configuration.md,
  contracts/api.md, CLAUDE.md
- **Checks run**: `ruff check` clean, `ruff format --check` clean, `mypy src` clean, `pytest tests/unit`:
  2080 passed, 8 failed (only the known `test_auth_headers.py` Windows failures). Integration tests were
  not run (no `TEST_DB_URL`).

## Summary

The design is sound and the implementation is clean and closely follows the plan. Using httpx's own
parser for the check closes the usual parser-mismatch bypasses: userinfo (`a@evil`), backslash
(`evil\@a`), `#`/`?` tricks, IDNA/punycode, IPv6 canonical forms and trailing dots were all probed and
handled consistently. Redirects are pinned off and tested, and the worker check runs before any
outbound call. Two issues remain. A user-supplied `Host` header gets past the allowlist at the HTTP
layer. And URLs that pydantic accepts but httpx rejects make create/update return 500 instead of 422.
**Requires changes.**

## Critical Issues

None.

## Major Issues

### M1: `extra_headers` can override `Host`, steering an allowed connection to a different virtual host (Status: Open)

- **Files**: `src/lib/schemas/schedule.py:234` (`extra_headers` accepts any header name),
  `src/worker/executors/base.py:39` and `:57` (only `User-Agent`, the OBO header and SDK auth headers
  are stripped)
- **Problem**: The allowlist checks the URL host, but httpx sends a caller-supplied `Host` header
  unchanged. This was verified: `httpx.Request('GET', 'https://allowed.example.com/x', headers={'Host': 'internal.svc'})`
  produces `Host: internal.svc` while connecting to `allowed.example.com`. The DIAL host is always
  allowed and usually sits behind a name-routing ingress or reverse proxy, so a user can create a
  schedule with `url=https://<dial-host>/...` and `extra_headers={"Host": "internal-admin.svc"}`.
  The ingress may then route the request to a backend the allowlist was meant to keep out of reach.
  This undermines the stated goal of US1 ("stop schedules from calling ... internal services") and
  SC-002. The same applies to any allowed host that is a shared proxy.
- **Fix**: Treat `Host` as a reserved header. Either reject it in `ScheduleProperties` (a
  `field_validator("extra_headers")` that fails on a case-insensitive `host` key, which gives a clear
  422), or strip it in the executors. A schema-level check is better because the user gets feedback.
  To keep old snapshots runnable, also strip it in `http_request_headers` / `sdk_extra_headers`
  (`without_headers(..., ("Host", ...))`). Add tests for both paths.

### M2: Allowlist check raises `httpx.InvalidURL` on URLs pydantic accepts, so create/update returns 500 (Status: Open)

- **Files**: `src/lib/utils/target_hosts.py:92` (`httpx.URL(url)`), called from
  `src/lib/schemas/schedule.py:408-410` and `src/worker/jobs.py:318-320`
- **Problem**: `ScheduleProperties.validate_url` uses pydantic's `AnyHttpUrl` (WHATWG/UTS-46, lenient).
  httpx is stricter about IDNA and control characters. `httpx.InvalidURL` subclasses `Exception`, not
  `ValueError`, so pydantic does not convert it into a validation error and it escapes the validator.
  This was reproduced with a non-empty allowlist:
  `ScheduleRequest.model_validate(... "url": "https://☃.net/x")` raises `httpx.InvalidURL: Invalid IDNA hostname`.
  `https://ａ.example.com/` (fullwidth) and a URL containing a zero-width space behave the same way.
  There is no global exception handler, so the REST endpoint and the MCP tools return 500 instead of
  the 422 required by contracts/api.md. In the worker, a stored snapshot like this falls into the
  generic `except Exception` branch. That branch fails closed, but it logs `unexpected_error` at error
  level with a traceback, and the run gets no `target_host` stage.
- **Fix**: Make `target_host` raise `ValueError`. Then treat an unparseable host as "not allowed" in
  `is_target_url_allowed` (fail closed), and give the 422 message a readable fallback. For example:

  ```python
  def target_host(url: str) -> str:
      try:
          raw = httpx.URL(url).raw_host
      except httpx.InvalidURL as exc:
          raise ValueError(f"URL host cannot be parsed: {exc}") from exc
      host = raw.decode("ascii").lower().removesuffix(".")
      return _canonical_ip(host) or host
  ```

  In `ScheduleRequest.validate_target_host`, let the `ValueError` surface as the 422 message, or catch
  it and raise `ValueError("properties.url host cannot be parsed")`. In `_ensure_target_host_allowed`,
  catch it and record a `target_host` stage error with `reason="host_unparseable"`. Add unit tests with
  `https://☃.net/x` for the schema, the matcher and `execute_run`.

## Minor Issues

### m1: Non-LDH and numeric-looking hosts are matched as DNS names (Status: Open)

- **File**: `src/lib/utils/target_hosts.py:92-120` (host side), `:76` (entry side)
- **Problem**: The checker and httpx agree, but the resolver below httpx (`getaddrinfo`) can read
  some host strings differently from the suffix comparison:
  - Hosts such as `0x7f.0.0.1`, `127.1` or `2130706433` are not IP literals to `ipaddress`, so the
    checker treats them as domain names. glibc `getaddrinfo` (inet_aton) resolves them to
    `127.0.0.1`. `parse_host_entry("*.0.0.1")` is accepted, because only a *complete* IP after `*.`
    is rejected. With that entry, `http://0x7f.0.0.1/` is allowed and reaches loopback, which goes
    against the spec edge case "Wildcards never match IP addresses".
  - httpx passes through hosts containing `\`, `%` or `_`. For example `x\.trusted.org` passes the
    `*.trusted.org` suffix test, while a resolver that applies DNS presentation-format escaping reads
    it as the two labels `x.trusted` + `org`.

  Neither case is exploitable with a sensible allowlist or public DNS. Still, the checker approves
  names whose resolution is ambiguous, and this is a security control.
- **Fix**: Fail closed on ambiguous hosts in `is_target_url_allowed`. Unless the host is a canonical
  IP literal, allow it only when every label matches `_LABEL_RE` and the last label is not all
  digits. Apply the same rule to entries: reject an entry whose last label is all digits (this also
  catches typos like `10.0.0.256`, see n1) and a wildcard whose remainder is all numeric labels. Add
  matcher tests for `http://0x7f.0.0.1/`, `http://127.1/` and `https://x\.trusted.org/`.

## Nits

### n1: Malformed IP-like entries are accepted silently (Status: Open)

- **File**: `src/lib/utils/target_hosts.py:68-80`
- `parse_host_entry` accepts `256.1.1.1` and `1.2.3` as domain names. A typo in an IP entry then never
  matches and fails closed, but it does not stop startup as FR-014 intends ("a typo stops the service
  at boot"). This is covered by the m1 fix (reject an all-numeric last label).

### n2: IPv6 zone IDs never match (Status: Open)

- **File**: `src/lib/utils/target_hosts.py:23-29`
- The entry `fe80::1%eth0` is accepted, but the URL form would be `fe80::1%25eth0` and would never
  match. pydantic rejects such URLs anyway. Consider rejecting entries with a `%` scope so the
  configuration fails loudly.

### n3: Exact entries cannot contain `_`, but URL hosts can (Status: Open)

- **File**: `src/lib/utils/target_hosts.py:32-42`
- Strict IDNA rejects `a_b.internal` as an entry, while httpx accepts it as a URL host. An operator
  can allow such a host only through a wildcard. This is acceptable, but document it in the
  README/contract row, or decide deliberately whether to allow it (this interacts with m1).

### n4: Empty host gives a confusing 422 message (Status: Open)

- **File**: `src/lib/schemas/schedule.py:410`
- `https:/api.example.com/x` passes pydantic (WHATWG repairs it), but httpx parses an empty host. The
  request is rejected (fail closed) with `properties.url host '' is not allowed`. A clearer message
  would help, and the M2 fallback can cover this case.

### n5: Inline imports in new tests

- **Files**: `tests/unit/lib/test_settings.py` (new `TestAllowedTargetHosts`: `from pydantic import ValidationError`
  inside tests), `tests/unit/lib/schemas/test_run.py`, `tests/unit/worker/executors/test_rest.py`,
  `tests/unit/worker/test_jobs.py`
- These follow the existing style of those files, so this is optional. Module-level imports would
  be cleaner.

## Intent Alignment

- **FR-010 ("before every outgoing call, including each retry attempt")**: the check runs once per
  run, before credentials (`jobs.py:396`), not per attempt. research.md R2 documents and justifies
  this (immutable snapshot URL, process-cached settings, no redirects), and it meets the requirement
  in effect. Accepted.
- **FR-012 (redirects)**: implemented more strictly than required. No redirect is ever followed, and
  `test_http_client.py` / `test_rest.py` pin this. The OpenAI SDK forwards `follow_redirects` only
  when request options set it, and the executors never do. Matches R6.
- **FR-009 / contracts/api.md**: the 422 location is `body.properties`, not `body.properties.url`, as
  decided in R1. The message names the field and the host and never echoes the allowlist. Matches.
  The only divergence is M2 (500 instead of 422 for some URLs).
- **US1 / SC-002 intent**: weakened by M1 (`Host` header override).
- Everything else (FR-001..FR-008, FR-011, FR-013..FR-015, the matching table and the invalid-entry
  list in contracts/configuration.md) is implemented and covered by tests.

## Checklist Pass

- **Correctness**: passes except M1 and M2. Empty-allowlist short-circuit keeps US3 behaviour
  identical. The DIAL host is compared host-only.
- **Security**: parser parity with the transport is good. M1 and m1 need attention. The error
  messages and the `target_host_blocked` log never include the allowlist or secrets.
- **Error handling / observability**: the structured `target_host_blocked` warning has all FR-013
  fields, the `target_host` stage is persisted and no retry is attempted. M2 affects the error path
  for unparseable hosts.
- **Type safety**: full hints. `mypy src` is clean. `Settings` is imported under `TYPE_CHECKING`, which
  avoids a runtime import cycle.
- **Conventions**: placement (`src/lib/utils`, layering respected), Google docstrings, ≤3 params,
  `logger` only, no `assert`, no new globals, empty `__init__.py`. All pass.
- **Tests**: thorough unit coverage (matcher table, entry validation, settings CSV/JSON/errors,
  schema validator, worker block/allow/retry, redirect invariant) plus integration tests for 422 on
  create/update, the persisted blocked run and the no-allowlist path. Missing: tests for M1, M2 and m1.
- **Docs**: README (api and worker), `api_contract.md`, `properties.md` and
  `scheduled_job_execution.md` are updated and match the behaviour. No DB change, so `db_tables.md`
  needs no update.

Verdict: CHANGES REQUESTED

---

# Round 2

- **Date**: 2026-12-23
- **Mode**: Verification (round-1 findings plus regressions and bypasses introduced by the fixes)
- **Checks run**: `ruff check` clean, `ruff format --check` clean, `mypy src` clean.
  `pytest tests/unit`: 2104 passed, 8 failed (only the known `test_auth_headers.py` failures).
  `pytest tests/integration` with `TEST_DB_URL`: 257 passed.
- **Probes**: `target_host`, `describe_host`, `is_target_url_allowed` and `parse_host_entry` were run
  against pydantic-accepted edge URLs (IDNA, tab/zero-width, percent escapes, empty host, NFKC
  userinfo, hex/octal IPv4 forms). `h11` was checked for `Host` header-name variants.

## Status of round-1 findings

| ID | Status | Resolution / evidence |
|----|--------|-----------------------|
| M1 | Resolved | `ScheduleRequest.validate_target_host` (`src/lib/schemas/schedule.py:415`) rejects a `Host` key in any case with a 422 while the allowlist is set. `_ensure_target_host_allowed` (`src/worker/jobs.py:325`) blocks old snapshots with `reason=host_header_override` before any outbound call. Variants such as `"host "` or `" Host"` get past `overrides_host`, but h11 refuses them as illegal header names (`LocalProtocolError`), so they never reach the wire. `Hoſt` fails ASCII encoding in httpx. HTTP/2 is not enabled, so `:authority` cannot be spoofed. Payload keys cannot inject `extra_headers` into the SDK call, because the explicit key comes after `**payload`. Not enforcing the rule with an empty allowlist is consistent with FR-002. Accepted. Tests exist for schema, worker and matcher. |
| M2 | Resolved (one residual edge, see m3) | `target_host` turns `httpx.InvalidURL` into `ValueError`. `is_target_url_allowed` fails closed. `https://☃.net/x` now gives a 422 on create/update and a `target_host` stage error in the worker (tests: `test_unparseable_host_is_rejected_with_422_shape`, `test_unparseable_host_is_recorded_as_target_host_stage`). |
| m1 | Resolved for decimal forms, still open for hex forms (see m2) | `127.1`, `0x7f.0.0.1`, `1.2.3`, `a_b.trusted.org` and `x\.trusted.org` are blocked. `*.0.0.1` is rejected at startup. |
| n1 | Resolved | `256.1.1.1` and `1.2.3` are rejected at startup. |
| n2 | Resolved | Entries containing `%` are rejected. |
| n3 | Won't fix (accepted) | Fails closed and matches the entry rules. |
| n4 | Partially open | `describe_host` only helps when httpx *fails* to parse the URL. For `https:/api.example.com/x` and `http:///x` (both accepted by pydantic), httpx parses an empty host successfully, so the message is still `properties.url host '' is not allowed`. Contrary to the author's note, pydantic does not require a host here, because the WHATWG parser repairs these URLs. The request fails closed, so this is cosmetic. Fix: in `validate_target_host`, when `describe_host(...) == ""`, raise `ValueError("properties.url has no host")`. |
| n5 | Resolved | The new test modules import at module level. Keeping the `test_jobs.py` convention is acceptable. |

## New findings

### m2 (Minor): Hex IPv4 shorthands still pass the "numeric last label" rule (Status: Open)

- **File**: `src/lib/utils/target_hosts.py:37-40` (`_is_dns_name`), used for both entries (`:50`) and
  hosts (`:166`)
- **Problem**: The rule only tests `labels[-1].isdigit()`. inet_aton-style resolvers (glibc
  `getaddrinfo`) and the WHATWG "ends in a number" rule also treat `0x`-prefixed hex labels as
  numeric. Verified: `parse_host_entry` accepts `0x7f000001`, `0x7f.0.0.0x1`, `*.0.0.0x1` and
  `*.0x1`. With the entry `*.0.0.0x1`, `is_target_url_allowed("http://127.0.0.0x1/")` returns
  `True`. That host resolves to `127.0.0.1`, and pydantic accepts the URL. This is the same class of
  issue as m1 and n1 ("wildcards never match IP addresses", "a typo stops the service at boot"),
  closed only for decimal labels. It needs an unusual entry, so a sensible allowlist is not
  exploitable, which is why it is Minor.
- **Fix**: Follow the WHATWG "ends in a number" definition:

  ```python
  _NUMERIC_LABEL_RE = re.compile(r"^(\d+|0x[0-9a-f]*)$")

  def _is_dns_name(host: str) -> bool:
      labels = host.split(".")
      return all(_LABEL_RE.fullmatch(label) for label in labels) and not _NUMERIC_LABEL_RE.fullmatch(labels[-1])
  ```

  Add `0x7f000001`, `*.0.0.0x1` and `*.0x1` to `test_rejects_ip_like_and_escaped_entries`, and
  `http://0x7f000001/` to `test_unparseable_or_non_dns_hosts_are_blocked`.

### m3 (Minor): `describe_host` can raise, and the worker calls it on every run, even with an empty allowlist (Status: Open)

- **Files**: `src/lib/utils/target_hosts.py:124-127`, `src/worker/jobs.py:321`
- **Problem**: The fallback `urlsplit(url).hostname` raises `ValueError` for a netloc that is invalid
  under NFKC. Verified with `https://a＃@☃.net/`: pydantic accepts it (it percent-encodes the
  userinfo), httpx rejects the IDNA host, and `urlsplit` then raises `netloc ... contains invalid
  characters under NFKC normalization`. The worker computes `host = describe_host(...)` *before*
  checking the allowlist, so:
  - With a non-empty allowlist, the run skips the `target_host` stage and `target_host_blocked` log
    (this is the M2 worker symptom again). It goes to the generic `unexpected_error` path, logged at
    error level with a traceback. It still fails closed with no outbound call.
  - With an empty allowlist, the new code path raises for such a snapshot, where FR-002 expects
    unchanged behaviour. The run would have failed later in the executor anyway, so the practical
    impact is small. Still, the allowlist step should be a no-op when the allowlist is unset.

  In the API path, the 422 message becomes urlsplit's text instead of the documented one.
- **Fix**: Make `describe_host` total, and compute it only on the blocked path:

  ```python
  def describe_host(url: str) -> str:
      try:
          return target_host(url)
      except ValueError:
          pass
      try:
          return urlsplit(url).hostname or ""
      except ValueError:
          return ""
  ```

  In `_ensure_target_host_allowed`, move `host = describe_host(...)` below the `else: return`, or
  return early when `not settings.allowed_target_hosts`. Add a unit test with
  `https://a\uff03@\u2603.net/` for `describe_host`, the schema validator and `execute_run`.

### n6 (Nit): Spec artifacts do not describe the new `Host` rule (Status: Open)

- **Files**: `specs/047-target-host-allowlist/contracts/api.md`, `contracts/configuration.md`, `spec.md`
- README, `api_contract.md` and `scheduled_job_execution.md` document the `Host` 422 and the
  `host_header_override` reason, but the feature's own contracts and requirements do not. Add an FR
  (or edge case) plus the 422 row and message to `contracts/api.md` so the spec stays the source of
  truth.

### n7 (Nit, informational): Other host-steering headers

- **File**: `src/lib/utils/target_hosts.py:130-139`
- `X-Forwarded-Host`, `Forwarded` and `X-Original-URL` can also influence routing on some
  proxies and frameworks. Mainstream ingresses route on `Host`/`:authority` only, so this is not
  a finding against the spec. Consider it if the DIAL ingress is known to honour any of them.

## Intent alignment (round 2)

- **FR-002**: kept on the API side (no check, no `Host` rule with an empty allowlist). The worker has
  one residual deviation, described in m3.
- **FR-009 / contracts/api.md**: unparseable hosts now return 422, as the contract requires. The
  `Host` 422 is a new behaviour that the contract does not list (n6).
- **US1 / SC-002**: the `Host`-override bypass is closed on both the create/update and the run paths.

## Checklist pass (round 2)

Correctness, type safety, conventions, layering, logging (no allowlist or secrets in messages),
tests and user-facing docs all pass. The remaining items (m2, m3, n4, n6, n7) are minor, fail
closed, and need either an unusual operator entry or an unusual URL. They do not block merging, but
m2 and m3 are small and worth fixing before the merge.

Verdict: APPROVED

---

# Round 3

- **Date**: 2026-12-23
- **Mode**: Verification of the round-2 fixes (m2, m3, n6). Only the delta was reviewed.
- **Checks run**: `pytest tests/unit/lib/utils/test_target_hosts.py tests/unit/worker/test_jobs.py`: 189 passed.
  `ruff check src tests` clean, `ruff format --check` clean, `mypy src` clean (92 files).
- **Probes**: `parse_host_entry`, `is_target_url_allowed` and `describe_host` were run against hex, mixed-case
  and hex-looking DNS names.

## Status of round-2 findings

| ID | Status | Resolution / evidence |
|----|--------|-----------------------|
| m2 | Resolved | `_NUMERIC_LABEL_RE = ^([0-9]+\|0x[0-9a-f]*)$` (IGNORECASE) follows the WHATWG "ends in a number" rule. Entries `0x7f000001`, `0X7F000001`, `*.0.0.0x1`, `*.0x1` and `a.0x` now fail startup. `http://0x7f000001/`, `http://127.0.0.0x1/` and `http://x.0x1/` are blocked. No false positives: `0xcafe.example.com` and `api.0x1a.com` are still accepted and matched, because only the last label is tested. `a.0xg` is not numeric under WHATWG, so it is correctly treated as a DNS name (and blocked here only because it is not listed). Tests cover all of this (`test_target_hosts.py:169-181`). |
| m3 | Resolved | `describe_host` wraps the `urlsplit` fallback in `try/except ValueError` and returns `""`, so it never raises (probed with `https://a\uff03@\u2603.net/`, `"not a url"` and `""`). `_ensure_target_host_allowed` calls it only after the allowed/no-override early return, so an empty allowlist does no host parsing (FR-002 restored). The worker now records such a URL at stage `target_host` (`test_unsplittable_url_still_recorded_as_target_host_stage`). |
| n4 | Won't fix (accepted) | Cosmetic. Fails closed. |
| n6 | Resolved | FR-016 in `spec.md`, the `Host` 422 message and run-time `error_text` in `contracts/api.md:31`, and the numeric-host rule plus the `Host` note in `contracts/configuration.md:37`. The texts match the code. |
| n7 | Informational (accepted) | No change needed. |

## New findings

None that block. Two optional nits:

- `src/worker/jobs.py:326,329`: `host = describe_host(...)` is repeated in both branches. It could be computed
  once after the `if/else`. This is cosmetic.
- `spec.md:96`: FR-016 is listed before FR-015. Consider moving it after FR-015 so the numbering reads in order.

No regressions were found. Error messages still do not include the allowlist.

Verdict: APPROVED
