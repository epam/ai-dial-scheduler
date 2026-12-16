# Quickstart: Conversation Names DIAL Chat Can Open and Share

## 1. Local checks

```bash
uv sync --all-extras
uv run pytest tests/unit/worker/test_conversation.py tests/unit/lib/schemas/test_schedule_schemas.py
make lint
make test
```

## 2. What to look at in the tests

- `TestConversationTitle` — the title rule: each forbidden character becomes a space, trim, byte budget, trailing dots,
  fallback, characters DIAL Chat allows are kept.
- `TestConversationFileName` — file name parts, deployment part rule, 218-byte bound, no `%` sequences, never `.`/`..`.
- `TestScheduleRequest` — `display_name` with control characters or > 256 characters is rejected; other special characters
  are accepted unchanged.

## 3. Manual check against a local stack

1. Start the stack (`docker compose up`, see [README](../../README.md)) and sign in (`scripts/dial_sign_in.py`).
2. Create a `chat_completion` schedule with `create_conversation: true` and `display_name`
   `": ; , = / \\ { } % & \" test"`, then run it now (`POST /v1/schedules/{id}/run`).
3. `GET /v1/schedules/{id}/runs/{run_id}`: `conversation_id` ends with `__test__{run_id}`; the schedule's `display_name` is unchanged.
4. Worker logs contain one `conversation_title_sanitized` entry for the run with `truncated=false`, `fallback=false`.
5. `POST /v1/schedules` with `display_name` `"a\tb"` → 422 naming `display_name`.

## 4. Verification on the development environment

Follow [spec.md › Verification](spec.md#verification-post-deployment-development-environment): each conversation is listed in
DIAL Chat with the sanitized title, opens, can be shared, and is linked from the schedule's run history.
