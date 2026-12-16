# Review Report: 044 Conversation Names DIAL Chat Can Open and Share

- **spec-dir**: `specs/044-conversation-name-sanitization`
- **Date**: 2026-12-16
- **Mode**: Verification (run 2; run 1 was the fresh review of the same date)
- **Artifacts consulted**: `spec.md`, `plan.md`, `tasks.md`, `research.md`, `data-model.md`,
  `contracts/conversation-naming.md`, `contracts/schedule-request.md`, `contracts/log-events.md`
- **Code under review**: uncommitted working tree on `044-conversation-name-sanitization` against `development`:
  `src/lib/constants.py`, `src/lib/schemas/schedule.py`, `src/lib/utils/conversation_header.py`,
  `src/worker/conversation.py`, `src/worker/jobs.py`, `src/api/v1/endpoints/schedules.py`, `CONFIGURATION.md`,
  `documentation/api_contract.md`, `documentation/properties.md`, and the four changed unit test modules
- **Reference**: DIAL Chat `prepareEntityName` / `getConversationTitleMaxBytes`
  (`apps/chat-api/src/conversations/utils/conversation.utils.ts`), `DIAL_ENTITY_NAME_FORBIDDEN_CHARS_RE`
  (`apps/chat-api/src/common/validators/dial-entity-name.validator.ts`), `CreateScheduledTaskBodyDto`, validator.js
  13.15.35 `isLength` (via class-validator 0.15.1 `@MaxLength`)

## Summary

**Approved.** All four improvements (I1-I4) and minor suggestions M1-M4 and M6 are resolved; M5 stays open by
agreement because it is outside the spec's scope. The fixes introduce no regression. One residual edge case of the M2
fix is noted under M2 for information only.

Status counts: 9 resolved, 1 open (M5, accepted out of scope), 0 new.

## Critical Issues

None.

## Improvements

### I1 — Raw Unicode bidi control characters in source and test files

- **Status**: Resolved
- **Where**: `src/worker/conversation.py` (`_DIRECTION_MARKS`); `tests/unit/worker/test_conversation.py`
  (`FORBIDDEN_TITLE_CHARS`, `FORBIDDEN_SEGMENT_CHARS`, title and deployment-part cases);
  `tests/unit/lib/schemas/test_schedule_schemas.py`
- **Problem (run 1)**: String literals held the invisible characters U+200E, U+200F, U+202A, U+202E, U+2066 and
  U+2069, the "Trojan Source" pattern (CVE-2021-42574), which made the forbidden set of FR-001 impossible to check
  by eye.
- **Resolution**: Every occurrence is now a `\uXXXX` escape (`_DIRECTION_MARKS = r"‎‏‪-‮⁦-⁩"`,
  `"rtl‮name"`, `"tab\tbidi‮"`, ...). A scan of `src/`, `tests/`, `documentation/`, `CONFIGURATION.md`
  and the spec dir finds no U+200E/U+200F/U+202A-U+202E/U+2066-U+2069 or U+FEFF character left. The only remaining
  non-ASCII selector is the visible emoji example in `research.md`, which is not a bidi control.

### I2 — The 256-character limit is counted differently from DIAL Chat's `@MaxLength(256)`

- **Status**: Resolved
- **Where**: `src/lib/schemas/schedule.py` (`_PRESENTATION_SELECTORS`, `_display_length`, `ScheduleRequest.display_name`,
  `validate_display_name`)
- **Problem (run 1)**: Pydantic's `max_length` counted every code point, while validator.js `isLength` (behind DIAL
  Chat's `@MaxLength`) does not count a U+FE0E/U+FE0F that follows another character, so for example
  `"⚠️" * 200` passed DIAL Chat and failed the scheduler (FR-009, research R7).
