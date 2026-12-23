#!/usr/bin/env python3
# Tests for outcomes-file.py and cost-of-pass.py (paper R4, step 1.5). Everything runs over invented pull requests, asks,
# tickets and by-task tables, so nothing here reads GitHub, bd or a transcript.
# Run: python3 -I sim/tools/test_cost_of_pass.py
import csv, json, os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
OUTCOMES = os.path.join(HERE, 'outcomes-file.py')
COP = os.path.join(HERE, 'cost-of-pass.py')
BY_TASK_COLS = 'task,task_source,requests,tokens,list_usd,unpriced,share_requests,share_list_usd'


def pr(number, state='MERGED', at='2026-11-10T00:00:00Z', text='', repo='Demo/one', branch=None, reviews=()):
    return {'repo': repo, 'number': number, 'state': state, 'mergedAt': at if state == 'MERGED' else None,
            'closedAt': None if state == 'OPEN' else at, 'headRefName': branch or 'work/%d' % number, 'text': text,
            'reviews': list(reviews)}


def scratch():
    return tempfile.mkdtemp(prefix='cop-')


def write(path, body):
    with open(path, 'w') as fh:
        fh.write(body)
    return path


def run(script, *args):
    return subprocess.run([sys.executable, '-I', script] + list(args), capture_output=True, text=True)


class Base(unittest.TestCase):
    def outcomes(self, prs, bd=None, asks=None, extra=()):
        d = scratch()
        src = {'prs': prs}
        if bd is not None:
            src['bd_issues'] = bd
        args = [write(os.path.join(d, 'in.json'), json.dumps(src)), os.path.join(d, 'outcomes.jsonl')]
        if asks is not None:
            args += ['--asks', write(os.path.join(d, 'asks.jsonl'), ''.join(json.dumps(a) + '\n' for a in asks))]
        r = run(OUTCOMES, *(args + list(extra)))
        self.assertEqual(r.returncode, 0, 'outcomes-file.py failed: ' + r.stderr)
        self.assertTrue(os.path.exists(args[1]), 'outcomes-file.py wrote no outcomes file')
        with open(args[1]) as fh:
            return args[1], [json.loads(x) for x in fh], fh.name

    def events(self, prs):
        # the outcomes file cost-of-pass reads; with none written, an empty one, so a cost test fails on its own figure
        d = scratch()
        out = os.path.join(d, 'outcomes.jsonl')
        r = run(OUTCOMES, write(os.path.join(d, 'in.json'), json.dumps({'prs': prs})), out)
        self.assertEqual(r.returncode, 0, 'outcomes-file.py failed: ' + r.stderr)
        return out if os.path.exists(out) else write(out, '')

    def table(self, spend, unassigned=0.0, unpriced=0):
        total = sum(spend.values()) + unassigned
        lines = [BY_TASK_COLS]
        lines += ['%s,cast,1,10,%.6f,0,0.0000,0.0000' % (k, v) for k, v in spend.items()]
        lines.append(',none,1,10,%.6f,%d,0.0000,%.4f' % (unassigned, unpriced, unassigned / total if total else 0))
        lines.append('TOTAL,,%d,10,%.6f,%d,1.0000,1.0000' % (len(spend) + 1, total, unpriced))
        return write(os.path.join(scratch(), 'by-task.csv'), '\n'.join(lines) + '\n')

    def cop(self, prs, spend, period='2026-11', **kw):
        path = self.events(prs)
        r = run(COP, path, period, '--spend', 'hosta=' + self.table(spend, **kw))
        self.assertEqual(r.returncode, 0, 'cost-of-pass.py failed: ' + r.stderr)
        return {g['repo']: g for g in csv.DictReader(r.stdout.splitlines())}

    def cells(self, got, repo, **want):
        self.assertIn(repo, got, 'no line for repo %s' % repo)
        self.assertEqual({k: got[repo].get(k) for k in want}, want, 'wrong figures for %s' % repo)


