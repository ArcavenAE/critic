# Usage row (R1)

One row per provider request, written by `sim/tools/ledger-s10-axes.py` when `LEDGER_ROWS_OUT` names a file. The row is the record behind every table the ledger prints; the design is `docs/design/2026-12-02-i987-token-accounting/paper.md` (R1, R2) in the orchestrator. Rows stay on the host that made them. They hold counts, names and identifiers only: never prompt, tool or command text, secret values or a sign-in address. Dollars, activity class and goal are not stored; a reader derives them from a dated price table and versioned rules.

Format: JSON lines, keys sorted, mode 0600. The path must be outside any git work tree (a path inside one is refused unless git ignores it).

| Field | Meaning |
|---|---|
| `schema`, `reader`, `source` | `critic.usage-row/1`; the writer and its version; `transcript` |
| `ts` | UTC time of the response |
| `request_key` | the harness's request id; the message id when a record carries none |
| `cluster` | the cluster label the run was given |
| `team`, `role`, `seat`, `session_key` | the seat's coordinates from the transcript's seat-name record or the launch log; null when the session has none. `seat` is the label without its generation, `session_key` the full label |
| `harness`, `harness_build`, `harness_session_id`, `model` | `claude`; the transcript's version string, or null; the transcript session id; the model id |
| `in`, `cache_read`, `cache_write_5m`, `cache_write_1h`, `out` | raw token classes of the counted copy, as the record reported them. A class the record does not carry is null, never 0. When a record carries only a total cache write, the part not in the 1 hour class is the 5 minute class and the 1 hour class is null. A reported 0 stays 0 |
| `reasoning_out` | null: Claude transcripts report none |
| `layout` | `additive`: cache sits beside input |
| `harness_cost_usd` | null: the transcript carries none |
| `error`, `source_class` | an API error; `main` or `subagent` |
| `tools` | tool names only |
| `repo` | the repository the request ran in, as the ledger's map resolves it |
| `cold_start` | cache write above zero and cache read zero, not an error |
| `cache_death` | a gap past the cache lifetime followed by a write of at least half the prompt |

Counting rule (C-04): a request counts once, on its `requestId`, falling back to `message.id` when a record has none; where a request is repeated, the copy with the largest output is taken whole, every class from that copy. `test_ledger_rows.py` carries the fixture: it fails on a double count and on taking the first copy.

Fields the paper names that this reader cannot fill from a transcript (`duration_ms`, `ttft_ms`, `workspace`, `account`, `parent_tool_use_id`, `subagent_type`, `task`, `task_source`, `branch`) are present and null. A missing value is never written as 0.

`sim/tools/usage-rows-hours.py` rebuilds an hour table from the rows, with an identity filter given as a file of session ids and a price table.

The ledger's own aggregates fill a missing class with 0, as they always did, so they do not move. A row with a null class is a gap: `usage-rows-hours.py` counts that request as unpriced and adds no dollars for it, and never prices the missing class as zero.
