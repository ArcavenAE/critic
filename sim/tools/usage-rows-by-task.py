#!/usr/bin/env python3
# usage-rows-by-task.py: split an arm's per-request usage rows by task (paper R3, step 1.2). A query over the rows that
# ledger-s10-axes.py writes (sim/tools/ledger-s10-axes.py, LEDGER_ROWS_OUT), joined to director's relay log by time. It adds no
# counting rule: each row is one request, counted once.
# Usage: python3 -I usage-rows-by-task.py ROWS_JSONL PRICES_JSON RELAY_LOG [--asks ASKS_JSONL] [--cast CAST_JSON]
#                                         [--branch-tasks BRANCH_JSON] [--routes ROUTES_JSONL [--route-prefix P]]
#                                         [--session SEAT]... [--from TS] [--to TS]
#   ROWS_JSONL    rows from the ledger, one JSON object per line
#   PRICES_JSON   the dated price table (micro-dollars per token) the ledger run used
#   RELAY_LOG     director's relay log (entries headed "## R-<n> (<UTC stamp>) -> <to>"). Only the heading and the field lines
#                 before "**Text, verbatim:**" are read: Task, Session. The quoted text, and any "## R-" or "**Task:**" inside
#                 it, is skipped, and no text from the log is ever printed
#   --asks        director's asks file; only rows {"event": "close", "ask_id", "closed_at"} are read. Every close is kept, and an
#                 interval ends at the first close after it opens
#   --cast        {"<seat label>": "<task>"}, tasks set at cast (rule A)
#   --branch-tasks {"<branch>": "<task>"}, a working branch joined to its task (rule D)
#   --routes      the supervisor's route ledger, one JSON object per line (a path the caller names; nothing here knows where it
#                 lives). Rows read: routed_to, routed_at, ask_id and, from 2026-12-03T02:38Z, task and session. Every other key
#                 is ignored, and so is any row without a routed_to string (an event row), a line that is not a JSON object, and a
#                 row with no usable stamp or no worker seat in routed_to; those are counted on stderr
#   --route-prefix the team prefix that turns a short routed_to such as builder@g1-0 into a session key. There is no default: with
#                 none given, a short form is skipped and counted (route_rows_short_form_no_prefix), while a full session key in
#                 routed_to, or a session field, still names its seat
#   --session     a seat label as the row carries it in session_key; the arm. Repeat it for a set. No flag: every row
#   --from, --to  the window, UTC stamps YYYY-MM-DDTHH:MM:SSZ; --from is included and --to is not
# Rules, per row, in this order; task_source records the one that assigned it:
#   cast      the seat has a task set at cast (A): its whole session is that task, never split
#   interval  (B) a relay entry with a task and a resolved session opens an interval for that seat; the seat's next relay entry,
#             or the close row of the ask (when --asks is given and the close is later than the open), ends it. A request in the
#             interval takes that task
#   interval-open  an interval of B that has no end in the data: it runs to the end of the asked window (no cap), under this
#             value so its share prints beside the unassigned share, and its rows are counted as rows_in_open_intervals on
#             stderr. The seat's reply, a third end the paper names, is not used: neither the relay log nor the asks file records
#             it. Intervals of one seat overlap only when two entries share a stamp; the one opened last, later in the log, wins
#   route     (E) the seat's latest route row at or before the request carries task and session: exact, task = its task
#   route-ask (E) the seat's latest route row has no usable task and session: ask grain, task = its ask_id. The seat is the
#             row's session when it has one, else the worker seat named in routed_to (builder, marvel-builder or architect in
#             a short form, or a full session key of a builder or architect). A route ends at the seat's next route row, or at
#             the first close of its ask after it (--asks close rows), whichever comes first. A route row whose label is unusable
#             still ends the earlier route for that seat; the request then falls through to rule D and is never given the
#             older task
#   route-open a route, exact or ask grain, that nothing ends: no later route row of the seat and no close of its ask. It runs to
#             the end of the asked window under this value, so its share prints beside the unassigned share, and its rows are
#             counted as rows_in_open_routes on stderr (the interval-open precedent)
#   branch    (D) the row's branch is in --branch-tasks. main and develop are never a task, even when the map names them: a seat
#             on a default branch is on no task. gitBranch is the branch of the session's working directory, so a seat in a
#             worktree under a shared checkout may record the checkout's branch and not the worktree's
#   none      outside every interval, and no other rule fits: task blank. A missing task never reads as zero
# The relay entry's Session is "<workspace>/<name>" or "unresolved"; the row's session_key is the name. An entry with a task
# and an unresolved session opens nothing and is counted as unresolved_entries. A Task is taken only in the shape of an ask id
# (I-<n>) and a Session only as a session key, the shapes the relay-log writer checks; any other value counts as absent, so
# nothing but an id reaches the table. A heading pasted into an outcome note, which the log writes unquoted, can still open an
# entry; the log's format shares that limit, and its Task value is still only taken as an id.
# Prints task,task_source,requests,tokens,list_usd,unpriced,share_requests,share_list_usd: one row per (task, rule), then the
# unassigned row (its shares are the unassigned share), then TOTAL, which is the arm. The rows sum to TOTAL in requests, tokens
# and unpriced, and in list_usd to within a micro-dollar per printed row, since each row is rounded once. list_usd is the hour reader's price (usage-rows-hours.py), summed unrounded
# and printed to six decimals; a row with a model that has no price, or with a null token class, counts as unpriced and adds no
# dollars. A diagnostic, never a gate (ADR-007). Rows and the relay log stay on the host: this prints counts, tokens, dollars
# and task ids only.
import argparse, bisect, collections, datetime, json, re, sys

