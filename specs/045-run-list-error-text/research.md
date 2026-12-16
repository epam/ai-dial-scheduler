# Research: Return the Failure Reason in the Runs List

**Feature**: [spec.md](./spec.md) | **Plan**: [plan.md](./plan.md)

## R1. Where the failure reason is stored today

**Finding**: Every failed run already stores a textual reason in `schedule_runs.result` under the key
`error_text`:

- Target failures (all executors, timeouts, retries exhausted): `ScheduleRunRepository.mark_error`
  writes `result = {"error_text": error_text}` (`src/worker/jobs.py` → `_persist_error`).
- Credentials failures: `ScheduleRunRepository.mark_credentials_error` writes
  `RunError.model_dump()` = `{"stage": "credentials", "error_text": ..., "credentials_response": ...}`.

**Decision**: Read `result["error_text"]`. No change to how the worker records failures.

## R2. Is extra database work needed?

**Finding**: `ScheduleRunRepository.list_for_schedule` executes `select(ScheduleRun)` and returns full
ORM rows, so `result` is already loaded for every run on the page. `ScheduleRunService.list_runs`
simply does not copy it into `RunListItem`.

**Decision**: No repository or query change. The mapping happens in `list_runs` on the rows it already
has. A column-projection optimisation (not loading `result` for non-error runs) is out of scope — it
would change the query for a feature that does not need it.

## R3. Expose the full `result`, or only the reason?

**Options**:

| Option | Payload impact | Verdict |
|--------|---------------|---------|
| Add `result` to `RunListItem` | A successful run's `result` is the target's full response (a REST body or a complete chat completion). A page of 20 could grow by megabytes. | Rejected |
| Add `error_text` (+ `stage`) | Small, bounded | `stage` rejected (see R5) |
| Add `error_text` only | Small, bounded by the limit | **Chosen** |

**Decision**: A single nullable `error_text: str | None` on `RunListItem` (FR-005).

## R4. Length limit

**Finding**: Most reasons are short (`httpx` status errors, timeouts). Some are long: an OpenAI SDK
`APIStatusError` stringifies as `Error code: <status> - <response body>`, embedding the target's
error JSON.

**Decision**: Cut `error_text` in the list to `RUN_LIST_ERROR_TEXT_MAX_LENGTH = 1000` characters (plain
slice, no ellipsis marker — the field contract documents the limit, and the detail endpoint has the full
text). 1000 matches the limit the DIAL Chat BFF already applies to the same text. The constant lives in
`src/lib/constants.py` with the other API-wide limits (`DEFAULT_PAGE_LIMIT`).

**Alternatives considered**: No limit (rejected — unbounded list growth, against the request's goal);
a smaller limit such as 200 (rejected — would cut typical SDK messages before the status/body that make
them useful).

## R5. Failure stage

**Finding**: `stage` exists only for credentials failures; target failures store no stage. The
requesting client (DIAL Chat) reads the stage from the run detail it already polls for a run it started,
not from the list.

**Decision**: Out of scope (YAGNI). It remains available from the run detail.

## R6. Which runs get a reason

**Decision**: Only runs with `status == "error"` and a `result` dict whose `error_text` is a string that
is non-blank after stripping. Returned text is the stripped value, then cut. Everything else — success,
in progress, missed, a failed run with `result is None`, a non-dict result, a missing key, a non-string
value, a blank string — yields `None` (FR-003). Gating on status prevents a successful target response
that happens to contain an `error_text` key from being shown as a failure reason.

## R7. Backward compatibility and other surfaces

- `RunListItem.error_text` defaults to `None`, so existing constructors (`POST /schedules/{id}/run`,
  tests) keep working and old clients ignore the extra key (FR-007).
- MCP: runs operations are exposed as MCP tools from the same OpenAPI (`src/api/mcp/route_maps.py`), so
  the tool output gains the same optional field — additive, no tool contract break.
- Run detail (`RunResponse`) is unchanged (FR-006).
