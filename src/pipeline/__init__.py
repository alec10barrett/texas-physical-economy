"""Scheduled, self-checking refresh of the data the app is built on.

A *source* is one upstream dataset plus the scripts that turn it into the
files the app reads. For each source the runner:

  1. probes the upstream (a cheap header or count query) and skips the work
     when nothing changed and the data is younger than its maximum age;
  2. backs up the files it is about to rewrite;
  3. runs the source's scripts (with retries and a timeout);
  4. checks the result (files exist, columns present, row counts haven't
     collapsed) and restores the backup if anything is wrong;
  5. records the outcome in data/pipeline/state.json and runs.jsonl.

Run it with  python src/pipeline/cli.py  (status | check | run | health).
"""
