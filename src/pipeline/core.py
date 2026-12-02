"""Pipeline engine: sources, state, backup/rollback, validation, runner.

Pure standard library + the project's own scripts (run as subprocesses from
the repo root, so they behave exactly as when run by hand).
"""

import contextlib
import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STATE_DIR = ROOT / "data/pipeline"
STAGE_DIR = STATE_DIR / "stage"
STATE_FILE = STATE_DIR / "state.json"
RUN_LOG = STATE_DIR / "runs.jsonl"
LOG_DIR = STATE_DIR / "logs"
BACKUP_DIR = STATE_DIR / "backup"
LOCK_FILE = STATE_DIR / "run.lock"


def now():
    return datetime.now(timezone.utc)


def iso(moment=None):
    return (moment or now()).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(text):
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=timezone.utc)


# ---------------------------------------------------------------- model

@dataclass
class Step:
    """One script. where="live" runs it in the real repo (downloads, which
    do their own atomic swaps); where="stage" runs it in a staging copy
    whose results are published only after the checks pass (builds)."""
    cmd: list                       # e.g. ["src/ingestion/x.py", "--limit", "0"]
    where: str = "live"
    timeout_s: int = 3 * 3600
    retries: int = 1                # extra attempts after a failure
    label: str = ""


@dataclass
class Source:
    id: str
    name: str
    tier: int                       # 1 = core, refreshed often; 2 = periodic
    max_age_days: float             # rebuild at least this often
    steps: list = field(default_factory=list)
    probe: object = None            # () -> dict fingerprint of the upstream
    protect: list = field(default_factory=list)   # repo-relative paths
    checks: list = field(default_factory=list)    # (root, prev_metrics) -> (errors, metrics)
    needs: list = field(default_factory=list)     # source ids that run first
    note: str = ""


class PipelineError(RuntimeError):
    pass


# ---------------------------------------------------------------- state

def load_state(path=STATE_FILE):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {"sources": {}}


def save_state(state, path=STATE_FILE):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True))
    tmp.replace(path)          # atomic: a reader never sees half a file


def log_run(entry, path=RUN_LOG):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as handle:
        handle.write(json.dumps(entry, sort_keys=True) + "\n")


