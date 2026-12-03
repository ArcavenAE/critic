#!/usr/bin/env python3
# Tests for the opt-in signals output of ledger-s10-axes.py (aae-orc-p561b, 12-factor study step 0).
# Every transcript here is invented. The signals file holds counts per role and session ordinal only: no command
# text, no hash, no path, no session id. Run: python3 -I sim/tools/test_ledger_s10_signals.py
import csv, os, re, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_ledger_s10_axes import MODEL, SCRIPT, run  # noqa: E402

ON = {'LEDGER_SIGNALS': '1'}
COLS = ['cluster', 'role', 'session_ordinal', 'tool_results', 'bytes_total', 'bytes_check_pass', 'bytes_check_fail',
        'bytes_other', 'check_runs', 'repeat_runs']
BUILDER = 'acme-builder-g1-0'
STAT_ITEMS = ('C1 passing-check share of builder tool-result bytes',
              'C2 runs of 3 or more consecutive identical failing commands per session')
THRESHOLDS = ('study reading: above about 5 percent; a reading, not a gate',
              'study reading: above 1 per 10 sessions; a reading, not a gate')
NUMBER = re.compile(r'^[0-9]+(\.[0-9]+)?$')
USAGE = {'input_tokens': 10, 'output_tokens': 5, 'cache_read_input_tokens': 100, 'cache_creation_input_tokens': 0}


def use(sid, key, tool, cmd, ts):
    block = {'type': 'tool_use', 'id': 'tu-%s' % key, 'name': tool,
             'input': {'command': cmd} if tool == 'Bash' else {'file_path': '/srv/demo/f'}}
    return {'type': 'assistant', 'timestamp': ts, 'sessionId': sid, 'cwd': '/srv/demo-fleet/a', 'requestId': 'r%s' % key,
            'uuid': 'u%s' % key, 'message': {'id': 'm%s' % key, 'model': MODEL, 'content': [block], 'usage': USAGE}}


def result(sid, key, content, is_error=None, ts='2026-10-05T10:00:30Z'):
    block = {'type': 'tool_result', 'tool_use_id': 'tu-%s' % key, 'content': content}
    if is_error is not None:
        block['is_error'] = is_error
    return {'type': 'user', 'timestamp': ts, 'sessionId': sid, 'cwd': '/srv/demo-fleet/a', 'uuid': 'ur%s' % key,
            'message': {'role': 'user', 'content': [block]}}


def session(sid, steps, hour=10, name=BUILDER):
    """steps: (tool, command, result size in bytes, is_error). One tool call and its result per step, in order."""
    recs = []
    for i, (tool, cmd, size, err) in enumerate(steps):
        key = '%s-%d' % (sid, i)
        ts = '2026-10-05T%02d:%02d:00Z' % (hour, i)
        recs.append(use(sid, key, tool, cmd, ts))
        recs.append(result(sid, key, 'x' * size, err, ts='2026-10-05T%02d:%02d:30Z' % (hour, i)))
    return (sid, name, recs)


def sig(res):
    assert 'signals.csv' in res, 'no signals.csv written; files: %s' % sorted(k for k in res if not k.startswith('_'))
    assert res['signals.csv'], 'signals.csv has a header and no rows'
    return res['signals.csv']


def one(sessions, **kw):
    return sig(run(SCRIPT, sessions, env_extra=ON, **kw))


