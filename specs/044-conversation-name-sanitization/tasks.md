---

description: "Task list for Conversation Names DIAL Chat Can Open and Share"
---

# Tasks: Conversation Names DIAL Chat Can Open and Share

**Input**: Design documents from `/specs/044-conversation-name-sanitization/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/conversation-naming.md,
contracts/schedule-request.md, contracts/log-events.md, quickstart.md

**Branch**: `044-conversation-name-sanitization`

**Tests**: REQUIRED — the constitution mandates TDD (Principle III). Every test task must be written first and observed failing
before its implementation task.

**Organization**: Tasks are grouped by user story (spec.md). US1 and US2 share one title rule and are implemented together.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: User story label (US1–US4) — only in user story phases

## Path Conventions

Single project: `src/`, `tests/` at repository root. Unit tests mirror `src/` under `tests/unit/`.

---

## Phase 1: Setup

- [X] T001 Confirm the branch is `044-conversation-name-sanitization` (from `development`); run `make lint` and `make test`
  and record that both pass before any change (baseline; no file changes)

---

## Phase 2: Foundational

- [X] T002 Add to `src/lib/constants.py`, next to `CONVERSATION_NAME_SEPARATOR`: `CONVERSATION_FILE_NAME_MAX_BYTES = 218`
  (comment: 255-byte Linux segment limit minus the 37-byte temporary suffix of DIAL Core's file-system storage; DIAL Chat
  uses the same budget), `CONVERSATION_TITLE_FALLBACK = "Scheduled task"`; next to `DEFAULT_PAGE_LIMIT`:
  `DISPLAY_NAME_MAX_LENGTH = 256` (comment: same limit DIAL Chat applies)

---

## Phase 3: User Stories 1 + 2 — Conversation always saved, opens and can be shared (Priority: P1) 🎯 MVP

**Goal**: The conversation file name and stored name are built from the title rule of
[conversation-naming.md](contracts/conversation-naming.md); no character DIAL Core refuses or DIAL Chat decodes reaches the
file name; the file name fits 218 bytes.

**Independent Test**: `build_conversation` / `conversation_id_for` for display names from the contract's example table give
exactly the documented titles, and every produced file name satisfies the contract's invariants.

### Tests (write first, must fail)

- [X] T003 [US1] [US2] In `tests/unit/worker/test_conversation.py` remove `TestEncodeNamePart`, the `encode_name_part` import and
  the 034 round-trip assertions (`unquote(leaf(...)) == ...`, "title is never escaped", `test_long_name_is_not_truncated`,
  `test_display_name_reaches_the_path_leaf_escaped_and_the_title_raw`); add `TestConversationTitle` for
  `conversation_title(location)`: (a) every example row of the contract table (deployment `gpt-4o`, 36-character UUID run
  id); (b) each single forbidden character `: ; , = / \ { } % & "`, `\t`, `\n`, `\x00`, `\x1f`, `\x7f`, `\x85`, `\u200e`,
  `\u200f`, `\u202a`, `\u202e`, `\u2066`, `\u2069` inside `a?b` gives `a b`; (c) allowed characters kept: `Hi! (draft) - v2.0
  _x_ ?`, `Привет`, `📈`, `a__b`; (d) surrounding whitespace trimmed, inner runs kept (`"  a  /  b  "` → `"a     b"`);
  (e) trailing dots then trailing whitespace stripped (`"Report..."` → `"Report"`, `"Report . ."` → `"Report ."`);
  (f) fallback for `""`, `"   "`, `"{}"`, `".."`, `"..."`; (g) title UTF-8 length never exceeds
  `218 - len(deployment part) - len(run_id) - 4` and is cut on a code-point boundary for Cyrillic (2-byte), CJK (3-byte) and
  emoji (4-byte) names; (h) a deployment part that leaves no budget yields `""`
- [X] T004 [US1] [US2] Add `TestConversationFileName` to `tests/unit/worker/test_conversation.py`: (a) leaf is
  `{deployment part}__{title}__{run_id}` and `conv.name == title` (replace `test_name_is_the_schedule_display_name` and
  `test_name_and_leaf_come_from_the_location` expectations for sanitized input; plain names unchanged); (b) parametrized over
  adversarial display names and deployment ids (reuse the old `test_leaf_is_always_one_decodable_segment` cases plus
  `{`, `"`, `\t`, 256 × `ж`): leaf has no `/ \ % { } "`, control char or direction mark, `unquote(leaf) == leaf`,
  `len(leaf.encode()) <= 218`, leaf not in `{".", ".."}`, contains `__` twice around the title; (c) deployment part:
  `anthropic.claude-v1:0` and `applications/bkt/Untitled app 1101__0.0.1` kept as today, `a%5Fb` → `a_5Fb`, `x{y}` → `x_y_`;
  (d) `conversation_id_for(location) == build_conversation(...).id` for `Daily / Report`, `Щоденний звіт 📈`, `50% done`
- [X] T005 [US1] [US2] Update `TestCreateRunConversationOrchestration` in `tests/unit/worker/test_conversation.py`: the
  conversation PUT for a location with display name `Sales: weekly {draft}` writes `name == "Sales  weekly  draft"` and a
  path ending in `__Sales  weekly  draft__{RUN_ID}`

