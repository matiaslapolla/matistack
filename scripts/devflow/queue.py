"""One build and test queue for every repo of the machine, with one lock so one job runs at a time."""

import fcntl
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from . import FAIL, OK, DevflowError, git, git_ok, primary

ORDER = {"check": 0, "clippy": 1, "prep": 2, "test": 3, "other": 4, "e2e": 5}
MIN_DISK_GB = 15
GB_PER_JOB = 2.0  # rustc peak of a GPUI workspace
STAMP = "%Y-%m-%dT%H:%M:%S"


def home() -> Path:
    state = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    d = Path(state) / "devflow" / "queue"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _now() -> str:
    return time.strftime(STAMP)


def event(name: str, **kv) -> None:
    line = f"{_now()} {name:<10} " + " ".join(f"{k}={v}" for k, v in kv.items())
    with (home() / "events.log").open("a") as fh:
        fh.write(line + "\n")


def load() -> list[dict]:
    p = home() / "jobs.jsonl"
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text().splitlines() if line.strip()]


def save(jobs: list[dict]) -> None:
    p = home() / "jobs.jsonl"
    tmp = p.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(j) + "\n" for j in jobs))
    tmp.replace(p)


def mem_avail_gb() -> float:
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) / 1024 / 1024
    except OSError:
        pass
    return 4.0


def disk_free_gb(p: Path) -> float:
    return shutil.disk_usage(p).free / 1024**3


