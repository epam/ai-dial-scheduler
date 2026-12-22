# Feature Specification: DIAL Budget Support for Schedule Runs

**Feature Branch**: `046-dial-budget-support`

**Created**: 2026-12-21

**Status**: Draft

**Input**: User description: "task-refined.md" — Support budget: a schedule can carry a DIAL budget, or opt in to the
owner's DIAL user preference. The resolved budget is sent with every target request of a run, saved on the run, and
attached to the run's logs.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Bill a schedule's runs to an explicit budget (Priority: P1)

A schedule owner wants the model calls made by their scheduled job charged to a specific DIAL budget. When creating
or updating the schedule, they set a budget in its properties. Every run of that schedule then sends that budget with
its target request, so DIAL bills the usage accordingly.

**Why this priority**: This is the core value of the feature. It works without any external lookup and covers the
most direct use case.

**Independent Test**: Create a schedule whose properties carry an explicit budget, trigger a run, and check that the
outgoing target request carries `X-DIAL-BUDGET` with that value on every attempt.

**Acceptance Scenarios**:

1. **Given** a schedule with `properties.dial.budget = "team-a"`, **When** a run executes, **Then** every attempt's
   target request carries `X-DIAL-BUDGET: team-a`.
2. **Given** a schedule with an explicit budget and a retry policy, **When** the first attempt fails with a retryable
   error and is retried, **Then** the retry carries the same budget value.
3. **Given** a schedule request with `properties.dial.budget` set to an empty or whitespace-only string, or to a value
   that can't be an HTTP header value, **When** the request is submitted, **Then** it is rejected with a validation
   error that points at the field.
4. **Given** a schedule of any target type (chat completion, responses, REST, SSE) with an explicit budget, **When** a
   run executes, **Then** the target request carries the budget header.

---

### User Story 2 - Use the owner's DIAL user-preference budget (Priority: P2)

A schedule owner who has a default budget in their DIAL user preferences wants their schedules to use it, so they
don't repeat it on every schedule. They opt in by including the `dial` section without a budget. Each run then looks
up the owner's current preference and uses it.

**Why this priority**: It builds on Story 1 and adds convenience, but it depends on an external lookup and brings new
failure modes.

**Independent Test**: Put `scheduler.budget` in the owner's preferences file, create a schedule with
`properties.dial = {}`, trigger a run, and check that the header carries the preference value. Change the preference
and check that the next run picks up the new value.

**Acceptance Scenarios**:

1. **Given** a schedule with `properties.dial = {}` (or `{"budget": null}`) and an owner preferences file containing
   `scheduler.budget = "team-b"`, **When** a run executes, **Then** the target request carries `X-DIAL-BUDGET: team-b`.
2. **Given** the same schedule, **When** the owner changes the preference to `"team-c"` between two runs, **Then** the
   second run uses `"team-c"`. The value is resolved per run, not when the schedule is saved.
3. **Given** an opted-in schedule whose owner has no preferences file, or whose file has no `scheduler.budget`,
   **When** a run executes, **Then** the run goes ahead without a budget header and its resolved budget is empty.
4. **Given** an opted-in schedule, **When** the preferences lookup fails for any reason other than "file not found"
   (server error, network failure, unreadable content, storage location unresolvable), **Then** the run is recorded as
   failed at a distinct "budget" stage, the target request is never sent, and the retry policy is not consumed.

---

### User Story 3 - Audit which budget a run used (Priority: P2)

An operator or schedule owner investigating costs or a failed run wants to see which budget a run was billed to.
They read it from the run record through the runs API, or filter the service logs by budget.

**Why this priority**: Without a record of the budget used, billing disputes and misconfiguration can't be diagnosed.
This matters most when the budget comes from a preference that may change later.

**Independent Test**: Run schedules with an explicit budget, a preference budget, and no budget. Check that each run
record exposes the resolved budget (or empty) through the run list and run detail endpoints, and that the run's log
lines written after resolution carry the value.

**Acceptance Scenarios**:

1. **Given** a completed run whose budget was resolved, **When** the owner reads the run details or the run list,
   **Then** the response includes the resolved budget.
2. **Given** a run whose target call failed after the budget was resolved, **When** the run is read, **Then** the
   resolved budget is still shown.
3. **Given** a run that failed at the budget stage, or a schedule without a `dial` section, **When** the run is read,
   **Then** the resolved budget is empty.
