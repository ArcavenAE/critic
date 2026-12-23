#!/usr/bin/env python3
# outcomes-file.py: the outcomes file (paper R4, step 1.5): one row per outcome event, built from exports of sources that
# already exist. Rows hold identifiers, dates, verdicts and types only: no title, body or comment text.
# Usage: python3 -I outcomes-file.py IN_JSON OUT_JSONL [--asks ASKS_JSONL] [--branch-map OUT_JSON]
#   IN_JSON       {"prs": [...], "bd_issues": [...]}. A pr is {repo, number, state, mergedAt, closedAt, headRefName,
#                 text (body plus commit messages), reviews: [{state, submittedAt}]}; a ticket is {id, issue_type, closed_at}.
#   --asks        director's asks file; only rows {"event": "close", "ask_id", "closed_at", "as"} are read
#   --branch-map  also write {head branch: owner/repo#n} for usage-rows-by-task.py --branch-tasks. A head branch that two
#                 finished PRs share, and main or develop, is left out: its spend could not be attributed.
# Row kinds: pr_merged, pr_closed_unmerged (tasks = the bd ids on the PR's Closes: and Refs: lines), review (verdict is the
#   GitHub review state; a verdict written only in a review body is not read), fix (a merged PR's Fixes-PR: trailer),
#   ask_closed, bd_closed, and gap (a source that was not given, so it never reads as zero).
# Collect the PRs, one `gh pr view` per PR (see fix-rates.py for why):
#   gh pr list --repo OWNER/REPO --state all --limit 1000 --json number --jq '.[].number' \
#     | while read n; do gh pr view "$n" --repo OWNER/REPO --json number,state,mergedAt,closedAt,headRefName,body,commits,reviews; done \
#     | jq -s --arg repo OWNER/REPO '[.[] | . + {repo: $repo, text: (.body + "\n" + ([.commits[].messageBody] | join("\n")))} | del(.body, .commits)]'
# A diagnostic input, never a gate (ADR-007). The output names repositories and ids: it stays on the host.
import argparse, collections, importlib.util, json, os, re

_spec = importlib.util.spec_from_file_location('fix_rates', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fix-rates.py'))
fix_rates = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fix_rates)

LINKS = re.compile(r'^[ \t]*(Closes|Refs):[ \t]*(.+)$', re.MULTILINE)
BD_ID = re.compile(r'[a-z][a-z0-9_]*(?:-[A-Za-z0-9_]+)*-[a-z0-9]+(?:\.[0-9]+)*')
DEFAULT_BRANCHES = ('main', 'develop')


def tickets(text):
    """bd ids on Closes: lines, then on Refs: lines, each once."""
    found = {'Closes': [], 'Refs': []}
    for word, rest in LINKS.findall(text or ''):
        found[word] += [t.rstrip('.') for t in re.split(r'[\s,;()]+', rest) if BD_ID.fullmatch(t.rstrip('.'))]
    return list(dict.fromkeys(found['Closes'] + found['Refs']))


def ref(repo, n):
    return '%s#%d' % (repo.lower(), int(n))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('source'); ap.add_argument('out'); ap.add_argument('--asks'); ap.add_argument('--branch-map')
    a = ap.parse_args()
    with open(a.source, encoding='utf-8') as fh:
        src = json.load(fh)
    rows, heads = [], collections.defaultdict(set)
    for p in src.get('prs') or []:
        r = ref(p['repo'], p['number'])
        for v in p.get('reviews') or []:
            rows.append({'kind': 'review', 'ref': r, 'at': v.get('submittedAt'), 'verdict': v.get('state')})
        if p.get('mergedAt'):
            kind, at = 'pr_merged', p['mergedAt']
            for t_repo, t_n in dict.fromkeys(fix_rates.fix_targets(p.get('text'))):
                rows.append({'kind': 'fix', 'ref': r, 'target': ref(t_repo, t_n), 'at': at})
        elif p.get('closedAt'):
            kind, at = 'pr_closed_unmerged', p['closedAt']
        else:
            continue
        rows.append({'kind': kind, 'ref': r, 'repo': p['repo'].lower(), 'at': at, 'tasks': tickets(p.get('text'))})
        if p.get('headRefName') and p['headRefName'] not in DEFAULT_BRANCHES:
            heads[p['headRefName']].add(r)
    if not src.get('prs'):
        rows.append({'kind': 'gap', 'source': 'prs'})
    if 'bd_issues' in src:
        rows += [{'kind': 'bd_closed', 'id': i['id'], 'type': i.get('issue_type'), 'at': i['closed_at']}
                 for i in src['bd_issues'] or [] if i.get('closed_at')]
    else:
        rows.append({'kind': 'gap', 'source': 'bd_issues'})
    if a.asks:
        with open(a.asks, encoding='utf-8', errors='replace') as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if isinstance(r, dict) and r.get('event') == 'close' and r.get('ask_id') and r.get('closed_at'):
                    rows.append({'kind': 'ask_closed', 'ask_id': r['ask_id'], 'at': r['closed_at'], 'how': r.get('as')})
    else:
        rows.append({'kind': 'gap', 'source': 'asks'})
    with open(a.out, 'w', encoding='utf-8') as fh:
        for row in rows:
            fh.write(json.dumps(row, sort_keys=True) + '\n')
    if a.branch_map:
        with open(a.branch_map, 'w', encoding='utf-8') as fh:
            json.dump({b: next(iter(v)) for b, v in sorted(heads.items()) if len(v) == 1}, fh, sort_keys=True)


if __name__ == '__main__':
    main()