def cargo_jobs() -> int:
    return max(1, min(os.cpu_count() or 4, int(mem_avail_gb() // GB_PER_JOB)))


def default_branch(repo: Path) -> str:
    head = git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD", check=False)
    if head:
        return head.split("/", 1)[1]
    return "main" if git_ok(repo, "rev-parse", "--verify", "-q", "refs/heads/main") else "master"


def _ready(repo: Path) -> str | None:
    """Why the primary checkout of `repo` cannot run its jobs, or None."""
    if not repo.is_dir():
        return f"{repo} is gone"
    want = default_branch(repo)
    if git(repo, "branch", "--show-current", check=False) != want:
        return f"{repo} is not on {want}"
    if git(repo, "status", "--porcelain", "-uno", check=False):
        return f"{repo} has uncommitted changes"
    return None


def add(cwd: Path, cmd: list[str], why: str, kind: str, branch: str | None) -> tuple[int, str]:
    if not cmd:
        raise DevflowError("queue add needs a command after --")
    repo = primary(cwd)
    branch = branch or git(cwd, "branch", "--show-current", check=False) or "HEAD"
    line = " ".join(cmd)
    jobs = load()
    if any(j["repo"] == str(repo) and j["cmd"] == line and j["status"] == "pending" for j in jobs):
        return OK, f"already queued: {line}\n"
    jid = max((j["id"] for j in jobs), default=0) + 1
    jobs.append(
        {
            "id": jid,
            "repo": str(repo),
            "branch": branch,
            "kind": kind,
            "cmd": line,
            "why": why,
            "added": _now(),
            "status": "pending",
        }
    )
    save(jobs)
    event("add", id=jid, repo=repo.name, kind=kind, branch=branch, cmd=repr(line))
    return OK, f"queued #{jid} ({repo.name}): {line}\n"


def listing(cwd: Path, everywhere: bool) -> str:
    repo = None if everywhere else str(primary(cwd))
    jobs = [j for j in load() if repo is None or j["repo"] == repo]
    jobs.sort(key=lambda j: (j["status"] != "pending", j["id"]))
    return (
        "".join(
            f"#{j['id']:<4} {j['status']:<8} {j['kind']:<6} {Path(j['repo']).name:<16} {j['branch']:<22} {j['cmd']}  — {j['why']}\n"
            for j in jobs
        )
        or "no jobs\n"
    )


def drop(ids: list[int], why: str) -> str:
    jobs = load()
    out = []
    for j in jobs:
        if j["id"] in ids and j["status"] == "pending":
            j["status"] = "dropped"
            event("dropped", id=j["id"], reason=repr(why))
            out.append(f"dropped #{j['id']}\n")
    save(jobs)
    return "".join(out) or "nothing pending with those ids\n"


def gate_file(cwd: Path) -> Path:
    common = Path(git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    return common / "devflow" / "gate.json"


def formatter(repo: Path) -> tuple[str, str]:
    if (repo / "Cargo.toml").is_file():
        return "rustfmt", "cargo fmt --all --check"
    if (repo / "pyproject.toml").is_file() or (repo / "ruff.toml").is_file():
        return "ruff format", "ruff format --check ."
    return "none", "true"


def gate(cwd: Path, state: str) -> str:
    f = gate_file(cwd)
    if state == "on":
        f.unlink(missing_ok=True)
        event("gate", repo=primary(cwd).name, state="on")
        return "gate on: devflow discovers the checks\n"
    name, cmd = formatter(primary(cwd))
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"fast": [{"name": name, "cmd": cmd}]}, indent=2) + "\n")
    event("gate", repo=primary(cwd).name, state="off")
    return f"gate off: commits run only {name} ({f})\n"


def clean(repo: Path, deep: bool = False) -> list[str]:
    before = disk_free_gb(repo)
    out = []
    main = default_branch(repo)
    for block in git(repo, "worktree", "list", "--porcelain").split("\n\n"):
        f = dict(line.split(" ", 1) for line in block.splitlines() if " " in line)
        path, br = f.get("worktree", ""), f.get("branch", "").removeprefix("refs/heads/")
        if "/.worktrees/" not in path or not br:
            continue
        merged = git_ok(repo, "merge-base", "--is-ancestor", br, main)
        if merged and not git(path, "status", "--porcelain", check=False):
            git(repo, "worktree", "remove", path)
            git(repo, "branch", "-d", br, check=False)
            out.append(f"removed worktree {path} ({br})")
    git(repo, "worktree", "prune")
    for t in (repo / ".worktrees").glob("*/target"):
        shutil.rmtree(t, ignore_errors=True)
        out.append(f"removed {t}")
    if deep or disk_free_gb(repo) < MIN_DISK_GB:
        for inc in (repo / "target").glob("*/incremental"):
            shutil.rmtree(inc, ignore_errors=True)
            out.append(f"removed {inc}")
    after = disk_free_gb(repo)
    event(
        "clean",
        repo=repo.name,
        deep=int(deep),
        freed_gb=f"{after - before:.1f}",
        disk_gb=f"{after:.0f}",
        mem_gb=f"{mem_avail_gb():.1f}",
        actions=len(out),
    )
    out.append(f"disk free {after:.0f} GB, mem available {mem_avail_gb():.1f} GB")
    return out


class Locked(DevflowError):
    pass


def _lock():
    fh = (home() / "run.lock").open("a+")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        fh.seek(0)
        holder = fh.read().strip() or "another run"
        fh.close()
        raise Locked(f"a queue run is in progress: {holder}")
    fh.seek(0)
    fh.truncate()
    fh.write(f"pid {os.getpid()} since {_now()}\n")
    fh.flush()
    return fh


def _wrap(cmd: str) -> list[str]:
    pre = []
    if shutil.which("nice"):
        pre += ["nice", "-n", "10"]
    if shutil.which("ionice"):
        pre += ["ionice", "-c", "3"]
    return pre + ["bash", "-lc", cmd]


def run(cwd: Path, everywhere: bool, dry: bool, keep_going: bool, write) -> int:
    jobs = load()
    scope = None if everywhere else str(primary(cwd))
    todo = sorted(
        (j for j in jobs if j["status"] == "pending" and (scope is None or j["repo"] == scope)),
        key=lambda j: (j["repo"], ORDER.get(j["kind"], 3), j["id"]),
    )
    if dry:
        for j in todo:
            write(f"#{j['id']} [{j['kind']}] {Path(j['repo']).name}: {j['cmd']}\n")
        return OK
    try:
        lock = _lock()
    except Locked as e:
        write(f"run refused: {e}\n")
        return FAIL
    try:
        return _run(jobs, todo, keep_going, write)
    finally:
        lock.close()


def _run(jobs: list[dict], todo: list[dict], keep_going: bool, write) -> int:
    logs = home() / "logs"
    logs.mkdir(exist_ok=True)
    start = time.time()
    event("run-start", jobs=len(todo), cpus=os.cpu_count(), mem_gb=f"{mem_avail_gb():.1f}")
    refused, failed_gate, ran = {}, set(), []
    for j in todo:
        repo = Path(j["repo"])
        if j["repo"] not in refused:
            refused[j["repo"]] = _ready(repo)
            if refused[j["repo"]]:
                write(f"{repo.name}: jobs stay pending, {refused[j['repo']]}\n")
            else:
                write("".join(f"{line}\n" for line in clean(repo)))
        if refused[j["repo"]]:
            continue
        if j["repo"] in failed_gate and not keep_going:
            j["status"] = "skipped"
            event("skip", id=j["id"])
            ran.append(j)
            continue
        env = {**os.environ}
        if (repo / "Cargo.toml").is_file():
            if disk_free_gb(repo) < MIN_DISK_GB or mem_avail_gb() < GB_PER_JOB:
                write("".join(f"{line}\n" for line in clean(repo, deep=True)))
            n = cargo_jobs()
            env.update(CARGO_TARGET_DIR=str(repo / "target"), CARGO_BUILD_JOBS=str(n), RUST_TEST_THREADS=str(n))
        log = logs / f"{j['id']}.log"
        write(f"#{j['id']} [{j['kind']}] {repo.name}: {j['cmd']}\n")
        t, mem0 = time.time(), mem_avail_gb()
        with log.open("w") as fh:
            code = subprocess.run(_wrap(j["cmd"]), cwd=repo, env=env, stdout=fh, stderr=subprocess.STDOUT).returncode
        j.update(status="pass" if code == 0 else "fail", secs=round(time.time() - t), log=str(log))
        waited = (t - time.mktime(time.strptime(j["added"], STAMP))) / 3600
        event(
            "job",
            id=j["id"],
            repo=repo.name,
            kind=j["kind"],
            status=j["status"],
            secs=j["secs"],
            mem_gb=f"{mem0:.1f}",
            waited_h=f"{waited:.1f}",
            cmd=repr(j["cmd"]),
        )
        write(f"   {j['status']} in {j['secs']}s  {log}\n")
        save(jobs)
        ran.append(j)
        if code != 0 and j["kind"] == "check":
            failed_gate.add(j["repo"])
    save(jobs)
    bad = [j for j in ran if j["status"] != "pass"]
    left = len(todo) - len(ran)
    event("run-end", secs=round(time.time() - start), passed=len(ran) - len(bad), not_passed=len(bad), pending=left)
    write(f"done: {len(ran) - len(bad)} pass, {len(bad)} not pass, {left} still pending\n")
    return FAIL if bad or left else OK


def stats() -> str:
    p = home() / "events.log"
    if not p.exists():
        return "no events yet\n"
    rows = [line.split(None, 2) for line in p.read_text().splitlines() if line.strip()]

    def kv(r):
        return dict(x.split("=", 1) for x in r[2].split() if "=" in x) if len(r) > 2 else {}

    jobs = [kv(r) for r in rows if r[1] == "job"]
    runs = [kv(r) for r in rows if r[1] == "run-end"]
    cleans = [kv(r) for r in rows if r[1] == "clean"]
    out = [f"queued {sum(r[1] == 'add' for r in rows)} jobs; ran {len(jobs)} in {len(runs)} run(s)"]
    for kind in ORDER:
        ks = [j for j in jobs if j.get("kind") == kind]
        if ks:
            secs = sum(int(j.get("secs", 0)) for j in ks)
            out.append(
                f"  {kind:<6} {len(ks):>3} jobs  {secs // 60}m{secs % 60:02d}s  pass {sum(j.get('status') == 'pass' for j in ks)}"
            )
    waits = [float(j["waited_h"]) for j in jobs if "waited_h" in j]
    if waits:
        out.append(f"  queue wait: max {max(waits):.1f} h")
    out.append(f"  cleanups {len(cleans)}, freed {sum(float(c.get('freed_gb', 0)) for c in cleans):.1f} GB")
    return "\n".join(out) + "\n"


def import_store(cwd: Path, path: Path) -> str:
    """Moves the jobs and events of an old per-repo `q.py` store into the global store."""
    path = path.resolve()
    old_jobs = path / "jobs.jsonl"
    if not old_jobs.is_file():
        raise DevflowError(f"no jobs.jsonl in {path}")
    repo = str(primary(path if path.is_dir() else path.parent))
    jobs = load()
    next_id = max((j["id"] for j in jobs), default=0) + 1
    moved = 0
    for line in old_jobs.read_text().splitlines():
        if not line.strip():
            continue
        j = json.loads(line)
        j.update(id=next_id, repo=repo)
        jobs.append(j)
        next_id += 1
        moved += 1
    save(jobs)
    old_events = path / "events.log"
    if old_events.is_file():
        with (home() / "events.log").open("a") as fh:
            fh.write(old_events.read_text())
    old_jobs.rename(old_jobs.with_suffix(".jsonl.imported"))
    event("import", repo=Path(repo).name, jobs=moved)
    return f"imported {moved} jobs from {path}\n"
