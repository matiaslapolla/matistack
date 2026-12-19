"""PreToolUse hook on Bash and file edits: block or ask on each limit, ask before a write to the e2e criteria, and run `check --fast` in each repo that a `git commit` commits in."""

import json
import os
import re
import shlex
from pathlib import Path

from . import E2E_CRITERIA

ALLOW, HOOK_ERROR, BLOCK = 0, 1, 2
ASK = "ask"  # a limit action, never an exit code: the CLI prints the ask decision and exits 0
_WORDS = (
    "commit",
    "deploy",
    "vercel",
    "wrangler",
    "switch",
    "checkout",
    "push",
    "create",
    "reset",
    "clean",
    "restore",
    "branch",
)
_FILE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
_CRITERIA_ASK = (
    "verification/criteria.json holds the owner's e2e thresholds, and only the owner sets them. "
    "Approve only if the owner gave these values."
)
_KEYWORDS = {"if", "then", "else", "elif", "do", "while", "until", "!"}
_PREFIXES = {"sudo", "timeout", "xargs", "exec", "time", "nice", "nohup", "env", "command", "builtin"}
_SHELLS = {"bash", "sh", "zsh"}
_RUNNERS = {"npx", "pnpx", "bunx"}
_PACKAGE_MANAGERS = {"pnpm", "npm", "yarn", "bun"}
_RUN_VERBS = {"dlx", "exec", "x"}
_DEPLOY_TOOLS = {"vercel", "wrangler"}
_VERCEL_VALUE_OPTS = {
    "--cwd",
    "--token",
    "-t",
    "--scope",
    "-S",
    "--team",
    "-T",
    "--local-config",
    "-A",
    "--global-config",
    "-Q",
}
_VERCEL_LOCAL = {
    "build",
    "dev",
    "env",
    "pull",
    "link",
    "login",
    "logout",
    "logs",
    "ls",
    "list",
    "inspect",
    "whoami",
    "domains",
    "dns",
    "certs",
    "project",
    "projects",
    "teams",
    "switch",
    "help",
    "init",
    "bisect",
    "git",
    "integration",
    "telemetry",
    "blob",
    "cache",
    "target",
}
_WRANGLER_VALUE_OPTS = {"--config", "-c", "--env", "-e", "--cwd"}
_WRANGLER_REMOTE = {"deploy", "publish", "rollback"}
_INFO_OPTS = {"--help", "-h", "--version", "-v", "-V"}
_BRANCH_OPTS = {"-b", "-B", "--orphan", "--detach"}
_DEPLOY = (
    "{0} is a CLI deploy or a production change. Deploys run from the Git integrations of Vercel and Cloudflare Pages, "
    "and only the owner runs this from the CLI. Do not retry it: give the owner the command."
)
_BRANCH = (
    "`git {0}` changes the branch of {1}. The `~/.claude` links read that checkout, so the config would stop working. "
    "Use `devflow wt new <slug>` and work in `.worktrees/<slug>`."
)
_PUSH = "`git push` publishes commits. The owner confirms each push."
_DISCARD = "`git {0}` deletes work that git cannot restore. The owner confirms each one."
_PULL_REQUEST = "`gh pr create` opens a pull request. The owner confirms each one."
_SCRIPT = "`{0}` runs a package script named deploy. The owner confirms it."
_SUBSTITUTION = re.compile(r"\$\(([^()]*)\)|(?<!\\)`([^`]*?)(?<!\\)`")
_SINGLE_QUOTED = re.compile(r"'[^']*'")
_FALLBACK_DEPLOY = re.compile(
    r"\b(?:vercel\b[^;&|\n]*?\s(?:deploy|redeploy|promote|rollback|--prod)\b|wrangler\b[^;&|\n]*?\s(?:deploy|publish|rollback)\b)"
)
_FALLBACK_PUSH = re.compile(r"\bgit\b[^;&|\n]*?\spush\b")
_FALLBACK_DISCARD = re.compile(
    r"\bgit\b[^;&|\n]*?\s(reset\s[^;&|\n]*--hard|clean\s[^;&|\n]*-[a-zA-Z]*f|branch\s[^;&|\n]*-D|(?:checkout|restore)\s[^;&|\n]*?\s\.(?:\s|$))"
)
_FALLBACK_BRANCH = re.compile(r"\bgit\b[^;&|\n]*?\s(switch|checkout)\b")
_FALLBACK_PULL_REQUEST = re.compile(r"\bgh(?:-org)?\b[^;&|\n]*?\spr\b[^;&|\n]*?\screate\b")
_PUNCT = ";&|()<>\n"
_SEPARATOR = set(";&|()\n")
_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_WRAPPERS = {"env", "command", "builtin", "time", "nice", "nohup", "{", "}"}
_GIT_VALUE_OPTS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"}
_HEREDOC = re.compile(r"(?<!<)<<(?!<)-?[ \t]*(?:\\([^\s;&|()<>]+)|'([^'\n]+)'|\"([^\"\n]+)\"|([^\s;&|()<>'\"]+))")
_FALLBACK = re.compile(
    r"(?:^|[;&|(\n])\s*(?:[A-Za-z_]\w*=\S*\s+)*git\s+((?:-C\s+\S+\s+|-c\s+\S+\s+|--?[\w-]+(?:=\S+)?\s+)*)commit\b"
)


