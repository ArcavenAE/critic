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
| `branch` | the record's `gitBranch`, as written; null when the record has none. It is the branch of the session's working directory, so a seat in a worktree under a shared checkout may record the checkout's branch and not the worktree's. A default branch (`main`, `develop`) is written as it is; the by-task join treats it as no task |
| `subagent_type` | for a subagent request, the `agentType` in the `.meta.json` file beside the subagent's transcript, kept only when it is a plain name; null for a main request, for a subagent file with no such record, and for a type that is not a plain name. No other key of that record is read |
| `cold_start` | cache write above zero and cache read zero, not an error |
| `cache_death` | a gap past the cache lifetime followed by a write of at least half the prompt |

Counting rule (C-04): a request counts once, on its `requestId`, falling back to `message.id` when a record has none; where a request is repeated, the copy with the largest output is taken whole, every class from that copy. `test_ledger_rows.py` carries the fixture: it fails on a double count and on taking the first copy.

Fields the paper names that this reader cannot fill from a transcript (`duration_ms`, `ttft_ms`, `workspace`, `account`, `parent_tool_use_id`, `task`, `task_source`) are present and null. A missing value is never written as 0.

`sim/tools/usage-rows-hours.py` rebuilds an hour table from the rows, with an identity filter given as a file of session ids and a price table.

The ledger's own aggregates fill a missing class with 0, as they always did, so they do not move. A row with a null class is a gap: `usage-rows-hours.py` counts that request as unpriced and adds no dollars for it, and never prices the missing class as zero.

`sim/tools/usage-rows-by-task.py` gives each row a task and prints a by-task table. It reads the rows, the price table and director's relay log, and never writes either. Per row, in order, and recorded in the table's `task_source`:

| `task_source` | Rule | Source |
|---|---|---|
| `cast` | A: the seat has a task set at cast, so its session is not split | `--cast`, a seat label to task map |
| `interval` | B: a relay entry that carries a task and a resolved session opens an interval for that seat. The seat's next entry, or the close row of the ask, ends it | the relay log, and `--asks` for close rows |
| `interval-open` | an interval of B with no end in the data. It runs to the end of the asked window, with no cap, and its share prints beside the unassigned share | |
| `branch` | D: the row's working branch is joined to a task | `--branch-tasks`; `main` and `develop` are never a task, even when the map names them |
| `none` | outside every interval and no other rule fits: the task is blank, never 0 | |

The seat's reply, a third end of an interval in the paper, is not used: neither the relay log nor the asks file records it. An interval with no end runs to the end of the asked window under `interval-open`, and its rows are counted on stderr as `rows_in_open_intervals`. When two entries of one seat share a stamp, the one opened last, later in the log, takes the request. An entry with a task whose session is unresolved opens nothing and is counted as `unresolved_entries`. From the relay log only the heading and the Task and Session fields are read; the quoted text is skipped and never printed. A Task is taken only as an ask id (`I-<n>`) and a Session only as a session key, so nothing but an id reaches the table. A heading pasted into an outcome note, which the log writes unquoted, can still open an entry; the log's format shares that limit. Every close of an ask is kept, and an interval ends at the first close after it opens. The table's rows sum to its `TOTAL` row, which is the arm, and the unassigned row's shares are the unassigned share. A diagnostic, never a gate.

`sim/tools/usage-rows-components.py` splits the rows by component and by subagent (paper R6, step 1.3). It reads the rows and the price table, adds no counting rule, and puts each row in exactly one component, the first that holds, in the ledger's own order for the first three:

| Component | Rule |
|---|---|
| `synthetic` | the model is `<synthetic>`. The ledger skips such requests before it writes rows, so this holds nothing from this writer; it keeps the split equal to the ledger's own order for rows from any other |
| `api error` | the row's `error` flag |
| `subagent` | `source_class` is `subagent`, and by the two rules above not an error and not synthetic. This is the old ledger's "subagent work" row. It is broken out by `subagent_type`, and a row whose `subagent_type` is null prints under a blank type, a gap and never a zero; the count goes to stderr as `subagent_type_missing`. A subagent file with no readable meta record prints under the blank type |
| `hub wait` | the row names tools and every one is `wait_for_message` or `inbox_summary` under either director tool prefix. This is not the old ledger's "hub wait (bus polling)" row: the ledger runs its director test before its hub wait test, so a director session's pure-wait requests sit in the ledger's director class and land in `hub wait` here. This component can exceed the ledger's row by that amount; unlike the subagent rows, the two are not equal |
| `startup` | `cold_start` |
| `rebuild` | `cache_death` |
| `steady work` | the rest |

It prints one line per component (per type for subagent) with requests, tokens, list dollars, the unpriced count and shares, then a `TOTAL` line the others sum to. It reports components and subagent types, never a seat. The token-class split (read, write, output) is a second, independent cut and is not made here. Pass condition of step 1.3: over one window, the subagent rows sum to the ledger's "subagent work" row; `test_usage_rows_components.py` checks it over a fixture. A diagnostic, never a gate.
