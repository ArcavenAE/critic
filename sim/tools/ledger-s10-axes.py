#!/usr/bin/env python3
# Transcript ledger with two extra axes: repo and goal. Same counting, cold-start, cache-death and
# pricing rules as ledger-s10.py (which stays unchanged, so October 2026 stays reproducible).
# Adds to every request: repo, from the record's cwd (path rules in the map table first, then the
# git common dir and its origin remote, so worktrees map to their parent repo, else "unknown");
# and goal, from the same map table. The script names no repo, team or goal; all of them live in
# the map table, which the operator edits. Writes aggregate rows only. No transcript text out.
# Usage: python3 -I ledger-s10-axes.py OUT_DIR PRICES_JSON CLUSTER_LABEL MAP_CSV [PROJECTS_ROOT [MARVEL_LOG_DIR [ASKS_JSONL [MONTH]]]]
# Counting (C-04, sim/requirements.md; paper.md R1 in the orchestrator): a request counts once, on its requestId, falling back to
#   message.id when a record has none. When a request is repeated across content blocks, the copy with the largest output is taken
#   whole, every token class from that one copy. Earlier the key was message.id and the first copy's input and cache counts were
#   kept with only the output maxed; the November 2026 re-run priced identically both ways (0 of 30 enterprise days and 0 of 17
#   ultra days differ).
# Rows (opt in): set LEDGER_ROWS_OUT=/path/rows.jsonl and the run also writes one usage row per request (docs/analysis/usage-row.md),
#   mode 0600, to a path outside any git work tree (a path inside one is refused unless git ignores it). Off unless set. Rows hold
#   counts, names and identifiers only, never prompt, tool or command text, and they stay on the host. usage-rows-hours.py rebuilds an
#   hour table from them.
#   MONTH is the audit month as YYYY-MM and defaults to 2026-10; an ASKS_JSONL of '' means none, so a month can be given alone.
#   A run for another month needs no edited copy of this script. A MONTH that is not YYYY-MM is refused before any output.
# MAP_CSV columns: kind,match,value,note. Kinds, applied in this order for goal:
#   activity       match = activity name                 -> goal (applies to every repo)
#   activity_repo  match = "activity|repo"               -> goal
#   team_first     match = team                          -> goal (before repo: a team whose work is its goal wherever it runs)
#   repo           match = repo (owner/name)             -> goal
#   team           match = team                          -> goal
#   path           match = regex on the cwd, home as ~    -> repo (applied before git)
#   own            match = regex on the cwd, home as ~    -> operator own work (outside fleet); value = the rule's
#                                                           name, shown in the `rule` column of unattributed-sessions.csv
#   own_skill      match = skill name                      -> operator own work (outside fleet); value = the rule's name,
#                                                           joined to a matching own rule's name with "+"
#   orchestrator   match = regex on the cwd, home as ~    -> external orchestration (outside marvel); value = the
#                                                           orchestrator name the project dir is rolled up to
#   director_sig_version  value = the table's version, printed by every audit as director_sig_version= in
#                                                           attribution-meta.txt and in axes-meta.json ("unversioned" when
#                                                           director_sig rows exist and this row does not, "none" when no rows)
#   director_sig   match = a signature, value = a class; rows are tried in map order and the first row that matches a
#                                                           request wins. Applies to the requests of "director sessions
#                                                           (coordination)" and is written to by-director-class.csv. A request
#                                                           is its set of tool_use blocks (counted by id across records).
#                  match syntax, clauses joined with & must all hold:
#   director_split match = a sub-line class, value = the parent class it was split from (a class some director_sig row
#                                                           produces). When any director_split row exists, director-split-bridge.csv
#                                                           is written in whole micro-dollars and requests, per parent: a memo line
#                                                           (the parent's own requests and cost plus every sub-line's, the parent's
#                                                           figure before the split), a new line for the parent's residual and one per
#                                                           sub-line (0 requests when the run never produced it), and a bridge line
#                                                           (the sum of the sub-lines). Identity: memo = residual + bridge. The file
#                                                           is not written without director_split rows; no other output changes.
#                    tool:NAME        some block is named NAME (a trailing * makes NAME a prefix)
#                    all:A|B          the request has tool blocks and every one is named A or B
#                    bash:WORDS       some segment of some Bash command starts with those words, after leading
#                                     environment assignments, a leading do/then/else and a path prefix; a command is
#                                     split into segments on && || ; | and newlines, and every segment is tried
#                    bashtext:TEXT    some Bash command contains TEXT
#                    *                any request
#                  A request with no tool block (text only) takes the class of the next tool-bearing request of its
#                  stream (one transcript file in time order), else of the previous one, else the residual class "no
#                  class (no tool call in the session)", a provisional name. by-director-inheritance.csv splits each class
#                  by how its requests got it: direct, next, previous or none. The command text is read to match
#                  and is never kept: only each segment's first three words and the bashtext needles that hit are held.
# Asks closed: ASKS_JSONL, an optional seventh argument, is a director asks.jsonl (intake rows and close rows). Its intake rows
# are joined to its own close rows by ask_id; asks-closed.csv counts the asks closed in the audit month by how they closed
# (one close per ask; a close with no intake row or outside the month is not counted). Only ask_id, event, closed_at, received_at and as
# are read (received_at only to tell an intake row): the text and reason fields are never looked at. A unit_cost row whose value is join:asks is that count's unit cost
# over every director class, and prints "pending" when no asks file is given.
# Unit costs: a unit_cost map row names a unit, its numerator class and its denominator's source. LEDGER_UNIT_COUNTS names a
# CSV (unit,count; counts only) that supplies the denominators, which transcripts cannot. unit-costs.csv prints each unit's
# cost in whole micro-dollars, or "n/a" with its source when the count is missing or zero, or "pending" for a unit whose
# source is not built yet. A missing denominator never reads as 0.
# Director's waiting: the director test runs before the hub-wait test, so a director session's requests whose tools are all
# bus waits are "director sessions (coordination)" and not "hub wait (bus polling)". director-wait-bridge.csv prints the old
# hub-wait and director rows as memo lines, the new rows, and a bridge row naming what moved, in whole micro-dollars; new
# hub wait plus the bridge equals the memo hub wait, and new director minus the bridge equals the memo director row.
# hub_wait_usd in unattributed-sessions.csv stays the old (memo) figure.
# Unmatched goal is "unmapped"; unmatched repo is "unknown". Both are reported as their own rows.
# git runs in every cwd that no path rule claims, so the map's path rules must claim any root git
# must not run in (quarantine and other read-only material). Git calls run with GIT_* cleared, so an
# inherited GIT_DIR cannot redirect them; a git call that hangs past its timeout maps that cwd to unknown.
# Seat attribution: the agent-name record in the transcript wins. When a session has none (a plain claude
# launch writes none), the seat comes from marvel's daemon log, where each launch is one line
# "session <workspace>/<seat> exec: ... '--session-id' '<uuid>'" (daemon.log and its rotated copies, gzip
# too, in MARVEL_LOG_DIR, default ~/.marvel/log). Each session is labelled with its method: agent-name,
# launch-log or none. A session with no seat is split by rule, in this order, and nothing is classed as
# operator work without a positive rule: own (kind own or own_skill), external orchestration (kind
# orchestrator), else "no seat name (unattributed)". A harness token (-claude, -codex, -opencode, -crush,
# -goose) and one shard token (-f1, -f6f7), in either order, end a seat base before the role is matched. A label is a seat only when its role part is a word in
# ROLES (generic role words; a host whose role words are outside the list sees those seats as unattributed, a
# known limit) or it starts with dryrun-; any other agent name is "agent-name (not a seat)". unattributed-sessions.csv rolls each project dir up to
# an orchestrator name, own, temp or home; it never prints a raw path. Every CSV ends its lines with a bare
# newline, not the csv module's CRLF default. A session whose agent-name is not a seat
# label has method "agent-name (not a seat)"; no output carries an agent name. A session that would otherwise be
# external orchestration is "director sessions (coordination)" when it calls the Skill tool with skill "director"
# at least once, or a user turn in the audit month holds a /director slash command (a <command-name>/director</command-name>
# block), or more than half of its tool calls start with the director tool prefix, which has two spellings in the
# transcripts, mcp__director__ and mcp__director-mcp__; the director_rule column of
# unattributed-sessions.csv says which (skill, mcp-majority, or both joined by "+"; a slash command counts as skill). Reported beside external
# orchestration and supervision and relay; no agent name is read for it. A model id with a trailing -YYYYMMDD date is priced at its undated id when only that is in
# the price file. filer and maintainer seats are activities "filing" and "maintenance". signin_hash in attribution-meta.txt is
# an unsalted 12-hex sha256 of the lowercased address: it tells two config dirs apart, and anyone who can
# guess the address can confirm it, so it is a pseudonym and not safe to publish. Writes aggregates only, no transcript text.
# Repo cache: a cwd that no path rule claims is resolved from git while the directory exists, and the answer is kept in a
# sidecar, so a rerun gives the same repo after a worktree is removed. The live git answer always wins while the path exists
# (a path reused for another repo follows the new repo); the sidecar answers for a path that is gone, and for one where git gives no
# answer (a timeout, say). A cwd that was never
# resolved and is gone stays "unknown" and is not stored. Known limit: one repo is kept per cwd, so a path reused for another
# repo gives every session read in that run the repo it has when the run starts. Location: $LEDGER_REPO_CACHE, else
# $XDG_CACHE_HOME/critic/ledger-repo-cache.csv, else ~/.cache/critic/ledger-repo-cache.csv. Format: CSV with the header
# cwd,repo,first_seen (first_seen is the UTC time of the run that first stored this repo for the cwd). A blank line is skipped. A file that does not
# parse is never overwritten: it is renamed to <file>.bad-<UTC stamp>, one line goes to stderr, and the run goes on with an empty
# cache. Writers take an exclusive flock on <file>.lock, re-read the file inside the lock, merge their rows, and replace it
# atomically, so concurrent runs keep each other's rows. Delete the file to resolve everything again. The file holds directory
# paths, lives outside OUT_DIR, is mode 600 in a 700 directory, and is never part of the output. Path-rule answers are not stored.
# Builder signals (aae-orc-p561b), off unless LEDGER_SIGNALS=1; no other output changes when it is on. signals.csv: one row per
# builder session, by role and session ordinal (the order of the session's first tool activity), never an id: tool results,
# result bytes (UTF-8 bytes of the text blocks) in total and split into passing check runs, failing check runs and other, check
# runs, and repeat runs. A check run is a Bash call with a segment that starts with a word of CHECKS (the verb list); it passes
# unless its tool_result carries the error flag. A repeat run is 3 or more consecutive tool calls of one session that are the
# same failing Bash command. signals-stats.csv gives n, median, p25 and p75 per session for C1 (passing-check bytes as a
# percent of the session's tool-result bytes) and C2 (repeat runs), with the study's reading beside each, which is no gate.
# Read and not stored: each result's size and error flag, and each Bash command (its segments' first words for the verb list,
# and a hash of the whole command held in memory to find repeats). No command text, hash, path or session id is written.
# The verb list (CHECKS) is matched after stripping env, timeout, nice, time and a cargo +toolchain word, and only those. The repeat
# identity is the command after the same stripping, with environment assignment values dropped (HOME=/x and HOME=/y are one command).
# The strip also passes over do, then, else, {, !, parentheses, a command's path prefix, and python's options before -m. A command is split
# into segments on && || ; | and newlines without reading quotes, so a quoted ; or && inside an argument can split a segment, and a command
# behind it can then read as a check (bash -c 'a; go test' counts the go test). This is a known limit of a verb list read from text.
# by-token-class.csv splits this host's list price by token class (input, cache write, cache read, output): requests is the
# count of priced requests that carry tokens of that class, list_usd the tokens times the price the script already applies
# (cache write is the 5 minute and the 1 hour tokens together). A request whose model has no price is in neither column.
# daily-tokens.csv (cluster, day, uncached_input, write_5m, write_1h, read, output, total) sums the tokens of every request that
# is not synthetic, per UTC day of the audit month, with the class names and the 5 minute and 1 hour cache write split of
# ledger-s10.csv. total is the five columns added. It is the denominator source for quota-per-mtok.py (glossary.md#quota-points-per-million-tokens).
# It reads one PROJECTS_ROOT, so it is one config home's tokens.
# per-item-stats.csv reports every per-item figure as n, median, p25 and p75, and never a mean: tokens per request (input, cache
# write, cache read, output, and the four together), list cost per request, requests per session and list cost per session. The
# statistic follows the glossary's general rule: a median with its p25, p75 and n, never a mean alone (critic docs/analysis/glossary.md). Percentiles use linear interpolation
# between order statistics (the position is p*(n-1) over the sorted values). A figure with n of 0 prints n/a in its three
# statistic cells, never 0. Cost figures count priced requests only; token figures count every request that is not synthetic.
import json,glob,os,re,collections,csv,sys,gzip,hashlib
try: import fcntl
except ImportError: fcntl=None
from datetime import datetime,timezone
MONTH=sys.argv[8] if len(sys.argv)>8 else '2026-10'
if not re.fullmatch(r'[0-9]{4}-(0[1-9]|1[0-2])',MONTH): sys.exit('month must be YYYY-MM, got %r'%MONTH)
out=sys.argv[1]; os.makedirs(out,exist_ok=True); P=json.load(open(sys.argv[2])); CLUSTER=sys.argv[3]; MAPF=sys.argv[4]
root=os.path.expanduser(sys.argv[5] if len(sys.argv)>5 else '~/.claude/projects')
LOGDIR=os.path.expanduser(sys.argv[6] if len(sys.argv)>6 else '~/.marvel/log')
import subprocess
HOME=os.path.expanduser('~')
MAP=collections.defaultdict(list)
for row in csv.DictReader(open(MAPF)):
    MAP[row['kind'].strip()].append((row['match'].strip(),row['value'].strip()))