@contextlib.contextmanager
def run_lock(path=LOCK_FILE, stale_after_s=12 * 3600):
    """One pipeline run at a time. A lock older than stale_after_s is from a
    crashed run and is taken over."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        age = time.time() - path.stat().st_mtime
        if age < stale_after_s:
            raise PipelineError(f"another run is in progress ({path})")
    path.write_text(f"{os.getpid()} {iso()}\n")
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            path.unlink()


# ---------------------------------------------------------------- due?

def is_due(source, state, fingerprint, force=False, moment=None):
    """(due, reason). Due when forced, never built, the upstream changed,
    or the last good build is older than max_age_days."""
    moment = moment or now()
    if force:
        return True, "forced"
    entry = (state.get("sources") or {}).get(source.id) or {}
    if not entry.get("last_success"):
        return True, "never built"
    if fingerprint is not None and fingerprint != entry.get("fingerprint"):
        return True, "upstream changed"
    age = (moment - parse_iso(entry["last_success"])).total_seconds() / 86400
    if age > source.max_age_days:
        return True, f"older than {source.max_age_days:g} days"
    return False, "up to date"


def order(sources, wanted=None):
    """Sources in dependency order (a source after everything it needs).
    wanted: ids to run (their needs are not added; the caller decides)."""
    by_id = {s.id: s for s in sources}
    done, out = set(), []

    def visit(sid, trail=()):
        if sid in done:
            return
        if sid in trail:
            raise PipelineError(f"dependency cycle at {sid}")
        for need in by_id[sid].needs:
            visit(need, trail + (sid,))
        done.add(sid)
        out.append(by_id[sid])
    for source in sources:
        visit(source.id)
    return [s for s in out if wanted is None or s.id in wanted]


# ---------------------------------------------------------------- staging

def _clone_tree(src, dest):
    """Copy a folder, using copy-on-write where the filesystem has it (APFS,
    btrfs, xfs), so a 600 MB folder costs no time or space."""
    for cmd in (["cp", "-cR", str(src), str(dest)],
                ["cp", "-R", "--reflink=auto", str(src), str(dest)]):
        try:
            if subprocess.run(cmd, capture_output=True).returncode == 0:
                return
        except OSError:
            pass
        shutil.rmtree(dest, ignore_errors=True)
    shutil.copytree(src, dest)


def make_stage(source, root=ROOT, stage_dir=STAGE_DIR):
    """A private copy of the repo layout to build in: the code and config
    (copied, so scripts that locate themselves by their own path stay inside
    it), data/processed (cloned), and read-only links to the raw data,
    curated files and bulk downloads."""
    root = Path(root)
    stage = Path(stage_dir) / source.id
    if stage.exists():
        shutil.rmtree(stage)
    (stage / "data").mkdir(parents=True)
    skip = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(root / "src", stage / "src", ignore=skip)
    if (root / "config").exists():
        shutil.copytree(root / "config", stage / "config")
    if (root / "data/processed").exists():
        _clone_tree(root / "data/processed", stage / "data/processed")
    else:
        (stage / "data/processed").mkdir()
    for rel in ("data/raw", "data/curated", "data/usage", "SDRDownload"):
        if (root / rel).exists():
            (stage / rel).symlink_to((root / rel).resolve())
    return stage


def commit_stage(source, stage, root=ROOT, backup_dir=BACKUP_DIR):
    """Publish the staged results: each protected path replaces the live one
    by rename, and the replaced copy is kept in backup_dir/<id>/ (one
    generation) so `rollback` can undo it."""
    stage, root = Path(stage), Path(root)
    keep = Path(backup_dir) / source.id
    if keep.exists():
        shutil.rmtree(keep)
    for rel in source.protect:
        new, live = stage / rel, root / rel
        if not new.exists():
            raise PipelineError(f"the build didn't produce {rel}")
        old = keep / rel
        old.parent.mkdir(parents=True, exist_ok=True)
        if live.exists():
            live.rename(old)
        live.parent.mkdir(parents=True, exist_ok=True)
        new.rename(live)


def rollback(source, root=ROOT, backup_dir=BACKUP_DIR):
    """Put back what the last build replaced. Returns the paths restored."""
    keep, restored = Path(backup_dir) / source.id, []
    for rel in source.protect:
        saved, live = keep / rel, Path(root) / rel
        if not saved.exists():
            continue
        if live.is_dir():
            shutil.rmtree(live)
        elif live.exists():
            live.unlink()
        saved.rename(live)
        restored.append(rel)
    return restored


# ---------------------------------------------------------------- steps

def run_step(step, log_path, cwd=ROOT, python=sys.executable):
    """Run one script from cwd, retrying on failure; output goes to
    log_path."""
    cmd = [python, *step.cmd]
    last = None
    for attempt in range(step.retries + 1):
        with open(log_path, "a") as log:
            log.write(f"\n$ {' '.join(map(str, cmd))}  (attempt "
                      f"{attempt + 1}, {iso()})\n")
            log.flush()
            try:
                done = subprocess.run(cmd, cwd=cwd, stdout=log,
                                      stderr=subprocess.STDOUT,
                                      timeout=step.timeout_s)
                last = done.returncode
            except subprocess.TimeoutExpired:
                last = "timeout"
        if last == 0:
            return
        if attempt < step.retries:
            time.sleep(min(30 * (attempt + 1), 120))
    raise PipelineError(f"{step.label or step.cmd[0]} failed ({last}); see "
                        f"{log_path}")


# ---------------------------------------------------------------- run one

def run_source(source, state, root=ROOT, force=False, dry_run=False,
               fingerprint=None, run_step_fn=run_step, log_dir=LOG_DIR,
               backup_dir=BACKUP_DIR, stage_dir=STAGE_DIR):
    """Probe-aware build of one source. Updates `state` in place and returns
    the run-log entry. Never raises for a failed build: nothing is
    published and the failure is recorded."""
    started = now()
    entry = {"source": source.id, "started": iso(started)}
    due, reason = is_due(source, state, fingerprint, force, started)
    entry["reason"] = reason
    if not due:
        entry["result"] = "skipped"
        return entry
    if dry_run:
        entry["result"] = "would run"
        return entry
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"{source.id}-{started.strftime('%Y%m%dT%H%M%SZ')}.log"
    prev = (state.setdefault("sources", {}).get(source.id) or {})
    stage = None
    try:
        for step in source.steps:
            if step.where == "stage":
                if stage is None:
                    stage = make_stage(source, root, stage_dir)
                run_step_fn(step, log_path, cwd=stage)
            else:
                run_step_fn(step, log_path, cwd=root)
        errors, metrics = [], {}
        for check in source.checks:
            e, m = check(stage or root, prev.get("metrics") or {})
            errors += e
            metrics.update(m)
        if errors:
            raise PipelineError("; ".join(errors))
        if stage is not None:
            commit_stage(source, stage, root, backup_dir)
    except (PipelineError, OSError) as exc:
        entry.update(result="failed", error=str(exc)[:500],
                     log=str(log_path))
        state["sources"][source.id] = {**prev, "last_attempt": iso(),
                                       "last_error": str(exc)[:500]}
    else:
        finished = now()
        entry.update(result="ok", seconds=round(
            (finished - started).total_seconds()), metrics=metrics,
            log=str(log_path))
        state["sources"][source.id] = {
            "name": source.name, "tier": source.tier,
            "last_success": iso(finished), "last_attempt": iso(finished),
            "fingerprint": fingerprint, "metrics": metrics,
            "builds": prev.get("builds", 0) + 1,
            "max_age_days": source.max_age_days, "last_error": None}
    finally:
        if stage is not None:
            shutil.rmtree(stage, ignore_errors=True)
    return entry


def input_fingerprint(source, state):
    """For a source with no upstream of its own: how many times each input
    has been built successfully. A rebuilt input (even in an earlier run, or
    after a failed attempt here) makes this source due."""
    sources = state.get("sources") or {}
    return {n: (sources.get(n) or {}).get("builds", 0)
            for n in source.needs}


def run_all(sources, state_path=STATE_FILE, root=ROOT, ids=None, force=False,
            dry_run=False, probe=True, lock_file=LOCK_FILE, **kwargs):
    """Run every due source in dependency order. Returns the run-log
    entries. kwargs go to run_source (tests pass folders and a step runner)."""
    entries = []
    with run_lock(lock_file) if not dry_run else contextlib.nullcontext():
        state = load_state(state_path)
        for source in order(sources, ids):
            fingerprint, note = None, None
            if source.probe and probe:
                try:
                    fingerprint = source.probe()
                except Exception as exc:    # a probe failure isn't fatal
                    note = f"probe failed: {type(exc).__name__}"
            elif source.needs:
                fingerprint = input_fingerprint(source, state)
            entry = run_source(source, state, root=root, force=force,
                               dry_run=dry_run, fingerprint=fingerprint,
                               **kwargs)
            if note:
                entry["note"] = note
            entries.append(entry)
            if not dry_run and entry["result"] in ("ok", "failed"):
                save_state(state, state_path)
                log_run(entry)
    return entries
