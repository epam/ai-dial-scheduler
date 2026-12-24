# Contract: API changes

All changes are additive, so there is no major version bump. The FastAPI-generated OpenAPI schema stays the source of truth. The only schema-visible change is the updated `properties.url` description.

## 1. Create / Update schedule: new 422 case

`POST /v1/schedules` and `PUT /v1/schedules/{schedule_id}`

When `ALLOWED_TARGET_HOSTS` is non-empty and the resolved `properties.url` host is neither allowed nor the `DIAL_URL` host:

```http
HTTP/1.1 422 Unprocessable Entity
Content-Type: application/json

{
  "detail": [
    {
      "type": "value_error",
      "loc": ["body", "properties"],
      "msg": "Value error, properties.url host 'evil.com' is not allowed by ALLOWED_TARGET_HOSTS",
      "input": { "...": "the submitted properties object" },
      "ctx": { "error": {} }
    }
  ]
}
```

- Nothing is created. On update, the stored schedule and its job are unchanged.
- The message names the host only and never the configured allowlist.
- A schedule whose `url` is omitted gets the DIAL default URL, which is always allowed.
- While the allowlist is non-empty, a `Host` entry (any case) in `properties.extra_headers` is rejected the same way, with `msg` "properties.extra_headers must not set 'Host' when ALLOWED_TARGET_HOSTS is configured". At run time such a stored schedule fails with `stage: "target_host"` and `error_text` "a 'Host' header override is not allowed by ALLOWED_TARGET_HOSTS".
- The MCP tools generated from these endpoints return the same error.

**`properties.url` description** (OpenAPI and MCP tool schema) gains this sentence: "If the deployment sets `ALLOWED_TARGET_HOSTS`, the URL's host must be on that list or have the DIAL Core origin (same scheme, host and port); otherwise the request is rejected with 422."

## 2. Run details / runs list: new failure stage

`GET /v1/schedules/{id}/runs/{run_id}` returns `result`:

```json
{
  "stage": "target_host",
  "error_text": "target host 'evil.com' is not allowed by ALLOWED_TARGET_HOSTS",
  "credentials_response": null,
  "budget_response": null
}
```

`GET /v1/schedules/{id}/runs` returns this item's `error_text` as `"target host 'evil.com' is not allowed by ALLOWED_TARGET_HOSTS"`.

Meaning: the target host was not allowed when the run started. No request was sent to DIAL or to the target, and no retries were attempted. `resolved_budget` and `conversation_id` are `null`.

## 3. Unchanged

- Get, list, pause, resume, and delete keep working for schedules whose host is no longer allowed.
- With `ALLOWED_TARGET_HOSTS` empty, every response is byte-identical to the previous release.
