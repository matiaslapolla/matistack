"""Hooks that fit a prompt to the model of the session. See docs/specs/prompt-tune.md."""

import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

PREFIX = "++"
ACTIVE = "PROMPTTUNE_ACTIVE"
REWRITE_TIMEOUT = 90
CACHE_DAYS = 30
PROFILES = Path(__file__).with_name("profiles.json")
CLIPBOARDS = (["wl-copy"], ["xclip", "-selection", "clipboard"], ["pbcopy"])

REWRITER = """You rewrite a prompt that a developer typed for a coding agent (Claude Code). The agent runs the model {model}.

Return only the rewritten prompt: no preface, no explanation, no quotes around it.

Rules:
- Keep the language of the original prompt.
- Keep the intent and each fact of the original. Do not invent requirements, file names, causes or numbers.
- Do not add tasks that the original does not ask for: no tests, docs, refactors or extra features.
- The lines below can make you add an instruction about how to work (the scope, a check before the report, when to stop). Such an instruction is not a new task.
- Where the original lacks something that the model needs (the reason, the definition of done, the scope), add a placeholder in square brackets that says what is missing, for example [definition of done]. The developer fills it.
- A prompt that is already good stays almost the same. Do not make it longer than the task needs.

A good task prompt for this model:
{write}

Remove from the prompt:
{remove}"""

REMINDER = (
    "prompttune: {model} is a new model on this machine. Run /doctor, then /doctor prompt-audit. "
    "It flags the instructions in CLAUDE.md, rules, skills and subagents that were written for older models."
)


def cache_dir() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "prompttune"


def state_dir() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "prompttune"


def settings_path() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "settings.json"


def _model_file(payload: dict, cache: Path) -> Path:
    return cache / f"{payload.get('session_id', 'unknown')}.model"


def _prune(cache: Path) -> None:
    horizon = time.time() - CACHE_DAYS * 86400
    for old in cache.glob("*.model"):
        try:
            if old.stat().st_mtime < horizon:
                old.unlink()
        except OSError:  # another session removed it first
            continue


def remember(payload: dict, cache: Path, state: Path) -> str:
    """Store the model that a SessionStart or PostModelSwitch payload brings. Returns the hook output."""
    switched = payload.get("to_model")
    model = switched or payload.get("model")
    if isinstance(model, dict):
        model = model.get("id")
    if not model:
        return ""
    cache.mkdir(parents=True, exist_ok=True)
    _model_file(payload, cache).write_text(model)
    _prune(cache)
    # Claude Code 2.1.337 shows no output of a PostModelSwitch hook. `/model` saves the model as the default,
    # so the next SessionStart brings it and reminds.
    if switched:
        return ""
    seen = state / "seen-models"
    known = seen.read_text().split("\n") if seen.exists() else []
    if model in known:
        return ""
    state.mkdir(parents=True, exist_ok=True)
    seen.write_text("\n".join([*filter(None, known), model]) + "\n")
    return json.dumps({"systemMessage": REMINDER.format(model=model)})


def _transcript_model(path: str | None) -> str | None:
    if not path:
        return None
    try:
        lines = Path(path).read_text(errors="replace").splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict):
            continue
        message = row.get("message")
        if row.get("type") == "assistant" and isinstance(message, dict) and message.get("model"):
            return message["model"]
    return None


def session_model(payload: dict, cache: Path, settings: Path) -> str:
    cached = _model_file(payload, cache)
    if cached.exists():
        return cached.read_text().strip()
    found = _transcript_model(payload.get("transcript_path"))
    if found:
        return found
    try:
        return json.loads(settings.read_text()).get("model") or ""
    except (OSError, ValueError):
        return ""


def guidance(model: str) -> tuple[list[str], list[str]]:
    """The write and remove lines for a model: the lines for all models, then the lines of its profile."""
    profiles = json.loads(PROFILES.read_text())
    shared = profiles.pop("all")
    low = model.lower()
    own = next((p for key, p in profiles.items() if low.startswith(key)), None)
    if own is None:
        own = next((p for p in profiles.values() if p["family"] in low), {})
    return shared["write"] + own.get("write", []), shared["remove"] + own.get("remove", [])


def _rewrite(prompt: str, model: str) -> str:
    """The prompt as the rewriter returns it. Raises RuntimeError when the rewriter fails."""
    write, remove = guidance(model)
    system = REWRITER.format(
        model=model or "of the Claude family",
        write="\n".join(f"- {line}" for line in write),
        remove="\n".join(f"- {line}" for line in remove),
    )
    command = ["claude", "-p", "--model", os.environ.get("PROMPTTUNE_MODEL", "sonnet")]
    command += ["--tools", "", "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence"]
    command += ["--setting-sources", "local", "--system-prompt", system]
    # The prompt goes through stdin: as an argument, a prompt that starts with "-" is read as an option.
    # An empty directory has no local settings and no CLAUDE.md, so the child loads no hooks and no project rules.
    with tempfile.TemporaryDirectory() as empty:
        try:
            child = subprocess.run(
                command,
                cwd=empty,
                input=prompt,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=REWRITE_TIMEOUT,
                env={**os.environ, ACTIVE: "1"},
            )
        except (OSError, ValueError, subprocess.TimeoutExpired) as e:
            raise RuntimeError(f"{type(e).__name__}: {e}") from e
    if child.returncode != 0 or not child.stdout.strip():
        raise RuntimeError((child.stderr or child.stdout).strip()[-400:] or f"exit {child.returncode}")
    return child.stdout.strip()


def _to_clipboard(text: str) -> str | None:
    """The name of the clipboard command that took the text, or None."""
    for command in CLIPBOARDS:
        if not shutil.which(command[0]):
            continue
        try:
            done = subprocess.run(
                command, input=text, encoding="utf-8", errors="replace", timeout=5, stdout=subprocess.DEVNULL
            )
        except (OSError, ValueError, subprocess.TimeoutExpired):
            continue
        if done.returncode == 0:
            return command[0]
    return None


def tune(payload: dict, cache: Path, settings: Path) -> str:
    """The hook output for a UserPromptSubmit payload: empty for a prompt without the prefix, else a block."""
    prompt = payload.get("prompt") or ""
    if os.environ.get(ACTIVE) or not prompt.startswith(PREFIX):
        return ""
    task = prompt[len(PREFIX) :].strip()
    if not task:
        return ""
    model = session_model(payload, cache, settings)
    try:
        better = _rewrite(task, model)
    except RuntimeError as e:
        reason = f"prompttune could not rewrite the prompt: {e}\nSend it again without `{PREFIX}`."
        return json.dumps({"decision": "block", "reason": reason})
    where = _to_clipboard(better)
    hint = f"Copied with {where}: paste it, edit it and send it." if where else "No clipboard command found: copy it."
    return json.dumps({"decision": "block", "reason": f"Prompt for {model or 'this model'}:\n\n{better}\n\n{hint}"})
