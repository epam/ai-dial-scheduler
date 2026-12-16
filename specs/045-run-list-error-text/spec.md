# Feature Specification: Return the Failure Reason in the Runs List

**Feature Branch**: `045-run-list-error-text`
**Created**: 2026-10-19
**Status**: Draft
**Input**: User description: "Return the failure reason of a failed schedule run in the runs list. Today the reason (`result.error_text`) is only available from the single-run detail endpoint, so a client that shows run history with failure reasons must call the detail endpoint once per failed run. Add a small, targeted field to the runs list so a client gets the reason in the same response, without loading each run's full result."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - See why a run failed directly in the runs list (Priority: P1)

A client (for example DIAL Chat's scheduled-task History panel) lists a schedule's runs and wants to show, next to each failed run, the reason it failed. Today the list carries only the run's status, so the client must issue one additional detail request per failed run to read the reason. The client wants the reason to arrive in the list response itself.

**Why this priority**: This is the whole feature. Without it, every client that displays failure reasons fans out one detail request per failed run on every list refresh — a cost that grows with the page size and the refresh rate, and that the run history page cannot avoid.

**Independent Test**: Seed a schedule with one failed run whose recorded reason is known, list that schedule's runs, and confirm the failed run's entry carries the reason, with no detail request made.

**Acceptance Scenarios**:

1. **Given** a run that failed with a recorded failure reason, **When** the schedule's runs are listed, **Then** that run's entry includes the failure reason.
2. **Given** a run that failed while retrieving credentials (a structured failure record that also carries a failure stage and the credentials lookup response), **When** the runs are listed, **Then** the run's entry includes only the failure reason — not the stage-specific lookup response.
3. **Given** a failed run whose recorded reason is longer than the list limit, **When** the runs are listed, **Then** the entry carries the reason cut to the limit, and the single-run detail still returns the full, unmodified reason.

---

### User Story 2 - Runs without a failure reason stay unambiguous and light (Priority: P1)

A client listing runs also sees successful, in-progress and missed runs, and failed runs recorded without a reason. For all of those the failure reason must be clearly absent, and the list must never start carrying a run's full result payload (which, for a successful run, can be the target's entire response).

**Why this priority**: Correctly representing "no failure reason" — and keeping the list small — is inseparable from the core value. Exposing the full result would trade N detail calls for a list response that can grow by the size of every target response on the page.

**Independent Test**: List runs for a schedule containing a successful run (with a large result), an in-progress run, and a failed run with no recorded reason; confirm each reports the failure reason as absent (null), and that no run's result payload appears in the list.

**Acceptance Scenarios**:

1. **Given** a successful run, **When** the runs are listed, **Then** its failure reason is reported as absent (null) and its result payload is not included.
2. **Given** an in-progress or missed run, **When** the runs are listed, **Then** its failure reason is reported as absent (null).
3. **Given** a failed run with no recorded reason (no result, a result without a reason, or a non-text reason), **When** the runs are listed, **Then** its failure reason is reported as absent (null).

---

### Edge Cases

- **Historical runs**: Failed runs recorded before this feature already store their reason; it is returned without any data migration.
- **Starting a run on demand**: The "run now" response reports a run that has just started, so its failure reason is absent (null).
- **Blank reason**: A failed run whose recorded reason is empty or whitespace-only reports the reason as absent (null).
- **Mixed page**: A page mixing failed and non-failed runs reports a reason only on the failed runs that have one.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The runs list MUST include, for each run, a failure reason field.
- **FR-002**: For a failed run whose stored result carries a non-blank textual failure reason, the field MUST contain that reason.
- **FR-003**: The field MUST be absent (null) for every run that is not in the failed state, and for every failed run without a non-blank textual failure reason.
- **FR-004**: The field in the runs list MUST be limited to a fixed maximum length; a longer reason MUST be cut to that length.
- **FR-005**: The runs list MUST NOT include any other part of a run's stored result (no full result, no failure stage, no credentials lookup response).
- **FR-006**: The single-run detail response MUST remain unchanged and keep returning the full stored result, including the uncut failure reason.
- **FR-007**: The change MUST be backward compatible: existing list fields, pagination, ordering and error responses are unchanged, and the new field is optional.

### Key Entities *(include if feature involves data)*

- **Schedule Run**: A recorded execution of a schedule. It already stores its failure reason inside its result when it fails; this feature exposes that stored reason in the runs list. No new data is stored.
- **Failure Reason**: The human-readable text recorded when a run fails (a target error, a timeout, a credentials failure). Produced by the existing worker failure handling.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A client can display the failure reason of every failed run on a runs page with exactly one request (the list request) — 0 additional detail requests.
- **SC-002**: For every failed run with a recorded reason, the runs list returns a non-empty reason in 100% of cases.
- **SC-003**: For every run without a recorded reason (non-failed, or failed without one), the runs list reports the reason as absent (null) in 100% of cases.
- **SC-004**: The per-run growth of the runs list response is bounded by the reason length limit; no run's result payload appears in the list.
- **SC-005**: Existing consumers of the runs list and run detail endpoints keep working unchanged.

## Assumptions

- The failure reason is the text the worker already records as `error_text` in a failed run's result, for both target failures and credentials failures; this feature does not change how or when it is recorded.
- A length limit of 1000 characters is sufficient for a list-level summary; the full reason stays available from the single-run detail endpoint.
- The failure stage (`credentials` vs `target`) is not required by the requesting client in the list and is out of scope; it remains available from the run detail.
- The failure reason is the run owner's own diagnostic text and is already returned by the run detail endpoint to the same caller; exposing it in the list does not widen who can see it.
