"""Run the repo's checks from `discover`, one line each, the log tail only on a failure."""

import json
import os
import re
import shutil
import signal
import subprocess
import time
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import Path

from . import FAIL, OK, DevflowError, git, tail, toplevel
from .discover import Check, discover

TAIL_LINES = 6
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
_PLAIN_RUNNER = re.compile(r"^(vitest|jest)(\s+(run|--run))?\s*$")
_NODE_TEST = re.compile(r"^CI=1 (pnpm|yarn|bun|npm) run test$")
_EXEC = {"pnpm": "pnpm exec", "yarn": "yarn", "bun": "bunx", "npm": "npx --no-install"}
_CHANGED = {"vitest": "vitest run --changed", "jest": "jest --onlyChanged"}
_PNPM_RECURSIVE_FLAGS = {"-r", "--recursive", "--if-present", "run"}
# Every package of a pnpm workspace depends on these root files, so a change to one tests them all.
_WORKSPACE_FILES = ("package.json", "pnpm-lock.yaml", "pnpm-workspace.yaml", ".npmrc", "tsconfig*.json", "*.config.*")
# Every crate of a cargo workspace depends on these root files, so a change to one tests them all.
_CARGO_ROOT_FILES = ("Cargo.toml", "Cargo.lock", "rust-toolchain", "rust-toolchain.toml", ".cargo/*")


