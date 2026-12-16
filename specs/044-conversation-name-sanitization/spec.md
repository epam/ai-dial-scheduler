# Feature Specification: Conversation Names DIAL Chat Can Open and Share

**Feature Branch**: `044-conversation-name-sanitization`

**Created**: 2026-12-16

**Status**: Draft

**Input**: User description: "A schedule whose name contains special characters (`: ; , = / \ { } % & "`, tab, control
characters, Unicode direction marks) produces a run conversation that either never appears in DIAL Chat or appears but cannot
be opened or shared. Sanitize the schedule name where it becomes part of the conversation, using the same character set DIAL
Chat applies to its own conversation names, and reject invalid names on creation."

## Background

When a `chat_completion` schedule with `create_conversation: true` succeeds, the scheduler saves the run as a DIAL
conversation at
`{bucket}/.scheduler/{schedule_id}/[{deployment folders}/]{deployment}__{display name}__{run id}`. The final segment of that
path is the conversation's file name in DIAL storage, and DIAL Chat derives the title it shows from it.

Today the display name is copied into that segment almost verbatim: only `%`, `/` and `\` are escaped (to `%25`, `%2F`,
`%5C`), nothing is removed and nothing is shortened ([034](../034-conversation-path-encoding/spec.md)). Investigation of a
reported bug against DIAL Core and DIAL Chat showed three failure classes:

1. **The conversation is never saved.** DIAL Core refuses a path segment that contains `{`, `}`, `"` or a character up to
   `0x1F`, and its file-system storage refuses a file name longer than 218 UTF-8 bytes. The write fails with 400, the failure
   is swallowed as non-fatal, the run is reported successful and no conversation appears in DIAL Chat.
2. **The conversation is listed but cannot be opened.** DIAL Chat decodes conversation paths once more before it re-encodes
   them, so the literal escapes the scheduler stored (`%2F`, `%5C`, `%25`) are turned back into `/`, `\`, `%` and DIAL Chat
   asks DIAL Core for a different resource (400 or 404). The same double decoding makes the run's `conversation_id` fail to
   match the id DIAL Chat lists, so the schedule's run history cannot link a run to its conversation.
3. **The title looks broken.** A schedule named `Report / Q4` is listed as `Report %2F Q4`.

DIAL Chat avoids all three for its own conversations by building the title from a fixed rule: characters it forbids in
names are replaced by spaces, the result is trimmed and cut to the storage byte budget. This feature applies the same rule to
scheduler-created conversations.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Every successful run gets its conversation, whatever the schedule is called (Priority: P1)

A user names a schedule freely — `Sales: weekly {draft}`, `"Daily" report`, a name pasted with a tab, a long name in
Cyrillic — and expects every successful run to appear in DIAL Chat.

**Why this priority**: Today such runs lose their conversation silently. This is the reported defect and data loss from
the user's point of view.

**Independent Test**: Run schedules whose display names contain each character DIAL Core refuses (`{`, `}`, `"`, tab, a
control character) and a 256-character Cyrillic name; verify each run saves a conversation and records its
`conversation_id`.

**Acceptance Scenarios**:

1. **Given** a display name containing `{`, `}` or `"`, **When** a run succeeds, **Then** a conversation is saved and the
   run's `conversation_id` is set.
2. **Given** a display name containing a tab, a newline or another control character (a schedule created before
   creation-time validation existed), **When** a run succeeds, **Then** a conversation is saved.
3. **Given** a display name of 256 characters in Cyrillic (512 UTF-8 bytes), **When** a run succeeds, **Then** a
   conversation is saved whose file name is at most 218 UTF-8 bytes.

---

### User Story 2 - The conversation opens and can be shared in DIAL Chat (Priority: P1)

A user opens a scheduler-created conversation from the DIAL Chat list or from the schedule's run history and shares it.

**Why this priority**: A conversation that is listed but fails to open, or cannot be shared, is the second half of the
reported defect.

