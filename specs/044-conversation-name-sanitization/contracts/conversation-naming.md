# Contract: Scheduler Conversation File Name and Title

Applies to conversations saved for `chat_completion` runs with `create_conversation: true`.

## Location

```text
conversations/{bucket}/.scheduler/{schedule_id}/[{deployment folders}/]{deployment part}__{title}__{run_id}
```

Unchanged from [043](../../043-conversation-id-header/spec.md) except how `{deployment part}` and `{title}` are produced. The
same value is the stored document `id`, the storage write target, `X-CONVERSATION-ID` (encoded per 043) and
`schedule_runs.conversation_id`.

## Title

Input: the schedule's `display_name`. Output: `{title}`, also stored as the document's `name`.

1. Replace each of these characters with a space (`U+0020`):
   - `:` `;` `,` `=` `/` `\` `{` `}` `%` `&` `"`
   - control characters `U+0000`–`U+001F`, `U+007F`–`U+009F` (tab, newline, NUL, DEL, …)
   - direction marks `U+200E`, `U+200F`, `U+202A`–`U+202E`, `U+2066`–`U+2069`
2. Trim leading and trailing whitespace.
3. Cut to the title budget on a code-point boundary:
   `218 − utf8(deployment part) − utf8(run_id) − 4` bytes, minimum 0.
4. Strip trailing `.`, then trailing whitespace.
5. If empty, use `Scheduled task`, cut to the same budget.

Spaces inside the title are kept as they are (not collapsed).

## Deployment part

The last `/`-separated part of the deployment id configured on the schedule (after percent-decoding, as today), with each of
`/` `\` `%` `{` `}` `"`, control characters and the direction marks above replaced by `_`. Everything else, including `:`,
spaces and `__`, is kept.

## Examples

Deployment `gpt-4o`, run id a 36-character UUID (title budget 172 bytes):

| `display_name` | `{title}` |
|---|---|
| `Daily report` | `Daily report` |
| `Report / Q4` | `Report   Q4` |
| `50% done` | `50  done` |
| `Sales: weekly {draft}` | `Sales  weekly  draft` |
| `: ; , = / \ { } % & " test` | `test` |
| `a<TAB>b` | `a b` |
| `rtl<U+202E>name` | `rtl name` |
| `Report...` | `Report` |
| `{}`, `..`, `"   "` | `Scheduled task` |
| `Щоденний звіт` | `Щоденний звіт` |
| 256 × `ж` (512 bytes) | 86 × `ж` (172 bytes) |

## Invariants

- `{title}` and `{deployment part}` contain no `/`, `\`, `%`, `{`, `}`, `"`, control character or direction mark.
- The file name is at most 218 UTF-8 bytes whenever the deployment part leaves room for the title.
- The file name is never `.` or `..`, and always contains two `__` separators around the title.
- Percent-decoding the file name leaves it unchanged.