### Implementation

- [X] T006 [US1] [US2] In `src/worker/conversation.py` add the two compiled patterns, `_truncate_utf8(value, max_bytes)`,
  `_title_from(text, max_bytes)`, `_deployment_name_part(deployment_id)` and public `conversation_title(location)` per
  [plan.md › Implementation Approach](plan.md#implementation-approach) steps 2–3, with Google-style docstrings that point to
  DIAL Chat's rule and DIAL Core's refused characters. Makes T003 pass
- [X] T007 [US1] [US2] In `src/worker/conversation.py` make `_conversation_leaf` join `_deployment_name_part`,
  `conversation_title` and `run_id`; set `name = conversation_title(build_input)` in `build_conversation`; delete
  `encode_name_part`; update the docstrings of `_conversation_leaf`, `conversation_resource_path` and `build_conversation`
  (no more escaping; title rule). Makes T004–T005 pass (depends on T006)
- [X] T008 [US1] [US2] Update the comment above the header-length guard in `src/worker/jobs.py` ("display_name has no length
  limit") to say the file name is bounded but the rest of the id is not, so the guard stays

**Checkpoint**: `uv run pytest tests/unit/worker` green.

---

## Phase 4: User Story 3 — Invalid names rejected on save (Priority: P2)

**Goal**: `display_name` with a `Cc` character or longer than 256 characters is rejected on create and update.

### Tests (write first, must fail)

- [X] T009 [P] [US3] In `tests/unit/lib/schemas/test_schedule_schemas.py` (`TestScheduleRequest`): (a) `a\tb`, `a\nb`,
  `\x00x`, `x\x7f`, `x\x85` raise `ValidationError` matching `display_name must not contain control characters`; (b) 257
  characters raises a `ValidationError` on `display_name`; 256 characters (also 256 × `ж`) is accepted; (c) `: ; , = / \ { }
  % & " test` and `rtl\u202ename` are accepted and stored unchanged; (d) the existing empty-name test still passes
- [X] T010 [P] [US3] Add an endpoint test in `tests/unit/api/v1/endpoints/test_schedules.py` (or the module that already
  tests create/update): `POST /v1/schedules/` and `PUT /v1/schedules/{id}` with `display_name` `a\tb` return 422 and the
  service is not called

### Implementation

- [X] T011 [US3] In `src/lib/schemas/schedule.py` declare `display_name: str = Field(max_length=DISPLAY_NAME_MAX_LENGTH)` on
  `ScheduleRequest` and extend `validate_display_name` to raise `display_name must not contain control characters` when
  any character has `unicodedata.category(c) == "Cc"`. Makes T009–T010 pass

---

## Phase 5: User Story 4 — The schedule keeps its real name (Priority: P3)

- [X] T012 [US4] In `tests/unit/worker/test_conversation.py` assert that `resolve_conversation_location` returns a location
  whose `display_name` equals the context's raw name (`Report / Q4`) while `conversation_title` of it is `Report   Q4`.
  Passes without code change (guards FR-010)

---

## Phase 6: Observability (FR-011)

- [X] T013 Add tests to `TestResolveConversationLocation` in `tests/unit/worker/test_conversation.py`: (a) display name
  `Report / Q4` → exactly one `conversation_title_sanitized` entry with `run_id`, `schedule_id`, `truncated=False`,
  `fallback=False`, and no field contains `Report`; (b) 256 × `ж` → `truncated=True`; (c) `{}` → `fallback=True`;
  (d) `Daily report` → no such entry
- [X] T014 Implement in `src/worker/conversation.py`: `conversation_title` reports through a private helper returning the title
  plus `truncated`/`fallback` flags; `resolve_conversation_location` logs `conversation_title_sanitized` when the title differs
  from the display name. Makes T013 pass (depends on T006)

---

## Phase 7: Documentation & Polish

- [X] T015 [P] `documentation/properties.md`: in `create_conversation`, describe the title rule (character set → space, trim,
  218-byte file name, trailing dots, fallback `Scheduled task`), that the title is also the stored name, the location pattern
  with `{title}` instead of `{display_name}`, and that the schedule's `display_name` is unchanged; document the
  `display_name` validation where `display_name` is described
- [X] T016 [P] `documentation/api_contract.md`: conversation title note (lines mentioning "titled after `display_name`") and
  `display_name` constraints (≤ 256 characters, no control characters); `CONFIGURATION.md` only if it describes
  `display_name` rules
- [X] T017 Run `uv run ruff format src tests`, `make lint` and `make test`; fix every finding
- [X] T018 Spawn `code-review-agent` (no main-agent context) on the branch diff; it writes
  `specs/044-conversation-name-sanitization/review_report.md`; address findings and repeat until clean
- [X] T019 Mark tasks done in this file; final `make lint` and `make test`

---

## Dependencies & Execution Order

- T001 → T002 → Phase 3 (T003–T005 tests, then T006 → T007 → T008)
- Phase 4 (T009–T011) depends only on T002 and can run in parallel with Phase 3
- T012 after T007; T013–T014 after T006
- Phase 7 after all implementation tasks

## Parallel Opportunities

- T009 and T010 (different test modules) in parallel with T003–T005
- T015 and T016 (different docs)