**Independent Test**: Run schedules whose display names contain `/`, `\`, `%` and `: ; , = &`; verify the conversation's file
name contains none of the characters DIAL Chat forbids and no percent-escape the scheduler introduced, and (after deployment)
that each conversation opens and can be shared in DIAL Chat.

**Acceptance Scenarios**:

1. **Given** a display name containing any of `: ; , = / \ { } % & "`, a tab, a control character or a Unicode direction
   mark, **When** the conversation is saved, **Then** each such character is replaced by a space in the title part of the
   file name and in the conversation's stored title.
2. **Given** that conversation, **When** the run's `conversation_id` is compared with the id DIAL Chat lists for it, **Then**
   they are equal once each is percent-decoded segment by segment.
3. **Given** a display name made only of characters DIAL Chat allows (letters in any script, digits, spaces, `-`, `_`, `.`,
   `!`, `?`, `(`, `)` and so on), **When** the conversation is saved, **Then** the title equals the display name.

---

### User Story 3 - Invalid names are rejected when the schedule is saved (Priority: P2)

A user or an MCP client creates or updates a schedule through the scheduler API. A name that can never be represented — one
containing control characters, or longer than DIAL Chat accepts — is refused with a clear validation error instead of being
accepted and silently mangled later.

**Why this priority**: Prevents new bad data. DIAL Chat's own backend already applies this rule to schedules created from its
UI, so the scheduler aligns API and MCP clients with it; it does not tighten anything DIAL Chat users can do today.

**Independent Test**: Create and update schedules through the API with a display name containing a tab, a newline, `\x00`,
`\x7f`, and a 257-character name; verify each is rejected with a validation error and nothing is stored.

**Acceptance Scenarios**:

1. **Given** a create or update request whose `display_name` contains a control character, **When** it is submitted,
   **Then** it is rejected with a validation error naming `display_name`, and the schedule is not created or changed.
2. **Given** a `display_name` longer than 256 characters, **When** it is submitted, **Then** it is rejected the same way.
3. **Given** a `display_name` containing `: ; , = / \ { } % & "` or a Unicode direction mark but no control character,
   **When** it is submitted, **Then** it is accepted and stored exactly as given (the characters are handled only where the
   name becomes part of a conversation, per User Story 2).

---

### User Story 4 - The schedule keeps its real name (Priority: P3)

A user who named a schedule `Report / Q4` still sees `Report / Q4` everywhere the schedule itself is shown; only the
conversation title is adapted.

**Why this priority**: Sanitizing must not leak back into the schedule's own data.

**Independent Test**: Create `Report / Q4`, run it, and verify the schedule API returns `Report / Q4` while the conversation
title is `Report   Q4`.

**Acceptance Scenarios**:

1. **Given** a schedule whose display name contains forbidden characters, **When** it is read through the API (single, list,
   run details), **Then** the display name is returned unchanged.

---

### Edge Cases

- **Name made only of forbidden characters, whitespace or dots** (`{}`, `"   "`, `..`): the title would be empty, so the
  fallback title `Scheduled task` is used. A file name is never `.` or `..` and the `__` separators are always present.
- **Trailing dots**: removed from the title, as DIAL Chat does (`Report...` → `Report`).
- **Surrounding whitespace**: trimmed; whitespace inside the title, including the spaces that replaced forbidden characters,
  is kept as is (`a/b` → `a b`, `a / b` → `a   b`), exactly as DIAL Chat does.
- **`__` inside the name**: kept. DIAL Chat reads the title as everything between the deployment and the trailing run id, so
  it is shown intact.