- **Resolution**: The limit is now checked in `validate_display_name` via
  `_display_length(v) = len(v) - len(re.findall("[^︎️][︎️]", v))`. This is the same regex
  validator.js 13.15.35 uses, and Python code points equal JS `length - surrogatePairs` for well-formed strings.
  Spot-checked in the container against the JS semantics: `"️"` → 1, `"a️️"` → 2,
  `"\U0001f600️"` → 1, `"⚠️" * 3` → 3, each equal to what `isLength` computes. `Field` declares
  `maxLength: 256` only through `json_schema_extra`, and the generated schema is
  `{"maxLength": 256, "title": "Display Name", "type": "string"}`, so OpenAPI still carries the limit. New tests:
  `"⚠️" * 256` and `"a" * 256 + "︎"` accepted, `"a" + "️" * 257` refused, alongside the
  256/257 and Cyrillic/emoji cases, plus 422 tests on create and update. `spec.md` Assumptions, `research.md` and
  `contracts/schedule-request.md` now describe the counting rule.

### I3 — `CONFIGURATION.md` still documents `display_name` and the header as they were before this change (FR-012)

- **Status**: Resolved
- **Where**: `CONFIGURATION.md` (`display_name` row, `create_conversation` row, conversation id header notes)
- **Problem (run 1)**: The `display_name` row omitted the 256-character and control-character rules, and the
  header notes said the id contains the `display_name` and can exceed 4096 bytes because of a long `display_name`.
- **Resolution**: The `display_name` row now states the 256-character limit, the control-character rule, that the
  name is stored unchanged, and that the conversation title is derived from it. The `create_conversation` row says
  forbidden characters become spaces and links to `properties.md`. The header notes now say the value contains "the
  conversation title (derived from `display_name`)" and blame long deployment or schedule folders for an oversized
  id, with the file name capped at 218 bytes.

### I4 — `documentation/properties.md`: every line ending rewritten

- **Status**: Resolved
- **Where**: `documentation/properties.md`
- **Problem (run 1)**: The working copy had been converted from CRLF to LF, so the diff rewrote all 118 lines.
- **Resolution**: `git ls-files --eol` shows `i/crlf w/crlf`, and `git diff --numstat` now reports 15 added and 3
  deleted lines, the real change. `CONFIGURATION.md` and `src/api/v1/endpoints/schedules.py` are `i/lf w/crlf`,
  which is the normal checkout state under the repository's `core.autocrlf=true`; their numstat is 5/4 and 3/2.
  `src/lib/schemas/schedule.py` is `i/lf w/lf`, which `autocrlf` commits unchanged, so no file's line endings change
  in the commit.

## Minor Suggestions

### M1 — The `encode_header_value` docstring describes escaping that no longer exists

