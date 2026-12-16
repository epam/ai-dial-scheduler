# Contract: Log Events

## New

| Event | Level | When | Fields |
|---|---|---|---|
| `conversation_title_sanitized` | info | Once per run, when the conversation location is resolved and the title differs from the schedule's display name | `run_id`, `schedule_id`, `truncated` (bool: the title was cut to the byte budget), `fallback` (bool: the fallback title was used) |

The display name and the title are never logged (they are user text). The entry carries `trace_id`/`span_id` like every log
entry emitted inside the run span.

## Unchanged

`conversation_id_resolved`, `conversation_id_resolve_failed`, `conversation_id_header_omitted`, `conversation_create_*`
([043 log events](../../043-conversation-id-header/contracts/log-events.md)).
