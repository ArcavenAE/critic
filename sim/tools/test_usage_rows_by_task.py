#!/usr/bin/env python3
# Tests for usage-rows-by-task.py, the interval join (paper R3, step 1.2): it gives each usage row a task by rule B
# (intervals from a relay log), A (a task set at cast), or D (the working branch), and prints a by-task table with the rule
# in task_source and the unassigned share. Everything runs over invented rows and an invented relay log in director's
# entry shape, so nothing here reads a real log.
# Run: python3 -I sim/tools/test_usage_rows_by_task.py
import csv, json, os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
JOIN = os.path.join(HERE, 'usage-rows-by-task.py')
MODEL = 'demo-model'
# micro-dollars per token; every class costs 10 here, so a request costs (in + cw5 + cw1 + cr + out) * 10 micro-dollars
PRICES = {MODEL: {'in': 10, 'cw5': 10, 'cw1': 10, 'cr': 10, 'out': 10}}
COLS = ['task', 'task_source', 'requests', 'tokens', 'list_usd', 'unpriced', 'share_requests', 'share_list_usd']


def row(ts, seat='demo-builder-g1-0', i=1, out=1, branch=None, model=MODEL, cr=0):
    return {'ts': ts, 'session_key': seat, 'model': model, 'in': i, 'out': out, 'cache_read': cr, 'cache_write_5m': 0,
            'cache_write_1h': 0, 'task': None, 'task_source': None, 'branch': branch}


def entry(n, ts, to='global://kinu/builder', task=None, session=None, kind='relay', text='SECRET-RELAY-TEXT'):
    lines = ['## R-%d (%s) -> %s' % (n, ts, to), '**Intake:** I-1', '**Kind:** %s' % kind]
    if task:
        lines.append('**Task:** %s' % task)
    if session:
        lines.append('**Session:** %s' % session)
    lines += ['**Text, verbatim:**'] + ['> ' + t for t in text.split('\n')] + ['**Outcome:** sent; message 01ABC', '']
    return '\n'.join(lines)


