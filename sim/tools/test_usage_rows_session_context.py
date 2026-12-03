#!/usr/bin/env python3
# Tests for usage-rows-session-context.py (aae-orc-p561b, part 2): a query over the usage rows that prints, per role, the
# context at a session's first request (C7), its peak (C3) and its last request (C5, the stated proxy for handoff), each as
# n, median, p25 and p75. Invented rows only. Run: python3 -I sim/tools/test_usage_rows_session_context.py
import csv, json, os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, 'usage-rows-session-context.py')
COLS = ['role', 'item', 'unit', 'n', 'median', 'p25', 'p75', 'note']
START = 'C7 context at the first request of a session'
PEAK = 'C3 peak context of a session'
LAST = 'C5 context at the last request of a session (handoff proxy)'
FIX = 'C5 fix rate of the session PRs'


def row(sid, ts, ctx=None, role='builder', i=None, cr=0, cw5=0, cw1=0, cls='main', error=False, model='demo-model'):
    """One request. ctx is the whole prompt side; unless a class is given it all sits in cache_read."""
    if i is None and ctx is not None and not (cr or cw5 or cw1):
        i, cr = 0, ctx
    return {'schema': 'critic.usage-row/1', 'harness_session_id': sid, 'session_key': 'seat-' + sid, 'seat': 'demo-seat',
            'role': role, 'ts': ts, 'model': model, 'in': i, 'cache_read': cr, 'cache_write_5m': cw5, 'cache_write_1h': cw1,
            'out': 5, 'source_class': cls, 'error': error}