def strip_heredocs(command: str) -> str:
    """Drop heredoc bodies: they are data, and their quotes would break the tokenizer.

    A `<<` without its terminator line is not a heredoc (a shift in `$((1 << 3))` or in quoted code), so its lines stay.
    """
    lines, out, i = command.split("\n"), [], 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        i += 1
        for m in _HEREDOC.finditer(line):
            delim = next(g for g in m.groups() if g)
            end = next((j for j in range(i, len(lines)) if lines[j].strip() == delim), None)
            if end is not None:
                i = end + 1
    return "\n".join(out)


def strip_comments(command: str) -> str:
    """Drop each unquoted `#` comment up to its newline, and keep the newline as a separator."""
    out, quote, i, n = [], None, 0, len(command)
    while i < n:
        c = command[i]
        if c == "\\" and quote != "'" and i + 1 < n:
            out.append(command[i : i + 2])
            i += 2
            continue
        if quote:
            quote = None if c == quote else quote
        elif c in "'\"":
            quote = c
        elif c == "#" and (i == 0 or command[i - 1] in " \t\n;&|()"):
            j = command.find("\n", i)
            i = n if j < 0 else j
            continue
        out.append(c)
        i += 1
    return "".join(out)


def clean(command: str) -> str:
    return strip_comments(strip_heredocs(command.replace("\\\n", "")))


def segments(command: str) -> list[list[str] | str]:
    """Simple commands as token lists, with each `(` and `)` kept as a marker string between them."""
    lex = shlex.shlex(clean(command), posix=True, punctuation_chars=_PUNCT)
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    lex.commenters = ""
    out, cur = [], []
    for tok in lex:
        if tok and all(c in _PUNCT for c in tok) and any(c in _SEPARATOR for c in tok):
            if cur:
                out.append(cur)
            cur = []
            out += [c for c in tok if c in "()"]
        else:
            cur.append(tok)
    if cur:
        out.append(cur)
    return out


def _resolve(here: Path, target: str) -> Path:
    return (here / os.path.expanduser(os.path.expandvars(target))).resolve()


def _git_call(seg: list[str], here: Path) -> tuple[Path, list[str]] | None:
    """The directory a `git` command runs in and its tokens from the subcommand on."""
    if os.path.basename(seg[0]) != "git":
        return None
    d, i = here, 1
    while i < len(seg):
        t = seg[i]
        if t in _GIT_VALUE_OPTS:
            if t == "-C" and i + 1 < len(seg):
                d = _resolve(d, seg[i + 1])
            i += 2
        elif t.startswith("-"):
            i += 1
        else:
            break
    return d, seg[i:]


