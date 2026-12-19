import argparse
import os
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


def _devserver_restart(args) -> int:
    from . import devserver

    if not args.command:
        raise DevflowError("devserver restart needs a command after --")
    code, out = devserver.restart(Path.cwd(), args.port, args.command, args.path, args.wait)
    (sys.stdout if code == 0 else sys.stderr).write(out)
    return code


def _e2e_run(args) -> int:
    from . import e2e

    if not args.command:
        raise DevflowError("e2e run needs the suite command after --")
    out = e2e.run(
        Path.cwd(),
        args.command,
        repeat=args.repeat,
        env_name=args.env,
        expect=args.expect_fail,
        cpu=args.cpu,
        mem=args.mem,
    )
    sys.stdout.write(f"{out.markdown}\nreport: {out.md_path}\ndata:   {out.json_path}\n")
    return out.code


def _e2e_step(args) -> int:
    from . import e2e

    e2e.append_step(
        args.flow, args.step, args.status, args.duration_ms, args.evidence, args.metric, args.model, args.error
    )
    return 0


def _e2e_wait(args) -> int:
    from . import e2e

    if not args.command:
        raise DevflowError("e2e wait needs a condition command after --")
    code, out = e2e.wait(args.command, args.timeout)
    sys.stderr.write(out)
    return code


def _e2e_lint(args) -> int:
    from . import e2e, toplevel

    root = toplevel(Path.cwd())
    paths = [e2e.repo_path(root, Path.cwd(), p) for p in args.paths] or e2e.load_flows(root)["tests"]
    found = e2e.lint(root, paths)
    sys.stdout.write("".join(f"{f}\n" for f in found) or "e2e lint: no sleeps, retries, skips or focus\n")
    return 1 if found else 0


def _e2e_break(args) -> int:
    from . import e2e, toplevel

    root = toplevel(Path.cwd())
    if args.action == "start":
        if not args.file:
            raise DevflowError("e2e break start needs FILE")
        sys.stdout.write(e2e.break_start(root, args.file))
    else:
        sys.stdout.write(e2e.break_restore(root) + "\n")
    return 0


def _app_detect(args) -> int:
    import json

    from . import app

    root = Path(args.root).resolve() if args.root else Path.cwd()
    sys.stdout.write(json.dumps(app.detect(root), indent=1) + "\n")
    return 0


def _app_shot(args) -> int:
    from . import app

    sys.stdout.write(f"{app.shot(args.url, args.out, args.size, args.wait_ms)}\n")
    return 0


def _app_tui(args) -> int:
    from . import app

    if args.tui == "start":
        if not args.command:
            raise DevflowError("app tui start needs a command after --")
        out = app.tui_start(Path.cwd(), args.name, args.size, args.command)
    elif args.tui == "send":
        out = app.tui_send(args.name, args.keys, args.literal)
    elif args.tui == "shot":
        out = app.tui_shot(args.name, args.wait)
    else:
        out = app.tui_stop(args.name)
    sys.stdout.write(out)
    return 0


def _app_winshot(args) -> int:
    from . import app

    path, label = app.winshot(args.out, args.cls, args.pid, args.title, args.layer, args.wait)
    sys.stdout.write(f"{path}  ({label})\n")
    return 0