class OutcomesTests(Base):
    def test_merged_and_unmerged_prs_become_rows_with_their_tickets_and_no_text(self):
        _, rows, _ = self.outcomes([pr(1, text='SECRET-BODY\nCloses: aae-orc-aaaa, aae-orc-bbbb\nRefs: aae-orc-cccc'),
                                    pr(2, state='CLOSED'), pr(3, state='OPEN')])
        got = {(r['kind'], r.get('ref')): r for r in rows}
        self.assertIn(('pr_merged', 'demo/one#1'), got, 'a merged PR has no outcome row')
        self.assertEqual(got[('pr_merged', 'demo/one#1')]['tasks'], ['aae-orc-aaaa', 'aae-orc-bbbb', 'aae-orc-cccc'],
                         'the Closes and Refs ids are not the PR tasks')
        self.assertIn(('pr_closed_unmerged', 'demo/one#2'), got, 'an unmerged PR has no outcome row')
        self.assertNotIn('demo/one#3', [r.get('ref') for r in rows], 'an open PR got an outcome row')
        self.assertNotIn('SECRET-BODY', json.dumps(rows), 'body text reached the outcomes file')

    def test_review_fix_ask_and_ticket_events(self):
        _, rows, _ = self.outcomes(
            [pr(1, reviews=[{'state': 'APPROVED', 'submittedAt': '2026-11-09T00:00:00Z'}]), pr(2, text='Fixes-PR: Demo/one#1')],
            bd=[{'id': 'aae-orc-aaaa', 'issue_type': 'bug', 'closed_at': '2026-11-11T00:00:00Z'}, {'id': 'aae-orc-open', 'issue_type': 'task'}],
            asks=[{'ask_id': 'I-1', 'received_at': '2026-11-01T00:00:00Z'},
                  {'event': 'close', 'ask_id': 'I-1', 'closed_at': '2026-11-02T00:00:00Z', 'outcome': 'done'}])
        kinds = {r['kind']: r for r in rows}
        self.assertEqual(kinds.get('review', {}).get('verdict'), 'APPROVED', 'no review row with its verdict')
        self.assertEqual(kinds.get('fix', {}).get('target'), 'demo/one#1', 'no fix row naming its target')
        self.assertEqual(kinds.get('ask_closed', {}).get('how'), 'done', 'no ask close row with how it closed')
        self.assertEqual((kinds.get('bd_closed', {}).get('id'), kinds.get('bd_closed', {}).get('type')), ('aae-orc-aaaa', 'bug'),
                         'no ticket close row with its type')

    def test_a_source_not_given_is_a_gap_row(self):
        _, rows, _ = self.outcomes([pr(1)])
        self.assertEqual(sorted(r['source'] for r in rows if r['kind'] == 'gap'), ['asks', 'bd_issues'],
                         'a source that was not read has no gap row')

    def test_branch_map_keeps_only_unambiguous_non_default_head_branches(self):
        out = os.path.join(scratch(), 'branches.json')
        self.outcomes([pr(1, branch='feat/a'), pr(2, branch='feat/twice'), pr(3, repo='Demo/two', branch='feat/twice'),
                       pr(4, branch='main'), pr(5, state='OPEN', branch='feat/open')], extra=['--branch-map', out])
        self.assertTrue(os.path.exists(out), 'no branch map written')
        with open(out) as fh:
            self.assertEqual(json.load(fh), {'feat/a': 'demo/one#1'}, 'the branch map links a branch it cannot attribute')