4. **Given** any run, **When** its logs are inspected, **Then** every log line written after budget resolution carries
   the resolved budget (or an explicit empty value) alongside the run identifier, and one log line states where the
   budget came from (schedule, user preferences, or none).

---

### User Story 4 - Existing schedules keep working unchanged (Priority: P1)

Owners of schedules created before this feature must see no change in behavior.

**Why this priority**: Regressions in running production schedules are unacceptable.

**Independent Test**: Run a schedule stored without a `dial` section and check that no preferences lookup happens,
no budget header is sent, and the run record's budget is empty.

**Acceptance Scenarios**:

1. **Given** a schedule without a `dial` section, or with `dial = null`, **When** a run executes, **Then** no
   preferences lookup is made and no budget header is added.
2. **Given** a schedule without a `dial` section whose custom headers already include `X-DIAL-BUDGET`, **When** a run
   executes, **Then** that custom header is sent unchanged.

---

### Edge Cases

- **Custom header clash**: the schedule's custom headers contain `X-DIAL-BUDGET` in any letter case and the resolved
  budget is not empty. The resolved budget replaces the custom value, and only one budget header is sent. If the
  resolved budget is empty, the custom value is sent unchanged.
- **Auth header precedence**: the owner's identity header always wins over both the budget header and custom headers.
- **Preference value of the wrong type**: `scheduler.budget` in the preferences file is a number, object, boolean, or
  empty string. It is treated as unset, a warning is logged, and the run proceeds without a budget.
- **Preferences file is not a JSON object**: for example a list or plain text. This is treated as a lookup failure,
  so the run fails at the budget stage.
- **Budget rejected by DIAL**: the target responds with an error status because of the budget. This is an ordinary
  target failure and follows the schedule's retry policy.
- **On-demand runs**: a run triggered manually through the API follows exactly the same resolution, header, logging,
  and persistence rules as a scheduled run.
- **Helper calls**: storage-location lookup, preferences lookup, identity resolution, and conversation creation never
  carry the budget header.
- **Bucket names with special characters**: the owner's storage location is encoded safely when building the
  preferences address, so it can't change the address structure.
- **Misconfigured preferences address**: the configured address template lacks the storage-location placeholder. The
  service refuses to start and reports the configuration error.

## Requirements *(mandatory)*

### Functional Requirements

**Schedule definition**

- **FR-001**: Schedule properties MUST accept an optional `dial` section. When present it is either `null` or an
  object with an optional `budget` field that is either `null` or a string.
- **FR-002**: An omitted `dial` section MUST behave exactly like `dial = null`. An empty `dial` object MUST behave
  exactly like `dial.budget = null`.
- **FR-003**: When `dial.budget` is a string, the system MUST reject it with a validation error if it is empty after
  trimming, longer than 256 characters, or contains characters not allowed in an HTTP header value (anything outside
  printable ASCII, including CR/LF).
- **FR-004**: The `dial` section MUST be accepted for every target type (chat completion, responses, REST, SSE).
- **FR-005**: The public API description of the `dial` field MUST explain the three states (absent/null = no budget;
  explicit budget; empty budget = use owner preference), because automated clients only see this description.

**Budget resolution**

- **FR-006**: The system MUST resolve a budget once per run, after the owner's identity credentials are obtained and
  before the first target attempt. Every attempt of that run MUST reuse that value.
- **FR-007**: Resolution rules:
  - `dial` absent or null → no budget, and no preferences lookup.
  - `dial.budget` set → that value.
  - `dial` present with no budget → the owner's preference value (may be empty).
- **FR-008**: Scheduled runs and on-demand runs MUST apply the same resolution rules.

**Owner preference lookup**

- **FR-009**: The preference MUST be read from the owner's preferences file. Its address is the DIAL base address
  followed by a configurable path template. The default template is
  `/v1/files/{user_bucket}/.client_data/.user-config.json`.
- **FR-010**: The path template MUST be overridable through deployment configuration. It MUST contain the
  `{user_bucket}` placeholder; the service MUST refuse to start if it doesn't.
- **FR-011**: The owner's storage location (`user_bucket`) and the preferences file MUST be read using the run owner's
  own delegated credentials, never the service's credentials.
- **FR-012**: The preference value MUST be read from the `scheduler.budget` path of the file content.
- **FR-013**: The preference MUST be treated as unset, and the run MUST proceed without a budget, when any of these is
  true:
  - the file does not exist;
  - `scheduler` or `scheduler.budget` is missing or null;
  - `scheduler.budget` is not a non-empty string (a warning is logged in this case).