def simple_commands(command: str, cwd: Path) -> list[tuple[list[str], Path]]:
    """Each simple command with the directory it runs in. Raises ValueError when the text does not tokenize."""
    out, here, subshells = [], cwd, []
    for seg in segments(command):
        if seg == "(":
            subshells.append(here)
            continue
        if seg == ")":
            here = subshells.pop() if subshells else here
            continue
        seg = _bare(seg)
        if not seg:
            continue
        if seg[0] == "cd":
            if len(seg) == 1:
                here = Path.home()
            elif seg[1] != "-":
                here = _resolve(here, seg[1])
            continue
        out.append((seg, here))
    return out


def _bare(seg: list[str]) -> list[str]:
    """The command without assignments, shell keywords and prefix commands: `timeout 60 git push` is `git push`."""
    while seg:
        if _ASSIGN.match(seg[0]) or seg[0] in _WRAPPERS or seg[0] in _KEYWORDS:
            seg = seg[1:]
        elif os.path.basename(seg[0]) in _PREFIXES:
            seg = seg[1:]
            while seg and (seg[0].startswith("-") or seg[0][:1].isdigit() or _ASSIGN.match(seg[0])):
                seg = seg[1:]
        else:
            break
    return seg


def commit_dirs(command: str, cwd: Path) -> list[Path]:
    """Directories in which the command runs `git commit`, in order, without repeats."""
    try:
        commands = simple_commands(command, cwd)
    except ValueError:
        return _fallback(command, cwd)
    found = []
    for seg, here in commands:
        call = _git_call(seg, here)
        if call and call[1][:1] == ["commit"] and call[0] not in found:
            found.append(call[0])
    return found


def _tool(seg: list[str]) -> list[str]:
    """The command without a package runner in front: `npx vercel deploy` and `pnpm vercel deploy` are `vercel deploy`."""
    name = os.path.basename(seg[0])
    if name in _RUNNERS:
        rest = seg[1:]
    elif name in _PACKAGE_MANAGERS and seg[1:2] and seg[1] in _RUN_VERBS:
        rest = seg[2:]
    elif name in _PACKAGE_MANAGERS and seg[1:2] and seg[1].split("@")[0] in _DEPLOY_TOOLS:
        return seg[1:]
    else:
        return seg
    while rest and rest[0].startswith("-"):
        rest = rest[1:]
    return rest


def _words(args: list[str], value_opts: set) -> list[str]:
    """The arguments that are not options and not the value of an option."""
    out, skip = [], False
    for a in args:
        if skip:
            skip = False
        elif a in value_opts:
            skip = True
        elif not a.startswith("-"):
            out.append(a)
    return out


def _deploy(seg: list[str]) -> str | None:
    """The label of the CLI deploy that the command runs, or None. Vercel is closed by default: bare `vercel` deploys."""
    tool = _tool(seg)
    if not tool:
        return None
    name, args = os.path.basename(tool[0]).split("@")[0], tool[1:]
    if name not in _DEPLOY_TOOLS or _INFO_OPTS & set(args):
        return None
    if name == "vercel":
        words = _words(args, _VERCEL_VALUE_OPTS)
        return None if words and words[0] in _VERCEL_LOCAL else f"`vercel {' '.join(words[:1] or ['deploy'])}`"
    words = _words(args, _WRANGLER_VALUE_OPTS)
    remote = next((w for w in words if w in _WRANGLER_REMOTE), None)
    return f"`wrangler {' '.join(words[: words.index(remote) + 1])}`" if remote and "--dry-run" not in args else None


def _deploy_script(seg: list[str]) -> str | None:
    if os.path.basename(seg[0]) in _PACKAGE_MANAGERS:
        words = [a for a in seg[1:] if not a.startswith("-")]
        if words[:1] == ["deploy"] or words[:2] == ["run", "deploy"]:
            return " ".join([os.path.basename(seg[0])] + words[: 2 if words[0] == "run" else 1])
    return None