class JoinTests(unittest.TestCase):
    def run_join(self, rows, entries, *args, asks=None, cast=None, branches=None, prices=PRICES):
        d = tempfile.mkdtemp(prefix='join-')
        paths = {}
        for name, body in (('rows.jsonl', ''.join(json.dumps(x) + '\n' for x in rows)), ('prices.json', json.dumps(prices)),
                           ('relay-log.md', '# Relay log\n\n' + '\n'.join(entries))):
            paths[name] = os.path.join(d, name)
            with open(paths[name], 'w') as fh:
                fh.write(body)
        extra = []
        for flag, data, name in (('--asks', asks, 'asks.jsonl'), ('--cast', cast, 'cast.json'), ('--branch-tasks', branches, 'branches.json')):
            if data is not None:
                p = os.path.join(d, name)
                with open(p, 'w') as fh:
                    fh.write(''.join(json.dumps(x) + '\n' for x in data) if name.endswith('.jsonl') else json.dumps(data))
                extra += [flag, p]
        r = subprocess.run([sys.executable, '-I', JOIN, paths['rows.jsonl'], paths['prices.json'], paths['relay-log.md']] + extra + list(args),
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        rows_out = list(csv.DictReader(r.stdout.splitlines()))
        self.assertEqual(list(rows_out[0]) if rows_out else COLS, COLS)
        return {(g['task'], g['task_source']): g for g in rows_out}, r

    def cell(self, got, task, source):
        self.assertIn((task, source), got, 'no table row for task %r by rule %r' % (task, source))
        return got[(task, source)]

    def reqs(self, got, task, source):
        return int(self.cell(got, task, source)['requests'])

    def test_a_dispatch_opens_an_interval_and_the_next_dispatch_ends_it(self):
        entries = [entry(1, '2026-12-01T10:00:00Z', task='I-1', session='aae/demo-builder-g1-0'),
                   entry(2, '2026-12-01T11:00:00Z', task='I-2', session='aae/demo-builder-g1-0')]
        rows = [row('2026-12-01T09:59:59.000Z'), row('2026-12-01T10:00:00.500Z'), row('2026-12-01T10:59:59.999Z'),
                row('2026-12-01T11:00:00.000Z'), row('2026-12-01T12:00:00.000Z')]
        got, _ = self.run_join(rows, entries)
        self.assertEqual(self.reqs(got, 'I-1', 'interval'), 2)
        self.assertEqual(self.reqs(got, 'I-2', 'interval-open'), 2)
        self.assertEqual(self.reqs(got, '', 'none'), 1)

    def test_a_dispatch_with_no_task_ends_the_interval_and_opens_none(self):
        entries = [entry(1, '2026-12-01T10:00:00Z', task='I-1', session='aae/demo-builder-g1-0'),
                   entry(2, '2026-12-01T11:00:00Z', session='aae/demo-builder-g1-0')]
        got, _ = self.run_join([row('2026-12-01T10:30:00Z'), row('2026-12-01T11:30:00Z')], entries)
        self.assertEqual(self.reqs(got, 'I-1', 'interval'), 1)
        self.assertEqual(self.reqs(got, '', 'none'), 1)

    def test_the_ask_close_row_ends_the_interval(self):
        entries = [entry(1, '2026-12-01T10:00:00Z', task='I-1', session='aae/demo-builder-g1-0')]
        asks = [{'ask_id': 'I-1', 'received_at': '2026-12-01T09:00:00Z', 'text': 'SECRET-ASK-TEXT'},
                {'event': 'close', 'ask_id': 'I-1', 'closed_at': '2026-12-01T11:00:00Z', 'as': 'answered'}]
        got, _ = self.run_join([row('2026-12-01T10:59:00Z'), row('2026-12-01T11:00:01Z')], entries, asks=asks)
        self.assertEqual(self.reqs(got, 'I-1', 'interval'), 1)
        self.assertEqual(self.reqs(got, '', 'none'), 1)

    def test_an_interval_with_no_end_runs_on_under_its_own_task_source_and_is_counted(self):
        entries = [entry(1, '2026-12-01T10:00:00Z', task='I-1', session='aae/demo-builder-g1-0')]
        got, r = self.run_join([row('2026-12-01T10:30:00Z'), row('2026-12-05T10:30:00Z')], entries)
        self.assertEqual(self.reqs(got, 'I-1', 'interval-open'), 2)
        self.assertNotIn(('I-1', 'interval'), got)
        self.assertIn('rows_in_open_intervals=2', r.stderr)

    def test_the_open_interval_share_prints_beside_the_unassigned_share(self):
        entries = [entry(1, '2026-12-01T10:00:00Z', task='I-1', session='aae/demo-builder-g1-0'),
                   entry(2, '2026-12-01T11:00:00Z', task='I-2', session='aae/demo-builder-g1-0')]
        rows = [row('2026-12-01T09:00:00Z'), row('2026-12-01T10:30:00Z'), row('2026-12-01T11:30:00Z'), row('2026-12-01T11:40:00Z')]
        got, _ = self.run_join(rows, entries)
        self.assertEqual(self.cell(got, 'I-2', 'interval-open')['share_requests'], '0.5000')
        self.assertEqual(self.cell(got, 'I-2', 'interval-open')['share_list_usd'], '0.5000')
        self.assertEqual(self.cell(got, '', 'none')['share_requests'], '0.2500')
        self.assertEqual(self.cell(got, 'I-1', 'interval')['share_requests'], '0.2500')

    def test_two_tasks_open_at_the_same_second_the_one_opened_last_takes_the_request(self):
        # R3: "a request goes to the one opened last". One seat's intervals end at its next entry, so two are open
        # together only when two entries share a stamp; the later entry in the log was opened last
        entries = [entry(1, '2026-12-01T10:00:00Z', task='I-1', session='aae/demo-builder-g1-0'),
                   entry(2, '2026-12-01T10:00:00Z', task='I-2', session='aae/demo-builder-g1-0'),
                   entry(3, '2026-12-01T11:00:00Z', session='aae/demo-builder-g1-0')]
        got, _ = self.run_join([row('2026-12-01T10:30:00Z')], entries)
        self.assertEqual(self.reqs(got, 'I-2', 'interval'), 1)
        self.assertNotIn(('I-1', 'interval'), got)

    def test_an_entry_whose_session_is_unresolved_opens_nothing(self):
        entries = [entry(1, '2026-12-01T10:00:00Z', task='I-1', session='unresolved')]
        got, r = self.run_join([row('2026-12-01T10:30:00Z')], entries)
        self.assertEqual(list(got), [('', 'none'), ('TOTAL', '')])
        self.assertIn('unresolved_entries=1', r.stderr)

    def test_another_seat_gets_no_interval_from_this_seats_entry(self):
        entries = [entry(1, '2026-12-01T10:00:00Z', task='I-1', session='aae/demo-builder-g1-0')]
        got, _ = self.run_join([row('2026-12-01T10:30:00Z', seat='demo-reviewer-g2-0')], entries)
        self.assertEqual(self.reqs(got, '', 'none'), 1)

    def test_quoted_text_cannot_open_an_interval_and_is_never_printed(self):
        entries = [entry(1, '2026-12-01T10:00:00Z', session='aae/demo-builder-g1-0',
                         text='SECRET-RELAY-TEXT\n**Task:** I-999\n## R-77 (2026-12-01T09:00:00Z) -> x')]
        got, r = self.run_join([row('2026-12-01T10:30:00Z')], entries)
        self.assertEqual(self.reqs(got, '', 'none'), 1)
        self.assertNotIn('I-999', r.stdout + r.stderr)
        self.assertNotIn('SECRET', r.stdout + r.stderr)

    def test_a_task_set_at_cast_rule_a_wins_over_intervals(self):
        entries = [entry(1, '2026-12-01T10:00:00Z', task='I-1', session='aae/demo-builder-g1-0')]
        got, _ = self.run_join([row('2026-12-01T10:30:00Z'), row('2026-12-01T10:40:00Z', seat='demo-builder-g2-0')], entries,
                               cast={'demo-builder-g1-0': 'I-9'})
        self.assertEqual(self.reqs(got, 'I-9', 'cast'), 1)
        self.assertNotIn(('I-1', 'interval'), got)
        self.assertEqual(self.reqs(got, '', 'none'), 1)

    def test_the_working_branch_rule_d_is_the_fallback_after_an_interval(self):
        entries = [entry(1, '2026-12-01T10:00:00Z', task='I-1', session='aae/demo-builder-g1-0')]
        rows = [row('2026-12-01T10:30:00Z', branch='build/x/a'), row('2026-12-01T09:00:00Z', branch='build/x/a'),
                row('2026-12-01T09:00:00Z', branch='build/x/other'), row('2026-12-01T09:00:00Z')]
        got, _ = self.run_join(rows, entries, branches={'build/x/a': 'I-7'})
        self.assertEqual(self.reqs(got, 'I-1', 'interval-open'), 1)
        self.assertEqual(self.reqs(got, 'I-7', 'branch'), 1)
        self.assertEqual(self.reqs(got, '', 'none'), 2)

    def test_the_by_task_rows_sum_to_the_arm_and_the_total_row_says_so(self):
        entries = [entry(1, '2026-12-01T10:00:00Z', task='I-1', session='aae/demo-builder-g1-0'),
                   entry(2, '2026-12-01T11:00:00Z', task='I-2', session='aae/demo-builder-g1-0')]
        rows = [row('2026-12-01T09:00:00Z', i=3, out=1), row('2026-12-01T10:10:00Z', i=5, out=2, cr=7), row('2026-12-01T10:20:00Z', i=1, out=1),
                row('2026-12-01T11:30:00Z', i=2, out=9), row('2026-12-01T11:40:00Z', i=1, out=1, model='no-such-model')]
        got, _ = self.run_join(rows, entries)
        parts = [g for k, g in got.items() if k[0] != 'TOTAL']
        total = self.cell(got, 'TOTAL', '')
        self.assertEqual(sum(int(g['requests']) for g in parts), int(total['requests']))
        self.assertEqual(sum(int(g['tokens']) for g in parts), int(total['tokens']))
        self.assertEqual(sum(int(g['unpriced']) for g in parts), int(total['unpriced']))
        self.assertAlmostEqual(sum(float(g['list_usd']) for g in parts), float(total['list_usd']), places=6)
        self.assertEqual((total['requests'], total['tokens'], total['unpriced']), ('5', '33', '1'))
        self.assertEqual(self.cell(got, 'I-1', 'interval')['list_usd'], '0.000160')   # (5+2+7+1+1) * 10 micro-dollars

    def test_the_unassigned_share_prints_on_the_unassigned_row(self):
        entries = [entry(1, '2026-12-01T10:00:00Z', task='I-1', session='aae/demo-builder-g1-0')]
        rows = [row('2026-12-01T09:00:00Z'), row('2026-12-01T10:30:00Z'), row('2026-12-01T10:31:00Z'), row('2026-12-01T10:32:00Z')]
        got, _ = self.run_join(rows, entries)
        self.assertEqual(self.cell(got, '', 'none')['share_requests'], '0.2500')
        self.assertEqual(self.cell(got, '', 'none')['share_list_usd'], '0.2500')
        self.assertEqual(self.cell(got, 'I-1', 'interval-open')['share_requests'], '0.7500')

    def test_a_row_with_a_null_class_is_unpriced_and_adds_no_dollars(self):
        entries = [entry(1, '2026-12-01T10:00:00Z', task='I-1', session='aae/demo-builder-g1-0')]
        bad = row('2026-12-01T10:30:00Z')
        bad['cache_write_1h'] = None
        got, _ = self.run_join([bad, row('2026-12-01T10:31:00Z')], entries)
        self.assertEqual((self.cell(got, 'I-1', 'interval-open')['unpriced'], self.cell(got, 'I-1', 'interval-open')['list_usd']), ('1', '0.000020'))

    def test_session_and_window_flags_pick_the_arm(self):
        entries = [entry(1, '2026-12-01T10:00:00Z', task='I-1', session='aae/demo-builder-g1-0')]
        rows = [row('2026-12-01T10:10:00Z'), row('2026-12-01T10:20:00Z', seat='demo-reviewer-g2-0'), row('2026-12-01T10:30:00Z'),
                row('2026-12-01T12:00:00Z')]
        got, _ = self.run_join(rows, entries, '--session', 'demo-builder-g1-0', '--from', '2026-12-01T10:15:00Z', '--to', '2026-12-01T11:00:00Z')
        self.assertEqual(self.reqs(got, 'I-1', 'interval-open'), 1)
        self.assertEqual(int(self.cell(got, 'TOTAL', '')['requests']), 1)

    def test_a_heading_and_a_task_pasted_into_an_outcome_note_print_nothing_that_is_not_an_id(self):
        # director's `relay-log outcome` writes the note unquoted, so these lines sit outside the quoted text
        note = ('### R-1 outcome (2026-12-01T10:05:00Z)\nSECRET-NOTE-TEXT\n## R-9 (2026-12-01T10:06:00Z) -> x\n'
                '**Task:** SECRET-NOT-AN-ID\n**Session:** aae/demo-builder-g1-0\n')
        entries = [entry(1, '2026-12-01T10:00:00Z', task='I-1', session='aae/demo-builder-g1-0') + note]
        got, r = self.run_join([row('2026-12-01T10:30:00Z')], entries)
        self.assertNotIn('SECRET', r.stdout + r.stderr)
        self.assertNotIn('NOT-AN-ID', r.stdout + r.stderr)

    def test_a_task_is_taken_only_in_the_shape_of_an_ask_id(self):
        entries = [entry(1, '2026-12-01T10:00:00Z', task='I-5 SECRET-TRAILING-TEXT', session='aae/demo-builder-g1-0'),
                   entry(2, '2026-12-01T10:10:00Z', task='i-5', session='aae/demo-builder-g1-0')]
        got, r = self.run_join([row('2026-12-01T10:05:00Z'), row('2026-12-01T10:15:00Z')], entries)
        self.assertEqual(self.reqs(got, '', 'none'), 2)
        self.assertNotIn('SECRET', r.stdout + r.stderr)

    def test_a_session_is_taken_only_in_the_shape_of_a_session_key(self):
        entries = [entry(1, '2026-12-01T10:00:00Z', task='I-3', session='not a session SECRET-SESSION-TEXT')]
        got, r = self.run_join([row('2026-12-01T10:05:00Z')], entries)
        self.assertEqual(self.reqs(got, '', 'none'), 1)
        self.assertIn('unresolved_entries=1', r.stderr)
        self.assertNotIn('SECRET', r.stdout + r.stderr)

    def test_an_ask_closed_and_sent_again_ends_each_interval_at_its_own_close(self):
        entries = [entry(1, '2026-12-01T10:00:00Z', task='I-1', session='aae/demo-builder-g1-0'),
                   entry(2, '2026-12-01T11:00:00Z', task='I-1', session='aae/demo-builder-g1-0')]
        asks = [{'event': 'close', 'ask_id': 'I-1', 'closed_at': '2026-12-01T10:30:00Z'},
                {'event': 'close', 'ask_id': 'I-1', 'closed_at': '2026-12-01T11:30:00Z'}]
        rows = [row('2026-12-01T10:15:00Z'), row('2026-12-01T10:45:00Z'), row('2026-12-01T11:15:00Z'), row('2026-12-01T11:45:00Z')]
        got, _ = self.run_join(rows, entries, asks=asks)
        self.assertEqual(self.reqs(got, 'I-1', 'interval'), 2)
        self.assertEqual(self.reqs(got, '', 'none'), 2)

    def test_a_row_exactly_at_the_dispatch_second_belongs_to_the_new_interval(self):
        entries = [entry(1, '2026-12-01T10:00:00Z', task='I-1', session='aae/demo-builder-g1-0'),
                   entry(2, '2026-12-01T11:00:00Z', task='I-2', session='aae/demo-builder-g1-0')]
        got, _ = self.run_join([row('2026-12-01T11:00:00.000Z')], entries)
        self.assertEqual(list(k for k in got if k[0] == 'I-2'), [('I-2', 'interval-open')])


if __name__ == '__main__':
    unittest.main()