class T(unittest.TestCase):
    def test_off_by_default_and_rows_unchanged_when_on(self):
        sessions = [session('s1', [('Bash', 'ax test', 100, False), ('Bash', 'ls', 50, False)])]
        off = run(SCRIPT, sessions)
        on = run(SCRIPT, sessions, env_extra=ON)
        self.assertTrue('signals.csv' not in off, 'signals.csv written with the flag off')
        self.assertTrue('signals.csv' in on, 'no signals.csv written when LEDGER_SIGNALS=1')
        for f in off:
            if not f.startswith('_'):
                self.assertEqual(off[f], on[f], f)

    def test_header_is_counts_only(self):
        rows = one([session('s1', [('Bash', 'ax test', 100, False)])])
        self.assertEqual(list(rows[0].keys()), COLS)

    def test_c1_split_by_pass_fail_other(self):
        rows = one([session('s1', [('Bash', 'ax test', 1000, False), ('Bash', 'cargo build', 400, True),
                                   ('Bash', 'ls -la', 100, False)])])
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r['role'], r['session_ordinal']), ('builder', '1'))
        self.assertEqual((r['tool_results'], r['bytes_total'], r['bytes_check_pass'], r['bytes_check_fail'],
                          r['bytes_other'], r['check_runs']), ('3', '1500', '1000', '400', '100', '2'))

    def test_missing_error_flag_reads_as_pass(self):
        rows = one([session('s1', [('Bash', 'ax lint', 70, None)])])
        self.assertEqual((rows[0]['bytes_check_pass'], rows[0]['bytes_check_fail']), ('70', '0'))

    def test_verb_list_counts_checks_and_only_checks(self):
        checks = ['ax test', 'ax build', 'ax lint', 'cargo test', 'cargo build --release', 'cargo clippy -- -D warnings',
                  'go test ./...', 'go build ./cmd/...', 'go vet ./...', 'golangci-lint run', 'cd sub && ax test',
                  'FOO=1 ax test', '/opt/bin/ax test', 'ax test 2>&1 | tail -5']
        others = ['git status', 'ls', 'ax claim x', 'cargo run', 'go mod tidy', 'echo ax test', 'cat ax']
        rows = one([session('s1', [('Bash', c, 10, False) for c in checks + others])])
        self.assertEqual(rows[0]['check_runs'], str(len(checks)))
        self.assertEqual(rows[0]['bytes_check_pass'], str(10 * len(checks)))
        self.assertEqual(rows[0]['bytes_other'], str(10 * len(others)))

    def test_extended_verbs_and_wrappers_count_as_checks(self):
        checks = ['env -i HOME=/x go test ./...', 'timeout 300 go test ./...', 'nice -n 5 cargo test', 'time cargo build',
                  'cargo +1.99.1 test', 'cargo fmt --check', 'cargo fmt', 'cargo check', 'gofmt -l .', 'pytest -q',
                  'python3 -m unittest discover', 'python3 -m pytest tests/', 'python3 -I sim/tools/test_x.py',
                  'python3 test_x.py', 'just test', 'just ci', 'just validate', 'just lint', 'just check', 'make test',
                  'make check', 'make lint', '(cd sub && go test ./...)', 'FOO=1 timeout 60 env -i go vet ./...',
                  'env -i HOME=/x PATH=/bin cargo clippy']
        others = ['python3 -', 'python3 -I', "python3 -c 'print(1)'", 'python3 sim/tools/usage-rows.py', 'bash tools/tests/x.sh',
                  'just deploy', 'make install', 'gofmt -w .', 'timeout 5 sleep 1', 'env', 'time ls', 'echo pytest',
                  'cat test_x.py', 'python3 notatest.py', 'cargo +1.99.1 run', 'env -i HOME=/x ls']
        rows = one([session('s1', [('Bash', c, 10, False) for c in checks + others])])
        self.assertEqual((rows[0]['check_runs'], rows[0]['bytes_check_pass'], rows[0]['bytes_other']),
                         (str(len(checks)), str(10 * len(checks)), str(10 * len(others))))

    def test_a_wrapped_failing_command_repeats_as_one_command(self):
        steps = [('Bash', 'env -i HOME=/x go test ./...', 10, True)] * 3
        rows = one([session('s1', steps)])
        self.assertEqual((rows[0]['check_runs'], rows[0]['bytes_check_fail'], rows[0]['repeat_runs']), ('3', '30', '1'))

    def _split(self, checks, others):
        rows = one([session('s1', [('Bash', c, 10, False) for c in checks + others])])
        return (rows[0]['check_runs'], rows[0]['bytes_other']), (str(len(checks)), str(10 * len(others)))

    def test_wrapper_options_are_stripped(self):
        checks = ['env -u FOO go test ./...', 'env -i -u FOO HOME=/x go test ./...', 'timeout -k 5 60 go test ./...',
                  'timeout -s KILL 60 go test ./...', 'timeout 1m go test ./...', 'nice go test ./...',
                  'nice -n 5 go test ./...', 'time -p go test ./...', 'time go test ./...']
        got, want = self._split(checks, [])
        self.assertEqual(got[0], want[0])

    def test_cargo_toolchain_with_other_verbs(self):
        checks = ['cargo +nightly build', 'cargo +1.99.1 clippy', 'cargo +stable check', 'cargo +stable test']
        others = ['cargo +nightly run', 'cargo +stable doc', 'cargo +nightly']
        got, want = self._split(checks, others)
        self.assertEqual(got, want)

    def test_a_wrapper_with_a_non_check_command_is_not_a_check(self):
        others = ['nice ls', 'timeout -k 5 60 ls', 'env -u FOO ls', 'time -p ls', 'nice -n 5 echo go test']
        got, want = self._split([], others)
        self.assertEqual(got[1], want[1])
        self.assertEqual(got[0], '0')

    def test_only_the_named_wrappers_are_stripped(self):
        others = ['sudo go test ./...', 'nohup go test ./...', 'xargs go test', "bash -c 'go test ./...'"]
        got, want = self._split([], others)
        self.assertEqual((got[0], got[1]), ('0', want[1]))

    def test_c2_identity_is_the_command_after_wrapper_stripping(self):
        mixed = ['go test ./pkg', 'env -i HOME=/x go test ./pkg', 'timeout 60 go test ./pkg']
        rows = one([session('s1', [('Bash', c, 10, True) for c in mixed])])
        self.assertEqual((rows[0]['check_runs'], rows[0]['repeat_runs']), ('3', '1'))

    def test_c2_different_arguments_are_different_commands(self):
        rows = one([session('s1', [('Bash', c, 10, True) for c in ('go test ./a', 'go test ./b', 'go test ./a')])])
        self.assertEqual((rows[0]['check_runs'], rows[0]['repeat_runs']), ('3', '0'))

    def test_non_bash_tool_results_are_other(self):
        rows = one([session('s1', [('Read', '', 300, False), ('Bash', 'ax test', 100, False)])])
        self.assertEqual((rows[0]['bytes_total'], rows[0]['bytes_other'], rows[0]['check_runs']), ('400', '300', '1'))

    def test_size_is_utf8_bytes_of_text_blocks(self):
        recs = [use('s1', 'a', 'Bash', 'ax test', '2026-10-05T10:00:00Z'),
                result('s1', 'a', [{'type': 'text', 'text': 'hé'}, {'type': 'image', 'source': 'x' * 999},
                                   {'type': 'text', 'text': 'ab'}], False)]
        rows = one([('s1', BUILDER, recs)])
        self.assertEqual(rows[0]['bytes_total'], '5')

    def test_orphan_result_counts_as_other(self):
        recs = [result('s1', 'nouse', 'x' * 40, False)]
        rows = one([('s1', BUILDER, recs)])
        self.assertEqual((rows[0]['bytes_total'], rows[0]['bytes_other'], rows[0]['check_runs']), ('40', '40', '0'))

    def test_results_outside_the_month_are_not_counted(self):
        s = session('s1', [('Bash', 'ax test', 100, False)])
        s[2].append(use('s1', 'late', 'Bash', 'ax test', '2026-11-05T10:00:00Z'))
        s[2].append(result('s1', 'late', 'x' * 900, False, ts='2026-11-05T10:00:30Z'))
        rows = one([s])
        self.assertEqual(rows[0]['bytes_total'], '100')

    def test_only_builder_role_and_ordinals_follow_first_activity(self):
        a = session('sa', [('Bash', 'ax test', 10, False)], hour=12)
        b = session('sb', [('Bash', 'ax test', 20, False)], hour=9)
        c = session('sc', [('Bash', 'ax test', 30, False)], hour=8, name='acme-reviewer-g1-0')
        d = session('sd', [('Bash', 'ax test', 40, False)], hour=11, name='acme-supervisor-g1-0')
        rows = one([a, b, c, d])
        self.assertEqual([(r['role'], r['session_ordinal'], r['bytes_total']) for r in rows],
                         [('builder', '1', '20'), ('builder', '2', '10')])

    def test_c2_runs_of_three_or_more_identical_failures(self):
        def runs(steps):
            return one([session('s1', [('Bash', c, 10, e) for c, e in steps])])[0]['repeat_runs']
        f = lambda c, n: [(c, True)] * n  # noqa: E731
        self.assertEqual(runs(f('ax test', 2)), '0')
        self.assertEqual(runs(f('ax test', 3)), '1')
        self.assertEqual(runs(f('ax test', 5)), '1')
        self.assertEqual(runs(f('ax test', 3) + [('ls', False)] + f('ax test', 3)), '2')
        self.assertEqual(runs(f('ax test', 2) + [('ax test', False)] + f('ax test', 2)), '0')
        self.assertEqual(runs(f('ax test', 3) + f('ax build', 3)), '2')
        self.assertEqual(runs([('ls', True)] * 3), '1')

    def test_c2_a_tool_call_between_breaks_the_run(self):
        steps = [('Bash', 'ax test', 10, True), ('Bash', 'ax test', 10, True), ('Edit', '', 5, False),
                 ('Bash', 'ax test', 10, True)]
        self.assertEqual(one([session('s1', steps)])[0]['repeat_runs'], '0')

    def test_c2_passing_repeats_do_not_count(self):
        self.assertEqual(one([session('s1', [('Bash', 'ax test', 10, False)] * 4)])[0]['repeat_runs'], '0')

    def test_nothing_but_role_and_integers_is_written(self):
        secret = 'ZZSECRETMARKERZZ'
        steps = [('Bash', 'cargo test --features %s' % secret, 10, True)] * 3
        sessions = [('uuid-abc-123', BUILDER, session('uuid-abc-123', steps)[2])]
        res = run(SCRIPT, sessions, env_extra=ON)
        rows = sig(res)
        for r in rows:
            for k, v in r.items():
                if k == 'role':
                    self.assertEqual(v, 'builder')
                elif k == 'cluster':
                    self.assertEqual(v, 'demo')
                else:
                    self.assertTrue(v.isdigit(), (k, v))
        # signals-stats.csv: every cell is a fixed label, a number, 'n/a' or the fixed threshold text
        self.assertTrue(res.get('signals-stats.csv'), 'signals-stats.csv has no rows')
        for r in res['signals-stats.csv']:
            self.assertEqual(r['cluster'], 'demo')
            self.assertIn(r['item'], STAT_ITEMS)
            self.assertIn(r['unit'], ('percent', 'runs'))
            self.assertTrue(r['n'].isdigit(), r['n'])
            for k in ('median', 'p25', 'p75'):
                self.assertTrue(r[k] == 'n/a' or NUMBER.match(r[k]), (k, r[k]))
            self.assertIn(r['study_threshold'], THRESHOLDS)
        # the two underscore keys are not output files: _cr lists files with a carriage return, _stderr is the run's stderr.
        # Neither is skipped here: the first must be empty and the second is scanned like every file.
        self.assertEqual(res['_cr'], [])
        for name, body in res.items():
            text = body if isinstance(body, str) else repr(body)
            for needle in (secret, 'uuid-abc-123', '/srv/demo-fleet', 'cargo', 'ax test'):
                self.assertNotIn(needle, text, name)

    def test_stats_file_reads_c1_and_c2_with_study_thresholds(self):
        s1 = session('s1', [('Bash', 'ax test', 1000, False), ('Bash', 'ls', 1000, False)], hour=9)
        s2 = session('s2', [('Bash', 'ls', 1000, False)] + [('Bash', 'ax test', 10, True)] * 3, hour=10)
        res = run(SCRIPT, [s1, s2], env_extra=ON)
        self.assertTrue('signals-stats.csv' in res, 'no signals-stats.csv written')
        by = {r['item']: r for r in res['signals-stats.csv']}
        for item in ('C1 passing-check share of builder tool-result bytes', 'C2 runs of 3 or more consecutive identical failing commands per session'):
            self.assertIn(item, by, 'no stats row for ' + item)
        c1 = by['C1 passing-check share of builder tool-result bytes']
        self.assertEqual((c1['unit'], c1['n'], c1['median'], c1['p25'], c1['p75']), ('percent', '2', '25', '12.5', '37.5'))
        self.assertIn('5 percent', c1['study_threshold'])
        c2 = by['C2 runs of 3 or more consecutive identical failing commands per session']
        self.assertEqual((c2['unit'], c2['n'], c2['median'], c2['p25'], c2['p75']), ('runs', '2', '0.5', '0.25', '0.75'))
        self.assertIn('1 per 10 sessions', c2['study_threshold'])

    def test_stats_n_is_zero_not_a_number_with_no_builder_sessions(self):
        res = run(SCRIPT, [session('s1', [('Bash', 'ax test', 10, False)], name='acme-reviewer-g1-0')], env_extra=ON)
        self.assertTrue('signals-stats.csv' in res, 'no signals-stats.csv written')
        c1s = [r for r in res['signals-stats.csv'] if r['item'].startswith('C1')]
        self.assertEqual(len(c1s), 1, 'no C1 row in signals-stats.csv')
        c1 = c1s[0]
        self.assertEqual((c1['n'], c1['median'], c1['p25'], c1['p75']), ('0', 'n/a', 'n/a', 'n/a'))


if __name__ == '__main__':
    unittest.main()