PATHR=[(re.compile(m),v) for m,v in MAP['path']]
OWNR=[(re.compile(m),v) for m,v in MAP['own']]
OWNSKILL=dict(MAP['own_skill'])
ORCHR=[(re.compile(m),v) for m,v in MAP['orchestrator']]
# Director signature table: rows in map order, each a list of clauses that must all hold (see the header).
DSIG=[([c.strip() for c in m.split('&')],v) for m,v in MAP['director_sig']]
# Director split: sub-line class -> parent class. A parent is itself never a sub-line, so a family is one level deep.
SPLITOF=dict(MAP['director_split']); PARENTS=set(SPLITOF.values())
DSIG_VERSION=(MAP['director_sig_version'][0][1] or 'unversioned') if MAP['director_sig_version'] else ('unversioned' if DSIG else 'none')
# Unit-cost table (a map kind, so a rename needs no code change): match = unit name, value = the numerator class (a
# director class from by-director-class.csv) or a status word, "pending" or "n/a", note = the denominator's source name.
UNITS=[(r['match'].strip(),r['value'].strip(),(r.get('note') or '').strip()) for r in csv.DictReader(open(MAPF)) if r['kind'].strip()=='unit_cost']
def read_unit_counts():
    # LEDGER_UNIT_COUNTS names a CSV with the header unit,count: counts only, no text. Unreadable or absent means no counts.
    path=os.environ.get('LEDGER_UNIT_COUNTS')
    if not path: return {}
    try:
        with open(path,newline='') as fh:
            res={}
            for r in csv.DictReader(fh):
                try: res[(r.get('unit') or '').strip()]=int((r.get('count') or '').strip())
                except ValueError: continue
            return res
    except OSError: return {}
