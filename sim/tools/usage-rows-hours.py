#!/usr/bin/env python3
# usage-rows-hours.py: rebuild an hour table from the per-request usage rows that ledger-s10-axes.py writes when
# LEDGER_ROWS_OUT is set. A query over the rows, not a second counting rule: the rows already hold each request once.
# Usage: python3 -I usage-rows-hours.py ROWS_JSONL PRICES_JSON [--sessions IDS_FILE] [--from HOUR] [--to HOUR]
#                                       [--host H] [--identity I] [--account A]
#   ROWS_JSONL   rows from the ledger, one JSON object per line
#   PRICES_JSON  the dated price table (micro-dollars per token) the ledger run used; a model with no price counts as unpriced
#   --sessions   a file of harness session ids, one per line: the identity filter. Rows of any other session are left out
#   --from, --to the window, as UTC hours written YYYY-MM-DDTHH:00Z; --from is included and --to is not
#   --host, --identity, --account  labels copied into the first three columns
# Prints host,identity,account,hour_utc,requests,list_usd,unpriced, one line per UTC hour that has a row, list_usd to four decimals.
# The price of a request is the ledger's: in*in + cache_write_5m*cw5 + cache_write_1h*cw1 + cache_read*cr + out*out, in
# micro-dollars; the model id is tried as written, then without a trailing -YYYYMMDD. Request prices are summed unrounded and each
# hour is rounded once, to four decimals, as the I-563 hour table was. Summed over a run this agrees with the ledger's
# axes-meta.json list total to the cent (the ledger rounds each request to a micro-dollar first; over a month of requests the two
# differ by well under a cent). Rows stay on the host: this prints counts and dollars only. A diagnostic, never a gate (ADR-007).
import argparse, collections, csv, json, re, sys

ap = argparse.ArgumentParser()
ap.add_argument('rows'); ap.add_argument('prices')
ap.add_argument('--sessions'); ap.add_argument('--from', dest='frm'); ap.add_argument('--to')
ap.add_argument('--host', default=''); ap.add_argument('--identity', default=''); ap.add_argument('--account', default='')
a = ap.parse_args()
P = json.load(open(a.prices))
keep = None
if a.sessions:
    keep = {l.strip() for l in open(a.sessions) if l.strip()}
for v in (a.frm, a.to):
    if v and not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:00Z', v):
        sys.exit('--from and --to are UTC hours written YYYY-MM-DDTHH:00Z, got %r' % v)


CLASSES = ('in', 'cache_write_5m', 'cache_write_1h', 'cache_read', 'out')


def price(model):
    return P.get(model) or P.get(re.sub(r'-\d{8}$', '', model or ''))


hours = collections.defaultdict(lambda: [0, 0, 0])
with open(a.rows) as fh:
    for line in fh:
        if not line.strip():
            continue
        r = json.loads(line)
        if keep is not None and r.get('harness_session_id') not in keep:
            continue
        h = r['ts'][:13] + ':00Z'
        if (a.frm and h < a.frm) or (a.to and h >= a.to):
            continue
        p = price(r.get('model'))
        if any(r.get(k) is None for k in CLASSES):
            p = None   # a class the row does not carry is a gap, not a zero: the request counts as unpriced
        c = hours[h]
        c[0] += 1
        if p:
            c[1] += (r['in'] * p['in'] + r['cache_write_5m'] * p['cw5'] + r['cache_write_1h'] * p['cw1']
                     + r['cache_read'] * p['cr'] + r['out'] * p['out'])
        else:
            c[2] += 1
w = csv.writer(sys.stdout, lineterminator='\n')
w.writerow(['host', 'identity', 'account', 'hour_utc', 'requests', 'list_usd', 'unpriced'])
for h in sorted(hours):
    n, usd, un = hours[h]
    w.writerow([a.host, a.identity, a.account, h, n, '%.4f' % (usd / 1e6), un])
