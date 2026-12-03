#!/usr/bin/env python3
# Tests for the two usage-row columns the transcript reader now fills (aae-orc-l2ily): `branch`, from the record's gitBranch,
# and `subagent_type`, from the subagent file's meta record, and for how the by-task join treats a default branch. Everything
# runs over invented transcripts and invented rows, so nothing here reads a real home directory.
# Run: python3 -I sim/tools/test_usage_row_fill.py
import csv, io, json, os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
LEDGER = os.path.join(HERE, 'ledger-s10-axes.py')
BYTASK = os.path.join(HERE, 'usage-rows-by-task.py')
SPLIT = os.path.join(HERE, 'usage-rows-components.py')
MODEL = 'demo-model'
PRICES = {MODEL: {'in': 10000, 'cw5': 10000, 'cw1': 10000, 'cr': 10000, 'out': 10000}}


def rec(sid, n, ts='2026-10-05T10:00:00Z', branch='unset', side=False, agent=None):
    r = {'type': 'assistant', 'timestamp': ts, 'sessionId': sid, 'cwd': '/srv/demo-fleet/a', 'requestId': 'req%s' % n,
         'uuid': 'u%s' % n, 'isSidechain': side,
         'message': {'id': 'm%s' % n, 'model': MODEL, 'content': [{'type': 'text', 'text': 'SECRET-PROMPT-TEXT'}],
                     'usage': {'input_tokens': 10, 'output_tokens': 5, 'cache_read_input_tokens': 100,
                               'cache_creation_input_tokens': 0}}}
    if branch != 'unset':
        r['gitBranch'] = branch
    if agent:
        r['agentId'] = agent
    return r


def run_ledger(main, subs=()):
    """main: records of the main transcript. subs: (agent id, records, meta dict or None) for each subagent file."""
    d = tempfile.mkdtemp(prefix='fill-')
    proj = os.path.join(d, 'cfg', 'projects', 'p')
    os.makedirs(os.path.join(proj, 's1', 'subagents'))
    with open(os.path.join(proj, 's1.jsonl'), 'w') as fh:
        fh.write(json.dumps({'type': 'agent-name', 'agentName': 'acme-builder-g1-0', 'sessionId': 's1'}) + '\n')
        for r in main:
            fh.write(json.dumps(r) + '\n')
    for agent, recs, meta in subs:
        base = os.path.join(proj, 's1', 'subagents', 'agent-%s' % agent)
        with open(base + '.jsonl', 'w') as fh:
            for r in recs:
                fh.write(json.dumps(r) + '\n')
        if meta is not None:
            with open(base + '.meta.json', 'w') as fh:
                json.dump(meta, fh)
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
    rows = None
    if os.path.exists(rows_path):
        with open(rows_path) as fh:
            rows = [json.loads(l) for l in fh if l.strip()]
    return r, rows, d


class BranchTests(unittest.TestCase):
    def rows(self, main, subs=()):
        r, rows, d = run_ledger(main, subs)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIsNotNone(rows)
        return {x['request_key']: x for x in rows}

    def test_the_branch_is_the_records_git_branch(self):
        got = self.rows([rec('s1', 1, branch='build/demo/feature-x')])
        self.assertEqual(got['req1']['branch'], 'build/demo/feature-x')

    def test_a_record_with_no_git_branch_has_a_null_branch_never_empty_or_zero(self):
        got = self.rows([rec('s1', 1), rec('s1', 2, branch='')])
        self.assertIsNone(got['req1']['branch'])
        self.assertIsNone(got['req2']['branch'])

    def test_a_default_branch_is_written_as_it_is(self):
        # the row is a record of what the transcript said; the join, not the row, decides that main is no task
        got = self.rows([rec('s1', 1, branch='main')])
        self.assertEqual(got['req1']['branch'], 'main')

    def test_a_subagent_row_carries_the_branch_of_its_own_record(self):
        got = self.rows([rec('s1', 1, branch='build/demo/feature-x')],
                        [('a1', [rec('s1', 2, side=True, branch='build/demo/feature-y', agent='a1')], {'agentType': 'Explore'})])
        self.assertEqual(got['req2']['branch'], 'build/demo/feature-y')


