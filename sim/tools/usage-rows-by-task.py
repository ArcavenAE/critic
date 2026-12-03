#!/usr/bin/env python3
# usage-rows-by-task.py: split an arm's per-request usage rows by task (paper R3, step 1.2). Stub: argument parsing only.
import argparse, sys

ap = argparse.ArgumentParser()
ap.add_argument('rows'); ap.add_argument('prices'); ap.add_argument('relay_log')
ap.add_argument('--asks'); ap.add_argument('--cast'); ap.add_argument('--branch-tasks')
ap.add_argument('--session', action='append', default=[]); ap.add_argument('--from', dest='frm'); ap.add_argument('--to')
ap.parse_args()
print('task,task_source,requests,tokens,list_usd,unpriced,share_requests,share_list_usd')
