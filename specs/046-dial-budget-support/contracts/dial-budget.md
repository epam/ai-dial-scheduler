# Contract: DIAL budget

Covers four surfaces:
- the `properties.dial` request field on `POST /v1/schedules` and `PUT /v1/schedules/{id}`;
- the `resolved_budget` response field on run list items, run details and `POST /v1/schedules/{id}/run`;
- the outbound `X-DIAL-BUDGET` header;
- the `USER_PREFERENCES_PATH` setting.

All changes are additive, so the contract's major version doesn't change. MCP tools are generated from the OpenAPI
contract and pick these changes up automatically.

## 1. Request: `properties.dial`

```json
{
  "display_name": "Nightly summary",
  "service_id": "dial-native",
  "trigger": { "cron": { "fields": { "hour": 2, "minute": 0 } } },
  "properties": {
    "target_type": "chat_completion",
    "url": "https://dial.example.com/openai/",
    "api_version": "2024-10-21",
    "payload": { "model": "gpt-4o", "messages": [{ "role": "user", "content": "Summarize" }] },
    "dial": { "budget": "team-a" }
  }
}
```

| Field | Type | Required | Default | Constraint |
|-------|------|----------|---------|------------|
| `properties.dial` | object or `null` | no | `null` | Allowed for every `target_type`. |
| `properties.dial.budget` | string or `null` | no | `null` | 1–256 printable ASCII characters (`0x20`–`0x7E`), no leading or trailing whitespace. |

Semantics:

| Value | Behavior on each run |
|-------|----------------------|
| `dial` omitted or `null` | No budget. No preference lookup. |
| `dial.budget = "<value>"` | `<value>` is the budget. |
| `dial = {}` or `dial.budget = null` | The budget is read from the owner's DIAL user preferences (`scheduler.budget`) when the run starts. If the preference is unset, the run has no budget. |

Validation errors are returned as `422` at `body.properties.dial.budget`, and nothing is persisted.

`GET` schedule responses return `properties` as stored. `dial` appears as `null` or `{"budget": <value or null>}`;
schedules created before this feature have no `dial` key.

## 2. Outbound target request

When the run's resolved budget is not null, every attempt's target request carries:

```text
X-DIAL-BUDGET: <resolved_budget>
```

- Applies to `chat_completion`, `responses`, `rest` and `sse`.
- An `extra_headers` entry with the same name, in any letter case, is replaced, so exactly one budget header is sent.
  When the resolved budget is null, such an entry is sent unchanged.
- The owner's identity header still takes precedence over everything.
- Not sent on helper calls: bucket lookup, preferences lookup, OBO credentials, conversation creation.

## 3. User preferences lookup (DIAL, outbound)

```text
GET {DIAL_URL}{USER_PREFERENCES_PATH with {user_bucket} = percent-encoded bucket}
<OBO header of the run owner>
```

Default path: `/v1/files/{user_bucket}/.client_data/.user-config.json`. The bucket comes from `GET {DIAL_URL}/v1/bucket`
with the same credentials.

Example file content that sets a preference:

```json
{ "scheduler": { "budget": "team-b" } }
```

| DIAL response | Effect |
|---------------|--------|
| 2xx, `scheduler.budget` valid string | the budget is the preference value |
| 2xx, key missing / `null` | no budget, run proceeds |
| 2xx, value not a string or fails the format rule | no budget, warning logged, run proceeds |
| 404 | no budget, run proceeds |
| other status, transport error, body not a JSON object, bucket lookup failure | run fails at stage `budget` (§5) |

## 4. Run responses: `resolved_budget`

Added to:
- `GET /v1/schedules/{id}/runs` items;
- `GET /v1/schedules/{id}/runs/{run_id}`;
- `POST /v1/schedules/{id}/run`, where it is always `null` because the run has just been created.

```json
{
  "id": "1d6c…",
  "status": "success",
  "start_time": "2026-12-22T02:00:00Z",
  "end_time": "2026-12-22T02:00:04Z",
  "conversation_id": null,
  "resolved_budget": "team-a"
}
```

| Field | Type | Meaning |
|-------|------|---------|
| `resolved_budget` | string or `null` | The budget sent with this run's target request. `null` when there was no budget, when the run failed before or during budget resolution, or when the run predates this feature. |

## 5. Failed-run result shape: stage `budget`

```json
{
  "stage": "budget",
  "error_text": "user preferences request failed with status 503",
  "credentials_response": null,
  "budget_response": { "status": 503, "body": "Service Unavailable" }
}
```

- `budget_response.status` is `null` for transport failures.
- Credentials-stage results keep their documented shape and gain an additive `"budget_response": null` key.
- Target failures keep the plain `{"error_text": "..."}` shape.

## 6. Configuration

| Env var | Services | Default | Rule |
|---------|----------|---------|------|
| `USER_PREFERENCES_PATH` | API, worker | `/v1/files/{user_bucket}/.client_data/.user-config.json` | Starts with `/`. Contains `{user_bucket}`, and no other `{...}` placeholder. Otherwise the service fails to start. |

## 7. Log events

| Event | Level | Fields |
|-------|-------|--------|
| `budget_resolved` | info | `run_id`, `schedule_id`, `source` (`schedule` \| `user_preferences` \| `none`), `resolved_budget` |
| `user_preferences_budget_invalid` | warning | `run_id`, `schedule_id`, `value_type` (the value itself is not logged) |
| `budget_resolve_failed` | warning | `run_id`, `schedule_id`, `reason`, `status_code` |
| `resolved_budget_persist_failed` | error | `run_id`, `schedule_id`, `error` |

From `budget_resolved` onward, every log line of the run carries `resolved_budget` through the structlog context.

## Documentation deliverables

- `documentation/properties.md`: the `dial` section.
- `documentation/api_contract.md`:
  - the `properties.dial` request field;
  - `resolved_budget` on run list items, run details and the run-now response;
  - the `budget` failure stage.
- `documentation/db_tables.md`: the `schedule_runs.resolved_budget` column.
- `documentation/scheduled_job_execution.md`: the budget resolution step and the `budget` stage.
- `README.md`: `USER_PREFERENCES_PATH` in the API and worker env tables.
- `CHANGELOG.md`: an entry.
