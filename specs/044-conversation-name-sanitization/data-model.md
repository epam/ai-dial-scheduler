# Data Model: Conversation Names DIAL Chat Can Open and Share

No database change and no migration.

## Schedule (`schedules`, existing)

| Field | Change |
|---|---|
| `display_name` | Stored and returned unchanged. New request validation only: ≤ 256 characters, no `Cc` characters ([contract](contracts/schedule-request.md)). |

## ConversationLocation (`src/lib/schemas/conversation.py`, existing)

Unchanged fields (`deployment_id`, `bucket`, `schedule_id`, `run_id`, `display_name`). `display_name` keeps the raw schedule
name; the title is derived from it on demand, so the model carries no second copy that could drift.

## Conversation title (derived, not stored)

`conversation_title(location: ConversationLocation) -> str` — pure, deterministic; see
[conversation-naming.md](contracts/conversation-naming.md). Inputs: `display_name`, the deployment part and `run_id` (for the
byte budget).

## DialConversation (existing)

| Field | Before | After |
|---|---|---|
| `id` | `conversations/…/{escaped deployment}__{escaped display_name}__{run_id}` | `conversations/…/{deployment part}__{title}__{run_id}` |
| `name` | raw `display_name` | `title` |
| `folderId` | unchanged | unchanged |

## ScheduleRun (`schedule_runs`, existing)

`conversation_id` keeps its meaning (the document `id`); new runs store ids built from the title. Existing rows are not
changed.

## Constants (`src/lib/constants.py`)

| Name | Value | Meaning |
|---|---|---|
| `CONVERSATION_FILE_NAME_MAX_BYTES` | `218` | Upper bound of the conversation file name in UTF-8 bytes (255 minus the 37-byte temporary suffix of DIAL Core's file-system storage) |
| `CONVERSATION_TITLE_FALLBACK` | `"Scheduled task"` | Title used when the display name has no usable character |
| `DISPLAY_NAME_MAX_LENGTH` | `256` | Maximum `display_name` length, as in DIAL Chat |