UNIT_COUNTS=read_unit_counts()
WINDOW=MONTH   # the audit's month, as a timestamp prefix
ROWS_PATH=os.environ.get('LEDGER_ROWS_OUT') or None
ROW_SCHEMA='critic.usage-row/1'; ROW_READER='ledger-s10-axes/1'
if ROWS_PATH:
    # Rows stay on the host that made them and out of any repository (paper.md section 4, R2 and section 6 item 10): a path inside
    # a git work tree is refused unless git ignores it, so a row cannot reach a commit. Checked before any transcript is read.
    ROWS_PATH=os.path.abspath(os.path.expanduser(ROWS_PATH)); _rd=os.path.dirname(ROWS_PATH)
    if not os.path.isdir(_rd): sys.exit('LEDGER_ROWS_OUT: directory %s does not exist'%_rd)
    _genv={k:v for k,v in os.environ.items() if not k.startswith('GIT_')}
    if subprocess.run(['git','-C',_rd,'rev-parse','--is-inside-work-tree'],capture_output=True,env=_genv).returncode==0 \
       and subprocess.run(['git','-C',_rd,'check-ignore','-q',ROWS_PATH],capture_output=True,env=_genv).returncode!=0:
        sys.exit('LEDGER_ROWS_OUT: %s is inside a git work tree and not ignored; put rows outside any checkout'%ROWS_PATH)
def read_asks_closed(path):
    # Joins intake rows of an asks.jsonl to its own close rows by ask_id and counts the asks closed in the audit window, by
    # how they closed. Only ask_id, event, closed_at and as are read; no other field is looked at and none is kept.
    # One close counts per ask; a close with no intake row, or outside the window, is not counted. None when unreadable.
    try: lines=open(path,errors='replace').read().splitlines()
    except OSError: return 'unreadable'
    intake=set(); closes={}
    for line in lines:
        try: r=json.loads(line)
        except ValueError: continue
        if not isinstance(r,dict) or not isinstance(r.get('ask_id'),str): continue
        if r.get('event')=='close':
            closes.setdefault(r['ask_id'],(r.get('closed_at') if isinstance(r.get('closed_at'),str) else '',str(r.get('as') or 'unrecorded')))
        elif isinstance(r.get('received_at'),str): intake.add(r['ask_id'])
    by=collections.Counter(how for a,(at,how) in closes.items() if a in intake and at.startswith(WINDOW))
    return by
ASKS_PATH=(sys.argv[7] or None) if len(sys.argv)>7 else None
ASKS_CLOSED=read_asks_closed(ASKS_PATH) if ASKS_PATH else None
RESIDUAL='no class (no tool call in the session)'   # provisional name: the design names none
# Split guard: a director_split row that cannot hold is named on stderr and the run goes on unchanged (the last row for a sub-line wins).
_known={v for _,v in DSIG}
_seen=set()
for _sub,_par in MAP['director_split']:
    if _par not in _known: print('director_split row %r -> %r: the parent is not a class any director_sig row produces'%(_sub,_par),file=sys.stderr)
    if _sub in _seen: print('director_split sub-line %r is named in more than one row; the last row wins'%_sub,file=sys.stderr)
    _seen.add(_sub)
NEEDLES=sorted({c[len('bashtext:'):] for cl,_ in DSIG for c in cl if c.startswith('bashtext:')})
SEGSPLIT=re.compile(r'&&|\|\||;|\||\n'); ENVASSIGN=re.compile(r'^[A-Za-z_][A-Za-z0-9_]*=\S*\s+')
def segments(cmd):
    # First three words of each segment of a shell command, after leading environment assignments, a leading
    # do/then/else and a path prefix on the first word. Only these words are kept; the command is not.
    res=[]
    for s in SEGSPLIT.split(cmd):
        s=s.strip()
        while ENVASSIGN.match(s): s=ENVASSIGN.sub('',s,1)
        w=s.split()
        while w and w[0] in ('do','then','else','{','(','!'): w=w[1:]
        if w:
            w[0]=w[0].rsplit('/',1)[-1]; res.append(tuple(w[:3]))
    return tuple(res)
def sig_block(b):
    # what the table needs from one tool_use block: its name, its segments' first words, the bashtext needles it holds
    cmd=(b.get('input') or {}).get('command') if isinstance(b.get('input'),dict) else None
    if b.get('name')!='Bash' or not isinstance(cmd,str): return (str(b.get('name') or ''),(),frozenset())
    return ('Bash',segments(cmd),frozenset(n for n in NEEDLES if n in cmd))
def clause_hits(c,blocks):
    names=[b[0] for b in blocks]
    if c=='*': return True
    kind,_,arg=c.partition(':')
    if kind=='tool': return any(n.startswith(arg[:-1]) if arg.endswith('*') else n==arg for n in names)
    if kind=='all': return bool(names) and set(names)<=set(arg.split('|'))
    if kind=='bash':
        w=tuple(arg.split())
        return bool(w) and any(s[:len(w)]==w for b in blocks if b[0]=='Bash' for s in b[1])
    if kind=='bashtext': return any(arg in b[2] for b in blocks if b[0]=='Bash')
    return False
def director_class(blocks):
    if not blocks: return None
    for cl,v in DSIG:
        if all(clause_hits(c,blocks) for c in cl): return v
    return 'unclassed'
GOAL={k:dict(MAP[k]) for k in ('activity','activity_repo','team_first','repo','team')}
SEAT=re.compile(r'^([a-z0-9]+(?:-[a-z0-9]+)*?)-g(\d+)-(\d+)$')
# The director tool prefix has two spellings in the transcripts: mcp__director__ and mcp__director-mcp__. Both count.
DIRPREFIX=('mcp__director__','mcp__director-mcp__')
WAIT={p+n for p in DIRPREFIX for n in ('wait_for_message','inbox_summary')}
SLASHDIR=re.compile(r'<command-name>/director</command-name>')   # a /director slash command, as a user turn records it
ROLES=['research-supervisor','supervisor','builder','reviewer','test-architect','architect','envoy','author','critic',
       'filer','maintainer','monitor','reader','writer','worker','editor','analyst','retrospector','introspector','sweeper',
       'fact-checker','merge-queue','researcher','director','lead','screener','panelist']
HARNESS=('claude','codex','opencode','crush','goose')
LAUNCH=re.compile(r"session [^/\s]+/(\S+) exec: .*'--session-id' '([0-9a-fA-F-]{36})'")
def H(x): return hashlib.sha256((x or '').encode()).hexdigest()[:12]
def parse_label(n):
    # (base, team, role) for a seat label, or None when it is not one. One trailing harness token ends the
    # base first, so reviewer-reviewer-claude reads as team reviewer, role reviewer. A name that merely looks like
    # <words>-gN-M is a seat only when its role part is a word in ROLES (or it starts with dryrun-).
    mm=SEAT.match(n)
    if not mm: return None
    b=mm.group(1); sb=b; shard=harness=False
    for _ in (0,1):   # one shard token (-f1, -f6f7) and one harness token end the base, in either order
        if not shard:
            t=re.sub(r'-f[0-9]+(f[0-9]+)*$','',sb); shard=(t!=sb); sb=t
        if not harness:
            for h in HARNESS:
                if sb.endswith('-'+h): sb=sb[:-len(h)-1]; harness=True; break
    role=next((x for x in ROLES if sb==x or sb.endswith('-'+x)),None)
    if role is None:
        # Only a role word from ROLES makes a seat label; a dryrun- prefix is the one other accepted shape.
        if not sb.startswith('dryrun-'): return None
        role=sb.split('-')[-1]
    team=sb[:-len(role)-1] if len(sb)>len(role) else '-'
    if team.endswith('-'+role): team=team[:-len(role)-1]
    return (b,team,role)
launch={}
for lf in sorted(glob.glob(LOGDIR+'/daemon.log*')):
    try:
        with (gzip.open(lf,'rt',errors='replace') if lf.endswith('.gz') else open(lf,'r',errors='replace')) as fh:
            for line in fh:
                m=LAUNCH.search(line)
                if m: launch[m.group(2).lower()]=m.group(1)
    except Exception: continue
