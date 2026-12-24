# Feature Specification: Target Host Allowlist

**Feature Branch**: `047-target-host-allowlist`

**Created**: 2026-12-23

**Status**: Draft

**Input**: User description: "Add ALLOWED_TARGET_HOSTS setting (exact hosts or wildcards). If it's empty, the current behaviour stays, allow DIAL_URL by default even if not mentioned in ALLOWED_TARGET_HOSTS. Check the URL when a schedule is created or updated. Check again in the worker before each call."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Operator restricts which hosts schedules may call (Priority: P1)

An operator deploying the scheduler wants to stop schedules from calling arbitrary hosts, such as internal services, cloud metadata endpoints, or untrusted third parties. They set `ALLOWED_TARGET_HOSTS` to a list of exact host names and wildcard patterns. After that, a schedule can be created or updated only if its target URL's host is in the list or is the DIAL host. Any other host is rejected right away with a clear validation error.

**Why this priority**: This is the main security control. Rejecting a bad URL when it is submitted gives the user immediate feedback and keeps disallowed targets out of storage.

**Independent Test**: Set the allowlist to `api.example.com, *.trusted.org`, then create schedules targeting `https://api.example.com/x`, `https://a.trusted.org/x`, the DIAL host, and `https://evil.com/x`. The first three are accepted and the last is rejected.

**Acceptance Scenarios**:

1. **Given** `ALLOWED_TARGET_HOSTS=api.example.com`, **When** a user creates a `rest` schedule with URL `https://api.example.com/hook`, **Then** the schedule is created.
2. **Given** `ALLOWED_TARGET_HOSTS=api.example.com`, **When** a user creates a `rest` schedule with URL `https://other.example.com/hook`, **Then** creation is rejected with a validation error naming the disallowed host, and nothing is stored or scheduled.
3. **Given** `ALLOWED_TARGET_HOSTS=*.trusted.org`, **When** a user creates a schedule targeting `https://svc.eu.trusted.org/x`, **Then** it is accepted. **When** the target is `https://trusted.org/x` or `https://nottrusted.org/x`, **Then** it is rejected.
4. **Given** a non-empty allowlist that does not list the DIAL host, **When** a user creates a `chat_completion` or `responses` schedule without a URL (so the DIAL default is used), or with an explicit URL on the DIAL host, **Then** the schedule is accepted.
5. **Given** a non-empty allowlist and an existing schedule, **When** a user updates the schedule to a URL whose host is not allowed, **Then** the update is rejected and the stored schedule is unchanged.

---

### User Story 2 - Worker blocks calls to hosts that are no longer allowed (Priority: P1)

Schedules may have been stored before the allowlist was introduced or tightened, or written to storage by some path other than the API. Before each call to a target, the worker checks the URL against the current allowlist. If the host is not allowed, the worker sends no request and the run fails with a clear reason.

**Why this priority**: Without this second check, existing schedules, and any schedule that bypasses API validation, would keep calling disallowed hosts. That would make the allowlist ineffective as a security control.

**Independent Test**: Store a schedule targeting `https://old.example.com/x` with no allowlist. Then restart the worker with `ALLOWED_TARGET_HOSTS=api.example.com` and trigger the schedule. No request reaches `old.example.com`, and the run is recorded as failed with a "target host not allowed" reason.

**Acceptance Scenarios**:

1. **Given** a stored schedule whose target host is not in the current allowlist, **When** its trigger fires or the user starts a run manually, **Then** no request is sent to the target and the run is recorded as failed with a failure reason saying the target host is not allowed.
2. **Given** a schedule with a retry policy whose target host is not allowed, **When** the run is blocked, **Then** no retries are attempted, because the outcome cannot change within the run.
3. **Given** a stored schedule whose target host is allowed, **When** it runs, **Then** it runs exactly as it does today.
4. **Given** a blocked call, **When** the operator checks the logs, **Then** there is a structured log entry with the schedule, run, the disallowed host, and a reason code.
5. **Given** a target that answers with a redirect to a host that is not allowed, **When** the worker makes the call, **Then** the redirect is not followed to that host.