- **FR-014**: The run MUST fail when any of these happens:
  - the storage-location lookup fails;
  - the preferences request returns any other error status or fails in transport;
  - the file content is not a JSON object.

  A failed run MUST be recorded with error stage `budget` and the DIAL response details, with no secrets. The target
  request MUST NOT be sent and the retry policy MUST NOT be consumed.

**Header injection**

- **FR-015**: When the resolved budget is not empty, every attempt's target request MUST carry the header
  `X-DIAL-BUDGET` with the resolved value, for every target type.
- **FR-016**: Header precedence MUST be:
  1. the owner's identity header;
  2. the resolved budget header;
  3. schedule custom headers.

  Header names are compared case-insensitively. A custom `X-DIAL-BUDGET` is replaced only when the resolved budget is
  not empty.
- **FR-017**: Helper requests (storage-location lookup, preferences lookup, credential resolution, conversation
  creation) MUST NOT carry the budget header.

**Observability**

- **FR-018**: After resolution, every log entry of the run MUST include the resolved budget (or an explicit empty
  value) alongside the run identifier.
- **FR-019**: The system MUST emit one `budget_resolved` log entry per run, giving the source of the value:
  `schedule`, `user_preferences`, or `none`.
- **FR-020**: Failures of the preferences lookup MUST be logged with the run identifier, the failure reason, and the
  DIAL status when available. Credentials MUST NOT be logged.

**Persistence and API**

- **FR-021**: Each run record MUST store the resolved budget. It is empty for runs without a budget, for runs that
  failed before or during resolution, and for runs created before this feature.
- **FR-022**: The resolved budget MUST be saved as soon as resolution succeeds, before the first attempt, so failed
  runs also record it.
- **FR-023**: The run list and run detail responses (REST and MCP) MUST include the resolved budget.
- **FR-024**: The hand-maintained documentation of schedule properties, the API contract, database tables, and
  deployment settings MUST be updated to describe the new field, column, error stage, and setting.

### Key Entities

- **Schedule properties: DIAL section**: an optional part of a schedule's run configuration that says whether and how
  a budget applies. Attribute: `budget` (optional text).
- **Owner preferences file**: a document in the schedule owner's DIAL storage. The scheduler only reads the
  `scheduler.budget` value from it. Owned and edited by the user outside the scheduler.
- **Run**: an existing entity, extended with `resolved_budget`, the budget actually used for that run, or empty.
- **Run error**: an existing entity, extended with a new failure stage, `budget`, next to the existing `credentials`
  and `target` stages.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 100% of target attempts of runs with a non-empty resolved budget carry the budget header with exactly
  the resolved value. 0% of attempts of runs with an empty resolved budget carry an injected budget header.
- **SC-002**: 100% of runs created after release expose their resolved budget (or empty) through the runs API. An
  owner can find out which budget a past run used in a single lookup.
- **SC-003**: Schedules without a `dial` section show no behavior change: zero extra outbound lookups, identical
  outgoing headers, and identical run outcomes compared with before the release.
- **SC-004**: When a preference changes, the next run that starts afterwards uses the new value, with no schedule
  edit needed.
- **SC-005**: A preferences-lookup failure never results in a target request being sent. Every such failure can be
  told apart from credential and target failures by its recorded stage.
- **SC-006**: For opted-in schedules, budget resolution adds no more than two lightweight outbound lookups per run,
  and the time from run start to first target attempt grows by less than one second under normal DIAL conditions.

## Assumptions

- A budget value is an opaque identifier interpreted only by DIAL. The scheduler doesn't check that the budget exists
  or that the owner may use it; DIAL enforces that and reports rejection as an ordinary target error.
- A budget identifier is not a secret and may be logged and returned through the API.
- The different names (`dial.budget` in schedule properties, `scheduler.budget` in the preferences file) are
  intentional: they live in two different documents with different owners.
- "File not found" from DIAL storage means the owner has never saved preferences, so it is treated as "no preference"
  rather than an error.
- Only the path part of the preferences address is configurable. The base address is always the configured DIAL
  address.
- The configurable path setting must be available to both the API service (on-demand runs) and the worker (scheduled
  runs).
- Only the source of the budget is logged; it is not persisted on the run.
- Log entries written before resolution (run start, run creation, credential lookup) can't carry the budget. That is
  expected and doesn't violate FR-018.
- Schedule properties are stored as flexible structured data, so adding the `dial` section needs no change to how
  schedules are stored. Only the run record gains a new field.