def _switches_branch(d: Path, rest: list[str]) -> bool:
    """`git checkout` with one name that is not a path changes the branch; with `--` or two names it restores files."""
    if rest[:1] == ["switch"]:
        return True
    args = rest[1:]
    if _BRANCH_OPTS & set(args):
        return True
    targets = [a for a in args if a == "-" or not a.startswith("-")]
    if "--" in args or len(targets) != 1:
        return False
    from . import git_ok

    target = targets[0]
    return (
        target == "-" or git_ok(d, "rev-parse", "-q", "--verify", f"{target}^{{commit}}") or not (d / target).exists()
    )


def _discards(rest: list[str]) -> str | None:
    """The label of a git command that deletes work without a commit or a branch that is not merged, or None."""
    verb, args = rest[0], rest[1:]
    short = "".join(a[1:] for a in args if a.startswith("-") and not a.startswith("--"))
    if verb == "reset" and "--hard" in args:
        return "reset --hard"
    if verb == "clean" and ("f" in short or "--force" in args) and "n" not in short and "--dry-run" not in args:
        return "clean -f"
    if verb == "branch" and ("D" in short or ("--force" in args and ("--delete" in args or "d" in short))):
        return "branch -D"
    if verb in ("checkout", "restore") and "." in args and "--staged" not in args:
        return f"{verb} ."
    return None


def _in_checkout(d: Path, checkout: Path) -> bool:
    from . import DevflowError, toplevel

    try:
        return toplevel(d).resolve() == checkout.resolve()
    except (DevflowError, OSError):
        return False


def _pull_request(seg: list[str]) -> bool:
    names = [os.path.basename(t) for t in seg]
    for marker in ("gh", "gh-org"):
        if marker in names:
            words = seg[names.index(marker) + 1 :]
            if "pr" in words and "create" in words[words.index("pr") :]:
                return True
    return False


def _nested(seg: list[str]) -> list[str]:
    """Shell text that the command runs inside itself: `bash -c '<text>'` and `eval <text>`."""
    out = []
    name = os.path.basename(seg[0])
    if name in _SHELLS and "-c" in seg[:-1]:
        out.append(seg[seg.index("-c") + 1])
    elif name == "eval":
        out.append(" ".join(seg[1:]))
    return out


def limits(command: str, cwd: Path, protected: Path | None, depth: int = 0) -> list[tuple[int | str, str]]:
    """A (BLOCK or ASK, reason) pair for each limit in the command. `protected` is the checkout that must keep its branch."""
    try:
        commands = simple_commands(command, cwd)
    except ValueError:
        return _fallback_limits(clean(command), cwd, protected)
    found = []
    for seg, here in commands:
        deploy = _deploy(seg)
        if deploy:
            found.append((BLOCK, _DEPLOY.format(deploy)))
        script = _deploy_script(seg)
        if script:
            found.append((ASK, _SCRIPT.format(script)))
        call = _git_call(seg, here)
        if call and call[1]:
            d, rest = call
            if (
                protected
                and rest[0] in ("switch", "checkout")
                and _in_checkout(d, protected)
                and _switches_branch(d, rest)
            ):
                found.append((BLOCK, _BRANCH.format(rest[0], protected)))
            if rest[0] == "push":
                found.append((ASK, _PUSH))
            discard = _discards(rest)
            if discard:
                found.append((ASK, _DISCARD.format(discard)))
        if _pull_request(seg):
            found.append((ASK, _PULL_REQUEST))
        if depth < 3:
            for text in _nested(seg):
                found += limits(text, here, protected, depth + 1)
    if depth < 3:  # a substitution inside quotes or in an assignment is one token, so the text itself is searched
        for a, b in _SUBSTITUTION.findall(_SINGLE_QUOTED.sub("''", clean(command))):
            found += limits(a or b, cwd, protected, depth + 1)
    return list(dict.fromkeys(found))