---

### User Story 3 - Existing deployments keep working unchanged (Priority: P2)

An operator upgrades the scheduler without setting `ALLOWED_TARGET_HOSTS`. Every schedule keeps working, and creating or updating schedules works as before, with no new rejections.

**Why this priority**: Backward compatibility. The feature is opt-in and must not break existing deployments.

**Independent Test**: Run the existing schedule creation and run flows with the setting unset or empty, and confirm the results match the previous release.

**Acceptance Scenarios**:

1. **Given** `ALLOWED_TARGET_HOSTS` is unset or empty, **When** a user creates, updates, or runs a schedule targeting any valid HTTP(S) host, **Then** the behaviour is identical to the current release.

---

### Edge Cases

- **Host matching is case-insensitive**: `API.Example.com` in a URL matches the entry `api.example.com`, and the reverse.
- **Port and scheme are ignored**: only the host is compared, so `https://api.example.com:8443/x` matches `api.example.com`. The existing rule that only HTTP(S) URLs are accepted still applies.
- **Wildcard scope**: `*.example.com` matches subdomains at any depth (`a.example.com`, `a.b.example.com`) but not `example.com` itself, and not look-alike names such as `badexample.com` or `example.com.evil.net`. To allow the apex as well, list it separately.
- **IP literal hosts** (IPv4, or bracketed IPv6): allowed only when the same IP is listed exactly. Wildcards never match IP addresses.
- **Trailing dot**: a fully qualified host such as `api.example.com.` is treated the same as `api.example.com`.
- **DIAL origin**: a URL with the scheme, host and effective port of `DIAL_URL` is always allowed, whatever path it uses, even when the allowlist is non-empty and does not mention it.
- **Invalid allowlist entries**: the service refuses to start, with an error naming the bad entry. Invalid entries include a scheme, path, or port; a bare `*`; a wildcard anywhere but the leftmost label (`api.*.com`); and an empty label. A misconfigured security control should fail loudly, not silently allow or block everything.
- **Whitespace and empty items** in the list, such as trailing commas or spaces around entries, are ignored.
- **Allowlist changes between create and run**: the worker check uses the configuration that is active when the call is made, so tightening the list takes effect for existing schedules at their next run.
- **Pausing and resuming** a schedule whose host is no longer allowed is not blocked. The worker check stops its runs.
- **Calls the scheduler makes to DIAL itself** (conversation creation, user preferences, budget lookup) always go to the DIAL host and are not affected.
- **Error messages** name the rejected host but do not reveal the configured allowlist.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The system MUST provide an `ALLOWED_TARGET_HOSTS` configuration setting that holds a list of host entries. Each entry is either an exact host name or IP address, or a wildcard of the form `*.<domain>`.
- **FR-002**: When `ALLOWED_TARGET_HOSTS` is unset or empty, the system MUST allow every target host, exactly as the current release does.
- **FR-003**: When `ALLOWED_TARGET_HOSTS` is non-empty, a target URL MUST be allowed only if its host matches an exact entry, matches a wildcard entry, or has the origin (scheme, host and effective port) of `DIAL_URL`.
- **FR-004**: The origin (scheme, host and effective port) of `DIAL_URL` MUST always be allowed, even when it is not listed in `ALLOWED_TARGET_HOSTS`.
- **FR-005**: Host matching MUST be case-insensitive and ignore a trailing dot, port, scheme, path, and query.
- **FR-006**: A wildcard entry `*.<domain>` MUST match any host that ends in `.<domain>`, at any subdomain depth. It MUST NOT match `<domain>` itself or any host where `<domain>` is not a whole-label suffix.
- **FR-007**: When a schedule is created, the system MUST check its resolved target URL (including a default DIAL URL filled in for omitted URLs) against the allowlist. A disallowed URL MUST be rejected with a validation error, and the schedule MUST NOT be stored or registered.
- **FR-008**: When a schedule is updated, the system MUST apply the same check. A disallowed URL MUST cause the update to be rejected and leave the stored schedule unchanged.
- **FR-009**: The create/update validation error MUST identify the target URL field and the rejected host, and MUST NOT list the configured allowed hosts.
- **FR-010**: Before every outgoing call to a schedule's target, including each retry attempt, the worker MUST check the target URL against the allowlist in effect at that moment.
- **FR-011**: When the worker check fails, the worker MUST NOT send any request to the target. It MUST mark the run as failed with a failure reason saying the target host is not allowed, and MUST NOT schedule retries for that run.
- **FR-012**: The worker MUST NOT follow an HTTP redirect from a target to a host that is not allowed.
- **FR-013**: Each blocked call MUST produce a structured log entry with the schedule ID, run ID, rejected host, decision (blocked), and a reason code, in line with the project's observability principle.
- **FR-014**: The system MUST validate `ALLOWED_TARGET_HOSTS` at startup and refuse to start if any entry is malformed (see Edge Cases). The error MUST name the offending entry.
- **FR-015**: The new setting and its matching rules MUST be documented in the project's configuration documentation.
- **FR-016** *(added after code review)*: While `ALLOWED_TARGET_HOSTS` is non-empty, the system MUST reject a `Host` entry (any letter case) in `properties.extra_headers` on create/update with 422 at `body.properties`, and MUST block such runs at run time with stage `target_host` (log reason `host_header_override`), because a `Host` override would route the call to a host other than the checked one. Hosts that are neither IP literals nor plain DNS names, or whose last label is numeric (decimal or `0x` hex, such as `127.1` or `0x7f.0.0.1`), MUST be treated as not allowed; such entries MUST be rejected at startup.

