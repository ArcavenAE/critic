#!/usr/bin/env python3
# cost-of-pass.py: cost per merged change, by repository, for one month. Definition: docs/analysis/glossary.md#cost-of-pass.
# A join of two files, with no counting or pricing rule of its own: the outcomes file (outcomes-file.py) and the by-task
# table of each host (usage-rows-by-task.py, which carries the price and the unassigned share).
# Usage: python3 -I cost-of-pass.py OUTCOMES_JSONL YYYY-MM --spend HOST=BY_TASK_CSV [--spend HOST=BY_TASK_CSV]...
# Spend reaches a pull request through a bd id on its Closes: or Refs: lines, or through its own ref owner/repo#n (which is
# also how a head branch joins, by outcomes-file.py --branch-map). A key linked by several finished PRs is split equally
# between them, so no dollar counts twice. The third link the paper names, the PR ref found in the session that opened the
# PR, is not read. Spend on an ask id that no PR names does not join; it is in unmatched_usd.
# How the figure is computed:
#   item      a task (the first key of a PR that has spend) with a merged PR in the month. Its value is the spend on its PRs
#             that ended in the month, over its merged PRs, plus the repository's spend on unmerged attempts (tasks with no
#             merge in that repository in that month, so one that merges later or elsewhere counts as unmerged here)
#             spread equally over every matched merged PR. So failed attempts are charged to the successes. The equal
#             spread is an assumption: the paper and the glossary do not say how unmerged spend enters a median. The script
#             says so on stderr with every run.
#   median, p25, p75, n   over items, by linear interpolation. pooled_usd_per_merge is all matched spend of the month over
#             matched merged PRs. A repository with unmerged spend and no matched merge has n/a for both on its own line; on
#             the ALL line that spend is in pooled_usd_per_merge and in no item, so it is not in the median.
#   unmerged, unmerged_matched   PRs closed unmerged in the month, and those that matched any spend
#   unmerged_usd    spend on those PRs, whichever task they belong to. n/a when none matched: not known is not free.
#   month_usd       all spend matched to PRs that ended in the month; n/a when no PR matched
#   outside_month_usd   (ALL line) spend linked to finished PRs that ended in another month
#   unmatched_usd       (ALL line) spend with a task that no finished PR links
#   unassigned_usd      (ALL line) spend no task rule assigned
#             On the ALL line month_usd + outside_month_usd + unmatched_usd + unassigned_usd is the tables' total spend.
#   join_coverage   merged PRs that matched any spend over merged PRs. A PR with no spend is left out, never read as 0.
#   change_fail     merged PRs of the month that a later merged PR names in a Fixes-PR: trailer (fix-rates.py's rule)
#   unassigned_share   the share of list dollars no task rule assigned, over every host's table
# The month is that of the merge or close. Spend counts only as far back as the by-task tables' window reaches, so a task
# begun before that window reads low. n/a means there is nothing to divide. A diagnostic, never a gate (ADR-007).
import argparse, collections, csv, json, re, sys

ap = argparse.ArgumentParser()
ap.add_argument('outcomes'); ap.add_argument('period'); ap.add_argument('--spend', action='append', required=True)
a = ap.parse_args()
if not re.fullmatch(r'[0-9]{4}-(0[1-9]|1[0-2])', a.period):
    sys.exit('cost-of-pass.py: the period is YYYY-MM, got %r' % a.period)