def raw_usage(u,cc):
    # The token classes as the record reported them: None for a class the record does not carry (never 0). The aggregates use the
    # zero-filled counts below, which stay as they were; only the usage row reads these. A total cache write with no 5 minute
    # figure is the 5 minute class less any 1 hour part, as the aggregates price it.
    cw=u.get('cache_creation_input_tokens'); w1=cc.get('ephemeral_1h_input_tokens'); w5=cc.get('ephemeral_5m_input_tokens')
    if w5 is None and cw is not None: w5=max(cw-(w1 or 0),0)
    return {'in':u.get('input_tokens'),'cr':u.get('cache_read_input_tokens'),'cw5':w5,'cw1':w1,'out':u.get('output_tokens')}
AGENT_TYPE=re.compile(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,63}')
_stypes={}
def agent_type(f):
    # A subagent file's type is the agentType of its sibling <name>.meta.json. Only that one key is read, and only a plain name
    # is kept: the record's other keys (a description among them) are never read into a row, and a type that is not a plain
    # name is dropped. No sibling, an unreadable one or a missing key is None, never a guess.
    if f not in _stypes:
        t=None
        try:
            with open(f[:-len('.jsonl')]+'.meta.json','rb') as mh: m=json.load(mh)
            v=m.get('agentType') if isinstance(m,dict) else None
            if isinstance(v,str) and AGENT_TYPE.fullmatch(v): t=v
        except Exception: pass
        _stypes[f]=t
    return _stypes[f]
# Builder signals (aae-orc-p561b), opt-in with LEDGER_SIGNALS=1 and off by default. Reads, and does not store: each tool_result's
# size and error flag, and the command of each Bash call (its segments' first words to tell a check run, and a hash of the whole
# command kept in memory to find repeats). signals.csv holds counts per role and session ordinal, and no command text, no hash,
# no path and no session id. CHECKS is the verb list: a Bash segment that starts with one of these words is a test, build or lint run.
SIGNALS=os.environ.get('LEDGER_SIGNALS')=='1'
CHECKS=[('ax','test'),('ax','build'),('ax','lint'),('cargo','test'),('cargo','build'),('cargo','clippy'),('cargo','fmt'),('cargo','check'),
        ('go','test'),('go','build'),('go','vet'),('gofmt','-l'),('golangci-lint',),('pytest',),('python3','-m','unittest'),('python3','-m','pytest'),
        ('python3','test_file'),('just','test'),('just','ci'),('just','validate'),('just','lint'),('just','check'),('make','test'),('make','check'),('make','lint')]
SIGTU={}; SIGRES=collections.defaultdict(list); SIGFIRST={}; SIGSEQ=[0]
def sig_note(sid,ts):
    if sid and (sid not in SIGFIRST or ts<SIGFIRST[sid]): SIGFIRST[sid]=ts
SIGENV=re.compile(r'^[A-Za-z_][A-Za-z0-9_]*=')
SIGDUR=re.compile(r'^[0-9.]+[smhd]?$')
def sig_segs(cmd):
    # The words of each segment of a Bash command after leading environment assignments and these wrappers only: env (its options, -u NAME,
    # and assignments), timeout (its options, -k and -s with their argument, and the duration), nice (-n N or -N), time (its options), and a
    # cargo +toolchain word. Any other leading word (sudo, nohup, xargs, bash -c) is left, so a command behind it is not a check.
    # Assignment values are dropped here, so HOME=/x and HOME=/y spellings of one command are one command.
    out=[]
    for sgm in SEGSPLIT.split(cmd):
        w=sgm.replace('(',' ').replace(')',' ').split()
        while True:
            while w and (SIGENV.match(w[0]) or w[0] in ('do','then','else','{','!')): w=w[1:]
            if not w: break
            h=w[0].rsplit('/',1)[-1]; i=1
            if h=='env':
                while i<len(w) and (w[i].startswith('-') or SIGENV.match(w[i])): i+=2 if w[i] in ('-u','-C','-S') else 1
            elif h=='timeout':
                while i<len(w) and w[i].startswith('-'): i+=2 if w[i] in ('-k','-s') else 1
                if i<len(w) and SIGDUR.match(w[i]): i+=1
            elif h=='nice':
                if i<len(w) and w[i]=='-n': i+=2
                elif i<len(w) and re.match(r'^-[0-9]+$',w[i]): i+=1
            elif h=='time':
                while i<len(w) and w[i].startswith('-'): i+=1
            else: break
            w=w[i:]
        if not w: continue
        w[0]=w[0].rsplit('/',1)[-1]
        if w[0]=='cargo' and len(w)>1 and w[1].startswith('+'): w=[w[0]]+w[2:]
        if w[0] in ('python','python3'):
            rest=w[1:]
            while rest and rest[0].startswith('-') and rest[0]!='-m': rest=rest[1:]
            if rest[:1]==['-m'] and len(rest)>1: w=['python3','-m',rest[1]]
            elif rest and re.match(r'^test_[^/]*\.py$',rest[0].rsplit('/',1)[-1]): w=['python3','test_file']
        out.append(tuple(w))
    return out
def is_check(sgs):
    return any(sg[:len(v)]==v for sg in sgs for v in CHECKS)
def result_size(c):
    # UTF-8 bytes of the text in a tool_result's content; a non-text block (an image) counts 0
    if isinstance(c,str): return len(c.encode('utf-8','replace'))
    return sum(len((x.get('text') or '').encode('utf-8','replace')) for x in (c or []) if isinstance(x,dict) and x.get('type')=='text' and isinstance(x.get('text'),str))
