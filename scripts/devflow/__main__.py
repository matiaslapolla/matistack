import argparse
import sys
from pathlib import Path

if not __package__:  # `python3 scripts/devflow` runs this file without a package context
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from devflow.__main__ import main

    sys.exit(main())

from . import ERROR, DevflowError  # noqa: E402


def _check(args) -> int:
    from . import check

    root, outcomes = check.run(Path.cwd(), args.fast, args.timeout)
    sys.stdout.write(check.render(root, outcomes))
    return check.status(outcomes)


def _wt_new(args) -> int:
    from . import wt

    code, out = wt.new(Path.cwd(), args.slug, args.base, not args.no_install)
    (sys.stdout if code == 0 else sys.stderr).write(out)
    return code


def _wt_finish(args) -> int:
    from . import wt

    code, out = wt.finish(Path.cwd(), args.branch, args.message)
    (sys.stdout if code == 0 else sys.stderr).write(out)
    return code


def _hook(args) -> int:
    from . import hook

    code, text = hook.main(sys.stdin.read())
    if code == hook.ASK:
        sys.stdout.write(hook.ask_output(text))
        return hook.ALLOW
    sys.stderr.write(text)
    return code


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="devflow", description="Fixed dev procedures. Exit 0 ok, 1 failed or refused, 2 devflow error."
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("check", help="run the repo's checks (typecheck, lint, tests, build)")
    s.add_argument(
        "--fast", action="store_true", help="skip build steps; run only changed-file tests when the runner can"
    )
    s.add_argument("--timeout", type=int, default=300, metavar="SECS", help="per-check timeout (default 300)")
    s.set_defaults(fn=_check)

    wt = sub.add_parser("wt", help="worktrees in .worktrees/<slug>/").add_subparsers(dest="wt", required=True)
    s = wt.add_parser("new", help="add .worktrees/<slug> on branch <slug>, copy .env*, install")
    s.add_argument("slug")
    s.add_argument("base", nargs="?", help="start point (default: the branch of the primary checkout)")
    s.add_argument("--no-install", action="store_true")
    s.set_defaults(fn=_wt_new)
    s = wt.add_parser("finish", help="merge --no-ff into the primary checkout's branch, remove, delete, prune")
    s.add_argument("branch")
    s.add_argument("-m", "--message", help="merge commit message (default: git's)")
    s.set_defaults(fn=_wt_finish)

    sub.add_parser(
        "gh-org",
        help="[--account USER] run gh with one account's token, picked by --account, "
        "GH_TOKEN or ~/.config/devflow/gh-accounts.json",
        add_help=False,
    )

    s = sub.add_parser(
        "hook",
        help="PreToolUse hook on Bash and file edits: limits, the e2e criteria guard, and check --fast before git commit (payload on stdin)",
    )
    s.set_defaults(fn=_hook)
    return p


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        if argv[:1] == ["gh-org"]:
            from . import gh_org

            return gh_org.run(Path.cwd(), argv[1:])
        args = parser().parse_args(argv)
        return args.fn(args)
    except DevflowError as e:
        sys.stderr.write(f"devflow: {e}\n")
        return ERROR
    except KeyboardInterrupt:
        return 130
    except Exception as e:  # exit 1 means failed, so a crash must not surface as Python's default exit
        sys.stderr.write(f"devflow: unexpected {type(e).__name__}: {e}\n")
        return ERROR


if __name__ == "__main__":
    sys.exit(main())