- **Status**: Resolved
- **Where**: `src/lib/utils/conversation_header.py`
- **Resolution**: The docstring now says a conversation name never contains `%` because the title rule replaces it,
  instead of claiming the name parts escape `%`, `/` and `\`.

### M2 — `fallback=True` is logged when the budget, not the name, empties the title

- **Status**: Resolved
- **Where**: `src/worker/conversation.py` (`_title_report`)
- **Resolution**: `_title_report` returns `_Title(title, truncated, fallback=False)` when `budget == 0`, so a usable
  name that no longer fits is logged as `truncated=True, fallback=False`. The new test
  `test_no_budget_left_is_logged_as_cut_not_replaced` pins this.
- **Note (no action needed)**: with a budget of 0 *and* a name that cleans to nothing (e.g. a stored `{}`), the event
  is logged with `truncated=False, fallback=False` although the title differs. That is consistent with the
  `log-events.md` field definitions (nothing was cut and no fallback was used) and needs two conditions the spec
  already calls unexpected, so it is not raised as an issue.

### M3 — U+FEFF trimming differs from DIAL Chat

- **Status**: Resolved
- **Where**: `src/worker/conversation.py` (`_LEADING_WHITESPACE`, `_TRAILING_WHITESPACE`, `_trim_end`, `_clean_title`)
- **Resolution**: Trimming now uses `[\s﻿]+` at both ends, which matches JavaScript `trim`/`trimEnd` for every
  character that can still be present after replacement. The only `\s` characters outside JS whitespace
  (U+001C-U+001F, U+0085) are control characters that were already replaced by spaces. The test
  `test_edge_byte_order_marks_are_trimmed_like_javascript_trim` covers a leading BOM, a trailing BOM, an inner BOM
  that is kept, and `"Report.﻿"` → `"Report"` (trim, then strip dots, as in `prepareEntityName`).

### M4 — The `display_name` description repeats the limit as a literal

- **Status**: Resolved
- **Where**: `src/lib/schemas/schedule.py` (`ScheduleRequest.display_name`)
- **Resolution**: The description is an f-string built from `DISPLAY_NAME_MAX_LENGTH`. (Cosmetic only: the
  `"...). Stored and " "returned unchanged."` literal split is odd but harmless.)

### M5 — Deployment folder segments are not sanitized (outside the spec's scope)

- **Status**: Open (accepted; out of scope)
- **Where**: `src/worker/conversation.py` (`conversation_resource_path`)
- **Detail**: Unchanged. FR-006 covers only the final deployment part; folder segments after `unquote` still go into
  the path as they are. Real buckets and folder names cannot contain the affected characters. The author chose to
  leave it, which the spec permits. Recorded only to mark the boundary.

### M6 — The report file name in `tasks.md` differs from the agent definition

- **Status**: Resolved
- **Where**: `specs/044-conversation-name-sanitization/tasks.md` (T018)
- **Resolution**: T018 now names `specs/044-conversation-name-sanitization/review_report.md`.

## Intent Alignment

- **FR-001 (character set)**: matches. The regex is DIAL Chat's `DIAL_ENTITY_NAME_FORBIDDEN_CHARS_RE` extended to C0,
  DEL and C1. It is now written with escapes (I1), and tests cover every character the spec lists.
- **FR-002 (order of steps)**: replace, trim, cut on a code-point boundary, strip trailing dots, strip trailing
  whitespace. This matches the spec and `prepareEntityName`, and trimming now includes U+FEFF like JS (M3).
  - Deliberate difference from DIAL Chat, unchanged: `prepareEntityName` keeps only the first non-empty line, while
    the scheduler replaces newlines with spaces, as FR-001 requires. It only affects schedules stored before FR-009.
- **FR-003 / FR-004 (budget and fallback)**: match. The budget uses the actual run id length (research R4), and the
  fallback is cut to the same budget. A budget of 0 is now reported as a cut (M2).
- **FR-005 / FR-008 (one title, one id)**: match. `conversation_title` feeds both `_conversation_leaf` and
  `DialConversation.name`; the header, document id, PUT target and `conversation_id` come from `conversation_id_for`.
- **FR-006 / FR-007**: match for the deployment part and run id; no `%` escape is introduced. See M5 for folder
  segments, which are outside the spec's scope.
- **FR-009**: matches. Create and update enforce non-empty, at most 256 characters counted like validator.js
  `isLength`, and no control characters. OpenAPI declares `maxLength: 256`. Schema-level and endpoint-level tests
  cover each rule.
- **FR-010**: matches. The location keeps the raw `display_name`, and a test guards it.
- **FR-011**: matches. One info event with `run_id`, `schedule_id`, `truncated` and `fallback`, and no user text.
- **FR-012**: matches. `api_contract.md`, `properties.md`, `CONFIGURATION.md` and the `create_schedule` endpoint
  docstring describe the rule (I3).

## Checklist Pass

- **Correctness & Logic**: passed. The title, budget and length-count logic is correct, including multi-byte cuts,
  trailing dots exposed by a cut, the fallback, a budget of 0, BOM trimming and presentation selectors.
- **Type Safety**: passed. Full annotations; `_Title` is a typed `NamedTuple`; Pydantic v2 `Field`,
  `json_schema_extra` and `field_validator` are used correctly.
- **Code Style & Conventions**: passed. No invisible characters in source; Google-style docstrings; imports in
  order; logger rather than `print`; lines at most 120 characters.
- **Architecture & Design**: passed. Pure functions with at most 2 parameters; constants live in `src/lib/constants.py`.
- **Database & ORM**: not applicable. There is no model or migration change.
- **Project Structure**: passed.
- **Testing**: passed. New cases for selector counting, BOM trimming and the zero-budget log flags. The author reports
  lint, mypy and the full suite passing (1839 passed, 227 skipped); this run did not re-execute the suite.
- **Security**: passed. User text stays out of logs; validation is at the API boundary; the Trojan Source hygiene
  issue (I1) is gone.
