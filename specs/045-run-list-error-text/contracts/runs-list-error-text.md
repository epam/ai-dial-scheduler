# Contract: List Schedule Runs — `error_text` field

**Method**: `GET`
**Path**: `/v1/schedules/{schedule_id}/runs`
**Auth**: DIAL auth headers (resolved to a user id via `get_user_id`); the schedule must be owned by
the caller.
**Change type**: Additive, nullable response field on each list item. Non-breaking — no major version
bump.
**Schema**: `src/lib/schemas/run.py` — `RunListItem`
**Requirement**: FR-001 – FR-005, FR-007

## Request

Unchanged.

| Kind | Name | Type | Notes |
|------|------|------|-------|
| Path | `schedule_id` | string | Owned schedule id |
| Query | `limit`, `offset` | int | Existing pagination |
| Query | `order_by`, `order_dir` | enum | Existing ordering (`created_at`, `asc`/`desc`) |

No request body.

## Response

**Success `200`** — paginated `Page[RunListItem]`; each item gains `error_text`:

```json
{
  "count": 2,
  "next": null,
  "previous": null,
  "results": [
    {
      "id": "1a2b...-uuid",
      "status": "error",
      "start_time": "2026-10-19T09:00:00Z",
      "end_time": "2026-10-19T09:00:01Z",
      "conversation_id": null,
      "error_text": "Server error '502 Bad Gateway' for url 'https://core.dial/openai/...'"
    },
    {
      "id": "8f0d...-uuid",
      "status": "success",
      "start_time": "2026-10-19T08:00:00Z",
      "end_time": "2026-10-19T08:00:03Z",
      "conversation_id": "conversations/<bucket>/.scheduler/<schedule_id>/<deployment>__<name>__<run-id>",
      "error_text": null
    }
  ]
}
```

| Field | Type | Nullable | Meaning |
|-------|------|----------|---------|
| `error_text` | `string` (≤ 1000 chars) | yes (`null`) | Failure reason of an `error` run, stripped and cut to 1000 characters; `null` for any other status and for a failed run without a recorded reason |

**Error cases** (unchanged):

| Condition | Status | Body |
|-----------|--------|------|
| Schedule not found or not owned | `404` | `{"detail": "Schedule not found: {schedule_id}"}` |
| Invalid pagination/ordering params | `422` | FastAPI validation error |

## Behaviour

- `error_text` is taken from the run's stored `result["error_text"]` only when `status` is `error` and
  the value is a non-blank string (FR-002, FR-003).
- For a credentials failure only the reason is returned; `stage` and `credentials_response` are not
  (FR-005).
- No other part of `result` is included in the list item (FR-005, SC-004).
- A reason longer than 1000 characters is cut to its first 1000 characters (after stripping). The full
  reason is available unchanged in `result.error_text` of
  `GET /v1/schedules/{schedule_id}/runs/{run_id}` (FR-004, FR-006).

## Other surfaces

- `GET /v1/schedules/{schedule_id}/runs/{run_id}` (`RunResponse`): unchanged.
- `POST /v1/schedules/{schedule_id}/run` (`RunListItem`): the item also carries `error_text`, always
  `null` — it reports a run that has just started.
- MCP tools generated from the runs operations gain the same optional field.