### Key Entities

- **Allowed target host entry**: One item of the `ALLOWED_TARGET_HOSTS` setting. Either an exact host (domain name or IP address) or a leading-wildcard domain pattern. Comes from deployment configuration and is not stored per schedule.
- **Schedule target URL**: The existing URL of a schedule (explicit, or the default DIAL URL). Its host is what the allowlist checks.
- **Run failure reason**: The existing failure reason on a run. It gains a new "target host not allowed" case.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: With a non-empty allowlist, 100% of create and update requests whose target host is not allowed are rejected, and none of them leave a stored or scheduled change behind.
- **SC-002**: With a non-empty allowlist, zero requests reach a disallowed host from scheduled runs, manual runs, or retries. This includes schedules stored before the allowlist was set or tightened.
- **SC-003**: With the allowlist unset or empty, the existing behaviour for creating, updating, and running schedules is unchanged. The full existing regression suite passes with no modifications to its expectations.
- **SC-004**: Schedules that use the DIAL default URL or an explicit DIAL-host URL keep working under any allowlist configuration, with no need to list the DIAL host.
- **SC-005**: Every blocked run shows the user a failure reason that identifies the disallowed host, so they can find the cause without operator help.
- **SC-006**: A deployment with a malformed allowlist entry fails at startup in 100% of cases and never runs with a partly applied allowlist.

## Assumptions

- `ALLOWED_TARGET_HOSTS` uses the same list format as the scheduler's other list-valued settings, and is read by both the API and the worker from the same deployment configuration.
- Matching works on the host name as written in the URL. The system does not resolve DNS, so it does not defend against DNS rebinding or against an allowed name that resolves to an internal address. Network-level egress controls remain the operator's job.
- The allowlist applies to every target type (`chat_completion`, `responses`, `rest`, `sse`).
- The allowlist is deployment-wide. Per-user or per-schedule allowlists are out of scope.
- No data migration is needed. Existing schedules are not rewritten or deleted when the allowlist changes. They are blocked at run time if their host is no longer allowed.
- The existing rule that target URLs must be valid HTTP(S) URLs stays and is checked before the allowlist.
- A blocked run is a deliberate policy outcome, not a transient error, so it is never retried, whatever the schedule's retry policy says.