names={}; msgs={}; rid_n=set(); recs=0; skills=collections.defaultdict(set); toolcalls=collections.defaultdict(collections.Counter); seen_tu=set()
for f in glob.glob(root+'/**/*.jsonl',recursive=True):
    sub='/subagents/' in f
    with open(f,'rb') as fh:
        for line in fh:
            try: r=json.loads(line)
            except Exception: continue
            t=r.get('type')
            if t=='agent-name' and r.get('agentName'): names[r.get('sessionId')]=r['agentName']; continue
            if t=='user':
                # A /director slash command in a user turn counts for the skill rule, as the Skill tool does in an assistant turn.
                c=(r.get('message') or {}).get('content')
                text=c if isinstance(c,str) else ' '.join(str(x.get('text') or '') for x in (c or []) if isinstance(x,dict) and x.get('type')=='text')
                if (r.get('timestamp') or '').startswith(WINDOW) and r.get('sessionId') and SLASHDIR.search(text): skills[r['sessionId']].add('director')
                if SIGNALS and (r.get('timestamp') or '').startswith(WINDOW) and r.get('sessionId') and not (sub or r.get('isSidechain')):
                    for b in (c if isinstance(c,list) else []):
                        if isinstance(b,dict) and b.get('type')=='tool_result':
                            SIGRES[r['sessionId']].append((b.get('tool_use_id'),result_size(b.get('content')),bool(b.get('is_error'))))
                            sig_note(r['sessionId'],r['timestamp'])
                continue
            if t!='assistant': continue
            ts=r.get('timestamp') or ''
            if not ts.startswith(WINDOW): continue
            recs+=1; m=r.get('message') or {}; mid=m.get('id') or ('nomid:'+str(r.get('uuid'))); rid_n.add(r.get('requestId'))
            u=m.get('usage') or {}; cc=u.get('cache_creation') or {}
            tools={b.get('name') for b in (m.get('content') or []) if isinstance(b,dict) and b.get('type')=='tool_use'}
            for b in (m.get('content') or []):
                if isinstance(b,dict) and b.get('type')=='tool_use' and b.get('name')=='Skill' and isinstance(b.get('input'),dict) and b['input'].get('skill'): skills[r.get('sessionId')].add(str(b['input']['skill']))
            # Tool calls are counted from every record of a message, once per tool_use id, because one message's content
            # can arrive over several records. A block with no id counts once per record.
            newblocks=[]
            for i,b in enumerate(m.get('content') or []):
                if isinstance(b,dict) and b.get('type')=='tool_use':
                    key=(mid,b['id']) if b.get('id') else ('noid',mid,r.get('uuid'),i)
                    if key in seen_tu: continue
                    seen_tu.add(key)
                    if SIGNALS and b.get('id') and not (sub or r.get('isSidechain')):
                        cmd=(b.get('input') or {}).get('command') if isinstance(b.get('input'),dict) else None
                        cmd=cmd if b.get('name')=='Bash' and isinstance(cmd,str) else None
                        SIGSEQ[0]+=1; sgs=sig_segs(cmd) if cmd is not None else []; SIGTU[b['id']]=(r.get('sessionId'),SIGSEQ[0],is_check(sgs),H(' && '.join(' '.join(x) for x in sgs)) if cmd is not None else None)
                        sig_note(r.get('sessionId'),ts)
                    if DSIG: newblocks.append(sig_block(b))
                    toolcalls[r.get('sessionId')]['n']+=1
                    if str(b.get('name') or '').startswith(DIRPREFIX): toolcalls[r.get('sessionId')]['director']+=1
            key=r.get('requestId') or mid   # C-04: a request counts once on requestId, falling back to message.id
            e=msgs.get(key)
            if e is None:
                e=msgs[key]={'mid':m.get('id') or '','rid':r.get('requestId') or '','ver':r.get('version') or '','cwd':r.get('cwd') or '','ts':ts,'model':m.get('model'),'sid':r.get('sessionId'),'stream':f,'side':bool(r.get('isSidechain')) or sub,'br':r.get('gitBranch') if isinstance(r.get('gitBranch'),str) and r.get('gitBranch') else None,'stype':agent_type(f) if sub else None,
                  'in':u.get('input_tokens') or 0,'cr':u.get('cache_read_input_tokens') or 0,'cw':u.get('cache_creation_input_tokens') or 0,
                  'cw5':cc.get('ephemeral_5m_input_tokens'),'cw1':cc.get('ephemeral_1h_input_tokens') or 0,'out':u.get('output_tokens') or 0,
                  'err':bool(r.get('isApiErrorMessage') or r.get('apiErrorStatus')),'tools':set(),'blocks':[],'usage_differs':False,'raw':raw_usage(u,cc)}
            else:
                if (u.get('output_tokens') or 0)!=e['out'] or (u.get('cache_read_input_tokens') or 0)!=e['cr']: e['usage_differs']=True
                # C-04: a repeated message takes the usage of its copy with the largest output, every class from that one copy.
                # The first copy has the smallest output when a reply streams, so keeping its input and cache counts is wrong.
                if (u.get('output_tokens') or 0)>e['out']:
                    e['in']=u.get('input_tokens') or 0; e['cr']=u.get('cache_read_input_tokens') or 0; e['cw']=u.get('cache_creation_input_tokens') or 0
                    e['cw5']=cc.get('ephemeral_5m_input_tokens'); e['cw1']=cc.get('ephemeral_1h_input_tokens') or 0
                    e['raw']=raw_usage(u,cc)
                e['out']=max(e['out'],u.get('output_tokens') or 0)
            e['tools']|=tools; e['blocks'].extend(newblocks)
def seat(sid):
    # (label, team, role, method, base)
    n=names.get(sid); method='agent-name'
    if not n and sid and sid.lower() in launch: n=launch[sid.lower()]; method='launch-log'
    if not n: return ('(no seat name)','-','-','none','(no seat name)')
    p=parse_label(n)
    if not p: return ('(named, not a seat label)','-','-','agent-name (not a seat)' if method=='agent-name' else method,'(named, not a seat label)')
    return (n,p[1],p[2],method,p[0])
# per stream ordering for cold start / cache death
streams=collections.defaultdict(list)
for mid,e in msgs.items(): streams[e['stream']].append(e)
def T(s): return datetime.fromisoformat(s.replace('Z','+00:00')).timestamp()
for s,L in streams.items():
    L.sort(key=lambda e:e['ts']); prev=None
    for e in L:
        cw5=e['cw5'] if e['cw5'] is not None else max(e['cw']-e['cw1'],0); e['cw5v']=cw5
        e['undetermined']= (e['cr']==0 and e['cw']==0 and not e['err'] and e['model']!='<synthetic>')
        e['cold']= (e['cw']>0 and e['cr']==0 and not e['err'])
        e['death']=False
        if prev:
            ttl=3600 if prev['cw1']>0 else 300
            prompt=prev['in']+prev['cr']+prev['cw']
            if T(e['ts'])-T(prev['ts'])>ttl and prompt>0 and e['cw']>=0.5*prompt: e['death']=True
        prev=e
def inherit_director_classes():
    # A request with tool blocks takes its own class (source direct). A text-only request takes the class of the next
    # tool-bearing request of its stream (source next), else of the previous one (source previous), else the residual
    # (source none). A stream is one transcript file in time order.
    for L in streams.values():
        own=[director_class(e['blocks']) for e in L]
        nxt=None; nx=[None]*len(L)
        for i in range(len(L)-1,-1,-1):
            nx[i]=nxt
            if own[i] is not None: nxt=own[i]
        prv=None
        for i,e in enumerate(L):
            if own[i] is not None: e['dclass'],e['dsrc']=own[i],'direct'; prv=own[i]
            elif nx[i] is not None: e['dclass'],e['dsrc']=nx[i],'next'
            elif prv is not None: e['dclass'],e['dsrc']=prv,'previous'
            else: e['dclass'],e['dsrc']=RESIDUAL,'none'
if DSIG: inherit_director_classes()
def act(e,role,cls,dirfirst=True):
    # dirfirst: the director test runs before the hub-wait test, so a director session's own pure-wait requests are
    # director coordination and not fleet hub wait. dirfirst=False is the old order, kept for the memo lines.
    if e['model']=='<synthetic>': return 'synthetic'
    if e['err']: return 'api errors'
    if e['side']: return 'subagent work'
    if dirfirst and role=='-' and cls==C_DIR: return cls
    if e['tools'] and e['tools']<=WAIT: return 'hub wait (bus polling)'
    if role=='-': return cls
    return {'builder':'building','reviewer':'review','research-supervisor':'research','supervisor':'supervision and relay','filer':'filing','maintainer':'maintenance','architect':'design','test-architect':'design','author':'design','envoy':'triage','critic':'review','reader':'research','analyst':'research','retrospector':'research','introspector':'research','writer':'design','editor':'design','worker':'building','fact-checker':'review','sweeper':'maintenance','researcher':'research','director':'supervision and relay','lead':'supervision and relay','screener':'review','panelist':'design'}.get(role,'other seat roles')
_rc={}
CACHEF=os.environ.get('LEDGER_REPO_CACHE') or os.path.join(os.environ.get('XDG_CACHE_HOME') or os.path.join(HOME,'.cache'),'critic','ledger-repo-cache.csv')
RNEW={}
def read_repo_cache(path):
    # ({cwd: (repo, first_seen)}, None) for a good or absent file; (None, reason) for one that does not parse
    if not os.path.exists(path): return {},None
    try:
        with open(path,newline='') as fh: text=fh.read()
        if '\x00' in text: raise ValueError('nul byte')
        rd=csv.reader(text.splitlines(True)); rows={}
        if next(rd,None)!=['cwd','repo','first_seen']: raise ValueError('header')
        for row in rd:
            if len(row)<=1 and not ''.join(row).strip(): continue   # a blank line is not a row
            if len(row)!=3 or not row[0] or not row[1]: raise ValueError('row')
            rows[row[0]]=(row[1],row[2])
        return rows,None
    except Exception as ex: return None,ex.__class__.__name__
