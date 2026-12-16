# Implementation Plan: Conversation Names DIAL Chat Can Open and Share

**Branch**: `044-conversation-name-sanitization` | **Date**: 2026-12-16 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/044-conversation-name-sanitization/spec.md`

## Summary

Build the run conversation's title from the schedule's display name with DIAL Chat's own rule — characters DIAL Chat forbids
in names (plus every control character) become spaces, the result is trimmed, cut to the 218-byte file-name budget and
stripped of trailing dots, with `Scheduled task` as fallback — and use that title both in the file name and as the stored
`name`. The deployment part keeps its characters except the few a stored path segment cannot carry, which become `_`. The
`%`-escaping of 034 is removed, so nothing DIAL Chat would decode a second time ever reaches the file name. Create/update
requests reject display names with control characters or longer than 256 characters, as DIAL Chat's backend does. No schema
change, no migration; the schedule's own name is untouched.

## Technical Context

**Language/Version**: Python 3.14

**Primary Dependencies**: Pydantic v2, structlog; stdlib `re`. No new dependency.

**Storage**: PostgreSQL — unchanged; no migration.

**Testing**: pytest, pytest-asyncio, pytest-mock (unit). No integration test needed: no repository, schema or query change.

**Target Platform**: Linux containers (API service and worker, same image)

**Project Type**: web-service with background worker

**Performance Goals**: Title derivation is O(len(display_name)) on ≤ 256 characters, once per run. No extra I/O.

**Constraints**: A run must never fail because of this feature. Header id, document id, PUT target and `conversation_id` must
stay one value (043). User text is not logged.

**Scale/Scope**: 3 source files, 3 test modules, 3 documentation files.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle / constraint | Status | Notes |
|---|---|---|
| I. Reliability First | ✅ | Removes a silent data-loss path (Core 400 on save) and a length overflow; pure function, no I/O, cannot raise on any `str`. |
| II. Observability | ✅ | New `conversation_title_sanitized` info event with `run_id`, `schedule_id`, reason flags ([contracts/log-events.md](contracts/log-events.md)); existing events unchanged. |
| III. Test-First | ✅ | Tasks start with failing tests for the title rule, the file name, the stored name and request validation. |
| IV. Contract-Driven API | ✅ | `display_name` constraints appear in the auto-generated OpenAPI (`maxLength`) and in [contracts/schedule-request.md](contracts/schedule-request.md); naming contract in [contracts/conversation-naming.md](contracts/conversation-naming.md). Tightening only for API/MCP clients, matching what DIAL Chat already enforces; no new or removed field, so no major version bump. |
| V. Simplicity & YAGNI | ✅ | One pure function for the title, one for the deployment part; no new model fields (title is derived); functions ≤ 3 params. |
| Layer rules (`lib` ↛ `api`/`worker`) | ✅ | Path/title logic stays in `src/worker/conversation.py`; constants in `src/lib/constants.py`; validation in `src/lib/schemas/schedule.py`. |
| Security (no secrets/user text in logs) | ✅ | Log carries flags only. |
| Workflow: branch `NNN-short-description` | ✅ | `044-conversation-name-sanitization`. |

**Post-design re-check (after Phase 1)**: unchanged — all ✅.

## Project Structure

### Documentation (this feature)

```text
specs/044-conversation-name-sanitization/
├── plan.md               # This file
├── spec.md
├── research.md           # Phase 0
├── data-model.md         # Phase 1
├── quickstart.md         # Phase 1
├── contracts/
│   ├── conversation-naming.md
│   ├── schedule-request.md
│   └── log-events.md
├── checklists/requirements.md
└── tasks.md              # Phase 2
```

### Source Code (repository root)

```text
src/
├── lib/
│   ├── constants.py                 # + CONVERSATION_FILE_NAME_MAX_BYTES, CONVERSATION_TITLE_FALLBACK,
│   │                                #   DISPLAY_NAME_MAX_LENGTH
│   └── schemas/schedule.py          # ScheduleRequest.display_name: max_length + no control characters
└── worker/
    ├── conversation.py              # - encode_name_part; + conversation_title, _deployment_name_part;
    │                                #   _conversation_leaf and build_conversation use them;
    │                                #   resolve_conversation_location logs conversation_title_sanitized
    └── jobs.py                      # comment on the header-length guard only

