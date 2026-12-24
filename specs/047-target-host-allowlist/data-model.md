# Data Model: Target Host Allowlist

This feature adds no database tables, columns, or migrations. It touches one configuration value, one stored JSON shape, and one validation rule.

## 1. Setting: `ALLOWED_TARGET_HOSTS`

| Attribute | Value |
|-----------|-------|
| Owner | `Settings.allowed_target_hosts` in `src/lib/settings.py` |
| Type | `list[str]` (normalised entries) |
| Default | `[]` (feature off, so every host is allowed) |
| Read by | API process (create/update validation, on-demand runs) and worker process (scheduled runs) |
| Lifetime | Fixed for the life of the process (`get_settings` is cached). A change takes effect on restart. |

**Input forms** (both accepted):
- JSON array: `["api.example.com", "*.trusted.org", "10.0.0.5"]`
- Comma-separated: `api.example.com, *.trusted.org, 10.0.0.5,`

**Entry kinds after normalisation**:

| Kind | Stored form | Example input → stored |
|------|-------------|------------------------|
| Exact DNS host | lower-case ASCII (IDNA), no trailing dot | `API.Example.com.` → `api.example.com`; `bücher.de` → `xn--bcher-kva.de` |
| Wildcard | `*.` + lower-case ASCII domain | `*.Trusted.ORG` → `*.trusted.org` |
| IP literal | canonical `ipaddress` text, no brackets | `[::0001]` → `::1`; `10.0.0.5` → `10.0.0.5` |

**Validation rules** (applied at startup; any failure stops the service with an error naming the entry):
- Surrounding whitespace is trimmed and empty items are dropped.
- Rejected: `://`, `/`, `@`, inner whitespace, a port (`host:443`), a bare `*`, `*` anywhere other than a leading `*.`, `*.` followed by an IP, empty labels, and labels outside `[a-z0-9-]{1,63}` or with a leading or trailing `-`.

## 2. Derived value: allowed-host decision

There is no stored state. It is a pure function of (target URL, allowlist, `DIAL_URL`):

```text
host = normalise(httpx.URL(url).raw_host)          # lower-case, ASCII, no trailing dot, no brackets
if allowlist is empty            -> allowed
if host == normalise(DIAL_URL)   -> allowed
if host is an IP                 -> allowed iff canonical(host) in exact IP entries
if host in exact entries         -> allowed
if any wildcard "*.d": host.endswith("." + d) -> allowed
otherwise                        -> blocked
```

## 3. Validation rule on `ScheduleRequest.properties`

| Aspect | Value |
|--------|-------|
| Applies to | `POST /v1/schedules`, `PUT /v1/schedules/{id}`, and the MCP tools generated from them |
| Input checked | `properties.url` after the default URL has been filled in |
| On failure | HTTP 422, `loc: ["body", "properties"]`, `msg` contains `properties.url host '<host>' is not allowed by ALLOWED_TARGET_HOSTS`. Nothing is stored and no job is registered or changed. |
| Not applied to | Reading stored schedules (get/list), pause/resume, delete, and the worker's re-parse of snapshots |

## 4. Run failure result: new stage `target_host`

`RunError.stage` (`src/lib/schemas/credentials.py`) gains the value `"target_host"`.

```json
{
  "stage": "target_host",
  "error_text": "target host 'evil.com' is not allowed by ALLOWED_TARGET_HOSTS",
  "credentials_response": null,
  "budget_response": null
}
```

**State transition of the run**: `in_progress` → `error`. The transition happens before credential resolution, so no OBO, budget, conversation, or target request is made, and the retry policy is never consulted. `resolved_budget` and `conversation_id` stay `null`. In the runs list, `error_text` shows the `error_text` above (through the existing feature-045 mapping).
