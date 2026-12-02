#!/usr/bin/env python3
# Tests for the per-request usage rows (R1) that ledger-s10-axes.py writes when LEDGER_ROWS_OUT is set, for the C-04
# counting fixture, and for usage-rows-hours.py, which rebuilds an hour table from the rows. Everything runs over
# invented transcripts, so nothing here reads a real home directory.
# Run: python3 -I sim/tools/test_ledger_rows.py
import csv, json, os, stat, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
LEDGER = os.path.join(HERE, 'ledger-s10-axes.py')
HOURS = os.path.join(HERE, 'usage-rows-hours.py')
MODEL = 'demo-model'
# micro-dollars per token; every class costs 10000 here, so a request costs (in + cw + cr + out) * 10000 micro-dollars
PRICES = {MODEL: {'in': 10000, 'cw5': 10000, 'cw1': 10000, 'cr': 10000, 'out': 10000}}
MAP = [('kind', 'match', 'value', 'note')]
# the row fields R1 names (paper.md section 4, R1) that a transcript reader can fill, and the three columns step 1.1 names
ROW_KEYS = {
    'schema', 'reader', 'source', 'ts', 'request_key', 'cluster', 'team', 'role', 'seat', 'session_key',
    'harness', 'harness_build', 'harness_session_id', 'model', 'in', 'cache_read', 'cache_write_5m',
    'cache_write_1h', 'out', 'reasoning_out', 'layout', 'harness_cost_usd', 'error', 'source_class',
    'tools', 'repo', 'cold_start', 'cache_death',
    # R1 names these too; a transcript carries none of them, so each is present and null, never absent and never 0
    'duration_ms', 'ttft_ms', 'workspace', 'account', 'parent_tool_use_id', 'subagent_type', 'task', 'task_source', 'branch'}
NULL_KEYS = ('duration_ms', 'ttft_ms', 'workspace', 'account', 'parent_tool_use_id', 'subagent_type', 'task', 'task_source',
             'branch', 'reasoning_out', 'harness_cost_usd')


def usage(i=10, out=5, cr=100, cw=0, cw1=0):
    u = {'input_tokens': i, 'output_tokens': out, 'cache_read_input_tokens': cr, 'cache_creation_input_tokens': cw}
    if cw1 is not None:   # real records carry the 5 minute and 1 hour split; pass None to leave it out
        u['cache_creation'] = {'ephemeral_5m_input_tokens': cw - cw1, 'ephemeral_1h_input_tokens': cw1}
    return u


def rec(sid, mid, rid='auto', ts='2026-10-05T10:00:00Z', u=None, cwd='/srv/demo-fleet/a', tools=(), side=False,
        version=None, model=MODEL, uuid=None):
    content = [{'type': 'tool_use', 'id': 'tu-%s-%s' % (mid, t), 'name': t, 'input': {'command': 'SECRET-COMMAND-TEXT'}}
               for t in tools]
    content.append({'type': 'text', 'text': 'SECRET-PROMPT-TEXT'})
    r = {'type': 'assistant', 'timestamp': ts, 'sessionId': sid, 'cwd': cwd, 'uuid': uuid or 'u-%s-%s' % (mid, ts),
         'isSidechain': side, 'message': {'id': mid, 'model': model, 'content': content, 'usage': u or usage()}}
    if rid == 'auto':
        rid = 'req-' + mid
    if rid is not None:
        r['requestId'] = rid
    if version:
        r['version'] = version
    return r