def default_base(root: Path) -> str:
    """`git config devflow.base` when set (a repo whose PRs target another branch), else origin/HEAD, main, master."""
    configured = git(root, "config", "--get", "devflow.base", check=False)
    head = git(root, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD", check=False)
    names = [configured] if configured else [head.split("/", 1)[1]] if "/" in head else []
    for name in names + ["main", "master"]:
        for ref in (name, f"origin/{name}"):
            if git(root, "rev-parse", "-q", "--verify", f"{ref}^{{commit}}", check=False):
                return ref
    raise DevflowError("no default branch found (main/master); pass --base")


def run_check(
    root: Path, check: Check, log: Path, timeout: int, base: str | None = None
) -> tuple[int | None, float, bool]:
    """`base` reaches the command as `$DEVFLOW_BASE`, so a gate.json check can scope itself to the diff."""
    start = time.monotonic()
    env = {**os.environ, "DEVFLOW_BASE": base} if base else None
    with open(log, "w") as f:
        f.write(f"$ {check.cmd}\n")
        f.flush()
        proc = subprocess.Popen(
            ["bash", "-c", check.cmd],
            cwd=root,
            stdout=f,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
            env=env,
        )
        try:
            code = proc.wait(timeout=timeout)
            return code, time.monotonic() - start, False
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            f.write(f"\n[devflow] timed out after {timeout}s\n")
            return None, time.monotonic() - start, True


@dataclass
class Outcome:
    check: Check
    code: int | None
    seconds: float
    timed_out: bool
    log: Path

    @property
    def ok(self) -> bool:
        return self.code == 0 and not self.timed_out


def base(root: Path) -> str:
    if not git(root, "rev-parse", "-q", "--verify", "HEAD^{commit}", check=False):
        return EMPTY_TREE
    try:
        ref = default_base(root)
    except DevflowError:
        return "HEAD"
    # During a merge the commit-to-be has MERGE_HEAD as a parent, so the base must count it,
    # or every commit the merge brings in reads as a change of this branch.
    merging = ["MERGE_HEAD"] if git(root, "rev-parse", "-q", "--verify", "MERGE_HEAD", check=False) else []
    return git(root, "merge-base", ref, "HEAD", *merging, check=False) or "HEAD"


def affected_tests(root: Path, check: Check) -> Check:
    """The runner's own changed-files mode, for a plain vitest or jest `test` script only."""
    m = _NODE_TEST.match(check.cmd)
    if check.name != "test" or not m:
        return check
    try:
        script = json.loads((root / "package.json").read_text()).get("scripts", {}).get("test", "")
    except (OSError, ValueError, AttributeError):
        return check
    if m.group(1) == "pnpm" and isinstance(script, str) and pnpm_recursive(script):
        return workspace_tests(root, "--if-present" in script.split())
    runner = _PLAIN_RUNNER.match(script.strip()) if isinstance(script, str) else None
    if not runner:
        return check
    return Check("test (changed)", f"CI=1 {_EXEC[m.group(1)]} {_CHANGED[runner.group(1)]}")


def pnpm_recursive(script: str) -> bool:
    """`pnpm -r test`, with `run`, `--recursive` or `--if-present` in any order, and nothing else."""
    words = script.split()
    if len(words) < 3 or words[0] != "pnpm" or words[-1] != "test":
        return False
    flags = set(words[1:-1])
    return bool(flags & {"-r", "--recursive"}) and flags <= _PNPM_RECURSIVE_FLAGS


def workspace_tests(root: Path, if_present: bool = False) -> Check:
    """The changed packages of a pnpm workspace and their dependents, one package at a time.

    Packages run in turn because parallel suites starve each other of memory and time out. The
    root project is left out: pnpm counts every file outside the packages as its change, and its
    own `test` script would run every package again.
    """
    since = base(root)
    changed = git(root, "diff", "--name-only", since, check=False).splitlines()
    flags = "-r --if-present" if if_present else "-r"
    if any("/" not in p and any(fnmatch(p, f) for f in _WORKSPACE_FILES) for p in changed):
        return Check("test (all packages)", f"CI=1 pnpm {flags} --workspace-concurrency=1 test")
    return Check(
        "test (changed packages)",
        f'CI=1 pnpm {flags} --workspace-concurrency=1 --filter "...[{since}]" --filter "!{{.}}" test',
    )


def cargo_tests(root: Path, check: Check) -> Check | None:
    """The crates that this commit changes in the root cargo workspace, and the crates that use them.

    The change is the diff against HEAD, so each commit tests its own change. The earlier commits
    of the branch passed their own check, and the full check before a merge runs every crate.
    None when no crate changed. The check stays whole when a root cargo file changed, when there
    is no HEAD, or when `cargo metadata` fails.
    """
    if check.name != "cargo test" or check.cmd != "cargo test":
        return check
    if not git(root, "rev-parse", "-q", "--verify", "HEAD^{commit}", check=False):
        return check
    changed = git(root, "diff", "--name-only", "HEAD", check=False).splitlines()
    if any(fnmatch(p, f) for p in changed for f in _CARGO_ROOT_FILES):
        return check
    try:
        r = subprocess.run(
            ["cargo", "metadata", "--format-version", "1", "--no-deps"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=120,
        )
        meta = json.loads(r.stdout) if r.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        meta = None
    if not meta:
        return check
    crates = {p["name"]: Path(p["manifest_path"]).parent.resolve() for p in meta["packages"]}
    users: dict[str, set[str]] = {name: set() for name in crates}
    for p in meta["packages"]:
        for d in p["dependencies"]:
            if d.get("path") and d["name"] in users:
                users[d["name"]].add(p["name"])
    top = root.resolve()
    hit = set()
    for rel in changed:
        path = top / rel
        owners = [n for n, d in crates.items() if path.is_relative_to(d)]
        if owners:
            hit.add(max(owners, key=lambda n: len(crates[n].parts)))
    todo = list(hit)
    while todo:
        for user in users[todo.pop()] - hit:
            hit.add(user)
            todo.append(user)
    if not hit:
        return None
    return Check("cargo test (changed crates)", "cargo test " + " ".join(f"-p {n}" for n in sorted(hit)))


def coetus_tests(root: Path, checks: list[Check]) -> list[Check] | None:
    """In a repo with a coetus scope map, coetus picks the tests of the changed files.

    None when the repo has no `coetus.toml` or coetus is not installed.
    """
    if not (root / "coetus.toml").is_file() or not shutil.which("coetus"):
        return None
    coetus = Check("test (coetus)", "coetus run")
    at = next((i for i, c in enumerate(checks) if c.name == "test"), len(checks))
    return checks[:at] + [coetus] + [c for c in checks[at:] if c.name != "test"]


def plan(root: Path, fast: bool) -> list[Check]:
    """The checks to run; empty when the repo has none besides the diff check."""
    try:
        found = discover(root, "", fast)
    except ValueError as e:
        raise DevflowError(str(e))
    checks = [c for c in found if c.name != "diff-check"]
    if not checks:
        return []
    if fast:
        checks = coetus_tests(root, checks) or [affected_tests(root, c) for c in checks]
        checks = [c for c in (cargo_tests(root, c) for c in checks) if c is not None]
    return checks + [Check("diff-check", f"git diff --check {base(root)}")]


def run(cwd: Path | str, fast: bool = False, timeout: int = 300) -> tuple[Path, list[Outcome]]:
    root = toplevel(cwd)
    checks = plan(root, fast)
    if not checks:
        return root, []
    logs = Path(git(root, "rev-parse", "--absolute-git-dir")) / "devflow" / "check"
    logs.mkdir(parents=True, exist_ok=True)
    since = base(root)
    outcomes = []
    for i, c in enumerate(checks, 1):
        log = logs / f"{i}-{re.sub(r'[^A-Za-z0-9]+', '-', c.name).strip('-')}.log"
        code, secs, timed_out = run_check(root, c, log, timeout, since)
        outcomes.append(Outcome(c, code, secs, timed_out, log))
    return root, outcomes


def render(root: Path, outcomes: list[Outcome], failures_only: bool = False) -> str:
    if not outcomes:
        return f"check: no checks found in {root}\n"
    lines = []
    for o in outcomes:
        if failures_only and o.ok:
            continue
        if o.ok:
            lines.append(f"{o.check.name}  ok  {o.seconds:.1f}s")
            continue
        why = "timeout" if o.timed_out else f"exit {o.code}"
        lines.append(f"{o.check.name}  FAIL ({why})  {o.seconds:.1f}s  log {o.log}")
        lines += tail(o.log.read_text(errors="replace"), TAIL_LINES)
    return "\n".join(lines) + "\n"


def status(outcomes: list[Outcome]) -> int:
    return OK if all(o.ok for o in outcomes) else FAIL