- **Truncation in the middle of a multi-byte character**: never happens; the title is cut on a character boundary.
- **Deployment ids**: they are not user text and legitimately contain characters the title rule forbids (`:` in
  `anthropic.claude-v1:0`). The deployment part keeps them; only characters that cannot sit in a stored path segment or that
  DIAL Chat decodes (`/`, `\`, `%`, `{`, `}`, `"`, control characters, Unicode direction marks) are replaced, by `_`. Real
  deployment ids contain none of these, so in practice the deployment part is unchanged.
- **A deployment part so long that no bytes are left for the title**: the title is empty and the file name is still
  well-formed. This needs a deployment name of more than 170 bytes and is not expected in practice.
- **Renaming a schedule**: each run's conversation uses the name in effect when the run's conversation location is resolved;
  earlier conversations keep their names.
- **Two schedules whose names differ only by forbidden characters** (`a/b`, `a\b`): they get the same title. Their
  conversations stay distinct because the schedule id and run id are part of the path.
- **Existing conversations**: conversations saved before this change keep their paths and are not migrated. Those whose
  names contain `%2F`, `%5C` or `%25` remain unopenable in DIAL Chat until DIAL Chat handles them; that fix belongs to DIAL
  Chat and is out of scope here.
- **Existing schedules with control characters or longer names**: they keep running; their conversations are sanitized per
  this feature. Updating such a schedule through the API requires fixing the name (User Story 3).
- **`X-CONVERSATION-ID`** ([043](../043-conversation-id-header/spec.md)): the header keeps carrying the run's conversation id,
  now built from the sanitized title, so header, stored conversation and `conversation_id` still agree.

## Requirements *(mandatory)*

### Functional Requirements

**Conversation title**

- **FR-001**: The conversation title MUST be derived from the schedule's display name by replacing every character of the
  following set with a space: `:`, `;`, `,`, `=`, `/`, `\`, `{`, `}`, `%`, `&`, `"`, every control character (C0 `U+0000`–
  `U+001F`, `U+007F`, C1 `U+0080`–`U+009F`, which includes tab and newline), and the Unicode direction marks `U+200E`,
  `U+200F`, `U+202A`–`U+202E`, `U+2066`–`U+2069`. The set is DIAL Chat's own set for conversation names, extended to all
  control characters.
- **FR-002**: The title MUST then be trimmed of surrounding whitespace (as JavaScript's `trim()` defines it, U+FEFF
  included), cut to the title byte budget (FR-003) on a character boundary, stripped of trailing dots and then of trailing
  whitespace (in that order, as DIAL Chat does).
- **FR-003**: The title byte budget MUST be 218 UTF-8 bytes minus the bytes of the deployment part, of the run id and of the
  two `__` separators, and never negative, so the whole file name is at most 218 UTF-8 bytes.
- **FR-004**: When FR-001–FR-002 yield an empty title, the title MUST be `Scheduled task`, subject to the same budget.
- **FR-005**: The same title MUST be used for the title part of the file name and for the conversation document's stored
  name.

**Rest of the file name**

- **FR-006**: The deployment part MUST keep every character except `/`, `\`, `%`, `{`, `}`, `"`, control characters and the
  Unicode direction marks of FR-001, each of which MUST be replaced by `_`. The run id MUST be used as is.
- **FR-007**: The file name MUST NOT contain percent-escape sequences introduced by the scheduler: the stored name is the name
  itself, so it does not change when it is percent-decoded.
- **FR-008**: The conversation id sent as `X-CONVERSATION-ID`, the stored document id, the storage write target and the run's
  `conversation_id` MUST all be built from the file name of FR-001–FR-007 (one source, as today).

**Schedule display name**

- **FR-009**: Create and update requests MUST reject a `display_name` that contains a control character (Unicode category
  `Cc`) or is longer than 256 characters, with a validation error naming `display_name`. This matches the rule DIAL Chat's
  backend applies to schedules created from its UI.
- **FR-010**: The display name MUST be stored and returned unchanged; sanitizing applies only to the conversation (title and
  file name). An empty or whitespace-only display name stays rejected as today.

**Observability**

- **FR-011**: When the title differs from the display name, the run MUST emit one informational log entry
  `conversation_title_sanitized` with the run id, the schedule id and whether the title was truncated or replaced by the
  fallback. Neither the display name nor the title is logged.

**Documentation**

