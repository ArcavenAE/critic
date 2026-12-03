#!/usr/bin/env python3
# usage-rows-session-context.py: the context a session carries at its first request, at its peak and at its last request, per role,
# from the per-request usage rows that ledger-s10-axes.py writes when LEDGER_ROWS_OUT is set. A query over the rows (paper section 6,
# item 11), so it adds no collection and no counting rule. Aae-orc-p561b, part 2, for the 12-factor study's C7, C3 and C5 reads.
# Usage: python3 -I usage-rows-session-context.py ROWS_JSONL [--role ROLE]...
#   --role   print only this role; repeat it for several. Without it every role in the rows is printed.
# Prints role,item,unit,n,median,p25,p75,note, one line per role and item, then one line for C5's fix rate.
#   C7  the context at the session's first request.    C3  the largest context of any request of the session.
#   C5  the context at the session's last request: the stated proxy for the handoff, since the rows hold no handoff event. It is
#       tokens and not a share of the window, because the rows carry no window size.
#   The context of a request is its whole prompt side: in + cache_read + cache_write_5m + cache_write_1h.
#   C5's fix-rate half is not measurable until step 1.5 (aae-orc-ltm2d) gives an outcomes file; its line says so.
# A session is the harness session id. Only main-stream requests that are not errors count. A row with any of the four classes null
# is skipped and counted on stderr as rows_skipped_null=N, never read as 0; sessions_start_moved=N and sessions_last_moved=N count the
# sessions whose first or last request was such a row, so that C7 or C5 read a later or earlier request (only the roles printed count). A row with no seat role belongs to "(no seat name)".
# Rows are grouped by role, never by seat, and no session id or seat name is printed. n, median, p25 and p75 are per session, and a
# role with no usable session prints n 0 and n/a. A reading for diagnosis, never a gate (ADR-007).
import argparse, collections, csv, json, sys

ap = argparse.ArgumentParser()
ap.add_argument('rows'); ap.add_argument('--role', action='append')
a = ap.parse_args()
CLASSES = ('in', 'cache_read', 'cache_write_5m', 'cache_write_1h')
NOSEAT = '(no seat name)'
sessions = collections.defaultdict(dict)   # role -> session id -> [(ts, context)]
roles = []
skipped = 0
with open(a.rows) as fh:
    for line in fh:
        if not line.strip():
            continue
        r = json.loads(line)
        role = r.get('role') or NOSEAT
        if role not in roles:
            roles.append(role)
        if r.get('source_class') != 'main' or r.get('error') or r.get('model') == '<synthetic>':
            continue
        null = any(not isinstance(r.get(c), int) for c in CLASSES)
        skipped += null
        sessions[role].setdefault(r.get('harness_session_id'), []).append((r.get('ts') or '', None if null else sum(r[c] for c in CLASSES)))


def pct(v, q):
    x = q * (len(v) - 1); lo = int(x); hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (x - lo)


def fmt(x):
    return str(int(x)) if x == int(x) else str(round(x, 2))


def stats(vals):
    v = sorted(vals)
    if not v:
        return ['0', 'n/a', 'n/a', 'n/a']
    return [str(len(v)), fmt(pct(v, .5)), fmt(pct(v, .25)), fmt(pct(v, .75))]


ITEMS = (('C7 context at the first request of a session', lambda s: s[0][1], ''),
         ('C3 peak context of a session', lambda s: max(c for _, c in s), ''),
         ('C5 context at the last request of a session (handoff proxy)', lambda s: s[-1][1],
          'last request of the session as the handoff proxy; tokens, not a share of the window'))
moved_start = moved_last = 0
out = csv.writer(sys.stdout, lineterminator='\n')
out.writerow(['role', 'item', 'unit', 'n', 'median', 'p25', 'p75', 'note'])
for role in roles:
    if a.role and role not in a.role:
        continue
    every = [sorted(s, key=lambda x: x[0]) for s in sessions[role].values()]
    per = [[x for x in s if x[1] is not None] for s in every]
    for full, usable in zip(every, per):
        if usable and full[0][1] is None:
            moved_start += 1
        if usable and full[-1][1] is None:
            moved_last += 1
    per = [s for s in per if s]
    for item, f, note in ITEMS:
        out.writerow([role, item, 'tokens'] + stats([f(s) for s in per]) + [note])
out.writerow(['all', 'C5 fix rate of the session PRs', 'rate', 'n/a', 'n/a', 'n/a', 'n/a', 'not measurable until 1.5 (aae-orc-ltm2d)'])
print('rows_skipped_null=%d' % skipped, file=sys.stderr)
print('sessions_start_moved=%d' % moved_start, file=sys.stderr)
print('sessions_last_moved=%d' % moved_last, file=sys.stderr)