PR_REF = re.compile(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#[0-9]+')


def norm(k):
    return k.lower() if PR_REF.fullmatch(k) else k


hosts, spend, seen = [], collections.Counter(), set()
total = unassigned = 0.0
unpriced = 0
for item in a.spend:
    host, _, path = item.partition('=')
    if not host or not path:
        sys.exit('cost-of-pass.py: --spend is HOST=BY_TASK_CSV, got %r' % item)
    if host in hosts:
        sys.exit('cost-of-pass.py: host %s is given twice; its spend would count twice' % host)
    hosts.append(host)
    with open(path, encoding='utf-8') as fh:
        text = fh.read()
    table = list(csv.DictReader(text.splitlines()))
    if not table or table[-1].get('task') != 'TOTAL':
        sys.exit('cost-of-pass.py: %s does not end in a TOTAL line, so it is not a whole by-task table' % path)
    if text in seen and float(table[-1]['list_usd']):   # hosts with no spend all print the same table
        sys.exit('cost-of-pass.py: %s is the same table as one already given; its spend would count twice' % path)
    seen.add(text)
    # each line is rounded to six decimals once, so the sum can differ by up to that much per line
    if abs(sum(float(r['list_usd']) for r in table[:-1]) - float(table[-1]['list_usd'])) > 1e-6 * len(table):
        sys.exit('cost-of-pass.py: the lines of %s do not add up to its TOTAL line' % path)
    total += float(table[-1]['list_usd'])
    unpriced += int(table[-1]['unpriced'])
    for r in table[:-1]:
        if r['task']:
            spend[norm(r['task'])] += float(r['list_usd'])
        else:
            unassigned += float(r['list_usd'])

with open(a.outcomes, encoding='utf-8') as fh:
    events = [json.loads(line) for line in fh if line.strip()]
prs = list({e['ref']: e for e in events if e['kind'] in ('pr_merged', 'pr_closed_unmerged')}.values())
links = collections.Counter()
for p in prs:
    p['keys'] = list(dict.fromkeys(p['tasks'] + [p['ref']]))
    links.update(p['keys'])
for p in prs:
    hit = [k for k in p['keys'] if spend.get(k)]
    p['task'] = hit[0] if hit else None
    p['usd'] = sum(spend[k] / links[k] for k in hit)
month = [p for p in prs if p['at'][:7] == a.period]
merged_at = {p['ref']: p['at'] for p in prs if p['kind'] == 'pr_merged'}
failed = {e['target'] for e in events if e['kind'] == 'fix' and e['target'] in merged_at and merged_at[e['target']] < e['at']}


def quantile(v, q):
    pos = q * (len(v) - 1)
    lo = int(pos)
    return v[lo] + (v[min(lo + 1, len(v) - 1)] - v[lo]) * (pos - lo)


def over(x, whole, fmt):
    return fmt % (x / whole) if whole else 'n/a'


def figures(group):
    merged = [p for p in group if p['kind'] == 'pr_merged']
    matched = [p for p in merged if p['task']]
    unmerged = [p for p in group if p['kind'] == 'pr_closed_unmerged']
    tasks = collections.defaultdict(lambda: [0, 0.0])   # per task: merged PRs, spend
    for p in matched:
        tasks[p['task']][0] += 1
        tasks[p['task']][1] += p['usd']
    pool = 0.0
    for p in unmerged:
        if p['task'] in tasks:
            tasks[p['task']][1] += p['usd']
        else:
            pool += p['usd']
    values = [usd / n + pool / len(matched) for n, usd in tasks.values()]
    return {'merged': len(merged), 'matched': len(matched), 'values': values,
            'unmerged': len(unmerged), 'unmerged_matched': sum(1 for p in unmerged if p['task']),
            'all_usd': pool + sum(usd for _, usd in tasks.values()),
            'unmerged_usd': sum(p['usd'] for p in unmerged), 'failed': sum(p['ref'] in failed for p in merged)}


COLS = ['repo', 'period', 'hosts', 'merged', 'merged_matched', 'join_coverage', 'n', 'p25', 'median', 'p75',
        'pooled_usd_per_merge', 'unmerged', 'unmerged_matched', 'unmerged_usd', 'month_usd', 'outside_month_usd', 'unmatched_usd',
        'unassigned_usd', 'change_fail', 'change_fail_rate', 'unassigned_share', 'unpriced']


def line(repo, f, rest=('', '', '')):   # rest: outside_month_usd, unmatched_usd, unassigned_usd, on the ALL line
    v = sorted(f['values'])
    q = ['%.2f' % quantile(v, x) if v else 'n/a' for x in (0.25, 0.5, 0.75)]
    return [repo, a.period, '+'.join(hosts), f['merged'], f['matched'], over(f['matched'], f['merged'], '%.4f'), len(v), *q,
            over(f['all_usd'], f['matched'], '%.2f'), f['unmerged'], f['unmerged_matched'],
            '%.2f' % f['unmerged_usd'] if f['unmerged_matched'] else 'n/a',
            '%.2f' % f['all_usd'] if f['matched'] or f['unmerged_matched'] else 'n/a', *rest,
            '%d/%d' % (f['failed'], f['merged']), over(f['failed'], f['merged'], '%.4f'),
            over(unassigned, total, '%.4f'), unpriced]


out = csv.writer(sys.stdout, lineterminator='\n')
out.writerow(COLS)
by_repo = collections.defaultdict(list)
for p in month:
    by_repo[p['repo']].append(p)
whole = {'merged': 0, 'matched': 0, 'values': [], 'unmerged': 0, 'unmerged_matched': 0, 'all_usd': 0.0, 'unmerged_usd': 0.0,
         'failed': 0}
for repo in sorted(by_repo):
    f = figures(by_repo[repo])
    out.writerow(line(repo, f))
    for k in whole:
        whole[k] += f[k]
outside = sum(p['usd'] for p in prs if p['at'][:7] != a.period)
unmatched = sum(v for k, v in spend.items() if k not in links)
out.writerow(line('ALL', whole, ['%.2f' % x for x in (outside, unmatched, unassigned)]))
if not prs:
    sys.stderr.write('gap: the outcomes file holds no pull request that merged or closed\n')
sys.stderr.write('assumption: unmerged spend of tasks with no merge in that repository in that month is spread equally over the '
                 'matched merged PRs\n')
for e in events:
    if e['kind'] == 'gap':
        sys.stderr.write('gap: %s was not read into the outcomes file\n' % e['source'])
sys.stderr.write('gap: the PR ref in the session that opened a PR is not read, so that link is missing\n')
