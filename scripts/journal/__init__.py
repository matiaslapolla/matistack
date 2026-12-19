import os
import subprocess
import time
from pathlib import Path

REL = Path(".claude") / "JOURNAL.md"
LOG_KEEP = 30
LOG_INJECT = 8
INJECT_CAP = 6000
CACHE_DAYS = 14

TEMPLATE = """<!-- journal v1 · HEAD: rewrite, ≤12 lines · LOG: newest first, 1 line `MM-DD HH:MM <sha|—> <what, or what was discarded and why>`, ≤30 entries, the Stop hook writes the commit lines · reference, don't copy -->
## HEAD
next: <one concrete action, doable now>
goal: <what this branch is for; link spec/plan>
state: <step n/m, what is done, what is missing>
blocked: <— or what>
files: <paths that matter now>
decided: <decisions still in play; link ADRs>

## LOG
MM-DD HH:MM <short sha|—> <what happened, or what was discarded and why>
"""


def cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(base) / "claude-journal"


def _git(cwd: str, *args: str) -> str | None:
    try:
        r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 else None


def root(cwd: str) -> Path | None:
    out = _git(cwd, "rev-parse", "--show-toplevel")
    return Path(out.strip()) if out else None


def _split(text: str) -> tuple[list[str], list[str]]:
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.strip() == "## LOG":
            return lines[: i + 1], [l for l in lines[i + 1 :] if l.strip()]
    return lines, []


def _baseline(cache: Path, session: str) -> float | None:
    """Session start time; None the first time a session is seen. Kept across clear/compact on purpose."""
    cache.mkdir(parents=True, exist_ok=True)
    marker = cache / f"{session}.start"
    try:
        return float(marker.read_text())
    except (OSError, ValueError):
        marker.write_text(str(time.time()))
        return None


def _prune(cache: Path):
    cutoff = time.time() - CACHE_DAYS * 86400
    for f in cache.iterdir():
        try:
            if f.stat().st_mtime < cutoff:
                f.unlink()
        except OSError:
            pass


def session_start(payload: dict, cache: Path) -> str:
    top = root(payload.get("cwd", "."))
    if top is None:
        return ""
    _baseline(cache, payload.get("session_id", "unknown"))
    _prune(cache)

    journal = top / REL
    if not journal.exists():
        return ""
    head, log = _split(journal.read_text())
    if len(log) > LOG_KEEP:
        journal.write_text("\n".join(head + log[:LOG_KEEP]) + "\n")
    out = f"Agent journal for this worktree ({journal}). Resume from `next:`.\n"
    for line in head + log[:LOG_INJECT]:
        if len(out) + len(line) + 1 > INJECT_CAP:
            break
        out += line + "\n"
    return out


def _last_commit(top: Path) -> tuple[str, int] | None:
    out = (_git(str(top), "log", "-1", "--format=%H %ct") or "").split()
    return (out[0], int(out[1])) if len(out) == 2 else None


def _own_commits(top: Path, start: int) -> list[tuple[str, str]]:
    """Filters on author date and email: an amend or rebase keeps the author date, and a pull brings others' commits."""
    email = (_git(str(top), "config", "user.email") or "").strip().lower()
    out = (
        _git(str(top), "log", f"-{LOG_KEEP}", f"--since=@{start}", "--format=%H%x00%h%x00%ct%x00%at%x00%ae%x00%s") or ""
    )
    commits = []
    for line in out.splitlines():
        sha, short, ct, at, author, subject = line.split("\0", 5)
        if int(at) >= start and (not email or author.lower() == email):
            commits.append((sha, f"{time.strftime('%m-%d %H:%M', time.localtime(int(ct)))} {short} {subject}"))
    return commits


def _reachable(top: Path, sha: str) -> bool:
    if _git(str(top), "merge-base", "--is-ancestor", sha, "HEAD") is not None:
        return True
    return bool((_git(str(top), "for-each-ref", "--count=1", "--contains", sha, "refs/heads/") or "").strip())


def _sha_of(line: str) -> str:
    parts = line.split(maxsplit=3)
    return parts[2] if len(parts) > 2 and len(parts[2]) >= 7 else ""


def _write_log(top: Path, journal: Path, commits: list[tuple[str, str]], written: Path, create: bool) -> bool:
    """Drop this session's lines for commits that are gone, prepend the missing ones. True when the file was created."""
    created = not journal.exists()
    if created and not (commits or create):
        return False
    head, log = _split(TEMPLATE if created else journal.read_text())
    if created:
        log = []
    if not head or head[-1].strip() != "## LOG":
        head += ["", "## LOG"]

    ours = [l for l in (written.read_text().split() if written.exists() else []) if l]
    gone = [sha for sha in ours if not _reachable(top, sha)]
    kept = [l for l in log if not (_sha_of(l) and any(sha.startswith(_sha_of(l)) for sha in gone))]
    present = {_sha_of(l) for l in kept} - {""}
    new = [(sha, entry) for sha, entry in commits if not any(sha.startswith(t) for t in present)]
    if not created and not new and len(kept) == len(log):
        return False

    written.write_text("\n".join([sha for sha in ours if sha not in gone] + [sha for sha, _ in new]) + "\n")
    journal.parent.mkdir(parents=True, exist_ok=True)
    journal.write_text("\n".join(head + ([entry for _, entry in new] + kept)[:LOG_KEEP]) + "\n")
    return created


def stop(payload: dict, cache: Path) -> str | None:
    top = root(payload.get("cwd", "."))
    if top is None or payload.get("stop_hook_active"):
        return None
    session = payload.get("session_id", "unknown")
    start = _baseline(cache, session)
    if start is None:
        return None
    commit = _last_commit(top)
    if commit is None:
        return None
    sha, committed = commit

    journal = top / REL
    stale_since = max(start, journal.stat().st_mtime) if journal.exists() else start
    blocked = cache / f"{session}.blocked"
    # %ct has whole seconds: a commit in the same second as the baseline must still count.
    block = committed >= int(stale_since) and not (blocked.exists() and blocked.read_text() == sha)
    created = _write_log(top, journal, _own_commits(top, int(start)), cache / f"{session}.logged", block)
    if not block:
        return None
    blocked.write_text(sha)

    reason = (
        f"A commit landed. The Stop hook already wrote the LOG lines for your commits in {journal}. "
        "Rewrite HEAD only, compressed: `next:` first, one concrete action. "
        "Do not add or edit LOG lines for these commits. "
        "Reference specs, ADRs and SHAs instead of copying them. Do not report the update to the user."
    )
    if created:
        reason += " The hook created the file from the template, so fill in each HEAD field."
    return reason
