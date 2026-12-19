"""Restart a dev server by its port."""

import os
import re
import signal
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import FAIL, OK, command, tail

GRACE = 5.0
_SS_PID = re.compile(r"pid=(\d+)")


def log_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(base) / "devflow"


def parse_ss(out: str) -> set[int]:
    return {int(p) for p in _SS_PID.findall(out)}


def pids_on(port: int) -> set[int]:
    """Listeners on the TCP port. The kill goes by PID, so it can never match the calling shell by name."""
    try:
        r = subprocess.run(["fuser", f"{port}/tcp"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        pids = {int(p) for p in re.findall(r"\d+", r.stdout)}
    except FileNotFoundError:
        r = subprocess.run(
            ["ss", "-ltnpH", f"sport = :{port}"], capture_output=True, text=True, stdin=subprocess.DEVNULL
        )
        pids = parse_ss(r.stdout)
    return pids - {os.getpid(), os.getppid()}


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def free(port: int) -> list[int]:
    pids = sorted(pids_on(port))
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
    deadline = time.monotonic() + GRACE
    while time.monotonic() < deadline and any(_alive(p) for p in pids):
        time.sleep(0.1)
    for pid in pids:
        if _alive(pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
    return pids


def _status(url: str) -> int | None:
    try:
        with urllib.request.urlopen(url, timeout=2) as resp:
            return resp.status
    except urllib.error.HTTPError as e:
        return e.code
    except (urllib.error.URLError, OSError, ValueError):
        return None


def restart(cwd: Path | str, port: int, argv: list[str], path: str = "/", wait: float = 60) -> tuple[int, str]:
    killed = free(port)
    lines = [f"killed {' '.join(map(str, killed))} on :{port}" if killed else f"port {port} was free"]
    log = log_dir() / f"devserver-{port}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "w") as f:
        proc = subprocess.Popen(
            command(argv), cwd=cwd, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True
        )
    lines.append(f"started pid {proc.pid}, log {log}")
    url = f"http://localhost:{port}{path if path.startswith('/') else '/' + path}"
    start = time.monotonic()
    last = None
    while time.monotonic() - start < wait:
        if proc.poll() is not None:
            lines.append(f"FAIL: the server exited with {proc.returncode} before {url} answered")
            lines += tail(log.read_text(errors="replace"), 30)
            return FAIL, "\n".join(lines) + "\n"
        last = _status(url)
        if last == 200:
            lines.append(f"ready {url} 200 in {time.monotonic() - start:.1f}s")
            return OK, "\n".join(lines) + "\n"
        time.sleep(0.25)
    got = f"last status {last}" if last else "no answer"
    lines.append(
        f"FAIL: {url} did not answer 200 in {wait:.0f}s ({got}). The server is still running as pid {proc.pid}."
    )
    lines += tail(log.read_text(errors="replace"), 30)
    return FAIL, "\n".join(lines) + "\n"