ap = argparse.ArgumentParser()
ap.add_argument('rows'); ap.add_argument('prices'); ap.add_argument('relay_log')
ap.add_argument('--asks'); ap.add_argument('--cast'); ap.add_argument('--branch-tasks')
ap.add_argument('--routes'); ap.add_argument('--route-prefix')
ap.add_argument('--session', action='append', default=[]); ap.add_argument('--from', dest='frm'); ap.add_argument('--to')
a = ap.parse_args()
STAMP = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z')
for v in (a.frm, a.to):
    if v and not STAMP.fullmatch(v):
        sys.exit('--from and --to are UTC stamps written YYYY-MM-DDTHH:MM:SSZ, got %r' % v)
CLASSES = ('in', 'cache_write_5m', 'cache_write_1h', 'cache_read', 'out')
DEFAULT_BRANCHES = ('main', 'develop')   # a seat on a default branch is on no task, whatever --branch-tasks says
ASK_ID = re.compile(r'^I-[0-9]+$')   # the shapes director's relay-log writer checks; anything else is no task, no session
SESSION_KEY = re.compile(r'^(unresolved|[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*)$')
HEADING = re.compile(r'^## R-([0-9]+) \(([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z)\) -> ')
INF = datetime.datetime.max.replace(tzinfo=datetime.timezone.utc)


def when(s):
    return datetime.datetime.fromisoformat(s)


def read_entries(path):
    """[(stamp, session name or None, task or None)] in file order. Fields are read only up to the quoted text."""
    out, cur = [], None
    with open(path, encoding='utf-8', errors='replace') as fh:
        for line in fh:
            m = HEADING.match(line)
            if m:
                cur = {'ts': when(m.group(2)), 'task': None, 'session': None, 'fields': True}
                out.append(cur)
            elif cur is not None and cur['fields']:
                if line.startswith('**Text, verbatim:**'):
                    cur['fields'] = False
                elif line.startswith('**Task:** '):
                    v = line[len('**Task:** '):].strip()
                    cur['task'] = v if ASK_ID.match(v) else None
                elif line.startswith('**Session:** '):
                    v = line[len('**Session:** '):].strip()
                    cur['session'] = v if SESSION_KEY.match(v) else None
    return out


closes = collections.defaultdict(list)   # ask id -> every close time, sorted
if a.asks:
    with open(a.asks, encoding='utf-8', errors='replace') as fh:
        for line in fh:
            if '"close"' not in line:
                continue
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get('event') == 'close' and r.get('ask_id') and r.get('closed_at'):
                closes[r['ask_id']].append(when(r['closed_at']))
for v in closes.values():
    v.sort()