def run_ledger(sessions, rows='on', rows_path=None, prices=None, subdir='p'):
    """sessions: list of (sid, agent_name or None, [records]). Returns (CompletedProcess, rows list or None, meta dict, dir)."""
    d = tempfile.mkdtemp(prefix='rows-')
    proj = os.path.join(d, 'cfg', 'projects', subdir)
    os.makedirs(proj)
    for sid, name, recs in sessions:
        with open(os.path.join(proj, sid + '.jsonl'), 'w') as fh:
            if name:
                fh.write(json.dumps({'type': 'agent-name', 'agentName': name, 'sessionId': sid}) + '\n')
            for r in recs:
                fh.write(json.dumps(r) + '\n')
    logd = os.path.join(d, 'log')
    os.makedirs(logd)
    with open(os.path.join(logd, 'daemon.log'), 'w') as fh:
        fh.write('\n')
    with open(os.path.join(d, 'cfg', '.claude.json'), 'w') as fh:
        json.dump({'oauthAccount': {'emailAddress': 'Someone@Example.test'}}, fh)
    with open(os.path.join(d, 'prices.json'), 'w') as fh:
        json.dump(PRICES if prices is None else prices, fh)
    with open(os.path.join(d, 'map.csv'), 'w', newline='') as fh:
        csv.writer(fh).writerows(MAP)
    out = os.path.join(d, 'out')
    os.makedirs(out)
    env = dict(os.environ, LEDGER_REPO_CACHE=os.path.join(d, 'repo-cache.csv'))
    env.pop('LEDGER_UNIT_COUNTS', None)
    env.pop('LEDGER_ROWS_OUT', None)
    path = rows_path or os.path.join(d, 'rows', 'rows.jsonl')
    if rows == 'on':
        os.makedirs(os.path.dirname(path), exist_ok=True)
        env['LEDGER_ROWS_OUT'] = path
    r = subprocess.run([sys.executable, '-I', LEDGER, out, os.path.join(d, 'prices.json'), 'demo',
                        os.path.join(d, 'map.csv'), os.path.join(d, 'cfg', 'projects'), logd, '', '2026-10'],
                       capture_output=True, text=True, env=env)
    got = None
    if os.path.exists(path):
        with open(path) as fh:
            got = [json.loads(l) for l in fh if l.strip()]
    meta = {}
    if os.path.exists(os.path.join(out, 'axes-meta.json')):
        with open(os.path.join(out, 'axes-meta.json')) as fh:
            meta = json.load(fh)
    return r, got, meta, d


def micro(row, prices=PRICES):
    p = prices[row['model']]
    return (row['in'] * p['in'] + row['cache_write_5m'] * p['cw5'] + row['cache_write_1h'] * p['cw1']
            + row['cache_read'] * p['cr'] + row['out'] * p['out'])


