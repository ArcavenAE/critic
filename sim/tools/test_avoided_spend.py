#!/usr/bin/env python3
# Tests for avoided-spend.py, over invented ledger outputs for two invented hosts. Nothing here reads a transcript, a
# real home directory or the network.
# Run: python3 -I sim/tools/test_avoided_spend.py
# The report: per host and UTC day, one identity's tokens by class and the list price of that usage, under the column
# header's stated assumption. A day or host with no rows is a gap and never a 0.
import csv, io, os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, 'avoided-spend.py')
CLASSES = ('uncached_input', 'write_5m', 'write_1h', 'read', 'output')
PRICED = 'avoided_enterprise_usd_at_list (assumes every token used on Ultra is Enterprise usage avoided)'


def write(path, header, rows):
    with open(path, 'w', newline='') as fh:
        w = csv.writer(fh, lineterminator='\n')
        w.writerow(header)
        w.writerows(rows)


def host_dir(root, name, days, by_class=None, unpriced=0, model_days=None, cluster=None, total_off=0,
             repeat=()):
    """days: {day: (five class counts, [list_usd per model])}. Writes the three files the ledger writes."""
    d = os.path.join(root, name)
    os.mkdir(d)
    cl = cluster or name
    write(os.path.join(d, 'daily-tokens.csv'), ['cluster', 'day'] + list(CLASSES) + ['total'],
          [[cl, day] + list(c) + [sum(c) + total_off] for day, (c, _) in sorted(days.items())])
    priced = model_days if model_days is not None else {day: u for day, (_, u) in days.items()}
    write(os.path.join(d, 'daily-by-model.csv'), ['cluster', 'day', 'model', 'requests', 'list_usd', 'unpriced'],
          [[cl, day, 'model-%d' % i, 1, '%.2f' % v, unpriced] for day, usd in sorted(priced.items())
           for i, v in enumerate(usd)])
    total = sum(v for u in priced.values() for v in u) if by_class is None else by_class
    write(os.path.join(d, 'by-token-class.csv'), ['cluster', 'token_class', 'requests', 'list_usd'],
          [[cl, 'input', 1, '%.2f' % total]] + [[cl, k, 1, '0.00'] for k in ('cache write', 'cache read', 'output')])
    for name_ in repeat:
        # write the named file's last row a second time
        path = os.path.join(d, name_)
        with open(path) as fh:
            last = fh.read().splitlines()[-1]
        with open(path, 'a') as fh:
            fh.write(last + '\n')
    return d


ALPHA = {'2031-02-03': ((1, 2, 3, 4, 5), [1.25, 0.50]), '2031-02-04': ((10, 20, 30, 40, 50), [2.00])}
BETA = {'2031-02-04': ((100, 200, 300, 400, 500), [4.10])}


LABEL = 'table-x, list, read 2031-01-01'


def run(hosts, missing=(), month='2031-02'):
    args = [sys.executable, '-I', SCRIPT, '--month', month, '--price-table', LABEL]
    for name, d in hosts:
        args += ['--host', '%s=%s' % (name, d)]
    for name in missing:
        args += ['--missing', name]
    return subprocess.run(args, capture_output=True, text=True)


class Report(unittest.TestCase):
    def table(self, missing=(), hosts=(('alpha', ALPHA), ('beta', BETA))):
        with tempfile.TemporaryDirectory() as root:
            p = run([(n, host_dir(root, n, days)) for n, days in hosts], missing)
        self.assertEqual(p.returncode, 0, 'report did not succeed: %s' % p.stderr)
        rows = list(csv.DictReader(io.StringIO(p.stdout)))
        self.assertTrue(rows, 'the report printed no rows')
        return rows

    def row(self, rows, host, day):
        found = [r for r in rows if r.get('host') == host and r.get('day') == day]
        self.assertEqual(len(found), 1, 'want one row for %s %s, got %d' % (host, day, len(found)))
        return found[0]

    def test_column_header_quotes_the_assumption_and_says_list(self):
        self.assertIn(PRICED, self.table()[0].keys())

    def test_a_day_prices_the_sum_of_its_models_and_keeps_its_classes(self):
        r = self.row(self.table(), 'alpha', '2031-02-03')
        self.assertEqual([r[c] for c in CLASSES] + [r['total'], r[PRICED]], ['1', '2', '3', '4', '5', '15', '1.75'])

    def test_every_day_of_the_month_prints_and_a_day_with_no_rows_is_a_gap_never_zero(self):
        rows = self.table()
        self.assertEqual(sum(1 for r in rows if r['host'] == 'beta' and r['day'] != 'total'), 28)
        r = self.row(rows, 'beta', '2031-02-03')
        self.assertEqual({r[c] for c in CLASSES + ('total', PRICED)}, {'gap'})

    def test_host_and_all_host_totals_are_the_sums_of_the_day_rows(self):
        rows = self.table()
        a = self.row(rows, 'alpha', 'total')
        self.assertEqual((a['read'], a['total'], a[PRICED], a['gap_days']), ('44', '165', '3.75', '26'))
        t = self.row(rows, 'all', 'total')
        self.assertEqual((t['read'], t['total'], t[PRICED], t['gap_days']), ('444', '1665', '7.85', '53'))

    def test_a_missing_host_is_all_gaps_and_the_all_total_says_it_is_incomplete(self):
        rows = self.table(missing=['gamma'])
        self.assertEqual(self.row(rows, 'gamma', 'total')[PRICED], 'gap')
        self.assertEqual(self.row(rows, 'gamma', '2031-02-04')['read'], 'gap')
        self.assertEqual([r['host'] for r in rows if r['day'] == 'total'], ['alpha', 'beta', 'gamma', 'all'])
        self.assertEqual(self.row(rows, 'all', 'total')['missing_hosts'], 'gamma')


    def test_a_day_with_rows_worth_nothing_prints_zero_dollars_and_not_a_gap(self):
        days = dict(ALPHA, **{'2031-02-05': ((0, 0, 0, 7, 0), [0.00])})
        r = self.row(self.table(hosts=(('alpha', days),)), 'alpha', '2031-02-05')
        self.assertEqual((r['read'], r['uncached_input'], r[PRICED]), ('7', '0', '0.00'))

    def test_every_row_carries_the_price_table_and_how_the_dollars_were_summed(self):
        for r in self.table():
            self.assertEqual((r.get('price_table'), r.get('summed_from')), (LABEL, 'daily-by-model rows'))


