#!/usr/bin/env python3
# usage-rows-components.py: split the per-request usage rows by component and by subagent (paper R6, step 1.3). A query over
# the rows that ledger-s10-axes.py writes (LEDGER_ROWS_OUT), like usage-rows-hours.py and usage-rows-by-task.py. It adds no
# counting rule: each row is one request, counted once, and lands in exactly one component.
# Usage: python3 -I usage-rows-components.py ROWS_JSONL PRICES_JSON [--from TS] [--to TS]
#   ROWS_JSONL   rows from the ledger, one JSON object per line
#   PRICES_JSON  the dated price table (micro-dollars per token) the ledger run used
#   --from, --to the window, UTC stamps YYYY-MM-DDTHH:MM:SSZ; --from is included and --to is not
# Components, tried in this order; the first that holds takes the request. The first three follow the ledger's own act() order
# (ledger-s10-axes.py), so the subagent component is the old ledger's "subagent work" row:
#   synthetic     the model is <synthetic>, which the ledger gives its own row before any other
#   api error     the row's error flag
#   subagent      source_class is subagent (and, by the two above, not an error and not synthetic). Broken out by subagent_type;
#                 a row whose subagent_type is null prints under a blank type, a gap and never a zero, and the count of such
#                 rows goes to stderr as subagent_type_missing. Today's reader leaves subagent_type null
#   hub wait      the row names tools and every one of them is a bus wait (wait_for_message or inbox_summary, under either
#                 director tool prefix), the ledger's own test
#   startup       cold_start: a cache write above zero and a cache read of zero
#   rebuild       cache_death: a gap past the cache lifetime followed by a large write
#   steady work   the rest
# The token-class split (read, write, output) is a second, independent cut and is not made here.
# Prints component,subagent_type,requests,tokens,list_usd,unpriced,share_requests,share_list_usd: one row per component (per type
# for subagent), then TOTAL, which is the whole window. The rows sum to TOTAL in requests, tokens and unpriced. list_usd is the
# hour reader's price (usage-rows-hours.py), summed unrounded and printed to six decimals; a row with a model that has no price,
# or with a null token class, counts as unpriced and adds no dollars. Reports components and subagent types, never a seat: a
# per-seat table is a score waiting to be chased. Rows stay on the host: this prints counts, tokens and dollars only, never a
# tool name or any row text. A diagnostic, never a gate (ADR-007).
import argparse, collections, datetime, json, re, sys

ap = argparse.ArgumentParser()
ap.add_argument('rows'); ap.add_argument('prices')
ap.add_argument('--from', dest='frm'); ap.add_argument('--to')
a = ap.parse_args()
STAMP = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z')
for v in (a.frm, a.to):
    if v and not STAMP.fullmatch(v):
        sys.exit('--from and --to are UTC stamps written YYYY-MM-DDTHH:MM:SSZ, got %r' % v)
P = json.load(open(a.prices))
CLASSES = ('in', 'cache_write_5m', 'cache_write_1h', 'cache_read', 'out')
ORDER = ('synthetic', 'api error', 'subagent', 'hub wait', 'startup', 'rebuild', 'steady work')
DIRPREFIX = ('mcp__director__', 'mcp__director-mcp__')   # the ledger's own
WAIT = {p + n for p in DIRPREFIX for n in ('wait_for_message', 'inbox_summary')}


def when(s):
    return datetime.datetime.fromisoformat(s.replace('Z', '+00:00'))


def price(model):
    return P.get(model) or P.get(re.sub(r'-\d{8}$', '', model or ''))


def component(r):
    if r.get('model') == '<synthetic>':
        return 'synthetic'
    if r.get('error'):
        return 'api error'
    if r.get('source_class') == 'subagent':
        return 'subagent'
    tools = r.get('tools') or []
    if tools and set(tools) <= WAIT:
        return 'hub wait'
    if r.get('cold_start'):
        return 'startup'
    if r.get('cache_death'):
        return 'rebuild'
    return 'steady work'


frm = when(a.frm) if a.frm else None
to = when(a.to) if a.to else None
# per (component, subagent type): [requests, tokens, micro-dollars, unpriced]
acc = collections.defaultdict(lambda: [0, 0, 0.0, 0])
missing_type = 0
with open(a.rows, encoding='utf-8') as fh:
    for line in fh:
        if not line.strip():
            continue
        r = json.loads(line)
        t = when(r['ts'])
        if (frm and t < frm) or (to and t >= to):
            continue
        comp = component(r)
        sub = ''
        if comp == 'subagent':
            sub = r.get('subagent_type') or ''
            missing_type += not sub
        c = acc[(comp, sub)]
        c[0] += 1
        c[1] += sum(r[k] for k in CLASSES if r.get(k) is not None)
        p = price(r.get('model'))
        if p is None or any(r.get(k) is None for k in CLASSES):
            c[3] += 1
        else:
            c[2] += (r['in'] * p['in'] + r['cache_write_5m'] * p['cw5'] + r['cache_write_1h'] * p['cw1']
                     + r['cache_read'] * p['cr'] + r['out'] * p['out'])
tot = [sum(c[i] for c in acc.values()) for i in range(4)]


def share(x, whole):
    return '%.4f' % (x / whole if whole else 0)


print('component,subagent_type,requests,tokens,list_usd,unpriced,share_requests,share_list_usd')
for comp in ORDER:
    for key in sorted(k for k in acc if k[0] == comp):
        c = acc[key]
        print('%s,%s,%d,%d,%.6f,%d,%s,%s' % (key[0], key[1], c[0], c[1], c[2] / 1e6, c[3], share(c[0], tot[0]), share(c[2], tot[2])))
print('TOTAL,,%d,%d,%.6f,%d,%s,%s' % (tot[0], tot[1], tot[2] / 1e6, tot[3], share(tot[0], tot[0]), share(tot[2], tot[2])))
sys.stderr.write('subagent_type_missing=%d\n' % missing_type)