- **FR-012**: User-facing documentation of `display_name` and `create_conversation` MUST describe the validation rule, the
  title rule (character set, byte budget, fallback) and that the schedule's own name is not changed.

### Superseded requirements

This feature deliberately replaces requirements of [034](../034-conversation-path-encoding/spec.md):

- 034 **FR-005**, **FR-007**, **SC-003** (the name portion decodes to the exact schedule name) and **FR-006** (no stripping of
  characters) — replaced by FR-001–FR-004: an exact, reversible name proved unaddressable by DIAL Chat.
- 034 **FR-008** (escape path separators, `%` first) — replaced by FR-001 and FR-006: separators and `%` are replaced,
  not escaped.
- 034 **SC-004** (names differing only in punctuation never collide) — relaxed: names differing only by forbidden characters
  share a title; the location stays unique through the schedule id and run id (Edge Cases).

### Key Entities

- **Conversation title**: the text DIAL Chat shows for a run's conversation, derived from the display name by FR-001–FR-004.
  Not stored on the schedule; recomputed from the schedule's current display name for each run.
- **Conversation location** (existing, [043](../043-conversation-id-header/spec.md)): unchanged fields; its file name is now
  built from the conversation title instead of the escaped display name.
- **Schedule** (existing): `display_name` gains the validation of FR-009; no stored data changes.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: For 100% of successful opted-in runs in a test set covering every character of FR-001 and names of 1, 128 and
  256 characters in Latin, Cyrillic and emoji, a conversation is saved and the run's `conversation_id` is set.
- **SC-002**: 100% of those conversations open in DIAL Chat and can be shared from it (verified after deployment).
- **SC-003**: For 100% of those runs, the schedule's run history in DIAL Chat links the run to its conversation.
- **SC-004**: 0 schedules can be created or updated through the scheduler API or MCP with a control character in the display
  name or a display name longer than 256 characters.
- **SC-005**: Zero runs fail because of this feature: run success rates for chat completion schedules are unchanged.

## Assumptions

- DIAL Chat's rule is taken from its backend as of 2026-12 (`DIAL_ENTITY_NAME_FORBIDDEN_CHARS_RE` and `prepareEntityName` in
  `ai-dial-chat`): forbidden characters are replaced by spaces, the title is cut to the storage budget and trailing dots are
  removed. DIAL Chat's create-schedule endpoint rejects control characters and names longer than 256 characters.
- DIAL Core refuses `/`, `{`, `}`, `"` and characters up to `0x1F` in a path segment (`ResourceDescriptorFactory`), and its
  file-system storage provider needs 37 of the 255 bytes a Linux file name allows, hence the 218-byte budget DIAL Chat also
  uses.
- DIAL Chat derives the visible title from the file name and uses the stored `name` only when it is marked as
  authoritative, which the scheduler does not do; keeping both equal (FR-005) avoids any divergence.
- The 256-character limit counts the way DIAL Chat's validation (validator.js `isLength`) does: Unicode code points,
  minus each presentation selector (U+FE0E, U+FE0F) that follows another character, so a name DIAL Chat accepts is
  never refused by the scheduler.

### Out of Scope

- Migrating or renaming conversations saved before this change.
- Changes in DIAL Chat (decoding of existing escaped names, sharing of attachments whose URLs contain raw spaces).
- Surfacing conversation-creation failures on the run record.
- Transliteration or any other change to characters DIAL Chat allows.

## Verification (post-deployment, development environment)

1. Create schedules named `: ; , = / \ { } % & " test`, `Report / Q4`, `50% done`, `{draft}` and a 256-character Cyrillic
   name, and keep any schedule created before deployment whose name contains a tab (it can no longer be created). Run each
   once.
2. Each run has a `conversation_id`; each conversation is listed in DIAL Chat with the sanitized title.
3. Each conversation opens, and sharing it produces a link.
4. The schedule's run history in DIAL Chat links each run to its conversation.
5. Creating a schedule named `a<TAB>b` or with 257 characters through the API returns a validation error.