class SubagentTypeTests(unittest.TestCase):
    def rows(self, main, subs):
        r, rows, d = run_ledger(main, subs)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIsNotNone(rows)
        return {x['request_key']: x for x in rows}, d

    def test_a_subagent_row_takes_its_type_from_the_files_meta_record(self):
        got, _ = self.rows([rec('s1', 1)], [('a1', [rec('s1', 2, side=True, agent='a1')], {'agentType': 'Explore', 'toolUseId': 'tu1'}),
                                            ('a2', [rec('s1', 3, side=True, agent='a2')], {'agentType': 'Plan'})])
        self.assertEqual(got['req2']['subagent_type'], 'Explore')
        self.assertEqual(got['req3']['subagent_type'], 'Plan')
        self.assertEqual(got['req2']['source_class'], 'subagent')

    def test_a_main_request_has_a_null_subagent_type(self):
        got, _ = self.rows([rec('s1', 1)], [('a1', [rec('s1', 2, side=True, agent='a1')], {'agentType': 'Explore'})])
        self.assertIsNone(got['req1']['subagent_type'])

    def test_a_subagent_file_with_no_meta_record_has_a_null_type_never_a_guess(self):
        got, _ = self.rows([rec('s1', 1)], [('a1', [rec('s1', 2, side=True, agent='a1')], None)])
        self.assertEqual(got['req2']['source_class'], 'subagent')
        self.assertIsNone(got['req2']['subagent_type'])

    def test_a_type_that_is_not_a_plain_name_is_dropped(self):
        got, _ = self.rows([rec('s1', 1)], [('a1', [rec('s1', 2, side=True, agent='a1')], {'agentType': 'two words and SECRET-TEXT'}),
                                            ('a2', [rec('s1', 3, side=True, agent='a2')], {'agentType': 'x' * 200}),
                                            ('a3', [rec('s1', 4, side=True, agent='a3')], {'agentType': 7})])
        for k in ('req2', 'req3', 'req4'):
            self.assertIsNone(got[k]['subagent_type'], k)

    def test_nothing_else_of_the_meta_record_reaches_the_rows(self):
        got, d = self.rows([rec('s1', 1)], [('a1', [rec('s1', 2, side=True, agent='a1')],
                                             {'agentType': 'Explore', 'description': 'SECRET-DESCRIPTION', 'toolUseId': 'tu-SECRET'})])
        text = json.dumps(got)
        self.assertEqual(got['req2']['subagent_type'], 'Explore', 'the fixture must fill the type for the leak check to mean anything')
        self.assertNotIn('SECRET', text)

    def test_the_component_split_prints_the_type_and_still_equals_the_old_subagent_work_row(self):
        r, rows, d = run_ledger([rec('s1', 1)], [('a1', [rec('s1', 2, side=True, agent='a1'), rec('s1', 3, side=True, agent='a1',
                                                                                              ts='2026-10-05T10:01:00Z')], {'agentType': 'Explore'}),
                                                 ('a2', [rec('s1', 4, side=True, agent='a2', ts='2026-10-05T10:02:00Z')], {'agentType': 'Plan'}),
                                                 ('a3', [rec('s1', 5, side=True, agent='a3', ts='2026-10-05T10:03:00Z')], None)])
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(d, 'out', 'axes-rows.csv')) as fh:
            old = sum(int(x['requests']) for x in csv.DictReader(fh) if x['activity'] == 'subagent work')
        s = subprocess.run([sys.executable, '-I', SPLIT, os.path.join(d, 'rows', 'rows.jsonl'), os.path.join(d, 'prices.json')],
                           capture_output=True, text=True)
        self.assertEqual(s.returncode, 0, s.stderr)
        sub = [x for x in csv.DictReader(io.StringIO(s.stdout)) if x['component'] == 'subagent']
        self.assertEqual({x['subagent_type']: int(x['requests']) for x in sub}, {'Explore': 2, 'Plan': 1, '': 1})
        self.assertEqual(sum(int(x['requests']) for x in sub), old)
        self.assertIn('subagent_type_missing=1', s.stderr)


def task_row(i, branch, ts='2026-10-05T10:00:00Z'):
    return {'ts': ts, 'session_key': 'demo-builder-g1-0', 'model': MODEL, 'in': 1, 'out': 1, 'cache_read': 0, 'cache_write_5m': 0,
            'cache_write_1h': 0, 'task': None, 'task_source': None, 'branch': branch}


class DefaultBranchTests(unittest.TestCase):
    def join(self, rows, branches):
        d = tempfile.mkdtemp(prefix='fill-join-')
        paths = {}
        for name, body in (('rows.jsonl', ''.join(json.dumps(x) + '\n' for x in rows)), ('prices.json', json.dumps(PRICES)),
                           ('relay-log.md', '# Relay log\n'), ('branches.json', json.dumps(branches))):
            paths[name] = os.path.join(d, name)
            with open(paths[name], 'w') as fh:
                fh.write(body)
        r = subprocess.run([sys.executable, '-I', BYTASK, paths['rows.jsonl'], paths['prices.json'], paths['relay-log.md'],
                            '--branch-tasks', paths['branches.json']], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return {(x['task'], x['task_source']): int(x['requests']) for x in csv.DictReader(io.StringIO(r.stdout))}

    def test_a_feature_branch_assigns_its_task(self):
        got = self.join([task_row(1, 'build/demo/feature-x')], {'build/demo/feature-x': 'I-7'})
        self.assertEqual(got.get(('I-7', 'branch')), 1)

    def test_main_and_develop_are_no_task_even_when_the_map_names_them(self):
        got = self.join([task_row(1, 'main'), task_row(2, 'develop')], {'main': 'I-8', 'develop': 'I-9'})
        self.assertNotIn(('I-8', 'branch'), got)
        self.assertNotIn(('I-9', 'branch'), got)
        self.assertEqual(got.get(('', 'none')), 2)


if __name__ == '__main__':
    unittest.main()
