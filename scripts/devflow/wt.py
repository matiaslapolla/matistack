"""Worktrees in `.worktrees/<slug>/` only: make one with env files and deps, finish one with a merge."""

import os
import re
import shutil
import subprocess
from pathlib import Path

from . import FAIL, OK, TRAILER, DevflowError, git, git_ok, primary, tail
from .check import run_check
from .discover import Check

DIR = ".worktrees"
_SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")
INSTALL_TIMEOUT = 900
SKIP_DIRS = {".git", DIR, "node_modules", ".next", "dist", "build", ".venv"}
INSTALLS = [
    [
        ("pnpm-lock.yaml", "pnpm install --frozen-lockfile"),
        ("yarn.lock", "yarn install"),
        ("bun.lock", "bun install"),
        ("bun.lockb", "bun install"),
        ("package-lock.json", "npm ci"),
    ],
    [("uv.lock", "uv sync"), ("poetry.lock", "poetry install")],
    [("composer.lock", "composer install")],
]


def message_with_trailer(message: str) -> str:
    body = message.rstrip()
    if not body:
        raise DevflowError("empty commit message")
    if TRAILER in body.splitlines():
        return body + "\n"
    return f"{body}\n\n{TRAILER}\n"


def worktrees(root: Path | str) -> list[dict]:
    """Each worktree as {path, branch, head}; the primary checkout comes first."""
    found, wt = [], None
    for line in git(root, "worktree", "list", "--porcelain").splitlines() + [""]:
        if line.startswith("worktree "):
            wt = {"path": line[9:], "branch": None, "head": None}
        elif wt is not None and line.startswith("HEAD "):
            wt["head"] = line[5:12]
        elif wt is not None and line.startswith("branch "):
            wt["branch"] = line[7:].removeprefix("refs/heads/")
        elif not line and wt is not None:
            found.append(wt)
            wt = None
    return found


def install_commands(root: Path) -> list[str]:
    return [
        next(cmd for lock, cmd in group if (root / lock).is_file())
        for group in INSTALLS
        if any((root / lock).is_file() for lock, _ in group)
    ]


def env_files(main: Path) -> list[str]:
    """`.env*` files of the primary checkout that git does not track, as relative paths."""
    found = []
    for dirpath, dirnames, filenames in os.walk(main):
        dirnames[:] = [
            d for d in dirnames if d not in SKIP_DIRS and not os.path.lexists(os.path.join(dirpath, d, ".git"))
        ]
        found += [os.path.relpath(os.path.join(dirpath, f), main) for f in filenames if f.startswith(".env")]
    if not found:
        return []
    tracked = set(git(main, "ls-files", "-z", "--", *found).split("\0"))
    return sorted(p for p in found if p not in tracked and (main / p).is_file())


def _branch_of(main: Path) -> str:
    branch = git(main, "branch", "--show-current", check=False)
    if not branch:
        raise DevflowError(f"the primary checkout {main} is on a detached HEAD")
    return branch


def new(cwd: Path | str, slug: str, base: str | None = None, install: bool = True) -> tuple[int, str]:
    main = primary(cwd)
    if not _SLUG.match(slug) or ".." in slug or not git_ok(main, "check-ref-format", "--branch", slug):
        raise DevflowError(f"bad slug {slug!r}: use letters, digits, '.', '_', '-' and '/'")
    path = main / DIR / slug.replace("/", "-")
    if not git_ok(main, "check-ignore", "-q", f"{DIR}/{path.name}"):
        return FAIL, f"wt new refused: {DIR}/ is not ignored in {main}. Add `{DIR}/` to .gitignore and commit it.\n"
    if path.exists():
        return FAIL, f"wt new refused: {path} already exists.\n"

    lines = []
    if git_ok(main, "rev-parse", "-q", "--verify", f"refs/heads/{slug}"):
        if base:
            return FAIL, f"wt new refused: branch {slug} exists, so it cannot start from {base}. Omit the base.\n"
        git(main, "worktree", "add", "-q", str(path), slug)
        lines.append(f"worktree {path} on existing branch {slug}")
    else:
        base = base or _branch_of(main)
        git(main, "worktree", "add", "-q", "-b", slug, str(path), base)
        lines.append(f"worktree {path} on new branch {slug} from {base}")

    for rel in env_files(main):
        dst = path / rel
        if dst.exists():
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(main / rel, dst)
        lines.append(f"copied {rel}")

    code = OK
    if install:
        logs = Path(git(path, "rev-parse", "--absolute-git-dir")) / "devflow"
        logs.mkdir(parents=True, exist_ok=True)
        for i, cmd in enumerate(install_commands(path), 1):
            log = logs / f"install-{i}.log"
            exit_code, secs, timed_out = run_check(path, Check("install", cmd), log, INSTALL_TIMEOUT)
            if exit_code == 0 and not timed_out:
                lines.append(f"install `{cmd}`  ok  {secs:.1f}s")
                continue
            code = FAIL
            lines.append(f"install `{cmd}`  FAIL ({'timeout' if timed_out else f'exit {exit_code}'})  {secs:.1f}s")
            lines.append(f"--- last 30 lines of {log}")
            lines += tail(log.read_text(errors="replace"), 30)
    lines.append(f"cd {path}")
    return code, "\n".join(lines) + "\n"


def finish(cwd: Path | str, branch: str, message: str | None = None) -> tuple[int, str]:
    main = primary(cwd)
    here = Path(cwd).resolve()
    target = _branch_of(main)
    if branch == target:
        return FAIL, f"wt finish refused: {branch} is the branch of the primary checkout.\n"
    if not git_ok(main, "rev-parse", "-q", "--verify", f"refs/heads/{branch}"):
        return FAIL, f"wt finish refused: no branch {branch}.\n"
    wt = next((Path(w["path"]) for w in worktrees(main) if w["branch"] == branch), None)
    if wt is not None:
        dirty = git(wt, "status", "--porcelain").splitlines()
        if dirty:
            shown = "\n".join(dirty[:10]) + ("\n..." if len(dirty) > 10 else "")
            return FAIL, f"wt finish refused: {wt} has uncommitted changes. Commit or discard them.\n{shown}\n"

    args = ["merge", "--no-ff"] + (["-m", message_with_trailer(message)] if message else ["--no-edit"])
    r = subprocess.run(
        ["git", *args, branch],
        cwd=main,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        stdin=subprocess.DEVNULL,
    )
    if r.returncode != 0:
        aborted = git_ok(main, "rev-parse", "-q", "--verify", "MERGE_HEAD") and git_ok(main, "merge", "--abort")
        out = "\n".join(tail(r.stdout + r.stderr, 30))
        note = "The merge was aborted. " if aborted else ""
        return (
            FAIL,
            f"{out}\nwt finish stopped: the merge of {branch} into {target} failed. {note}The worktree is kept.\n",
        )
    lines = [f"merged {branch} into {target} ({git(main, 'rev-parse', '--short', 'HEAD')})"]

    if wt is not None:
        git(main, "worktree", "remove", str(wt))
        lines.append(f"removed {wt}")
    git(main, "branch", "-d", branch)
    lines.append(f"deleted branch {branch}")
    git(main, "worktree", "prune")
    lines.append("pruned")
    if wt is not None and here.is_relative_to(wt.resolve()):
        lines.append(f"cd {main}")
    return OK, "\n".join(lines) + "\n"