class Rounding(unittest.TestCase):
    # ALPHA has 3 priced model rows and 4 class rows, each rounded to the cent, so rounding explains a gap between
    # the two ways of at most 7 half cents (0.035). The model rows sum to 3.75.
    def run_with(self, class_total):
        with tempfile.TemporaryDirectory() as root:
            return run([('alpha', host_dir(root, 'alpha', ALPHA, by_class=class_total))])

    def test_a_gap_rounding_can_explain_is_accepted_and_the_row_sum_prints(self):
        for class_total in (3.78, 3.72):
            p = self.run_with(class_total)
            self.assertEqual(p.returncode, 0, p.stderr)
            rows = list(csv.DictReader(io.StringIO(p.stdout)))
            self.assertEqual([r[PRICED] for r in rows if r['host'] == 'all'], ['3.75'])

    def test_a_gap_rounding_cannot_explain_is_refused(self):
        for class_total in (3.79, 3.71):
            p = self.run_with(class_total)
            self.assertEqual(p.returncode, 2, 'want a refusal at %s, got rc %d' % (class_total, p.returncode))
            self.assertIn('by-token-class', p.stderr)

    def test_a_difference_between_the_two_ways_is_said_on_stderr(self):
        p = self.run_with(3.78)
        self.assertIn('alpha: by day 3.75, by-token-class 3.78, difference -0.03', p.stderr)

    def test_no_difference_says_nothing(self):
        p = self.run_with(3.75)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(p.stdout, 'the report printed nothing')
        self.assertEqual(p.stderr, '')


class Refusals(unittest.TestCase):
    def refused(self, say, **kw):
        with tempfile.TemporaryDirectory() as root:
            p = run([('alpha', host_dir(root, 'alpha', ALPHA, **kw))])
        self.assertEqual(p.returncode, 2, 'want a refusal (%s), got rc %d' % (say, p.returncode))
        self.assertIn(say, p.stderr)
        self.assertEqual(p.stdout, '', 'a refused run prints no table')

    def test_the_second_way_of_pricing_disagrees(self):
        self.refused('by-token-class', by_class=9.99)

    def test_an_unpriced_request(self):
        self.refused('unpriced', unpriced=1)

    def test_tokens_and_prices_cover_different_days(self):
        self.refused('different days', model_days={'2031-02-03': [3.75]})

    def test_the_files_are_another_host_s(self):
        self.refused('cluster', cluster='beta')

    def test_a_total_that_is_not_the_sum_of_the_classes(self):
        self.refused('total', total_off=1)

    def test_a_second_row_for_one_day_and_model(self):
        self.refused('second row', repeat=('daily-by-model.csv',))

    def test_a_second_row_for_one_token_class(self):
        self.refused('second row', repeat=('by-token-class.csv',))

    def test_a_day_the_month_does_not_have(self):
        for bad in ('2031-02-30', '2031-02-3'):
            with tempfile.TemporaryDirectory() as root:
                p = run([('alpha', host_dir(root, 'alpha', dict(ALPHA, **{bad: ((1, 0, 0, 0, 0), [0.25])})))])
            self.assertEqual(p.returncode, 2, 'want a refusal for %s, got rc %d' % (bad, p.returncode))
            self.assertIn('outside', p.stderr)

    def test_a_day_outside_the_month(self):
        with tempfile.TemporaryDirectory() as root:
            p = run([('alpha', host_dir(root, 'alpha', ALPHA))], month='2031-03')
        self.assertEqual(p.returncode, 2, 'want a refusal, got rc %d' % p.returncode)
        self.assertIn('outside', p.stderr)


if __name__ == '__main__':
    unittest.main()
