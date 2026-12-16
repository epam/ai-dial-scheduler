# Research: Conversation Names DIAL Chat Can Open and Share

All decisions below were taken with the user (character set = DIAL Chat's full set) or verified against the code of
`ai-dial-core` and `ai-dial-chat` (development branches, 2026-12). No open `NEEDS CLARIFICATION` items remain.

## R1. Why the current names fail

**Finding** (traced end to end; a script replaying the scheduler → DIAL Core → DIAL Chat round trip reproduced every row):

| Display name contains | Result today | Cause |
|---|---|---|
| `{`, `}`, `"`, tab, any char ≤ `0x1F` | Conversation never saved; run still successful | DIAL Core `ResourceDescriptorFactory.isValidFilename` refuses `/ { } "` and `c <= 0x1F` → PUT 400 → `ConversationCreationError` swallowed in `_maybe_create_conversation` |
| more than ~170 bytes after deployment + run id | Conversation never saved on file-system storage | jclouds `filesystem` provider writes `<name>-<uuid>` (37 bytes) first; Linux caps a segment at 255 bytes |
| `/` | Listed; opening fails with 400 | Stored `…a%2Fb…`; DIAL Chat's backend `encodeDialResourcePath` decodes before re-encoding → asks Core for `a/b` |
| `\`, `%` | Listed; opening fails with 404 | Same double decoding → asks Core for `a\b` / `50%` instead of `a%5Cb` / `50%25` |
| `/`, `\`, `%` | Run history cannot link run ↔ conversation | DIAL Chat compares `schedule_runs.conversation_id` (raw, `a%2Fb`) and the listed id (URL form, `a%252Fb`) after one `decodeURIComponent` each → `a/b` ≠ `a%2Fb` |
| `/`, `\`, `%` | Title shows `%2F`, `%5C`, `%25` | DIAL Chat takes the title from the stored file name |
| `: ; , = &`, spaces, bidi marks, `__` | Works | — |

**Conclusion**: the only robust fix on the scheduler side is to never put into the file name a character DIAL Core refuses,
or a `%` sequence DIAL Chat would decode, and to bound the length. Escaping (034's approach) cannot work while DIAL Chat
decodes paths a second time.

## R2. Character set

**Decision**: DIAL Chat's set for conversation names — `: ; , = / \ { } % & "`, tab, `U+0000`, `U+200E`, `U+200F`,
`U+202A`–`U+202E`, `U+2066`–`U+2069` (`DIAL_ENTITY_NAME_FORBIDDEN_CHARS_RE` in `ai-dial-chat`) — extended to every control
character (`U+0000`–`U+001F`, `U+007F`–`U+009F`).

**Rationale**:
- Chosen by the user ("as in DIAL Chat, the full set").
- It covers everything DIAL Core refuses except control characters other than tab/NUL; the extension closes that gap. DIAL Chat
  itself never meets other control characters in titles because it splits the first message into lines first and its
  create-schedule endpoint rejects them; the scheduler must cope with schedules created through its own API before FR-009.
- DIAL Chat's title-listing endpoint (`parseConversationResourceId`) rejects any `\p{Cc}`, so C1 characters must go too.
- A scheduler title then obeys the same rule as a DIAL Chat title, so DIAL Chat's rename dialog and every other name check
  treat it like one of its own.

**Alternatives considered**:
- Minimal set (only what breaks: `/ \ { } " %` and control characters): keeps `: ; , = &`, which work today. Rejected by the
  user in favour of parity with DIAL Chat.
- Percent-escaping (status quo, 034): unaddressable in DIAL Chat (R1).

## R3. Replacement character

**Decision**: a space, as DIAL Chat's `prepareEntityName` does. Spaces are not collapsed.

**Rationale**: parity with DIAL Chat titles; a space never needs encoding in storage and reads naturally (`Report / Q4` →
`Report   Q4`). Collapsing runs of spaces would be a second, scheduler-only rule.

**Alternatives considered**: `_` (would make titles differ from DIAL Chat's for the same input); deletion (`a/b` → `ab`
merges words).

## R4. Length budget and order of operations

**Decision**: replace forbidden characters → trim → cut to `218 − bytes(deployment part) − bytes(run id) − 4` UTF-8 bytes on a
code-point boundary → strip trailing dots and whitespace → fallback `Scheduled task` if empty (cut to the same budget).

**Rationale**:
- 218 = 255 − 37, DIAL Chat's `DIAL_STORED_FILE_NAME_MAX_BYTES`, with the same reasoning (R1).
- DIAL Chat computes the title budget the same way (`getConversationTitleMaxBytes`), but reserves a fixed 36-byte UUID; the
  scheduler uses the actual run id length (always a UUID in production, shorter ids in tests).
- Trailing-dot stripping after the cut mirrors DIAL Chat (a cut can expose a dot) and makes `.`/`..` impossible as a title.
- Cutting on a code-point boundary: Python `str` iteration is by code point, so no partial UTF-8 sequence can be produced.
  (A grapheme cluster such as an emoji with a modifier may be split; DIAL Chat does the same.)

## R5. Deployment part

**Decision**: keep the deployment part, replacing only `/ \ % { } "`, control characters and the bidi marks of R2 with `_`.
Run id unchanged.

**Rationale**:
- Deployment ids are not user text and legitimately contain characters R2 forbids in titles: `:` in Bedrock ids
  (`anthropic.claude-v1:0`), `__` and spaces in application names. DIAL Chat keeps them in its own file names; its
  path-segment check (`PATH_SEGMENT_FORBIDDEN_CHAR_RE`) forbids only `/ \ %`, NUL, control and bidi characters.
- `%` must go for the same double-decoding reason as in titles (R1); `{ } "` because DIAL Core refuses them.
- `_` rather than a space: a deployment id with a space where an unsafe character was is more misleading than an underscore,
  and real ids never contain these characters, so the choice only matters defensively.
- The id has already been percent-decoded once (`unquote` in `resolve_conversation_location`, 034), so `%` here can only be a
  literal percent sign.

## R6. Title vs. stored `name`

**Decision**: the conversation document's `name` is the same sanitized title.

**Rationale**: DIAL Chat shows the file-name title and uses `name` only when `llmNamingDone` is set
(`resolveListDisplayTitle`). Keeping them equal removes any chance of a title that differs between the list and the open
conversation, and a later rename in DIAL Chat starts from a valid name. The schedule's own `display_name` is untouched.

## R7. Creation-time validation

**Decision**: `ScheduleRequest.display_name` is limited to 256 characters and rejects any `Cc` character, in addition to the
existing non-empty check. The length is counted in the validator the way validator.js `isLength` (behind DIAL Chat's
`@MaxLength`) counts it: code points minus each U+FE0E/U+FE0F that follows another character. Pydantic's `max_length`
counts every code point and would refuse `⚠️` × 200, which DIAL Chat accepts, so the schema only declares
`maxLength: 256` for OpenAPI.

**Rationale**:
- Mirrors DIAL Chat's `CreateScheduledTaskBodyDto` (`@MaxLength(256)`, `@Matches(/^[^\p{Cc}]*$/u)`), so a schedule created
  from DIAL Chat can never hit a stricter scheduler rule, and API/MCP clients get the same contract.
- R2's other characters are not rejected: DIAL Chat accepts them, users type them on purpose, and FR-001 handles them.
- Applies to create and update (`ScheduleRequest` is the body of both; the MCP server proxies the REST API). Existing rows are
  not validated, so stored schedules keep working.

**Alternatives considered**: rejecting the whole R2 set (would break DIAL Chat's create flow with an upstream 422 for names
DIAL Chat considers valid); no validation (silently accepts names whose control characters the user cannot see).

## R8. Where the title is computed and logged

**Decision**: a pure function `conversation_title(location)` in `src/worker/conversation.py`, used by both the file-name
builder and `build_conversation`; `resolve_conversation_location` logs `conversation_title_sanitized` once per run when the
title differs from the display name.

**Rationale**:
- One source for the title keeps the 043 invariant (header id == document id == PUT target == `conversation_id`) without a
  new field on `ConversationLocation` or `RunContext`.
- The location is resolved exactly once per run, so the log entry is emitted once. Logging only flags (`truncated`,
  `fallback`) keeps user text out of logs, consistent with the existing conversation log events.

## R9. Interaction with 043 (`X-CONVERSATION-ID`)

- 043/R2 kept `%` literal in the header because name parts escaped it. After this change no `%` reaches the file name at all,
  so the header stays unambiguous and, for ASCII titles, equals `conversation_id` byte for byte.
- The 4096-byte header guard stays: bucket, schedule id and deployment folders are still unbounded in principle, but the
  file name, previously the only user-controlled part, is now bounded to 218 bytes.

## R10. Compatibility

- No schema or migration: the title is derived, not stored.
- Conversations saved before deployment are not moved (034 FR-012 still holds).
- API contract: `display_name` gains `maxLength: 256` in OpenAPI and a validation error for control characters — a tightening
  for API/MCP clients only, already enforced for DIAL Chat users.