def quarantine_repo_cache(path,why):
    aside=path+'.bad-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    try: os.replace(path,aside)
    except OSError:
        print('repo cache unreadable (%s) and could not be moved aside; it is left as it is and not rewritten'%why,file=sys.stderr); return False
    print('repo cache unreadable (%s); moved aside to %s and started empty'%(why,os.path.basename(aside)),file=sys.stderr); return True
RCACHE,_why=read_repo_cache(CACHEF)
SAVEOK=True
if RCACHE is None:
    RCACHE={}; SAVEOK=quarantine_repo_cache(CACHEF,_why)
GITENV={k:v for k,v in os.environ.items() if not k.startswith('GIT_')}
def git(d,*a):
    try: r=subprocess.run(['git','--no-optional-locks','-c','core.fsmonitor=false','-C',d,*a],capture_output=True,timeout=20,env=GITENV)
    except subprocess.TimeoutExpired: return ''
    return r.stdout.decode('utf-8','replace').strip() if r.returncode==0 else ''
def repo_of(cwd):
    if cwd in _rc: return _rc[cwd]
    k=cwd.replace(HOME,'~',1) if cwd.startswith(HOME) else cwd
    v=next((val for rx,val in PATHR if rx.search(k)),None)
    if v is None and cwd and os.path.isdir(cwd):
        common=git(cwd,'rev-parse','--path-format=absolute','--git-common-dir')
        if common:
            top=common[:-5] if common.endswith('/.git') else common
            url=git(top,'remote','get-url','origin')
            if url:
                u=re.sub(r'\.git$','',url.rstrip('/')); parts=re.split(r'[:/]',u); v='/'.join(parts[-2:])
            else: v=os.path.basename(top.rstrip('/'))
            if v and (cwd not in RCACHE or RCACHE[cwd][0]!=v): RNEW[cwd]=v
    if v is None and cwd in RCACHE: v=RCACHE[cwd][0]   # the path is gone, or git gave no answer for it
    _rc[cwd]=v or 'unknown'; return _rc[cwd]
def goal_of(a,repo,team):
    for key,src in ((a,'activity'),(a+'|'+repo,'activity_repo'),(team,'team_first'),(repo,'repo'),(team,'team')):
        if key in GOAL[src]: return GOAL[src][key]
    return 'unmapped'
C_OWN='operator own work (outside fleet)'; C_ORCH='external orchestration (outside marvel)'; C_DIR='director sessions (coordination)'; C_NONE='no seat name (unattributed)'
def tilde(cwd): return cwd.replace(HOME,'~',1) if cwd.startswith(HOME) else cwd
first={}
for e in msgs.values():
    if e['model']=='<synthetic>': continue
    if e['sid'] not in first or e['ts']<first[e['sid']][0]: first[e['sid']]=(e['ts'],e['cwd'])
_cc={}
def rollup(k,orch,own):
    # A project dir is never printed raw: an own rule says 'own' (checked first, as uclass() does), an
    # orchestrator rule names it, a temp or scratch path says 'temp', anything else says 'home'.
    if own: return 'own'
    if orch is not None: return orch
    if re.match(r'^(/tmp/|/private/tmp/|/var/folders/|/private/var/folders/)',k) or 'scratchpad' in k: return 'temp'
    return 'home'
def price(model):
    # exact id first, then the id without a trailing -YYYYMMDD date (claude-haiku-4-5-20251001 -> claude-haiku-4-5)
    return P.get(model) or P.get(re.sub(r'-\d{8}$','',model or ''))
def uclass(sid):
    # class and rolled-up project dir of a session with no seat; one answer per session
    if sid in _cc: return _cc[sid]
    k=tilde(first.get(sid,('',''))[1])
    orch=next((v for rx,v in ORCHR if rx.search(k)),None)
    prules=[v for rx,v in OWNR if rx.search(k)]
    srules=[OWNSKILL[x] for x in sorted(skills.get(sid,set())&set(OWNSKILL))]
    own=bool(prules) or bool(srules)
    rule='+'.join(dict.fromkeys(prules+srules))
    tc=toolcalls[sid]
    dr=[x for x,hit in (('skill','director' in skills.get(sid,set())),('mcp-majority',bool(tc['n']) and 2*tc['director']>tc['n'])) if hit]
    if own: c=C_OWN
    elif orch is not None: c=C_DIR if dr else C_ORCH
    else: c=C_NONE
    _cc[sid]=(c,rollup(k,orch,own),rule if c==C_OWN else '','+'.join(dr) if c==C_DIR else ''); return _cc[sid]
rows=collections.defaultdict(lambda:collections.Counter())
seatrows=collections.defaultdict(lambda:collections.Counter())
daily=collections.defaultdict(lambda:collections.Counter())
sess=collections.defaultdict(lambda:collections.Counter()); sessmeta={}
bymethod=collections.Counter(); bridge=collections.defaultdict(lambda:collections.Counter()); HUBWAIT='hub wait (bus polling)'; MOVED='moved from hub wait to director sessions'
famrows=collections.defaultdict(lambda:collections.Counter())
dirrows=collections.defaultdict(lambda:collections.Counter()); inhrows=collections.defaultdict(lambda:collections.Counter())
TOKEN_CLASSES=('input','cache write','cache read','output')
tk=collections.defaultdict(lambda:collections.Counter())
reqtok=collections.defaultdict(list); requsd=[]; sessreq=collections.Counter(); sessusd=collections.Counter()
ROWLIST=[]
dtok=collections.defaultdict(collections.Counter)
for e in msgs.values():
    if e['model']=='<synthetic>': continue
    lab,team,role,method,base=seat(e['sid'])
    cls=uclass(e['sid'])[0] if role=='-' else None
    a=act(e,role,cls); a_old=act(e,role,cls,False); p=price(e['model']); repo=repo_of(e['cwd']); goal=goal_of(a,repo,team)
    usd=round((e['in']*p['in']+e['cw5v']*p['cw5']+e['cw1']*p['cw1']+e['cr']*p['cr']+e['out']*p['out'])) if p else 0
    tcl=(e['in'],e['cw5v']+e['cw1'],e['cr'],e['out'])
    for nm,v in zip(TOKEN_CLASSES,tcl): reqtok[nm].append(v)
    dt=dtok[e['ts'][:10]]; dt['uncached_input']+=e['in']; dt['write_5m']+=e['cw5v']; dt['write_1h']+=e['cw1']; dt['read']+=e['cr']; dt['output']+=e['out']
    reqtok['total'].append(sum(tcl)); sessreq[e['sid']]+=1
    if ROWS_PATH:
        # One R1 row per request. Names and counts only: no prompt, tool input or command text, no sign-in address, no dollars.
        ROWLIST.append((e['ts'],e['rid'] or e['mid'],{'schema':ROW_SCHEMA,'reader':ROW_READER,'source':'transcript','ts':e['ts'],'request_key':e['rid'] or e['mid'],
         'cluster':CLUSTER,'team':None if team=='-' else team,'role':None if role=='-' else role,'seat':None if base.startswith('(') else base,
         'session_key':None if lab.startswith('(') else lab,'harness':'claude','harness_build':e['ver'] or None,'harness_session_id':e['sid'],'model':e['model'],
         'in':e['raw']['in'],'cache_read':e['raw']['cr'],'cache_write_5m':e['raw']['cw5'],'cache_write_1h':e['raw']['cw1'],'out':e['raw']['out'],'reasoning_out':None,'layout':'additive',
         'harness_cost_usd':None,'duration_ms':None,'ttft_ms':None,'workspace':None,'account':None,'parent_tool_use_id':None,
         'subagent_type':e['stype'] if e['side'] else None,'task':None,'task_source':None,'branch':e['br'],'error':e['err'],'source_class':'subagent' if e['side'] else 'main','tools':sorted(t for t in e['tools'] if t),
         'repo':repo,'cold_start':e['cold'],'cache_death':e['death']}))
    if p: requsd.append(usd); sessusd[e['sid']]+=usd
    k=(e['ts'][:10],repo,goal,a,team,role)
    c=rows[k]; c['requests']+=1; bymethod[method]+=1
    sk=(cls if cls else base,method,team,role,a); sc=seatrows[sk]; sc['requests']+=1
    dc=daily[(e['ts'][:10],e['model'])]; dc['requests']+=1
    for line,act_name in (('memo',a_old),('new',a)):
        if act_name in (HUBWAIT,C_DIR):
            bx=bridge[(line,act_name)]; bx['requests']+=1; bx['usd_micro']+=usd
    if a_old==HUBWAIT and a==C_DIR: bx=bridge[('bridge',MOVED)]; bx['requests']+=1; bx['usd_micro']+=usd
    if cls==C_DIR and DSIG:
        for dx in (dirrows[e['dclass']],inhrows[(e['dclass'],e['dsrc'])]):
            dx['requests']+=1
            if p: dx['usd_micro']+=usd
            else: dx['unpriced']+=1
        fam=SPLITOF.get(e['dclass'],e['dclass'])
        if fam in PARENTS:
            fx=famrows[fam]; fx['requests']+=1
            if p: fx['usd_micro']+=usd
    if p:
        c['usd_micro']+=usd; sc['usd_micro']+=usd; dc['usd_micro']+=usd
        for nm,n_tok,cost in (('input',e['in'],e['in']*p['in']),('cache write',e['cw5v']+e['cw1'],e['cw5v']*p['cw5']+e['cw1']*p['cw1']),
                              ('cache read',e['cr'],e['cr']*p['cr']),('output',e['out'],e['out']*p['out'])):
            if n_tok>0: tk[nm]['requests']+=1
            tk[nm]['usd_micro']+=cost
    else: c['unpriced']+=1; sc['unpriced']+=1; dc['unpriced']+=1
    if cls:
        x=sess[e['sid']]; x['requests']+=1; x['usd_micro']+=usd
        if a_old=='hub wait (bus polling)': x['hub_micro']+=usd
        d=e['ts'][:10]; m=sessmeta.setdefault(e['sid'],[d,d]); m[0]=min(m[0],d); m[1]=max(m[1],d)