by_seat = collections.defaultdict(list)
unresolved = 0
for e in read_entries(a.relay_log):
    if e['session'] in (None, 'unresolved'):
        unresolved += e['task'] is not None
        continue
    by_seat[e['session'].split('/')[-1]].append(e)
INTERVALS = {}   # seat -> (starts, [(start, end, task)])
n_intervals = 0
for seat, es in by_seat.items():
    es.sort(key=lambda e: e['ts'])
    iv = []
    for i, e in enumerate(es):
        if not e['task']:
            continue
        end = es[i + 1]['ts'] if i + 1 < len(es) else INF
        c = next((x for x in closes.get(e['task'], ()) if x > e['ts']), None)   # the first close after this dispatch
        if c is not None and c < end:
            end = c
        iv.append((e['ts'], end, e['task']))
    n_intervals += len(iv)
    INTERVALS[seat] = ([x[0] for x in iv], iv)

TASK_LABEL = re.compile(r'[A-Za-z0-9][A-Za-z0-9._#/:-]{0,63}')    # a bd id or a PR ref; anything else is no task
ASK_LABEL = re.compile(r'[A-Za-z0-9][A-Za-z0-9._#/: -]{0,63}')    # a route row's ask_id: the ledger's own labels, spaces included
FULL_SEAT = re.compile(r'(?<![A-Za-z0-9-])((?:[a-z0-9]+-)*?(?:builder|architect)-g[0-9]+-[0-9]+)(?![A-Za-z0-9-])')
SHORT_SEAT = re.compile(r'(?<![A-Za-z0-9-])(marvel-builder|builder|architect)[@/](g[0-9]+-[0-9]+)(?![A-Za-z0-9-])')


NO_PREFIX = 'no-prefix'   # a short form that cannot become a session key, because no --route-prefix was given


def route_seat(to):
    """The worker session key a routed_to names, NO_PREFIX for a short form with no prefix to build its key, or None."""
    if not isinstance(to, str):
        return None
    m = FULL_SEAT.search(to)
    if m:
        return m.group(1)
    m = SHORT_SEAT.search(to)
    if not m:
        return None
    return a.route_prefix + m.group(1) + '-' + m.group(2) if a.route_prefix else NO_PREFIX


def read_routes(path):
    """({seat: [(start, end, label)]}, counters). A route runs from its stamp to the seat's next route row or the first close of its ask
    after it, whichever comes first, and to INF when neither exists. label is (task, source) or None for an unusable label."""
    per = collections.defaultdict(list)
    cnt = collections.Counter()
    with open(path, encoding='utf-8', errors='replace') as fh:
        for n, line in enumerate(fh):
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except ValueError:
                cnt['unreadable'] += 1
                continue
            if not isinstance(r, dict):
                cnt['not_objects'] += 1
                continue
            if 'routed_to' not in r:
                cnt['events'] += 1
                continue
            sess = r.get('session')
            seat = sess.split('/')[-1] if isinstance(sess, str) and SESSION_KEY.fullmatch(sess) and sess != 'unresolved' else None
            seat = seat or route_seat(r.get('routed_to'))
            at = r.get('routed_at')
            if seat == NO_PREFIX:
                cnt['no_prefix'] += 1
                seat = None
            if not seat or not isinstance(at, str) or not STAMP.fullmatch(at):
                cnt['skipped'] += 1
                continue
            task, ask = r.get('task'), r.get('ask_id')
            ask = ask if isinstance(ask, str) and ASK_LABEL.fullmatch(ask) else None
            if isinstance(task, str) and TASK_LABEL.fullmatch(task) and isinstance(sess, str) and SESSION_KEY.fullmatch(sess):
                label = (task, 'route')
            elif ask:
                label = (ask, 'route-ask')
            else:
                label = None
            per[seat].append((when(at), n, label, ask))
            cnt['kept'] += 1
    out = {}
    for seat, es in per.items():
        es.sort(key=lambda e: (e[0], e[1]))
        rows = []
        for i, (start, _, label, ask) in enumerate(es):
            end = es[i + 1][0] if i + 1 < len(es) else INF
            c = next((x for x in closes.get(ask, ()) if x > start), None) if ask else None
            if c is not None and c < end:
                end = c
            rows.append((start, end, label))
        out[seat] = ([x[0] for x in rows], rows)
    return out, cnt


