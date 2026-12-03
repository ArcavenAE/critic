#!/usr/bin/env python3
# Tests for usage-rows-components.py, the component and subagent split (paper R6, step 1.3): it puts every usage row in
# exactly one component and breaks the subagent component out by subagent type. Everything runs over invented rows and
# invented transcripts, so nothing here reads a real home directory.
# Run: python3 -I sim/tools/test_usage_rows_components.py
import csv, io, json, os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SPLIT = os.path.join(HERE, 'usage-rows-components.py')
LEDGER = os.path.join(HERE, 'ledger-s10-axes.py')
MODEL = 'demo-model'
# micro-dollars per token; every class costs 10000 here, so a request costs (in + cw5 + cw1 + cr + out) * 10000 micro-dollars
PRICES = {MODEL: {'in': 10000, 'cw5': 10000, 'cw1': 10000, 'cr': 10000, 'out': 10000}}
WAIT = ['mcp__director__wait_for_message']
COLS = ['component', 'subagent_type', 'requests', 'tokens', 'list_usd', 'unpriced', 'share_requests', 'share_list_usd']


def row(i, ts='2026-10-05T10:00:00Z', source_class='main', error=False, model=MODEL, tools=(), cold=False, death=False,
        subtype=None, out=1, cr=0, cw5=0):
    return {'ts': ts, 'request_key': 'r%s' % i, 'session_key': 'demo-builder-g1-0', 'model': model, 'in': 1, 'out': out,
            'cache_read': cr, 'cache_write_5m': cw5, 'cache_write_1h': 0, 'source_class': source_class, 'error': error,
            'tools': list(tools), 'cold_start': cold, 'cache_death': death, 'subagent_type': subtype}