class CostOfPassTests(Base):
    def test_unmerged_spend_is_charged_to_the_merged_changes(self):
        got = self.cop([pr(1, text='Closes: t-1'), pr(2, text='Closes: t-2'), pr(3, state='CLOSED', text='Refs: t-3')],
                       {'t-1': 10.0, 't-2': 30.0, 't-3': 8.0})
        self.cells(got, 'demo/one', n='2', p25='19.00', median='24.00', p75='29.00', pooled_usd_per_merge='24.00', unmerged_usd='8.00')

    def test_a_merge_with_no_spend_lowers_join_coverage_and_is_never_zero(self):
        got = self.cop([pr(1, text='Closes: t-1'), pr(2, text='Closes: t-2'), pr(3, text='Closes: t-none')], {'t-1': 10.0, 't-2': 30.0})
        self.cells(got, 'demo/one', merged='3', merged_matched='2', join_coverage='0.6667', n='2', median='20.00')

    def test_no_matched_merge_prints_na_and_keeps_the_unmerged_spend(self):
        got = self.cop([pr(1), pr(2, state='CLOSED', text='Refs: t-2')], {'t-2': 5.0})
        self.cells(got, 'demo/one', n='0', p25='n/a', median='n/a', p75='n/a', pooled_usd_per_merge='n/a', unmerged_usd='5.00')

    def test_one_tasks_spend_is_shared_between_its_pull_requests_and_counted_once(self):
        got = self.cop([pr(1, text='Closes: t-1'), pr(2, text='Refs: t-1')], {'t-1': 12.0})
        self.cells(got, 'demo/one', merged_matched='2', n='1', median='6.00', pooled_usd_per_merge='6.00')

    def test_spend_keyed_by_pr_ref_and_by_ticket_both_reach_the_change(self):
        got = self.cop([pr(1, text='Closes: t-1')], {'t-1': 4.0, 'Demo/one#1': 3.0})
        self.cells(got, 'demo/one', median='7.00')

    def test_a_task_across_two_repos_is_split(self):
        got = self.cop([pr(1, text='Closes: t-1'), pr(2, repo='Demo/two', text='Refs: t-1')], {'t-1': 10.0})
        self.cells(got, 'demo/one', median='5.00')
        self.cells(got, 'demo/two', median='5.00')

    def test_only_outcomes_that_ended_in_the_period_count(self):
        got = self.cop([pr(1, text='Closes: t-1'), pr(2, at='2026-10-31T23:59:59Z', text='Closes: t-2')], {'t-1': 10.0, 't-2': 30.0})
        self.cells(got, 'demo/one', merged='1', median='10.00', pooled_usd_per_merge='10.00')

    def test_unassigned_share_unpriced_and_unmatched_spend_are_printed(self):
        got = self.cop([pr(1, text='Closes: t-1')], {'t-1': 10.0, 'I-9': 30.0}, unassigned=60.0, unpriced=2)
        self.cells(got, 'demo/one', unassigned_share='0.6000', unpriced='2')
        self.cells(got, 'ALL', unassigned_share='0.6000', unmatched_usd='30.00')

    def test_change_fail_rate_sits_beside_the_figure(self):
        got = self.cop([pr(1, at='2026-11-02T00:00:00Z', text='Closes: t-1'), pr(2, text='Fixes-PR: Demo/one#1\nFixes-PR: Demo/one#1')],
                       {'t-1': 10.0})
        self.cells(got, 'demo/one', change_fail='1/2', change_fail_rate='0.5000')

    def test_spend_from_two_hosts_is_summed_and_both_are_named(self):
        path = self.events([pr(1, text='Closes: t-1')])
        r = run(COP, path, '2026-11', '--spend', 'hosta=' + self.table({'t-1': 1.0}), '--spend', 'hostb=' + self.table({'t-1': 2.0}))
        self.assertEqual(r.returncode, 0, 'cost-of-pass.py failed: ' + r.stderr)
        got = {g['repo']: g for g in csv.DictReader(r.stdout.splitlines())}
        self.cells(got, 'demo/one', median='3.00', hosts='hosta+hostb')

    def test_a_host_given_twice_or_a_table_with_no_total_is_refused(self):
        path = self.events([pr(1)])
        t = self.table({'t-1': 1.0})
        r = run(COP, path, '2026-11', '--spend', 'hosta=' + t, '--spend', 'hosta=' + t)
        self.assertIn('twice', r.stderr, 'a host given twice was not refused by name')
        self.assertNotEqual(r.returncode, 0)
        cut = write(os.path.join(scratch(), 'cut.csv'), BY_TASK_COLS + '\nt-1,cast,1,1,1.000000,0,1,1\n')
        r = run(COP, path, '2026-11', '--spend', 'hosta=' + cut)
        self.assertIn('TOTAL', r.stderr, 'a truncated by-task table was not refused by name')
        self.assertNotEqual(r.returncode, 0)


if __name__ == '__main__':
    unittest.main()