ROUTES, ROUTE_COUNT = read_routes(a.routes) if a.routes else ({}, collections.Counter())
cast = json.load(open(a.cast)) if a.cast else {}
branches = json.load(open(a.branch_tasks)) if a.branch_tasks else {}
P = json.load(open(a.prices))
arm = set(a.session)
frm = when(a.frm) if a.frm else None
to = when(a.to) if a.to else None


def price(model):
    return P.get(model) or P.get(re.sub(r'-\d{8}$', '', model or ''))


def assign(r, t):
    seat = r.get('session_key')
    if seat in cast:
        return cast[seat], 'cast', False
    starts, iv = INTERVALS.get(seat, ([], []))
    k = bisect.bisect_right(starts, t) - 1
    if k >= 0 and t < iv[k][1]:
        return iv[k][2], ('interval-open' if iv[k][1] == INF else 'interval'), iv[k][1] == INF
    starts, rt = ROUTES.get(seat, ([], []))
    k = bisect.bisect_right(starts, t) - 1
    if k >= 0 and t < rt[k][1] and rt[k][2]:   # an ended route, or one with an unusable label, falls through to rule D
        return rt[k][2][0], ('route-open' if rt[k][1] == INF else rt[k][2][1]), False
    if r.get('branch') in branches and r['branch'] not in DEFAULT_BRANCHES:
        return branches[r['branch']], 'branch', False
    return '', 'none', False


# per (task, source): [requests, tokens, micro-dollars, unpriced]
acc = collections.defaultdict(lambda: [0, 0, 0.0, 0])
open_rows = open_route_rows = 0
with open(a.rows, encoding='utf-8') as fh:
    for line in fh:
        if not line.strip():
            continue
        r = json.loads(line)
        if arm and r.get('session_key') not in arm:
            continue
        t = when(r['ts'])
        if (frm and t < frm) or (to and t >= to):
            continue
        task, src, is_open = assign(r, t)
        open_rows += src == 'interval-open'
        open_route_rows += src == 'route-open'
        c = acc[(task, src)]
        c[0] += 1
        c[1] += sum(r[k] for k in CLASSES if r.get(k) is not None)
        p = price(r.get('model'))
        if p is None or any(r.get(k) is None for k in CLASSES):
            c[3] += 1
        else:
            c[2] += (r['in'] * p['in'] + r['cache_write_5m'] * p['cw5'] + r['cache_write_1h'] * p['cw1']
                     + r['cache_read'] * p['cr'] + r['out'] * p['out'])
acc.setdefault(('', 'none'), [0, 0, 0.0, 0])
tot = [sum(c[i] for c in acc.values()) for i in range(4)]


def share(x, whole):
    return '%.4f' % (x / whole if whole else 0)


print('task,task_source,requests,tokens,list_usd,unpriced,share_requests,share_list_usd')
for key in sorted(k for k in acc if k != ('', 'none')) + [('', 'none')]:
    c = acc[key]
    print('%s,%s,%d,%d,%.6f,%d,%s,%s' % (key[0], key[1], c[0], c[1], c[2] / 1e6, c[3], share(c[0], tot[0]), share(c[2], tot[2])))
print('TOTAL,,%d,%d,%.6f,%d,%s,%s' % (tot[0], tot[1], tot[2] / 1e6, tot[3], share(tot[0], tot[0]), share(tot[2], tot[2])))
sys.stderr.write('unresolved_entries=%d intervals=%d rows_in_open_intervals=%d\n' % (unresolved, n_intervals, open_rows))
if a.routes:
    c = ROUTE_COUNT
    sys.stderr.write('route_rows=%d route_rows_skipped=%d route_rows_short_form_no_prefix=%d route_event_rows=%d route_lines_unreadable=%d '
                     'route_lines_not_objects=%d rows_in_open_routes=%d\n' % (c['kept'], c['skipped'], c['no_prefix'], c['events'], c['unreadable'],
                                                                           c['not_objects'], open_route_rows))
