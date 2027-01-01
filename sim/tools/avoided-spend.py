#!/usr/bin/env python3
# Avoided spend: the list price of one identity's tokens, per host and UTC day, under the assumption that every token it
# used is usage another identity would otherwise have paid for (here Ultra against Enterprise). List prices, not contract
# rates, and never to be added to list dollars, billed dollars or quota points.
# Usage: python3 -I avoided-spend.py --month YYYY-MM --price-table TEXT --host NAME=DIR [--host ...] [--missing NAME ...]
#   DIR holds the ledger reader's daily-tokens.csv, daily-by-model.csv and by-token-class.csv for that identity on that host;
#   NAME must equal their cluster column. TEXT names the price table, its date and whether it is list or contract rate.
#   --missing names a host with no files: it prints as gaps and the all-host total names it.
# Output: CSV on stdout. A day or host with no rows prints "gap", never 0. The dollars are the daily-by-model rows summed;
# by-token-class is the second way, and the two may differ only by what rounding each row to the cent can explain.
# A difference that rounding explains is printed per host on stderr. A host named on neither --host nor --missing cannot be
# known to the script, so the caller names every host.
# A refused input prints nothing on stdout and exits 2. Reads only the files named.
import argparse, calendar, csv, os, sys
from decimal import Decimal

CLASSES = ('uncached_input', 'write_5m', 'write_1h', 'read', 'output')
TOKENS = CLASSES + ('total',)
PRICED = 'avoided_enterprise_usd_at_list (assumes every token used on Ultra is Enterprise usage avoided)'
SUMMED = 'daily-by-model rows'
HALF_CENT = Decimal('0.005')


def refuse(why):
    print('avoided-spend: ' + why, file=sys.stderr)
    sys.exit(2)


def read(host, d, name):
    try:
        with open(os.path.join(d, name), newline='') as fh:
            rows = list(csv.DictReader(fh))
    except OSError as e:
        refuse('%s: %s' % (host, e))
    for r in rows:
        if r['cluster'] != host:
            refuse('%s: %s holds cluster %r' % (host, name, r['cluster']))
    return rows


def once(host, name, rows, *keys):
    seen = set()
    for r in rows:
        k = tuple(r[c] for c in keys)
        if k in seen:
            refuse('%s: %s has a second row for %s' % (host, name, ' '.join(k)))
        seen.add(k)
    return rows


def load(host, d, month, calendar_days):
    """{day: {class: tokens, PRICED: Decimal}} for one host, or a refusal."""
    days = {}
    for r in once(host, 'daily-tokens.csv', read(host, d, 'daily-tokens.csv'), 'day'):
        day, row = r['day'], {c: int(r[c]) for c in TOKENS}
        if day not in calendar_days:
            refuse('%s: %s is outside the days of %s' % (host, day, month))
        if row['total'] != sum(row[c] for c in CLASSES):
            refuse('%s: %s total is not the sum of the classes' % (host, day))
        days[day] = row
    models = once(host, 'daily-by-model.csv', read(host, d, 'daily-by-model.csv'), 'day', 'model')
    if any(int(r['unpriced']) for r in models):
        refuse('%s: unpriced requests, so the dollars would be short' % host)
    if {r['day'] for r in models} != set(days):
        refuse('%s: tokens and prices cover different days' % host)
    for r in models:
        days[r['day']][PRICED] = days[r['day']].get(PRICED, Decimal(0)) + Decimal(r['list_usd'])
    classes = once(host, 'by-token-class.csv', read(host, d, 'by-token-class.csv'), 'token_class')
    by_day = sum((v[PRICED] for v in days.values()), Decimal(0))
    by_class = sum((Decimal(r['list_usd']) for r in classes), Decimal(0))
    if abs(by_day - by_class) > HALF_CENT * (len(models) + len(classes)):
        refuse('%s: %s by day and %s by-token-class differ by more than rounding' % (host, by_day, by_class))
    if by_day != by_class:
        print('avoided-spend: %s: by day %s, by-token-class %s, difference %s' % (host, by_day, by_class, by_day - by_class),
              file=sys.stderr)
    return days


def cells(values):
    """The number cells of one row; None is a gap."""
    if values is None:
        return [*['gap'] * len(TOKENS), 'gap']
    return [*[values[c] for c in TOKENS], '%.2f' % values[PRICED]]


def add(rows):
    rows = list(rows)
    return {c: sum(r[c] for r in rows) for c in TOKENS + (PRICED,)} if rows else None


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--month', required=True)
    p.add_argument('--price-table', required=True)
    p.add_argument('--host', action='append', default=[])
    p.add_argument('--missing', action='append', default=[])
    a = p.parse_args()
    try:
        year, mon = (int(x) for x in a.month.split('-'))
        last = calendar.monthrange(year, mon)[1]
    except ValueError:
        refuse('month must be YYYY-MM, got %r' % a.month)
    calendar_days = ['%s-%02d' % (a.month, n) for n in range(1, last + 1)]
    hosts = {}
    for spec in a.host:
        name, sep, d = spec.partition('=')
        if not sep or name in hosts:
            refuse('--host takes NAME=DIR, each name once: %r' % spec)
        hosts[name] = load(name, d, a.month, calendar_days)
    for name in a.missing:
        if name in hosts:
            refuse('%s is both given and missing' % name)
        hosts[name] = {}
    if not hosts:
        refuse('no host named')
    out = []
    for name, days in hosts.items():
        out += [[name, day, *cells(days.get(day)), '', ''] for day in calendar_days]
    for name, days in hosts.items():
        out.append([name, 'total', *cells(add(days.values())), last - len(days), ''])
    gaps = sum(last - len(days) for days in hosts.values())
    out.append(['all', 'total', *cells(add(v for days in hosts.values() for v in days.values())), gaps,
                ' '.join(a.missing)])
    w = csv.writer(sys.stdout, lineterminator='\n')
    w.writerow(['host', 'day', *TOKENS, PRICED, 'gap_days', 'missing_hosts', 'price_table', 'summed_from'])
    w.writerows(r + [a.price_table, SUMMED] for r in out)


if __name__ == '__main__':
    main()
