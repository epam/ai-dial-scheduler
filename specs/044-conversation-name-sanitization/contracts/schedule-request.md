# Contract: `display_name` in Create/Update Schedule Requests

Applies to `POST /v1/schedules` and `PUT /v1/schedules/{schedule_id}` (body `ScheduleRequest`) and to the MCP tools that
proxy them.

| Rule | Before | After |
|---|---|---|
| Required string | yes | yes |
| Not empty / not whitespace-only | `display_name must not be empty` | unchanged |
| Maximum length | none | 256 characters, counted like DIAL Chat (code points, minus a U+FE0E/U+FE0F that follows another character); OpenAPI `maxLength: 256` |
| Control characters (Unicode category `Cc`, e.g. tab, newline, NUL, DEL) | accepted | rejected: `display_name must not contain control characters` |
| `: ; , = / \ { } % & "`, direction marks, any other character | accepted | accepted, stored and returned unchanged |

A rejected request returns the API's standard validation error (HTTP 422) and changes nothing. Stored schedules are not
re-validated; they keep running and are only checked again when updated.

This is the rule DIAL Chat's backend already applies when it creates or updates a schedule (`CreateScheduledTaskBodyDto`).