class RowsTests(unittest.TestCase):
    def ok(self, sessions, **kw):
        r, rows, meta, d = run_ledger(sessions, **kw)
        self.assertEqual(r.returncode, 0, r.stderr)
        if kw.get('rows', 'on') == 'on':
            self.assertIsNotNone(rows, 'LEDGER_ROWS_OUT was set and no rows file was written')
        return rows, meta, d

    def test_rows_are_off_unless_asked(self):
        rows, meta, d = self.ok([('s1', None, [rec('s1', 'm1')])], rows='off')
        self.assertIsNone(rows)
        self.assertEqual(meta['requests_priced_or_not'], 1)
        for root, _, files in os.walk(d):
            for f in files:
                self.assertFalse(f.endswith('.jsonl') and 'rows' in f, os.path.join(root, f))

    def test_rows_written_when_asked_one_per_request_with_the_named_fields(self):
        sess = [('s1', 'acme-builder-g1-0', [rec('s1', 'm1'), rec('s1', 'm2', ts='2026-10-05T10:01:00Z')])]
        r, rows, meta, d = run_ledger(sess)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIsNotNone(rows, 'LEDGER_ROWS_OUT was set and no rows file was written')
        self.assertEqual(len(rows), meta['requests_priced_or_not'])
        for row in rows:
            self.assertEqual(set(row), ROW_KEYS)
            self.assertEqual((row['source'], row['harness'], row['layout'], row['cluster']), ('transcript', 'claude', 'additive', 'demo'))
            self.assertEqual((row['team'], row['role']), ('acme', 'builder'))
            for k in NULL_KEYS:
                self.assertIsNone(row[k], k)

    def test_rows_file_is_private(self):
        r, rows, meta, d = run_ledger([('s1', None, [rec('s1', 'm1')])])
        self.assertEqual(r.returncode, 0, r.stderr)
        p = os.path.join(d, 'rows', 'rows.jsonl')
        self.assertTrue(os.path.exists(p), 'no rows file')
        self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)

    def test_row_list_total_equals_axes_meta_to_the_cent(self):
        recs = [rec('s1', 'm%d' % i, ts='2026-10-05T10:%02d:00Z' % i, u=usage(i + 1, i + 2, 100 + i, i)) for i in range(7)]
        recs.append(rec('s1', 'mx', ts='2026-10-05T11:00:00Z', model='no-such-model'))
        rows, meta, d = self.ok([('s1', None, recs)])
        priced = sum(micro(x) for x in rows if x['model'] in PRICES)
        self.assertEqual(round(priced / 1e6, 2), meta['list_usd'])
        self.assertEqual(len(rows), meta['requests_priced_or_not'])
        self.assertEqual(sum(1 for x in rows if x['model'] not in PRICES), meta['unpriced'])

    def test_cold_start_cache_death_and_subagent_columns(self):
        recs = [rec('s1', 'm1', ts='2026-10-05T10:00:00Z', u=usage(10, 5, 0, 500)),       # cold start: write, no read
                rec('s1', 'm2', ts='2026-10-05T10:01:00Z', u=usage(10, 5, 500, 0)),       # warm
                rec('s1', 'm3', ts='2026-10-05T10:30:00Z', u=usage(10, 5, 0, 600)),       # 29 minutes later, large write: death
                rec('s1', 'm4', ts='2026-10-05T10:30:30Z', u=usage(10, 5, 600, 0), side=True)]
        rows, meta, d = self.ok([('s1', None, recs)])
        by = {x['request_key']: x for x in rows}
        self.assertTrue(by['req-m1']['cold_start'])
        self.assertFalse(by['req-m2']['cold_start'])
        self.assertTrue(by['req-m3']['cache_death'])
        self.assertFalse(by['req-m2']['cache_death'])
        self.assertEqual((by['req-m1']['source_class'], by['req-m4']['source_class']), ('main', 'subagent'))

    def test_subagent_transcript_file_is_a_subagent(self):
        r, rows, meta, d = run_ledger([('s1', None, [rec('s1', 'm1')])], subdir=os.path.join('p', 'subagents'))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIsNotNone(rows)
        self.assertEqual(rows[0]['source_class'], 'subagent')

    def test_no_prompt_or_tool_text_in_a_row_and_tool_names_only(self):
        rows, meta, d = self.ok([('s1', None, [rec('s1', 'm1', tools=('Bash', 'mcp__x__y'))])])
        with open(os.path.join(d, 'rows', 'rows.jsonl')) as fh:
            raw = fh.read()
        for text in ('SECRET-PROMPT-TEXT', 'SECRET-COMMAND-TEXT', 'Someone@Example'):
            self.assertNotIn(text, raw)
        self.assertEqual(sorted(rows[0]['tools']), ['Bash', 'mcp__x__y'])

    def test_request_key_and_build(self):
        sess = [('s1', None, [rec('s1', 'm1', rid='R-ONE', version='9.9.9'), rec('s1', 'm2', rid=None, ts='2026-10-05T10:02:00Z')])]
        rows, meta, d = self.ok(sess)
        by = {x['request_key']: x for x in rows}
        self.assertEqual(by['R-ONE']['harness_build'], '9.9.9')
        self.assertIn('m2', by)
        self.assertEqual(by['R-ONE']['harness_session_id'], 's1')

    def test_c04_a_request_repeated_over_content_blocks_counts_once(self):
        copies = [rec('s1', 'm1', uuid='ua'), rec('s1', 'm1', uuid='ub'), rec('s1', 'm1', uuid='uc')]
        rows, meta, d = self.ok([('s1', None, copies)])
        self.assertEqual(len(rows), 1, 'a repeated reply was counted more than once')
        self.assertEqual(meta['requests_priced_or_not'], 1)
        self.assertEqual(rows[0]['out'], 5)
        self.assertEqual(rows[0]['cache_read'], 100)

    def test_c04_the_largest_copy_is_taken_whole_not_the_first(self):
        first = rec('s1', 'm1', uuid='ua', u=usage(10, 1, 0, 500))
        last = rec('s1', 'm1', uuid='ub', u=usage(20, 50, 100, 0))
        for order in ((first, last), (last, first)):
            rows, meta, d = self.ok([('s1', None, list(order))])
            self.assertEqual(len(rows), 1)
            x = rows[0]
            self.assertEqual((x['in'], x['out'], x['cache_read'], x['cache_write_5m'] + x['cache_write_1h']), (20, 50, 100, 0),
                             'every class must come from the copy with the largest output')
            self.assertEqual(round(micro(x) / 1e6, 2), meta['list_usd'])

    def test_c04_the_key_is_the_request_id_falling_back_to_the_message_id(self):
        # paper.md R1: a request counts once on requestId, falling back to message.id.
        # Two message ids under one request id are one request; the larger copy is taken whole.
        a = rec('s1', 'mA', rid='R1', uuid='ua', u=usage(10, 1, 0, 500))
        b = rec('s1', 'mB', rid='R1', uuid='ub', u=usage(20, 50, 100, 0))
        rows, meta, d = self.ok([('s1', None, [a, b])])
        self.assertEqual(len(rows), 1, 'one request id was counted more than once')
        self.assertEqual((rows[0]['request_key'], rows[0]['in'], rows[0]['out']), ('R1', 20, 50))
        # One message id under two request ids is two requests.
        c = rec('s1', 'mC', rid='R2', uuid='uc', ts='2026-10-05T10:05:00Z')
        d2 = rec('s1', 'mC', rid='R3', uuid='ud', ts='2026-10-05T10:06:00Z')
        rows, meta, d = self.ok([('s1', None, [c, d2])])
        self.assertEqual(sorted(x['request_key'] for x in rows), ['R2', 'R3'])
        # With no request id, the message id is the key.
        e = rec('s1', 'mE', rid=None, uuid='ue')
        f = rec('s1', 'mE', rid=None, uuid='uf')
        rows, meta, d = self.ok([('s1', None, [e, f])])
        self.assertEqual([x['request_key'] for x in rows], ['mE'])

    def test_a_class_the_record_does_not_carry_is_null_not_zero(self):
        # paper.md R1: a raw class is "null when it reports none". A record with no cache_read_input_tokens and no cache
        # creation at all gives null in the row for those classes, while the counted classes keep their value.
        bare = rec('s1', 'm1', u={'input_tokens': 10, 'output_tokens': 5})
        rows, meta, d = self.ok([('s1', None, [bare])])
        x = rows[0]
        self.assertEqual((x['in'], x['out']), (10, 5))
        for k in ('cache_read', 'cache_write_5m', 'cache_write_1h'):
            self.assertIsNone(x[k], k)
        # A total cache write with no 1 hour breakdown: the total is the 5 minute class as the ledger prices it, the 1 hour class is null.
        total_only = rec('s1', 'm2', ts='2026-10-05T10:01:00Z', u={'input_tokens': 1, 'output_tokens': 2, 'cache_read_input_tokens': 3, 'cache_creation_input_tokens': 7})
        rows, meta, d = self.ok([('s1', None, [total_only])])
        x = rows[0]
        self.assertEqual((x['cache_read'], x['cache_write_5m']), (3, 7))
        self.assertIsNone(x['cache_write_1h'])
        # A reported zero stays 0.
        zero = rec('s1', 'm3', ts='2026-10-05T10:02:00Z', u=usage(10, 5, 0, 0, cw1=0))
        rows, meta, d = self.ok([('s1', None, [zero])])
        self.assertEqual((rows[0]['cache_read'], rows[0]['cache_write_5m'], rows[0]['cache_write_1h']), (0, 0, 0))

    def test_null_classes_do_not_move_the_aggregates(self):
        bare = rec('s1', 'm1', u={'input_tokens': 10, 'output_tokens': 5})
        explicit = rec('s1', 'm1', u={'input_tokens': 10, 'output_tokens': 5, 'cache_read_input_tokens': 0, 'cache_creation_input_tokens': 0})
        r1, rows1, meta1, d1 = run_ledger([('s1', None, [bare])])
        r2, rows2, meta2, d2 = run_ledger([('s1', None, [explicit])])
        self.assertEqual((r1.returncode, r2.returncode), (0, 0), r1.stderr + r2.stderr)
        self.assertEqual(meta1, meta2)
        self.assertEqual(meta1['list_usd'], 0.15)
        self.assertIsNotNone(rows1)

    def test_the_largest_copy_keeps_its_own_nulls(self):
        first = rec('s1', 'm1', uuid='ua', u={'input_tokens': 10, 'output_tokens': 1, 'cache_read_input_tokens': 50})
        last = rec('s1', 'm1', uuid='ub', u={'input_tokens': 20, 'output_tokens': 9})
        rows, meta, d = self.ok([('s1', None, [first, last])])
        self.assertEqual((rows[0]['in'], rows[0]['out']), (20, 9))
        self.assertIsNone(rows[0]['cache_read'], 'the first copy\'s cache_read leaked into the counted copy')

    def test_rows_path_inside_a_git_work_tree_is_refused(self):
        repo = tempfile.mkdtemp(prefix='rows-repo-')
        subprocess.run(['git', 'init', '-q', repo], check=True)
        r, rows, meta, d = run_ledger([('s1', None, [rec('s1', 'm1')])], rows='off')
        env = dict(os.environ, LEDGER_REPO_CACHE=os.path.join(d, 'repo-cache.csv'), LEDGER_ROWS_OUT=os.path.join(repo, 'rows.jsonl'))
        out2 = os.path.join(d, 'out2')
        os.makedirs(out2)
        r2 = subprocess.run([sys.executable, '-I', LEDGER, out2, os.path.join(d, 'prices.json'), 'demo', os.path.join(d, 'map.csv'),
                             os.path.join(d, 'cfg', 'projects'), os.path.join(d, 'log'), '', '2026-10'],
                            capture_output=True, text=True, env=env)
        self.assertNotEqual(r2.returncode, 0, 'rows were allowed inside a git work tree')
        self.assertIn('git work tree', r2.stderr)
        self.assertFalse(os.path.exists(os.path.join(repo, 'rows.jsonl')))


