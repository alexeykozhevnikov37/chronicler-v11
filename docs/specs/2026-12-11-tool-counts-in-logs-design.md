# Tool counts in logs: design

Approved by the user in conversation on 2026-12-11. Size: a small change.

## Intent
A call's log shows only the files it touched, never which tools the agent used. A continuity call made 37 model requests (nearly identical output on turns 3-35, no tool errors) and the log could not say which tool it kept calling. The log should make such loops visible.

## Goals
- The call line shows how many times each tool was used in the call.
- Each `request <label> turn=N` line shows the names of the tools the model asked for in that turn.

## Non-goals
- No `last_tool` field (considered and dropped by the user).
- No one-line-per-tool-call logging, no tool arguments, no per-call success flag.
- No new numeric limits.

## Approaches
1. Counts per tool on the call line plus tool names on each request line (chosen by the user). Compact; reveals loops while the call runs and afterwards.
2. Only the last tool of the call: does not reveal a loop.
3. One log line per tool call: complete, but noisy; the existing `tool error` warnings already cover failures.

## Design
- `_Session._loop` (`chronicler/runner.py`) passes the names of the turn's `tool_use` blocks to `log_request` and counts them in a per-session `tool_counts` (name to count), in call order. Tool uses refused as cut off are counted too, since the model chose them.
- The count goes into the call entry as `tools` (a dict). `debug_entry` (`chronicler/record.py`) and the call record carry it; the failed-call entry in `chronicler/call.py` carries it too. Other callers of `log_call` (`chronicler/chron.py`) get it from their session likewise.
- `call_lines` (`chronicler/logs.py`) adds an indented line `  tools: read_files×3; write_files×1` when the entry has counts. Entries without `tools` show nothing. The Debug view draws from `call_lines`, so it shows the same.
- `log_request` appends ` tools=read_files,write_files` when the turn has tool uses; a final text turn has none.
- The spec section on logs is edited in the same commit.

## Left to the builder
Exact field plumbing through the call record; the format of the separator (`×`, as in the example, unless the log's encoding objects, then `x`); tests with the fake model.
