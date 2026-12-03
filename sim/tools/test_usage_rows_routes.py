#!/usr/bin/env python3
# Tests for the route rules of usage-rows-by-task.py (aae-orc-r3l7r, paper R3): a worker seat's requests take their task from the
# supervisor's route ledger. A route row that carries `task` and `session` is exact (task_source `route`); an older row is matched by
# seat from `routed_to` and gives its `ask_id` (task_source `route-ask`, ask grain). Everything runs over invented rows and an
# invented ledger in the shapes the real one mixes, so nothing here reads a real ledger.
# Run: python3 -I sim/tools/test_usage_rows_routes.py
import csv, json, os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
JOIN = os.path.join(HERE, 'usage-rows-by-task.py')
MODEL = 'demo-model'
PRICES = {MODEL: {'in': 10, 'cw5': 10, 'cw1': 10, 'cr': 10, 'out': 10}}
SEAT = 'arcaven-kinu-builder-g1-0'
COLS = ['task', 'task_source', 'requests', 'tokens', 'list_usd', 'unpriced', 'share_requests', 'share_list_usd']


def row(ts, seat=SEAT, branch=None):
    return {'ts': ts, 'session_key': seat, 'model': MODEL, 'in': 1, 'out': 1, 'cache_read': 0, 'cache_write_5m': 0,
            'cache_write_1h': 0, 'task': None, 'task_source': None, 'branch': branch}


def route(ts, ask='I-1', to='builder@g1-0', task=None, session=None, **more):
    r = {'record': 'supervisor/route-record@1', 'ask_id': ask, 'routed_to': to, 'routed_at': ts, 'rule': 'SECRET-RULE-TEXT'}
    if task is not None:
        r['task'] = task
    if session is not None:
        r['session'] = session
    r.update(more)
    return r


def entry(ts, task, session):
    return '\n'.join(['## R-1 (%s) -> global://kinu/builder' % ts, '**Intake:** I-1', '**Kind:** relay', '**Task:** %s' % task,
                      '**Session:** %s' % session, '**Text, verbatim:**', '> x', '**Outcome:** sent', ''])


