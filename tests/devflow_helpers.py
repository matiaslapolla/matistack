"""Shared fixtures for the devflow tests: temp git repos, fake tools on PATH, a CLI runner."""

import atexit
import shutil
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
SCRIPT = SCRIPTS / "devflow"
sys.path.insert(0, str(SCRIPTS))


class Sandbox:
    """A temp dir with its own git config, a fake-tool bin dir and helpers to make repos."""

    def __init__(self):
        self.tmp = Path(tempfile.mkdtemp())
        atexit.register(shutil.rmtree, self.tmp, ignore_errors=True)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        gitconfig = self.tmp / "gitconfig"
        gitconfig.write_text(
            "[user]\n\temail = t@t\n\tname = t\n[init]\n\tdefaultBranch = master\n"
            "[commit]\n\tgpgsign = false\n[advice]\n\tdetachedHead = false\n"
        )
        self.env = {
            **os.environ,
            "GIT_CONFIG_GLOBAL": str(gitconfig),
            "GIT_CONFIG_NOSYSTEM": "1",
            "PATH": f"{self.bin}{os.pathsep}{os.environ.get('PATH', '')}",
            "XDG_CACHE_HOME": str(self.tmp / "cache"),
            "CI": "1",
        }

    def git(self, cwd, *args) -> str:
        r = subprocess.run(["git", *args], cwd=cwd, env=self.env, capture_output=True, text=True)
        if r.returncode != 0:
            raise AssertionError(f"git {args}: {r.stderr}")
        return r.stdout.strip()

    def repo(self, name="repo", files: dict[str, str] | None = None) -> Path:
        root = self.tmp / name
        root.mkdir(parents=True)
        self.git(root, "init", "-q", "-b", "master")
        self.write(root, files or {"a.txt": "a\n"})
        self.git(root, "add", "-A")
        self.git(root, "commit", "-qm", "init")
        return root

    def write(self, root: Path, files: dict[str, str]):
        for rel, text in files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)

    def commit(self, root: Path, files: dict[str, str], msg="change"):
        self.write(root, files)
        self.git(root, "add", "-A")
        self.git(root, "commit", "-qm", msg)

    def tool(self, name: str, body: str) -> Path:
        p = self.bin / name
        p.write_text("#!/usr/bin/env bash\n" + body)
        p.chmod(p.stat().st_mode | stat.S_IXUSR)
        return p

    def run(self, cwd, *args, stdin: str | None = None, env: dict | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            cwd=cwd,
            input=stdin,
            text=True,
            capture_output=True,
            env={**self.env, **(env or {})},
            timeout=120,
        )


def gate_json(checks: list[tuple[str, str]]) -> str:
    import json

    return json.dumps({"checks": [{"name": n, "cmd": c} for n, c in checks]})