def _queue(args) -> int:
    from . import primary, queue

    cwd = Path.cwd()
    out = sys.stdout.write
    if args.q == "add":
        code, text = queue.add(cwd, args.command, args.why, args.kind, args.branch)
        out(text)
        return code
    if args.q == "list":
        out(queue.listing(cwd, args.all))
    elif args.q == "drop":
        out(queue.drop(args.ids, args.why))
    elif args.q == "gate":
        out(queue.gate(cwd, args.state))
    elif args.q == "clean":
        out("".join(f"{line}\n" for line in queue.clean(primary(cwd), args.deep)))
    elif args.q == "run":
        return queue.run(cwd, args.all, args.dry, args.keep_going, lambda t: (out(t), sys.stdout.flush()))
    elif args.q == "stats":
        out(queue.stats())
    elif args.q == "import":
        out(queue.import_store(cwd, Path(args.path)))
    return 0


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

    ds = sub.add_parser("devserver", help="dev server by port").add_subparsers(dest="ds", required=True)
    s = ds.add_parser(
        "restart",
        help="kill the listeners on <port>, start <cmd>, wait for HTTP 200",
        usage="devflow devserver restart <port> [--path P] [--wait SECS] -- <cmd>",
    )
    s.add_argument("port", type=int)
    s.add_argument("--path", default="/", help="path to poll (default /)")
    s.add_argument("--wait", type=float, default=60, metavar="SECS", help="seconds to wait for 200 (default 60)")
    s.set_defaults(fn=_devserver_restart)

    e2 = sub.add_parser(
        "e2e", help="e2e suite: run it under limits into a report, append a step, lint flakes, break test"
    ).add_subparsers(dest="e2e", required=True)
    s = e2.add_parser(
        "run",
        help="run the suite under CPU and memory limits; check verification/criteria.json; write the report",
        usage="devflow e2e run [--repeat N] [--env NAME] [--expect-fail FLOW/STEP] [--cpu 800%%] [--mem 12G] -- <cmd>",
    )
    s.add_argument("--repeat", type=int, default=1, help="runs; each counts, none is a retry (default 1)")
    s.add_argument("--env", default=os.environ.get("E2E_ENV", "local"), help="environment name (default local)")
    s.add_argument("--expect-fail", metavar="FLOW/STEP", help="break test: pass only if FLOW/STEP fails first")
    s.add_argument("--cpu", default="800%", help="CPUQuota (default 800%%)")
    s.add_argument("--mem", default="12G", help="MemoryMax (default 12G)")
    s.set_defaults(fn=_e2e_run)
    s = e2.add_parser("step", help="append one step event to $E2E_EVENTS, for shell suites")
    s.add_argument("--flow", required=True)
    s.add_argument("--step", required=True)
    s.add_argument("--status", required=True, choices=["pass", "fail"])
    s.add_argument("--duration-ms", type=float)
    s.add_argument("--evidence", action="append", metavar="PATH", help="relative to $E2E_EVIDENCE; repeatable")
    s.add_argument("--metric", action="append", metavar="NAME=NUMBER", help="repeatable")
    s.add_argument("--model")
    s.add_argument("--error")
    s.set_defaults(fn=_e2e_step)
    s = e2.add_parser(
        "wait",
        help="poll a condition command until it exits 0, or fail after the timeout",
        usage="devflow e2e wait [--timeout SECS] -- <condition>",
    )
    s.add_argument("--timeout", type=float, default=10, metavar="SECS", help="default 10")
    s.set_defaults(fn=_e2e_wait)
    s = e2.add_parser("lint", help="find sleeps, retries, skips and focus in the suite and the runner config")
    s.add_argument("paths", nargs="*", help="default: the tests of verification/flows.json")
    s.set_defaults(fn=_e2e_lint)
    s = e2.add_parser("break", help="start a guarded break of one product file, or restore it from HEAD")
    s.add_argument("action", choices=["start", "restore"])
    s.add_argument("file", nargs="?")
    s.set_defaults(fn=_e2e_break)

    ap = sub.add_parser("app", help="find the runnable parts; capture a page, a TUI screen or a window").add_subparsers(
        dest="app", required=True
    )
    s = ap.add_parser("detect", help="JSON of the runnable parts: kind, stack, start, port, env, db, seed, auth")
    s.add_argument("--root", help="repo root (default: the current directory)")
    s.set_defaults(fn=_app_detect)
    s = ap.add_parser("shot", help="screenshot of a URL with headless Chromium; prints the PNG path")
    s.add_argument("url")
    s.add_argument("--out", help="PNG path (default ~/.cache/devflow/shots/)")
    s.add_argument("--size", default="1280x800", help="WxH (default 1280x800)")
    s.add_argument("--wait-ms", type=int, default=5000, help="time for the page scripts to run (default 5000)")
    s.set_defaults(fn=_app_shot)
    tui = ap.add_parser("tui", help="drive a terminal app in a detached tmux session").add_subparsers(
        dest="tui", required=True
    )
    s = tui.add_parser(
        "start", help="start <cmd> in session <name>", usage="devflow app tui start <name> [--size WxH] -- <cmd>"
    )
    s.add_argument("name")
    s.add_argument("--size", default="120x40", help="WxH (default 120x40)")
    s = tui.add_parser("send", help="send tmux key names (Enter, Down, C-c, q) to <name>")
    s.add_argument("name")
    s.add_argument("keys", nargs="+")
    s.add_argument("--literal", action="store_true", help="send the keys as text")
    s = tui.add_parser("shot", help="print the screen of <name>, and the exit code if the app exited")
    s.add_argument("name")
    s.add_argument("--wait", type=float, default=0.5, metavar="SECS", help="wait before the capture (default 0.5)")
    s = tui.add_parser("stop", help="kill session <name>")
    s.add_argument("name")
    for p_ in tui.choices.values():
        p_.set_defaults(fn=_app_tui)
    s = ap.add_parser("winshot", help="screenshot of a Hyprland window or layer with grim; prints the PNG path")
    s.add_argument("--class", dest="cls", help="substring of the window class")
    s.add_argument("--pid", type=int)
    s.add_argument("--title", help="substring of the window title")
    s.add_argument("--layer", help="layer namespace glob, for example omarchy-bar")
    s.add_argument("--out", help="PNG path (default ~/.cache/devflow/shots/)")
    s.add_argument("--wait", type=float, default=15, metavar="SECS", help="wait for the window (default 15)")
    s.set_defaults(fn=_app_winshot)

    qp = sub.add_parser(
        "queue", help="one build and test queue for every repo, run one job at a time under one lock"
    ).add_subparsers(dest="q", required=True)
    s = qp.add_parser("add", help="queue a command of the repo of the cwd: queue add --why TEXT -- CMD ...")
    s.add_argument("--why", required=True)
    s.add_argument("--kind", default="test", choices=["check", "clippy", "prep", "test", "other", "e2e"])
    s.add_argument("--branch", help="default: the branch of the cwd")
    s = qp.add_parser("list", help="the jobs of the repo of the cwd, pending first")
    s.add_argument("--all", action="store_true", help="the jobs of every repo")
    s = qp.add_parser("drop", help="drop pending jobs")
    s.add_argument("ids", nargs="+", type=int)
    s.add_argument("--why", required=True)
    s = qp.add_parser("gate", help="off: commits of this repo run only its formatter; on: devflow discovers the checks")
    s.add_argument("state", choices=["on", "off"])
    s = qp.add_parser("clean", help="remove merged clean worktrees, their target dirs, and caches when disk is low")
    s.add_argument("--deep", action="store_true", help="also the incremental caches of target/")
    s = qp.add_parser("run", help="run the pending jobs of this repo, one at a time, on its primary checkout")
    s.add_argument("--all", action="store_true", help="the pending jobs of every repo")
    s.add_argument("--dry", action="store_true", help="list what would run")
    s.add_argument("--keep-going", action="store_true", help="do not skip after a failed check job")
    qp.add_parser("stats", help="queued, ran, time by kind, waits and cleanups")
    s = qp.add_parser("import", help="move an old per-repo q.py store into the global store")
    s.add_argument("path")
    for p_ in qp.choices.values():
        p_.set_defaults(fn=_queue)

    s = sub.add_parser(
        "hook",
        help="PreToolUse hook on Bash and file edits: limits, the e2e criteria guard, and check --fast before git commit (payload on stdin)",
    )
    s.set_defaults(fn=_hook)
    return p


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    tail = []
    if (
        argv[:1] == ["devserver"]
        or argv[:2] in (["e2e", "run"], ["e2e", "wait"])
        or argv[:3] == ["app", "tui", "start"]
        or argv[:2] == ["queue", "add"]
    ) and "--" in argv:
        i = argv.index("--")
        argv, tail = argv[:i], argv[i + 1 :]
    try:
        if argv[:1] == ["gh-org"]:
            from . import gh_org

            return gh_org.run(Path.cwd(), argv[1:])
        args = parser().parse_args(argv)
        args.command = tail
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