def save_repo_cache():
    # Failure to write the sidecar never fails the run: the next run resolves again.
    if not RNEW or not SAVEOK: return
    try:
        d=os.path.dirname(CACHEF); os.makedirs(d,mode=0o700,exist_ok=True)
        lockfd=os.open(CACHEF+'.lock',os.O_RDWR|os.O_CREAT,0o600)
        try:
            if fcntl: fcntl.flock(lockfd,fcntl.LOCK_EX)
            cur,why=read_repo_cache(CACHEF)
            if cur is None:
                if not quarantine_repo_cache(CACHEF,why): return
                cur={}
            now=datetime.now(timezone.utc).isoformat(timespec='seconds')
            for c,v in RNEW.items():
                if c not in cur or cur[c][0]!=v: cur[c]=(v,now)
            tmpf=CACHEF+'.%d.tmp'%os.getpid()
            fd=os.open(tmpf,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
            with os.fdopen(fd,'w',newline='') as fh:
                w=csv.writer(fh, lineterminator='\n'); w.writerow(['cwd','repo','first_seen']); w.writerows([c,v[0],v[1]] for c,v in sorted(cur.items()))
            os.replace(tmpf,CACHEF)
        finally: os.close(lockfd)
    except Exception as ex: print('repo cache not written: %s'%ex.__class__.__name__,file=sys.stderr)
save_repo_cache()
def write(name,keyf,hdr):
    t=collections.defaultdict(lambda:collections.Counter())
    for k,c in rows.items(): t[keyf(k)].update(c)
    with open(out+'/'+name,'w',newline='') as fh:
        w=csv.writer(fh,lineterminator='\n'); w.writerow(['cluster',*hdr,'requests','unpriced','list_usd'])
        for k in sorted(t,key=lambda k:-t[k]['usd_micro']): w.writerow([CLUSTER,*k,t[k]['requests'],t[k]['unpriced'],round(t[k]['usd_micro']/1e6,2)])
write('axes-rows.csv',lambda k:k,['day','repo','goal','activity','team','role'])
write('by-repo.csv',lambda k:(k[1],),['repo'])
write('by-goal.csv',lambda k:(k[2],),['goal'])
write('repo-by-activity.csv',lambda k:(k[1],k[3]),['repo','activity'])
def wr(name,hdr,data):
    with open(out+'/'+name,'w',newline='') as fh:
        w=csv.writer(fh,lineterminator='\n'); w.writerow(hdr); w.writerows(data)
wr('by-seat-label.csv',['cluster','label_base','method','team','role','activity','requests','unpriced','list_usd'],
   [[CLUSTER,*k,c['requests'],c['unpriced'],round(c['usd_micro']/1e6,2)] for k,c in sorted(seatrows.items(),key=lambda kc:-kc[1]['usd_micro'])])
wr('unattributed-sessions.csv',['cluster','session_hash','class','project_dir','rule','director_rule','first_day','last_day','requests','list_usd','hub_wait_usd'],
   [[CLUSTER,H(sid),uclass(sid)[0],uclass(sid)[1],uclass(sid)[2],uclass(sid)[3],sessmeta[sid][0],sessmeta[sid][1],c['requests'],round(c['usd_micro']/1e6,2),round(c['hub_micro']/1e6,2)]
    for sid,c in sorted(sess.items(),key=lambda kc:-kc[1]['usd_micro'])])
# Director's waiting: the memo lines are the old hub-wait and director rows, the new lines are the rows after the director
# test runs first, and the bridge is what moved. new hub + bridge = memo hub; new director - bridge = memo director.
wr('director-wait-bridge.csv',['cluster','line','row','requests','usd_micro'],
   [[CLUSTER,ln,rw,bridge[(ln,rw)]['requests'],bridge[(ln,rw)]['usd_micro']] for ln,rw in
    (('memo',HUBWAIT),('memo',C_DIR),('new',HUBWAIT),('new',C_DIR),('bridge',MOVED))])
if UNITS:
    # A unit's cost is its class's list cost over a counted denominator, in whole micro-dollars. A zero, missing or absent
    # count, or a class the run did not find, prints "n/a" with the source named, never 0; a unit whose value is a status word prints that word.
    rowsu=[]
    for unit,val,src in UNITS:
        if val=='join:asks':
            # numerator: every director class; denominator: asks closed, from the asks.jsonl join argument
            if ASKS_PATH is None: rowsu.append([CLUSTER,unit,'','','',src,'pending']); continue
            if ASKS_CLOSED=='unreadable': rowsu.append([CLUSTER,unit,'','','','asks file unreadable: '+ASKS_PATH,'n/a']); continue
            # no director rows found (no director_sig rows in the map) means no cost to divide: n/a, never 0; a found set
            # that sums to zero is a true zero
            cnt=sum(ASKS_CLOSED.values()); usd=sum(c['usd_micro'] for c in dirrows.values()) if dirrows else None
            rowsu.append([CLUSTER,unit,'all director classes','' if usd is None else usd,cnt,src,round(usd/cnt) if cnt and usd is not None else 'n/a']); continue
        if val in ('pending','n/a',''):
            rowsu.append([CLUSTER,unit,'','',str(UNIT_COUNTS[unit]) if unit in UNIT_COUNTS else '',src,'pending' if val=='pending' else 'n/a']); continue
        # A class the run did not find has no cost to divide: it prints n/a with its source, never 0. A class that was found and
        # cost nothing is a true zero and prints 0.
        cnt=UNIT_COUNTS.get(unit); usd=dirrows[val]['usd_micro'] if val in dirrows else None
        rowsu.append([CLUSTER,unit,val,'' if usd is None else usd,'' if cnt is None else cnt,src,round(usd/cnt) if cnt and usd is not None else 'n/a'])
    wr('unit-costs.csv',['cluster','unit','class','class_usd_micro','denominator','source','unit_usd_micro'],rowsu)
if isinstance(ASKS_CLOSED,collections.Counter):
    wr('asks-closed.csv',['cluster','as','closed'],[[CLUSTER,'all',sum(ASKS_CLOSED.values())]]+[[CLUSTER,k,ASKS_CLOSED[k]] for k in sorted(ASKS_CLOSED)])
def pct(v,q):
    # linear interpolation between order statistics; v is sorted and not empty
    x=q*(len(v)-1); lo=int(x); hi=min(lo+1,len(v)-1); return v[lo]+(v[hi]-v[lo])*(x-lo)
def fmt(x): return str(int(x)) if x==int(x) else str(round(x,2))
def stat_row(item,unit,vals):
    v=sorted(vals)
    if not v: return [CLUSTER,item,unit,0,'n/a','n/a','n/a']
    return [CLUSTER,item,unit,len(v),fmt(pct(v,.5)),fmt(pct(v,.25)),fmt(pct(v,.75))]
wr('per-item-stats.csv',['cluster','item','unit','n','median','p25','p75'],
   [stat_row('tokens per request: '+nm,'tokens',reqtok[nm]) for nm in TOKEN_CLASSES+('total',)]
   +[stat_row('list cost per request','usd_micro',requsd),stat_row('requests per session','requests',list(sessreq.values())),
     stat_row('list cost per session','usd_micro',list(sessusd.values()))])
DTOK=('uncached_input','write_5m','write_1h','read','output')
wr('daily-tokens.csv',['cluster','day',*DTOK,'total'],
   [[CLUSTER,d,*[dtok[d][c] for c in DTOK],sum(dtok[d][c] for c in DTOK)] for d in sorted(dtok)])
wr('by-token-class.csv',['cluster','token_class','requests','list_usd'],
   [[CLUSTER,nm,tk[nm]['requests'],round(tk[nm]['usd_micro']/1e6,2)] for nm in TOKEN_CLASSES])
if DSIG:
    wr('by-director-inheritance.csv',['cluster','class','direction','requests','unpriced','list_usd'],
       [[CLUSTER,k[0],k[1],c['requests'],c['unpriced'],round(c['usd_micro']/1e6,2)] for k,c in sorted(inhrows.items(),key=lambda kc:(kc[0][0],kc[0][1]))])
    wr('by-director-class.csv',['cluster','class','requests','unpriced','list_usd'],
       [[CLUSTER,k,c['requests'],c['unpriced'],round(c['usd_micro']/1e6,2)] for k,c in sorted(dirrows.items(),key=lambda kc:(-kc[1]['usd_micro'],kc[0]))])
if SPLITOF:
    # Per parent: memo = the family's own accumulation over every request (parent and sub-lines), and the lines are read from the
    # per-class rows, so the identity memo = residual + bridge is a check and not a restatement.
    def cnt(k,f): return dirrows[k][f] if k in dirrows else 0
    srows=[]
    for par in sorted(PARENTS):
        subs=sorted(k for k,v in SPLITOF.items() if v==par)
        srows.append([CLUSTER,par,'memo',par,famrows[par]['requests'],famrows[par]['usd_micro']])
        srows.append([CLUSTER,par,'new',par,cnt(par,'requests'),cnt(par,'usd_micro')])
        srows+=[[CLUSTER,par,'new',k,cnt(k,'requests'),cnt(k,'usd_micro')] for k in subs]
        srows.append([CLUSTER,par,'bridge',par,sum(cnt(k,'requests') for k in subs),sum(cnt(k,'usd_micro') for k in subs)])
    wr('director-split-bridge.csv',['cluster','parent','line','row','requests','usd_micro'],srows)
wr('daily-by-model.csv',['cluster','day','model','requests','list_usd','unpriced'],
   [[CLUSTER,d,m,c['requests'],round(c['usd_micro']/1e6,2),c['unpriced']] for (d,m),c in sorted(daily.items())])
if SIGNALS:
    # One row per builder session, ordinal by the session's first tool activity, never its id. A request's tool_result is joined to its
    # tool_use by id; a result with no matching call counts in the total and as other. A run is 3 or more consecutive tool calls of one
    # session that are the same failing Bash command (any other tool call, a pass or a different command ends it).
    calls=collections.defaultdict(list)
    for tid,(sid,sq,chk,h) in SIGTU.items(): calls[sid].append((sq,tid,chk,h))
    sigsess=[sid for sid in set(SIGFIRST) if seat(sid)[2]=='builder']
    srows=[]; c1=[]; c2=[]
    for n,sid in enumerate(sorted(sigsess,key=lambda x:(SIGFIRST[x],x)),1):
        tot=pas=fal=chk=0; failed={}
        for tid,size,err in SIGRES.get(sid,[]):
            tot+=size; tu=SIGTU.get(tid)
            if tid in SIGTU and tu[0]==sid and tu[2]:
                chk+=1
                if err: fal+=size
                else: pas+=size
            if err: failed[tid]=True
        reps=0; run=0; prev=None
        for sq,tid,_,h in sorted(calls.get(sid,[])):
            key=h if h is not None and failed.get(tid) else None
            if key is not None and key==prev: run+=1
            else:
                if run>=3: reps+=1
                run=1 if key is not None else 0
            prev=key
        if run>=3: reps+=1
        srows.append([CLUSTER,'builder',n,len(SIGRES.get(sid,[])),tot,pas,fal,tot-pas-fal,chk,reps])
        if tot>0: c1.append(100*pas/tot)
        c2.append(reps)
    wr('signals.csv',['cluster','role','session_ordinal','tool_results','bytes_total','bytes_check_pass','bytes_check_fail','bytes_other','check_runs','repeat_runs'],srows)
    # The thresholds are the study's readings and no gate (SOUL section 8).
    wr('signals-stats.csv',['cluster','item','unit','n','median','p25','p75','study_threshold'],
       [stat_row('C1 passing-check share of builder tool-result bytes','percent',c1)+['study reading: above about 5 percent; a reading, not a gate'],
        stat_row('C2 runs of 3 or more consecutive identical failing commands per session','runs',c2)+['study reading: above 1 per 10 sessions; a reading, not a gate']])
def signin():
    cfg=os.path.dirname(root.rstrip('/'))
    for f in (cfg+'/.claude.json',HOME+'/.claude.json' if cfg==HOME+'/.claude' else None):
        try:
            em=json.load(open(f))['oauthAccount']['emailAddress']
            if em: return H(em.strip().lower())
        except Exception: continue
    return 'none'
with open(out+'/attribution-meta.txt','w') as fh:
    for m,key in (('agent-name','agent_name'),('agent-name (not a seat)','agent_name_not_a_seat'),('launch-log','launch_log'),('none','none')): fh.write('requests_%s=%d\n'%(key,bymethod[m]))
    fh.write('# signin_hash is an unsalted 12-hex pseudonym of the signed-in address, not safe to publish\n')
    fh.write('signin_hash=%s\n'%signin())
    fh.write('director_sig_version=%s\n'%DSIG_VERSION)
tot=collections.Counter()
for c in rows.values(): tot.update(c)
if ROWS_PATH:
    ROWLIST.sort(key=lambda x:(x[0],x[1]))
    fd=os.open(ROWS_PATH,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600); os.fchmod(fd,0o600)
    with os.fdopen(fd,'w') as fh:
        for _,_,row in ROWLIST: fh.write(json.dumps(row,sort_keys=True,separators=(',',':'))+'\n')
meta={'requests_priced_or_not':tot['requests'],'unpriced':tot['unpriced'],'list_usd':round(tot['usd_micro']/1e6,2),
 'unknown_repo_usd':round(sum(c['usd_micro'] for k,c in rows.items() if k[1]=='unknown')/1e6,2),
 'unmapped_goal_usd':round(sum(c['usd_micro'] for k,c in rows.items() if k[2]=='unmapped')/1e6,2),'distinct_cwds':len(_rc),'director_sig_version':DSIG_VERSION}
json.dump(meta,open(out+'/axes-meta.json','w'),indent=1); print(json.dumps(meta,indent=1))
