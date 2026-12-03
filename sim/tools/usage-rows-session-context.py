#!/usr/bin/env python3
# STUB (p561b part 2 red gate): one empty row per role and item, and the fix-rate line. Nothing is computed.
import json, sys
roles = []
for line in open(sys.argv[1]):
    r = json.loads(line).get('role') or '(no seat name)'
    if r not in roles:
        roles.append(r)
print('role,item,unit,n,median,p25,p75,note')
for r in roles:
    for item in ('C7 context at the first request of a session', 'C3 peak context of a session',
                 'C5 context at the last request of a session (handoff proxy)'):
        print('%s,%s,tokens,0,,,,' % (r, item))
print('all,C5 fix rate of the session PRs,rate,n/a,n/a,n/a,n/a,not measurable until 1.5 (aae-orc-ltm2d)')