class HoursTests(unittest.TestCase):
    def hours(self, rows, *args):
        d = tempfile.mkdtemp(prefix='hours-')
        with open(os.path.join(d, 'rows.jsonl'), 'w') as fh:
            for x in rows:
                fh.write(json.dumps(x) + '\n')
        with open(os.path.join(d, 'prices.json'), 'w') as fh:
            json.dump(PRICES, fh)
        r = subprocess.run([sys.executable, '-I', HOURS, os.path.join(d, 'rows.jsonl'), os.path.join(d, 'prices.json')] + list(args),
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return list(csv.DictReader(r.stdout.splitlines())), d

    def row(self, ts, sid='s1', model=MODEL, i=1, out=1, cr=0, cw5=0, cw1=0):
        return {'ts': ts, 'harness_session_id': sid, 'model': model, 'in': i, 'out': out, 'cache_read': cr,
                'cache_write_5m': cw5, 'cache_write_1h': cw1}

    def test_hour_table_sums_by_utc_hour_with_four_decimals(self):
        rows = [self.row('2026-10-05T10:05:00Z'), self.row('2026-10-05T10:59:59Z', cr=3), self.row('2026-10-05T11:00:00Z', cw5=2, cw1=3),
                self.row('2026-10-05T11:30:00Z', model='no-such-model')]
        got, d = self.hours(rows, '--host', 'kinu', '--identity', 'ultra', '--account', 'acct')
        self.assertEqual(list(got[0]), ['host', 'identity', 'account', 'hour_utc', 'requests', 'list_usd', 'unpriced'])
        by = {g['hour_utc']: g for g in got}
        self.assertEqual((by['2026-10-05T10:00Z']['requests'], by['2026-10-05T10:00Z']['list_usd'], by['2026-10-05T10:00Z']['unpriced']), ('2', '0.0700', '0'))
        self.assertEqual((by['2026-10-05T11:00Z']['requests'], by['2026-10-05T11:00Z']['list_usd'], by['2026-10-05T11:00Z']['unpriced']), ('2', '0.0700', '1'))
        self.assertEqual((by['2026-10-05T10:00Z']['host'], by['2026-10-05T10:00Z']['identity'], by['2026-10-05T10:00Z']['account']), ('kinu', 'ultra', 'acct'))

    def test_request_prices_are_summed_unrounded_and_the_hour_is_rounded_once(self):
        # 1000 requests at 0.4 micro-dollars each: 0.0004 USD in the hour; rounding each request first would give 0
        d = tempfile.mkdtemp(prefix='hours-')
        with open(os.path.join(d, 'rows.jsonl'), 'w') as fh:
            for _ in range(1000):
                fh.write(json.dumps(self.row('2026-10-05T10:05:00Z', i=1, out=0)) + '\n')
        with open(os.path.join(d, 'prices.json'), 'w') as fh:
            json.dump({MODEL: {'in': 0.4, 'cw5': 0, 'cw1': 0, 'cr': 0, 'out': 0}}, fh)
        r = subprocess.run([sys.executable, '-I', HOURS, os.path.join(d, 'rows.jsonl'), os.path.join(d, 'prices.json')], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(list(csv.DictReader(r.stdout.splitlines()))[0]['list_usd'], '0.0004')

    def test_sessions_file_is_the_identity_filter(self):
        rows = [self.row('2026-10-05T10:05:00Z', sid='keep'), self.row('2026-10-05T10:06:00Z', sid='drop')]
        d = tempfile.mkdtemp(prefix='ids-')
        with open(os.path.join(d, 'ids.txt'), 'w') as fh:
            fh.write('keep\n')
        got, _ = self.hours(rows, '--sessions', os.path.join(d, 'ids.txt'))
        self.assertEqual([g['requests'] for g in got], ['1'])

    def test_from_and_to_bound_the_window(self):
        rows = [self.row('2026-10-05T09:59:59Z'), self.row('2026-10-05T10:00:00Z'), self.row('2026-10-05T12:00:00Z')]
        got, _ = self.hours(rows, '--from', '2026-10-05T10:00Z', '--to', '2026-10-05T12:00Z')
        self.assertEqual([g['hour_utc'] for g in got], ['2026-10-05T10:00Z'])

    def test_a_row_with_a_null_class_is_unpriced_not_priced_as_zero(self):
        rows = [self.row('2026-10-05T10:05:00Z'), dict(self.row('2026-10-05T10:06:00Z'), cache_read=None)]
        got, d = self.hours(rows)
        self.assertEqual((got[0]['requests'], got[0]['list_usd'], got[0]['unpriced']), ('2', '0.0200', '1'))

    def test_the_hour_table_from_ledger_rows_matches_the_ledger_total(self):
        recs = [rec('s1', 'm%d' % i, ts='2026-10-05T%02d:%02d:00Z' % (10 + i // 4, (i % 4) * 10), u=usage(i + 1, i + 2, 100 + i, i)) for i in range(9)]
        r, rows, meta, d = run_ledger([('s1', None, recs)])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIsNotNone(rows)
        got, _ = self.hours(rows)
        self.assertEqual(round(sum(float(g['list_usd']) for g in got), 2), meta['list_usd'])
        self.assertEqual(sum(int(g['requests']) for g in got), meta['requests_priced_or_not'])


if __name__ == '__main__':
    unittest.main()