def _fallback_limits(text: str, cwd: Path, protected: Path | None) -> list[tuple[int | str, str]]:
    """Text that does not tokenize: a word match decides, so a limit holds also when the parse fails."""
    found = []
    if _FALLBACK_DEPLOY.search(text):
        found.append((BLOCK, _DEPLOY.format("This command")))
    branch = _FALLBACK_BRANCH.search(text)
    if branch and protected and _in_checkout(cwd, protected):
        found.append((BLOCK, _BRANCH.format(branch.group(1), protected)))
    if _FALLBACK_PUSH.search(text):
        found.append((ASK, _PUSH))
    discard = _FALLBACK_DISCARD.search(text)
    if discard:
        found.append((ASK, _DISCARD.format(discard.group(1))))
    if _FALLBACK_PULL_REQUEST.search(text):
        found.append((ASK, _PULL_REQUEST))
    return found


def _config_checkout() -> Path | None:
    from . import DevflowError, primary

    try:
        return primary(Path(__file__).resolve().parent)
    except (DevflowError, OSError):
        return None


def _fallback(command: str, cwd: Path) -> list[Path]:
    found = []
    for m in _FALLBACK.finditer(clean(command)):
        d = cwd
        for c in re.findall(r"-C\s+(\S+)", m.group(1)):
            d = _resolve(d, c.strip("'\""))
        if d not in found:
            found.append(d)
    return found


def run(payload: dict) -> tuple[int | str, str]:
    tool, tool_input = payload.get("tool_name"), payload.get("tool_input") or {}
    if tool in _FILE_TOOLS:
        path = os.path.normpath(str(tool_input.get("file_path") or tool_input.get("notebook_path") or ""))
        return (ASK, _CRITERIA_ASK) if Path(path).as_posix().endswith(E2E_CRITERIA) else (ALLOW, "")
    if tool != "Bash":
        return ALLOW, ""
    command = tool_input.get("command") or ""
    # the name alone, so a `cd verification && ... criteria.json` asks too
    criteria = [(ASK, _CRITERIA_ASK)] if Path(E2E_CRITERIA).name in command else []
    if not criteria and not any(w in command for w in _WORDS):
        return ALLOW, ""
    cwd = Path(payload.get("cwd") or os.getcwd())
    found = criteria + limits(command, cwd, _config_checkout())
    blocks = [reason for action, reason in found if action == BLOCK]
    if blocks:
        return BLOCK, "\n".join(blocks) + "\n"
    asks = " ".join(dict.fromkeys(reason for action, reason in found if action == ASK))
    try:
        failures = _failed_checks(command, cwd)
    except Exception as e:
        if not asks:
            raise
        return ASK, f"{asks} The commit check did not run: {type(e).__name__}: {e}"  # a hook bug must not drop the ask
    if failures:
        return BLOCK, "".join(failures)
    return (ASK, asks) if asks else (ALLOW, "")


def _failed_checks(command: str, cwd: Path) -> list[str]:
    from . import OK, DevflowError, check, toplevel

    roots = []
    for d in commit_dirs(command, cwd):
        try:
            root = toplevel(d)
        except (DevflowError, OSError):
            continue
        if root not in roots:
            roots.append(root)
    failures = []
    for root in roots:
        _, outcomes = check.run(root, fast=True)
        if check.status(outcomes) != OK:
            failures.append(
                f"devflow check --fast failed in {root}, so the commit was blocked. "
                "Fix these failures, then commit again.\n" + check.render(root, outcomes, failures_only=True)
            )
    return failures


def ask_output(reason: str) -> str:
    return json.dumps(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "ask",
                "permissionDecisionReason": reason,
            }
        }
    )


def main(stdin: str) -> tuple[int | str, str]:
    try:
        payload = json.loads(stdin)
        if not isinstance(payload, dict):
            return ALLOW, ""
        return run(payload)
    except Exception as e:  # exit 2 would block the commit, so a hook bug must exit 1, which never blocks
        return HOOK_ERROR, f"devflow hook: {type(e).__name__}: {e}\n"