def go(rows, *args):
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, 'rows.jsonl')
        with open(p, 'w') as fh:
            fh.write(''.join(json.dumps(x) + '\n' for x in rows))
        r = subprocess.run([sys.executable, '-I', SCRIPT, p] + list(args), capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    out = list(csv.DictReader(r.stdout.splitlines()))
    return out, r


def cell(rows, role, item):
    hit = [x for x in rows if x['role'] == role and x['item'] == item]
    assert len(hit) == 1, 'no single row for role %r item %r; got %s' % (role, item, [(x['role'], x['item']) for x in rows])
    return hit[0]


class T(unittest.TestCase):
    def test_start_peak_last_per_role(self):
        rows = [row('a', '2026-11-01T10:00:00Z', 100), row('a', '2026-11-01T10:01:00Z', 300), row('a', '2026-11-01T10:02:00Z', 200),
                row('b', '2026-11-01T11:00:00Z', 50), row('b', '2026-11-01T11:01:00Z', 50), row('b', '2026-11-01T11:02:00Z', 400)]
        out, _ = go(rows)
        got = {k: (cell(out, 'builder', k)['n'], cell(out, 'builder', k)['median'], cell(out, 'builder', k)['p25'],
                   cell(out, 'builder', k)['p75']) for k in (START, PEAK, LAST)}
        self.assertEqual(got, {START: ('2', '75', '62.5', '87.5'), PEAK: ('2', '350', '325', '375'),
                               LAST: ('2', '300', '250', '350')})

    def test_header_has_no_session_or_seat(self):
        out, r = go([row('a', '2026-11-01T10:00:00Z', 100)])
        self.assertTrue(out, 'no rows printed')
        self.assertEqual(list(out[0]), COLS)
        self.assertNotIn('seat-a', r.stdout)
        self.assertNotIn('demo-seat', r.stdout)

    def test_context_is_every_prompt_class(self):
        out, _ = go([row('a', '2026-11-01T10:00:00Z', i=7, cr=100, cw5=20, cw1=3)])
        self.assertEqual(cell(out, 'builder', PEAK)['median'], '130')

    def test_ordered_by_time_not_by_file_order(self):
        rows = [row('a', '2026-11-01T10:02:00Z', 200), row('a', '2026-11-01T10:00:00Z', 100), row('a', '2026-11-01T10:01:00Z', 300)]
        out, _ = go(rows)
        self.assertEqual((cell(out, 'builder', START)['median'], cell(out, 'builder', LAST)['median']), ('100', '200'))

    def test_subagent_and_error_rows_are_left_out(self):
        rows = [row('a', '2026-11-01T10:00:00Z', 100), row('a', '2026-11-01T10:01:00Z', 9000, cls='subagent'),
                row('a', '2026-11-01T10:02:00Z', 9000, error=True), row('a', '2026-11-01T10:03:00Z', 150)]
        out, _ = go(rows)
        self.assertEqual((cell(out, 'builder', PEAK)['median'], cell(out, 'builder', LAST)['median']), ('150', '150'))

    def test_a_missing_class_is_never_read_as_zero(self):
        rows = [row('a', '2026-11-01T10:00:00Z', 100), row('a', '2026-11-01T10:01:00Z', 500, i=None, cr=500)]
        rows[1]['cache_write_5m'] = None
        out, r = go(rows)
        self.assertEqual((cell(out, 'builder', PEAK)['median'], cell(out, 'builder', LAST)['median']), ('100', '100'))
        self.assertIn('rows_skipped_null=1', r.stderr)

    def test_each_of_the_four_classes_when_null_skips_the_row(self):
        for cls in ('in', 'cache_read', 'cache_write_5m', 'cache_write_1h'):
            bad = row('a', '2026-11-01T10:01:00Z', i=1, cr=900, cw5=0, cw1=0)
            bad[cls] = None
            out, r = go([row('a', '2026-11-01T10:00:00Z', 100), bad])
            self.assertEqual(cell(out, 'builder', PEAK)['median'], '100', cls)
            self.assertIn('rows_skipped_null=1', r.stderr, cls)

    def test_a_null_first_request_leaves_the_next_row_as_the_start(self):
        bad = row('a', '2026-11-01T10:00:00Z', i=1, cr=900)
        bad['cache_write_1h'] = None
        out, r = go([bad, row('a', '2026-11-01T10:01:00Z', 120), row('a', '2026-11-01T10:02:00Z', 200)])
        self.assertEqual((cell(out, 'builder', START)['median'], cell(out, 'builder', PEAK)['median']), ('120', '200'))
        self.assertIn('rows_skipped_null=1', r.stderr)

    def test_a_session_whose_only_row_is_null_is_not_a_session(self):
        bad = row('a', '2026-11-01T10:00:00Z', i=1, cr=900)
        bad['in'] = None
        out, r = go([bad, row('b', '2026-11-01T10:00:00Z', 100)])
        for item in (START, PEAK, LAST):
            c = cell(out, 'builder', item)
            self.assertEqual((c['n'], c['median']), ('1', '100'), item)
        self.assertIn('rows_skipped_null=1', r.stderr)

    def test_n_counts_sessions_not_requests(self):
        rows = [row('a', '2026-11-01T10:0%d:00Z' % k, 100 + k) for k in range(4)] + [row('b', '2026-11-01T11:00:00Z', 50)]
        out, _ = go(rows)
        self.assertEqual([cell(out, 'builder', k)['n'] for k in (START, PEAK, LAST)], ['2', '2', '2'])

    def _nulled(self, ts, sid='a'):
        bad = row(sid, ts, i=1, cr=900)
        bad['cache_write_5m'] = None
        return bad

    def test_stderr_counts_sessions_whose_start_moved(self):
        rows = [self._nulled('2026-11-01T10:00:00Z'), row('a', '2026-11-01T10:01:00Z', 120), row('a', '2026-11-01T10:02:00Z', 200)]
        _, r = go(rows)
        self.assertIn('sessions_start_moved=1', r.stderr)
        self.assertIn('sessions_last_moved=0', r.stderr)

    def test_stderr_counts_sessions_whose_last_request_moved(self):
        rows = [row('a', '2026-11-01T10:00:00Z', 100), row('a', '2026-11-01T10:01:00Z', 120), self._nulled('2026-11-01T10:02:00Z')]
        _, r = go(rows)
        self.assertIn('sessions_start_moved=0', r.stderr)
        self.assertIn('sessions_last_moved=1', r.stderr)

    def test_a_null_in_the_middle_moves_neither(self):
        rows = [row('a', '2026-11-01T10:00:00Z', 100), self._nulled('2026-11-01T10:01:00Z'), row('a', '2026-11-01T10:02:00Z', 120)]
        _, r = go(rows)
        self.assertIn('rows_skipped_null=1', r.stderr)
        self.assertIn('sessions_start_moved=0', r.stderr)
        self.assertIn('sessions_last_moved=0', r.stderr)

    def test_moved_counts_are_per_session_and_a_session_with_no_usable_row_is_not_one(self):
        rows = [self._nulled('2026-11-01T10:00:00Z', 'a'), self._nulled('2026-11-01T10:01:00Z', 'a'), row('a', '2026-11-01T10:02:00Z', 100),
                self._nulled('2026-11-01T11:00:00Z', 'b'), self._nulled('2026-11-01T11:01:00Z', 'b'),
                row('c', '2026-11-01T12:00:00Z', 100), self._nulled('2026-11-01T12:01:00Z', 'c')]
        _, r = go(rows)
        self.assertIn('rows_skipped_null=5', r.stderr)
        self.assertIn('sessions_start_moved=1', r.stderr)
        self.assertIn('sessions_last_moved=1', r.stderr)

    def test_roles_are_separate_and_a_session_with_no_seat_has_its_own_label(self):
        rows = [row('a', '2026-11-01T10:00:00Z', 100, role='builder'), row('b', '2026-11-01T10:00:00Z', 900, role='reviewer'),
                row('c', '2026-11-01T10:00:00Z', 40, role=None)]
        out, _ = go(rows)
        self.assertEqual(cell(out, 'builder', PEAK)['median'], '100')
        self.assertEqual(cell(out, 'reviewer', PEAK)['median'], '900')
        self.assertEqual(cell(out, '(no seat name)', PEAK)['median'], '40')

    def test_roles_filter(self):
        rows = [row('a', '2026-11-01T10:00:00Z', 100, role='builder'), row('b', '2026-11-01T10:00:00Z', 900, role='reviewer')]
        out, _ = go(rows, '--role', 'reviewer')
        self.assertEqual({x['role'] for x in out if x['item'] == PEAK}, {'reviewer'})

    def test_fix_rate_half_says_it_is_not_measurable(self):
        out, _ = go([row('a', '2026-11-01T10:00:00Z', 100)])
        fx = cell(out, 'all', FIX)
        self.assertEqual((fx['n'], fx['median'], fx['p25'], fx['p75']), ('n/a', 'n/a', 'n/a', 'n/a'))
        self.assertIn('not measurable until 1.5 (aae-orc-ltm2d)', fx['note'])

    def test_handoff_proxy_and_unit_are_stated(self):
        out, _ = go([row('a', '2026-11-01T10:00:00Z', 100)])
        last = cell(out, 'builder', LAST)
        self.assertEqual(last['unit'], 'tokens')
        self.assertIn('last request of the session', last['note'])
        self.assertIn('not a share of the window', last['note'])

    def test_a_role_with_no_usable_row_prints_n_zero(self):
        out, _ = go([row('a', '2026-11-01T10:00:00Z', 100, error=True)])
        self.assertEqual(cell(out, 'builder', PEAK)['n'], '0')
        self.assertEqual(cell(out, 'builder', PEAK)['median'], 'n/a')


if __name__ == '__main__':
    unittest.main()