class RouteTests(unittest.TestCase):
    def run_join(self, rows, ledger, *args, use_ledger=True, entries=(), cast=None, branches=None, raw_ledger=None, prefix='arcaven-kinu-',
                 closes=None):
        d = tempfile.mkdtemp(prefix='route-')
        p = lambda n: os.path.join(d, n)
        with open(p('rows.jsonl'), 'w') as fh:
            fh.write(''.join(json.dumps(x) + '\n' for x in rows))
        with open(p('prices.json'), 'w') as fh:
            json.dump(PRICES, fh)
        with open(p('relay-log.md'), 'w') as fh:
            fh.write('# Relay log\n\n' + '\n'.join(entries))
        with open(p('routes.jsonl'), 'w') as fh:
            fh.write(raw_ledger if raw_ledger is not None else ''.join(json.dumps(x) + '\n' for x in ledger))
        extra = ['--routes', p('routes.jsonl')] if use_ledger else []
        if use_ledger and prefix:
            extra += ['--route-prefix', prefix]
        # closes: None bounds every route with a far close of its ask, so a test that is not about the end reads a bounded route;
        # a list is the exact set of close rows; the empty list leaves routes with no end
        if closes is None:
            closes = [{'event': 'close', 'ask_id': r['ask_id'], 'closed_at': '2026-12-31T00:00:00Z'}
                      for r in (ledger or []) if isinstance(r.get('ask_id'), str)]
        with open(p('asks.jsonl'), 'w') as fh:
            fh.write(''.join(json.dumps(x) + '\n' for x in closes))
        extra += ['--asks', p('asks.jsonl')]
        for flag, data, name in (('--cast', cast, 'cast.json'), ('--branch-tasks', branches, 'branches.json')):
            if data is not None:
                with open(p(name), 'w') as fh:
                    json.dump(data, fh)
                extra += [flag, p(name)]
        r = subprocess.run([sys.executable, '-I', JOIN, p('rows.jsonl'), p('prices.json'), p('relay-log.md')] + extra + list(args),
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = list(csv.DictReader(r.stdout.splitlines()))
        self.assertEqual(list(out[0]) if out else COLS, COLS)
        return {(g['task'], g['task_source']): int(g['requests']) for g in out if g['task'] != 'TOTAL' and int(g['requests'])}, r

    def route_line(self, r):
        """The route counters on stderr as a dict of ints."""
        for line in r.stderr.splitlines():
            if line.startswith('route_rows='):
                return {k: int(v) for k, v in (x.split('=') for x in line.split())}
        self.fail('no route counter line on stderr: %r' % r.stderr)

    def test_a_route_row_with_task_and_session_is_exact(self):
        got, _ = self.run_join([row('2026-12-03T03:00:00Z')],
                               [route('2026-12-03T02:40:00Z', task='aae-orc-r3l7r', session='aae/' + SEAT, to='builder@g1-0')])
        self.assertEqual(got.get(('aae-orc-r3l7r', 'route')), 1, 'want 1 request(s) at (aae-orc-r3l7r, route), table: %r' % (got,))
        self.assertNotIn(('I-1', 'route-ask'), got)

    def test_an_older_row_is_matched_by_seat_and_gives_its_ask_at_ask_grain(self):
        got, _ = self.run_join([row('2026-12-01T10:00:00Z')], [route('2026-12-01T09:00:00Z', ask='I-7')])
        self.assertEqual(got.get(('I-7', 'route-ask')), 1, 'want 1 request(s) at (I-7, route-ask), table: %r' % (got,))

    def test_every_routed_to_spelling_maps_to_the_seat(self):
        for to in ('builder@g1-0', 'builder/arcaven-kinu-builder-g1-0', 'agent://arcaven-kinu/arcaven-kinu-builder-g1-0',
                   'builder@arcaven-kinu-builder-g1-0', 'arcaven-kinu/builder@g1-0', 'arcaven-kinu-builder-g1-0'):
            got, _ = self.run_join([row('2026-12-01T10:00:00Z')], [route('2026-12-01T09:00:00Z', ask='I-7', to=to)])
            self.assertEqual(got.get(('I-7', 'route-ask')), 1, 'routed_to %r: want 1 request at (I-7, route-ask), table: %r' % (to, got))

    def test_a_request_takes_the_latest_route_row_before_it(self):
        ledger = [route('2026-12-01T09:00:00Z', ask='I-1'), route('2026-12-01T11:00:00Z', ask='I-2')]
        got, _ = self.run_join([row('2026-12-01T08:00:00Z'), row('2026-12-01T10:00:00Z'), row('2026-12-01T12:00:00Z')], ledger)
        self.assertEqual(got.get(('I-1', 'route-ask')), 1, 'want 1 request(s) at (I-1, route-ask), table: %r' % (got,))
        self.assertEqual(got.get(('I-2', 'route-ask')), 1, 'want 1 request(s) at (I-2, route-ask), table: %r' % (got,))
        self.assertEqual(got.get(('', 'none')), 1, 'want 1 request(s) at (, none), table: %r' % (got,))

    def test_a_row_at_the_route_second_belongs_to_the_new_route_and_a_tie_goes_to_the_later_line(self):
        ledger = [route('2026-12-01T09:00:00Z', ask='I-1'), route('2026-12-01T10:00:00Z', ask='I-2'), route('2026-12-01T10:00:00Z', ask='I-3')]
        got, _ = self.run_join([row('2026-12-01T10:00:00Z')], ledger)
        self.assertEqual(list(k for k in got if k[1] == 'route-ask'), [('I-3', 'route-ask')])

    def test_the_latest_row_decides_exact_or_ask_grain(self):
        ledger = [route('2026-12-03T02:40:00Z', task='aae-orc-r3l7r', session='aae/' + SEAT), route('2026-12-03T04:00:00Z', ask='I-9')]
        got, _ = self.run_join([row('2026-12-03T03:00:00Z'), row('2026-12-03T05:00:00Z')], ledger)
        self.assertEqual(got.get(('aae-orc-r3l7r', 'route')), 1, 'want 1 request(s) at (aae-orc-r3l7r, route), table: %r' % (got,))
        self.assertEqual(got.get(('I-9', 'route-ask')), 1, 'want 1 request(s) at (I-9, route-ask), table: %r' % (got,))

    def test_the_session_field_names_the_seat_over_routed_to(self):
        got, _ = self.run_join([row('2026-12-03T03:00:00Z'), row('2026-12-03T03:00:00Z', seat='arcaven-kinu-builder-g2-0')],
                               [route('2026-12-03T02:40:00Z', task='aae-orc-x1', session='aae/arcaven-kinu-builder-g2-0', to='builder@g1-0')])
        self.assertEqual(got.get(('aae-orc-x1', 'route')), 1, 'want 1 request(s) at (aae-orc-x1, route), table: %r' % (got,))
        self.assertEqual(got.get(('', 'none')), 1, 'want 1 request(s) at (, none), table: %r' % (got,))

    def test_a_route_to_another_seat_assigns_nothing(self):
        got, _ = self.run_join([row('2026-12-01T10:00:00Z')], [route('2026-12-01T09:00:00Z', to='builder@g2-0')])
        self.assertEqual(got, {('', 'none'): 1})

    def test_only_worker_seats_are_mapped_from_the_short_form(self):
        rows = [row('2026-12-01T10:00:00Z', seat='arcaven-kinu-marvel-builder-g1-0'), row('2026-12-01T10:00:00Z'),
                row('2026-12-01T10:00:00Z', seat='arcaven-kinu-supervisor-g1-0'), row('2026-12-01T10:00:00Z', seat='arcaven-kinu-architect-g1-0')]
        ledger = [route('2026-12-01T09:00:00Z', ask='I-5', to='marvel-builder@g1-0'), route('2026-12-01T09:00:00Z', ask='I-6', to='supervisor@review-supervisor-g1-0'),
                  route('2026-12-01T09:00:00Z', ask='I-8', to='architect@g1-0'), route('2026-12-01T09:00:00Z', ask='I-4', to='global://director')]
        got, _ = self.run_join(rows, ledger)
        self.assertEqual(got.get(('I-5', 'route-ask')), 1, 'want 1 request(s) at (I-5, route-ask), table: %r' % (got,))
        self.assertEqual(got.get(('I-8', 'route-ask')), 1, 'want 1 request(s) at (I-8, route-ask), table: %r' % (got,))
        self.assertNotIn(('I-6', 'route-ask'), got)
        self.assertNotIn(('I-4', 'route-ask'), got)
        self.assertEqual(got.get(('', 'none')), 2, 'want 2 request(s) at (, none), table: %r' % (got,))

    def test_event_rows_garbage_lists_and_rows_with_no_time_are_skipped_and_counted(self):
        raw = '\n'.join([json.dumps({'event': 'ack', 'ask_id': 'I-1', 'at': '2026-12-01T09:00:00Z'}), 'not json {', json.dumps([1, 2]),
                         json.dumps({'ask_id': 'I-2', 'routed_to': ['builder@g1-0', 'builder@g2-0'], 'routed_at': '2026-12-01T09:00:00Z'}),
                         json.dumps({'ask_id': 'I-3', 'routed_to': 'builder@g1-0'}),
                         json.dumps({'ask_id': 'I-4', 'routed_to': 'builder@g1-0', 'routed_at': 'yesterday'}),
                         json.dumps(route('2026-12-01T09:30:00Z', ask='I-5')), ''])
        got, r = self.run_join([row('2026-12-01T10:00:00Z')], None, raw_ledger=raw,
                               closes=[{'event': 'close', 'ask_id': 'I-5', 'closed_at': '2026-12-31T00:00:00Z'}])
        self.assertEqual(got, {('I-5', 'route-ask'): 1})
        c = self.route_line(r)
        self.assertEqual((c.get('route_rows'), c.get('route_rows_skipped'), c.get('route_event_rows'), c.get('route_lines_unreadable'), c.get('route_lines_not_objects')),
                         (1, 3, 1, 1, 1), c)

    def test_a_task_or_ask_that_is_not_a_plain_label_is_not_taken(self):
        ledger = [route('2026-12-01T09:00:00Z', ask='I-5', task='two words SECRET-TASK-TEXT', session='aae/' + SEAT),
                  route('2026-12-01T09:30:00Z', ask='ask with "quote" SECRET-ASK-TEXT\nline', to='builder@g1-0'),
                  route('2026-12-01T09:40:00Z', ask=7, to='builder@g1-0')]
        got, r = self.run_join([row('2026-12-01T09:10:00Z'), row('2026-12-01T09:35:00Z'), row('2026-12-01T09:50:00Z')], ledger)
        self.assertEqual(got.get(('I-5', 'route-ask')), 1, 'want 1 request(s) at (I-5, route-ask), table: %r' % (got,))
        self.assertEqual(got.get(('', 'none')), 2, 'want 2 request(s) at (, none), table: %r' % (got,))
        self.assertNotIn('SECRET', r.stdout + r.stderr)

    def test_no_other_field_of_the_ledger_reaches_the_output(self):
        got, r = self.run_join([row('2026-12-01T10:00:00Z')], [route('2026-12-01T09:00:00Z', ask='I-7', reading={'note': 'SECRET-READING'},
                                                                      alternatives=['SECRET-ALT'])])
        self.assertEqual(got, {('I-7', 'route-ask'): 1})
        self.assertNotIn('SECRET', r.stdout + r.stderr)

    def test_without_the_ledger_argument_nothing_is_routed(self):
        got, _ = self.run_join([row('2026-12-01T10:00:00Z')], [route('2026-12-01T09:00:00Z')], use_ledger=False)
        self.assertEqual(got, {('', 'none'): 1})

    def test_cast_and_the_relay_interval_come_before_a_route_and_a_route_comes_before_the_branch_rule(self):
        ledger = [route('2026-12-01T09:00:00Z', ask='I-route')]
        got, _ = self.run_join([row('2026-12-01T10:00:00Z')], ledger, cast={SEAT: 'I-cast'})
        self.assertEqual(got, {('I-cast', 'cast'): 1})
        got, _ = self.run_join([row('2026-12-01T10:00:00Z')], ledger, entries=[entry('2026-12-01T09:30:00Z', 'I-5', 'aae/' + SEAT)])
        self.assertEqual(got, {('I-5', 'interval-open'): 1})
        got, _ = self.run_join([row('2026-12-01T10:00:00Z', branch='build/x/y')], ledger, branches={'build/x/y': 'I-branch'})
        self.assertEqual(got, {('I-route', 'route-ask'): 1})
        got, _ = self.run_join([row('2026-12-01T08:00:00Z', branch='build/x/y')], ledger, branches={'build/x/y': 'I-branch'})
        self.assertEqual(got, {('I-branch', 'branch'): 1})

    def test_a_route_row_is_not_cut_short_by_the_window_flags(self):
        # --from and --to cut the requests, not the ledger: a route before the window still gives its task inside it
        got, _ = self.run_join([row('2026-12-02T10:00:00Z')], [route('2026-12-01T09:00:00Z', ask='I-7')], '--from', '2026-12-02T00:00:00Z')
        self.assertEqual(got, {('I-7', 'route-ask'): 1})

    def test_a_route_carried_into_the_next_day_with_no_end_is_route_open(self):
        got, r = self.run_join([row('2026-12-02T10:00:00Z')], [route('2026-12-01T09:00:00Z', ask='I-7')], '--from', '2026-12-02T00:00:00Z', closes=[])
        self.assertEqual(got, {('I-7', 'route-open'): 1})
        self.assertEqual(self.route_line(r).get('rows_in_open_routes'), 1)

    def test_a_route_ends_at_its_asks_first_close_after_it(self):
        closes = [{'event': 'close', 'ask_id': 'I-7', 'closed_at': '2026-12-01T08:00:00Z'}, {'event': 'close', 'ask_id': 'I-7', 'closed_at': '2026-12-01T11:00:00Z'},
                  {'event': 'close', 'ask_id': 'I-7', 'closed_at': '2026-12-01T13:00:00Z'}, {'event': 'close', 'ask_id': 'I-99', 'closed_at': '2026-12-01T09:30:00Z'}]
        got, _ = self.run_join([row('2026-12-01T10:00:00Z'), row('2026-12-01T12:00:00Z')], [route('2026-12-01T09:00:00Z', ask='I-7')], closes=closes)
        self.assertEqual(got.get(('I-7', 'route-ask')), 1, got)
        self.assertEqual(got.get(('', 'none')), 1, got)

    def test_an_exact_route_also_ends_at_its_asks_close(self):
        closes = [{'event': 'close', 'ask_id': 'I-7', 'closed_at': '2026-12-03T04:00:00Z'}]
        got, _ = self.run_join([row('2026-12-03T03:00:00Z'), row('2026-12-03T05:00:00Z')],
                               [route('2026-12-03T02:40:00Z', ask='I-7', task='aae-orc-x1', session='aae/' + SEAT)], closes=closes)
        self.assertEqual(got, {('aae-orc-x1', 'route'): 1, ('', 'none'): 1})

    def test_a_route_with_no_later_row_and_no_close_is_route_open_and_its_share_prints_beside_none(self):
        ledger = [route('2026-12-01T09:00:00Z', ask='I-7')]
        got, r = self.run_join([row('2026-12-01T08:00:00Z'), row('2026-12-04T10:00:00Z'), row('2026-12-05T10:00:00Z')], ledger, closes=[])
        self.assertEqual(got, {('', 'none'): 1, ('I-7', 'route-open'): 2})
        self.assertNotIn(('I-7', 'route-ask'), got)
        self.assertEqual(self.route_line(r).get('rows_in_open_routes'), 2)

    def test_an_exact_route_with_no_end_is_route_open_under_its_task(self):
        got, _ = self.run_join([row('2026-12-03T03:00:00Z')], [route('2026-12-03T02:40:00Z', task='aae-orc-x1', session='aae/' + SEAT)], closes=[])
        self.assertEqual(got, {('aae-orc-x1', 'route-open'): 1})

    def test_a_later_row_for_the_seat_ends_a_route_so_it_is_not_open(self):
        ledger = [route('2026-12-01T09:00:00Z', ask='I-1'), route('2026-12-01T11:00:00Z', ask='I-2')]
        got, _ = self.run_join([row('2026-12-01T10:00:00Z'), row('2026-12-01T12:00:00Z')], ledger, closes=[])
        self.assertEqual(got, {('I-1', 'route-ask'): 1, ('I-2', 'route-open'): 1})

    def test_an_unusable_label_falls_through_to_the_branch_rule(self):
        ledger = [route('2026-12-01T09:00:00Z', ask='I-5'), route('2026-12-01T09:30:00Z', ask='bad "label"\nSECRET-ASK', to='builder@g1-0')]
        got, r = self.run_join([row('2026-12-01T09:40:00Z', branch='build/x/y'), row('2026-12-01T09:41:00Z')], ledger, branches={'build/x/y': 'I-branch'})
        self.assertEqual(got, {('I-branch', 'branch'): 1, ('', 'none'): 1})
        self.assertNotIn('SECRET', r.stdout + r.stderr)

    def test_a_short_form_is_skipped_and_counted_when_no_prefix_is_given(self):
        ledger = [route('2026-12-01T09:00:00Z', ask='I-1', to='builder@g1-0'),
                  route('2026-12-01T09:10:00Z', ask='I-2', to='builder/arcaven-kinu-builder-g1-0'),
                  route('2026-12-01T09:20:00Z', ask='I-3', to='builder@g1-0', task='aae-orc-x3', session='aae/' + SEAT)]
        got, r = self.run_join([row('2026-12-01T09:05:00Z'), row('2026-12-01T09:15:00Z'), row('2026-12-01T09:25:00Z')], ledger, prefix=None)
        self.assertEqual(got, {('', 'none'): 1, ('I-2', 'route-ask'): 1, ('aae-orc-x3', 'route'): 1})
        c = self.route_line(r)
        self.assertEqual((c.get('route_rows'), c.get('route_rows_skipped'), c.get('route_rows_short_form_no_prefix')), (2, 1, 1), c)

    def test_there_is_no_default_prefix(self):
        got, r = self.run_join([row('2026-12-01T10:00:00Z')], [route('2026-12-01T09:00:00Z', ask='I-1', to='builder@g1-0')], prefix=None)
        self.assertEqual(got, {('', 'none'): 1})


if __name__ == '__main__':
    unittest.main()