tests/unit/
├── worker/test_conversation.py      # title rule, file name, stored name, budget, fallback, log event;
│                                    #   034 escape/round-trip tests replaced
└── lib/schemas/test_schedule_schemas.py  # display_name validation

documentation/properties.md, documentation/api_contract.md, CONFIGURATION.md (if it documents display_name)
```

**Structure Decision**: Existing layout. The title belongs to conversation path building, so it lives next to
`_conversation_leaf` in `src/worker/conversation.py`. `CHANGELOG.md` is frozen (releases are documented on GitHub), so it is
not updated.

## Implementation Approach

1. **Constants** — `CONVERSATION_FILE_NAME_MAX_BYTES = 218`, `CONVERSATION_TITLE_FALLBACK = "Scheduled task"`,
   `DISPLAY_NAME_MAX_LENGTH = 256`.
2. **Title (TDD)** — module-level compiled patterns:
   - `_TITLE_FORBIDDEN = re.compile(r'[:;,=/\\{}%&"\x00-\x1f\x7f-\x9f\u200e\u200f\u202a-\u202e\u2066-\u2069]')`
   - `_SEGMENT_FORBIDDEN = re.compile(r'[/\\%{}"\x00-\x1f\x7f-\x9f\u200e\u200f\u202a-\u202e\u2066-\u2069]')`

   `_truncate_utf8(value, max_bytes)` cuts on a code-point boundary. `_title_from(text, max_bytes)` = replace → `strip()` →
   truncate → `rstrip(".")` → `rstrip()` (trailing dots, then trailing whitespace, in that order, as DIAL Chat does). `conversation_title(location)` computes the budget from
   the deployment part and `run_id`, returns `_title_from(display_name)` or, if empty, `_title_from(fallback)`.
3. **Deployment part** — `_deployment_name_part(deployment_id)` = last `/` part with `_SEGMENT_FORBIDDEN` → `_`.
4. **File name** — `_conversation_leaf` joins `_deployment_name_part`, `conversation_title`, `run_id`; `encode_name_part`
   and its 034 docstrings are removed. `build_conversation` sets `name = conversation_title(build_input)`.
5. **Log** — `resolve_conversation_location` builds the location, computes the title and, if it differs from the display
   name, logs `conversation_title_sanitized` with `truncated` and `fallback` flags. A small `_title_report(location)` helper
   returns the title and the two flags so the rule is not duplicated.
6. **Validation** — `ScheduleRequest.display_name: str = Field(max_length=DISPLAY_NAME_MAX_LENGTH)`; the existing
   `validate_display_name` also raises `display_name must not contain control characters` when any character has
   `unicodedata.category(c) == "Cc"`.
7. **Docs** — `documentation/properties.md` (`create_conversation`: title rule, location pattern), `documentation/api_contract.md`
   (conversation title note, `display_name` constraints), `CONFIGURATION.md` if it describes `display_name`.
8. **Quality gates** — `make lint`, `make test`; code-review-agent loop per the constitution SDLC; report in this folder.
9. **Dev verification** — [quickstart.md](quickstart.md).

## Risks & Mitigations

| Risk | Mitigation |
|---|---|
| Titles of new runs differ from older runs of the same schedule (`Report / Q4` vs `Report %2F Q4`) | Intended; older runs were not openable anyway. Documented. |
| DIAL Chat changes its forbidden set | The set is one pattern in one module with a pointer to DIAL Chat's source; the rule is pinned by tests. |
| API/MCP clients that send control characters or > 256 characters now get 422 | Same rule as DIAL Chat's UI; message names the field; existing schedules keep running. |
| Existing conversations with `%2F`/`%5C`/`%25` remain unopenable | Out of scope here; handled on the DIAL Chat side. |

## Complexity Tracking

No constitution violations.