class SplitTests(unittest.TestCase):
    def split(self, rows, *args, prices=PRICES):
        d = tempfile.mkdtemp(prefix='components-')
        rp, pp = os.path.join(d, 'rows.jsonl'), os.path.join(d, 'prices.json')
        with open(rp, 'w') as fh:
            fh.write(''.join(json.dumps(x) + '\n' for x in rows))
        with open(pp, 'w') as fh:
            json.dump(prices, fh)
        r = subprocess.run([sys.executable, '-I', SPLIT, rp, pp] + list(args), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        table = list(csv.DictReader(io.StringIO(r.stdout)))
        self.header = r.stdout.split('\n')[0].split(',') if r.stdout else []
        return table, r.stderr

    def one(self, table, component):
        """The one row of a component; fails with a message when the table has none."""
        got = [t for t in table if t['component'] == component]
        self.assertEqual(len(got), 1, 'want one %r row, the table has %d: %r' % (component, len(got), [t['component'] for t in table]))
        return got[0]

    def count(self, table, component, subtype=None):
        """Requests of a component; of one subagent type when given ('' is the blank type)."""
        return sum(int(t['requests']) for t in table
                   if t['component'] == component and (subtype is None or t['subagent_type'] == subtype))

    def test_the_header_names_the_columns(self):
        table, _ = self.split([row(1)])
        self.assertEqual(self.header, COLS)
        self.one(table, 'TOTAL')

    def test_every_row_lands_in_exactly_one_component_and_the_components_sum_to_total(self):
        rows = [row(1, error=True), row(2, source_class='subagent'), row(3, tools=WAIT), row(4, cold=True, cr=0, cw5=5),
                row(5, death=True, cw5=5), row(6), row(7, model='<synthetic>')]
        table, _ = self.split(rows)
        by = {c: self.count(table, c) for c in ('synthetic', 'api error', 'subagent', 'hub wait', 'startup', 'rebuild', 'steady work')}
        self.assertEqual(by, {'synthetic': 1, 'api error': 1, 'subagent': 1, 'hub wait': 1, 'startup': 1, 'rebuild': 1, 'steady work': 1})
        total = [self.one(table, 'TOTAL')]
        self.assertEqual(int(total[0]['requests']), 7)
        parts = [t for t in table if t['component'] != 'TOTAL']
        self.assertEqual(sum(int(t['requests']) for t in parts), 7)
        self.assertEqual(sum(int(t['tokens']) for t in parts), int(total[0]['tokens']))

    def test_an_api_error_beats_subagent(self):
        # the ledger's own order: a subagent request that is an API error is an API error
        table, _ = self.split([row(1, source_class='subagent', error=True)])
        self.assertEqual(self.count(table, 'api error'), 1)
        self.assertEqual(self.count(table, 'subagent'), 0)

    def test_a_synthetic_request_is_its_own_component_before_errors_and_subagents(self):
        table, _ = self.split([row(1, source_class='subagent', model='<synthetic>'), row(2, error=True, model='<synthetic>')])
        self.assertEqual(self.count(table, 'synthetic'), 2)
        self.assertEqual(self.count(table, 'subagent'), 0)
        self.assertEqual(self.count(table, 'api error'), 0)

    def test_hub_wait_needs_tools_and_every_one_of_them_a_bus_wait(self):
        rows = [row(1, tools=WAIT), row(2, tools=WAIT + ['Bash']), row(3, tools=[])]
        table, _ = self.split(rows)
        self.assertEqual(self.count(table, 'hub wait'), 1)
        self.assertEqual(self.count(table, 'steady work'), 2)

    def test_both_director_tool_prefixes_and_both_wait_tools_count_as_a_bus_wait(self):
        names = ['mcp__director__wait_for_message', 'mcp__director__inbox_summary', 'mcp__director-mcp__wait_for_message',
                 'mcp__director-mcp__inbox_summary']
        table, _ = self.split([row(i, tools=[n]) for i, n in enumerate(names)])
        self.assertEqual(self.count(table, 'hub wait'), 4)

    def test_startup_beats_rebuild_and_hub_wait_beats_startup(self):
        table, _ = self.split([row(1, cold=True, death=True, cw5=5), row(2, cold=True, tools=WAIT, cw5=5)])
        self.assertEqual(self.count(table, 'startup'), 1)
        self.assertEqual(self.count(table, 'rebuild'), 0)
        self.assertEqual(self.count(table, 'hub wait'), 1)

    def test_subagent_rows_are_broken_out_by_type_and_a_missing_type_is_a_blank_row_never_zero(self):
        rows = [row(1, source_class='subagent', subtype='Explore'), row(2, source_class='subagent', subtype='Explore'),
                row(3, source_class='subagent', subtype='Plan'), row(4, source_class='subagent')]
        table, err = self.split(rows)
        self.assertEqual(self.count(table, 'subagent', 'Explore'), 2)
        self.assertEqual(self.count(table, 'subagent', 'Plan'), 1)
        self.assertEqual(self.count(table, 'subagent', ''), 1)
        self.assertEqual(self.count(table, 'subagent'), 4)
        self.assertIn('subagent_type_missing=1', err)

    def test_dollars_are_the_hour_readers_price_and_a_null_class_is_unpriced_not_zero(self):
        rows = [row(1, source_class='subagent', out=3), row(2, source_class='subagent')]
        rows[1]['cache_read'] = None
        table, _ = self.split(rows)
        sub = self.one(table, 'subagent')
        # request 1: in 1 + out 3 = 4 tokens at 10000 micro-dollars each = 0.04 dollars; request 2 has a gap, so no dollars
        self.assertEqual(float(sub['list_usd']), 0.04)
        self.assertEqual(int(sub['unpriced']), 1)
        self.assertEqual(int(sub['requests']), 2)

    def test_a_model_with_no_price_is_unpriced(self):
        table, _ = self.split([row(1, model='unpriced-model')])
        self.assertEqual(int(self.one(table, 'steady work')['unpriced']), 1)

    def test_the_window_includes_from_and_excludes_to(self):
        rows = [row(1, ts='2026-10-05T09:59:59Z'), row(2, ts='2026-10-05T10:00:00Z'), row(3, ts='2026-10-05T11:00:00Z')]
        table, _ = self.split(rows, '--from', '2026-10-05T10:00:00Z', '--to', '2026-10-05T11:00:00Z')
        self.assertEqual(int(self.one(table, 'TOTAL')['requests']), 1)

    def test_a_bad_window_stamp_is_refused(self):
        d = tempfile.mkdtemp(prefix='components-')
        for name, body in (('rows.jsonl', ''), ('prices.json', '{}')):
            with open(os.path.join(d, name), 'w') as fh:
                fh.write(body)
        r = subprocess.run([sys.executable, '-I', SPLIT, os.path.join(d, 'rows.jsonl'), os.path.join(d, 'prices.json'), '--from', 'yesterday'],
                           capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('UTC stamps', r.stderr)

    def test_no_row_text_reaches_the_output(self):
        # a table with rows in it, and markers in the fields the tool must not print: a tool name, a subagent type's
        # neighbour, a session key and a request key
        rows = [row(1, tools=['SECRET-TOOL-NAME'], source_class='subagent', subtype='Explore'), row(2, tools=['SECRET-TOOL-NAME'])]
        rows[0]['prompt'] = 'SECRET-PROMPT-TEXT'
        rows[0]['session_key'] = 'SECRET-SESSION'
        rows[1]['request_key'] = 'SECRET-REQUEST'
        table, err = self.split(rows)
        self.assertEqual(self.count(table, 'subagent', 'Explore'), 1, 'the table must have rows for the leak check to mean anything')
        self.assertEqual(self.count(table, 'steady work'), 1)
        self.assertNotIn('SECRET', json.dumps(table) + err)

def trec(sid, n, ts, side=False, err=False, model=MODEL, tools=(), cw=0, cr=100):
    content = [{'type': 'tool_use', 'id': 'tu-%s-%s' % (n, t), 'name': t} for t in tools] + [{'type': 'text', 'text': 'SECRET-PROMPT-TEXT'}]
    r = {'type': 'assistant', 'timestamp': ts, 'sessionId': sid, 'cwd': '/srv/demo-fleet/a', 'requestId': 'req%s' % n,
         'uuid': 'u%s' % n, 'isSidechain': side,
         'message': {'id': 'm%s' % n, 'model': model, 'content': content,
                     'usage': {'input_tokens': 10, 'output_tokens': 5, 'cache_read_input_tokens': cr,
                               'cache_creation_input_tokens': cw,
                               'cache_creation': {'ephemeral_5m_input_tokens': cw, 'ephemeral_1h_input_tokens': 0}}}}
    if err:
        r['isApiErrorMessage'] = True
    return r


class AcceptanceTests(unittest.TestCase):
    """Step 1.3's measure: over one window, the subagent rows sum to the old ledger's "subagent work" row."""

    def test_subagent_rows_sum_to_the_old_ledgers_subagent_work_row(self):
        d = tempfile.mkdtemp(prefix='components-acc-')
        proj = os.path.join(d, 'cfg', 'projects', 'p')
        os.makedirs(proj)
        recs = [trec('s1', 1, '2026-10-05T10:00:00Z'),
                trec('s1', 2, '2026-10-05T10:01:00Z', side=True),
                trec('s1', 3, '2026-10-05T10:02:00Z', side=True),
                trec('s1', 4, '2026-10-05T10:03:00Z', side=True, err=True),          # old ledger: api errors
                trec('s1', 5, '2026-10-05T10:04:00Z', side=True, model='<synthetic>'),  # old ledger: synthetic
                trec('s1', 6, '2026-10-06T10:00:00Z', side=True),                       # a second day in the window
                trec('s1', 7, '2026-10-05T10:05:00Z', tools=WAIT),
                trec('s1', 8, '2026-11-01T10:00:00Z', side=True)]                       # outside the window
        with open(os.path.join(proj, 's1.jsonl'), 'w') as fh:
            fh.write(json.dumps({'type': 'agent-name', 'agentName': 'acme-builder-g1-0', 'sessionId': 's1'}) + '\n')
            for r in recs:
                fh.write(json.dumps(r) + '\n')
        logd = os.path.join(d, 'log')
        os.makedirs(logd)
        with open(os.path.join(logd, 'daemon.log'), 'w') as fh:
            fh.write('\n')
        with open(os.path.join(d, 'cfg', '.claude.json'), 'w') as fh:
            json.dump({'oauthAccount': {'emailAddress': 'Someone@Example.test'}}, fh)
        with open(os.path.join(d, 'prices.json'), 'w') as fh:
            json.dump(PRICES, fh)
        with open(os.path.join(d, 'map.csv'), 'w', newline='') as fh:
            csv.writer(fh).writerows([('kind', 'match', 'value', 'note')])
        out = os.path.join(d, 'out')
        os.makedirs(out)
        rows_path = os.path.join(d, 'rows', 'rows.jsonl')
        os.makedirs(os.path.dirname(rows_path))
        env = dict(os.environ, LEDGER_REPO_CACHE=os.path.join(d, 'repo-cache.csv'), LEDGER_ROWS_OUT=rows_path)
        env.pop('LEDGER_UNIT_COUNTS', None)
        r = subprocess.run([sys.executable, '-I', LEDGER, out, os.path.join(d, 'prices.json'), 'demo', os.path.join(d, 'map.csv'),
                            os.path.join(d, 'cfg', 'projects'), logd, '', '2026-10'], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(out, 'axes-rows.csv')) as fh:
            old = [x for x in csv.DictReader(fh) if x['activity'] == 'subagent work']
        old_requests = sum(int(x['requests']) for x in old)
        old_usd = sum(float(x['list_usd']) for x in old)
        self.assertEqual(old_requests, 3, 'the fixture should leave three requests in the old subagent work row')
        s = subprocess.run([sys.executable, '-I', SPLIT, rows_path, os.path.join(d, 'prices.json')], capture_output=True, text=True)
        self.assertEqual(s.returncode, 0, s.stderr)
        new = [x for x in csv.DictReader(io.StringIO(s.stdout)) if x['component'] == 'subagent']
        self.assertEqual(sum(int(x['requests']) for x in new), old_requests)
        self.assertAlmostEqual(sum(float(x['list_usd']) for x in new), old_usd, places=2)
        # the rest of the window is accounted for: every row is in one component and the components sum to the total
        table = list(csv.DictReader(io.StringIO(s.stdout)))
        total = [x for x in table if x['component'] == 'TOTAL'][0] if any(x['component'] == 'TOTAL' for x in table) else self.fail('the table has no TOTAL row')
        self.assertEqual(sum(int(x['requests']) for x in table if x['component'] != 'TOTAL'), int(total['requests']))
        # seven requests are in the October window; the ledger drops the synthetic one before it writes rows (ledger-s10-axes.py
        # skips model <synthetic> in its main loop), so six rows reach the split, and the eighth request is in November
        self.assertEqual(int(total['requests']), 6)


if __name__ == '__main__':
    unittest.main()
