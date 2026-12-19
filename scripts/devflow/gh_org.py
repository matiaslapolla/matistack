"""Run `gh` as a chosen account, with that account's token in the child's environment only."""

import json
import os
import re
import subprocess
from pathlib import Path

from . import DevflowError, git, toplevel

HOST = "github.com"
CONFIG = Path.home() / ".config" / "devflow" / "gh-accounts.json"
_OWNER = re.compile(r"github\.com[:/]+([^/]+)/")


def owner(url: str) -> str | None:
    m = _OWNER.search(url)
    return m.group(1).lower() if m else None


def accounts() -> dict:
    """`{"default": "<user>", "owners": {"<owner>": "<user>"}}`, both keys optional; no file is an empty config."""
    path = Path(os.environ.get("DEVFLOW_GH_ACCOUNTS") or CONFIG)
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise DevflowError(f"cannot read {path}: {e}")
    if not isinstance(data, dict):
        raise DevflowError(f"{path} must hold a JSON object")
    return data


def account_for(cwd: Path | str) -> str | None:
    try:
        url = git(toplevel(cwd), "remote", "get-url", "origin", check=False)
    except DevflowError:
        url = ""
    config = accounts()
    owners = {k.lower(): v for k, v in (config.get("owners") or {}).items()}
    return owners.get(owner(url) or "") or config.get("default")


def token(account: str) -> str | None:
    r = subprocess.run(
        ["gh", "auth", "token", "--hostname", HOST, "--user", account],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
    )
    value = r.stdout.strip()
    return value if r.returncode == 0 and value else None


def split_account(args: list[str]) -> tuple[str | None, list[str]]:
    """Only a leading `--account` belongs to gh-org: later arguments go to gh unchanged."""
    if args[:1] == ["--account"]:
        name, rest = (args[1] if len(args) > 1 else ""), args[2:]
    elif args and args[0].startswith("--account="):
        name, rest = args[0].split("=", 1)[1], args[1:]
    else:
        return None, args
    if not name:
        raise DevflowError("--account needs a gh account name")
    return name, rest


def run(cwd: Path | str, args: list[str]) -> int:
    """No global `gh auth switch`: parallel sessions and a killed run leave the active account as it was.

    The account comes from --account, else a GH_TOKEN the caller set, else the config for
    origin's owner, else gh's active account."""
    account, args = split_account(args)
    env = dict(os.environ)
    if account is None and env.get("GH_TOKEN"):
        return subprocess.run(["gh", *args], cwd=cwd, env=env).returncode
    account = account or account_for(cwd)
    if account is None:
        env.pop("GH_TOKEN", None)
    else:
        value = token(account)
        if value is None:
            raise DevflowError(f"gh has no token for {account}; run `gh auth login` for {account}")
        env["GH_TOKEN"] = value
        env.pop("GITHUB_TOKEN", None)
    return subprocess.run(["gh", *args], cwd=cwd, env=env).returncode
