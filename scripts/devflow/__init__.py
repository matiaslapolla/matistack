"""Fixed dev procedures in one call each: checks, worktrees, gh accounts, dev servers."""

import re
import subprocess
from pathlib import Path

OK, FAIL, ERROR = 0, 1, 2
TRAILER = "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
E2E_CRITERIA = "verification/criteria.json"  # owner-only: the hook asks before each write


class DevflowError(Exception):
    pass


_SECRETS = [
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"), "sk-[REDACTED]"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"), "github_pat_[REDACTED]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"), "gh_[REDACTED]"),
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), "AKIA[REDACTED]"),
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=\-]{8,}"), r"\1 [REDACTED]"),
    (
        re.compile(
            r"(?i)\b((?:[a-z0-9_]*_)?(?:password|passwd|pwd|token|secret|api_?key))(\s*[=:]\s*)([\"']?)[^\s\"'&;,]+"
        ),
        r"\1\2\3[REDACTED]",
    ),
]


def redact(text: str | None) -> str:
    if not text:
        return ""
    for pattern, repl in _SECRETS:
        text = pattern.sub(repl, text)
    return text


def git(cwd: Path | str, *args: str, check: bool = True) -> str:
    r = subprocess.run(
        ["git", "-c", "core.quotepath=off", *args], cwd=cwd, capture_output=True, encoding="utf-8", errors="replace"
    )
    if check and r.returncode != 0:
        raise DevflowError(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout.strip() if r.returncode == 0 else ""


def git_ok(cwd: Path | str, *args: str) -> bool:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, stdin=subprocess.DEVNULL).returncode == 0


def toplevel(cwd: Path | str) -> Path:
    return Path(git(cwd, "rev-parse", "--show-toplevel"))


def primary(cwd: Path | str) -> Path:
    """Root of the main working tree, also when `cwd` is inside a linked worktree."""
    common = Path(git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    return common.parent


def tail(text: str, n: int) -> list[str]:
    return redact("\n".join(text.splitlines()[-n:])).splitlines()


def command(argv: list[str]) -> list[str]:
    """One argument is a shell line, several are an argv list."""
    return ["bash", "-c", argv[0]] if len(argv) == 1 else argv
