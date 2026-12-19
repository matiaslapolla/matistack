"""Find the runnable parts of a repo, and capture evidence that one runs: a page, a TUI screen, a desktop window."""

import fnmatch
import glob
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from . import DevflowError, git
from .devserver import log_dir
from .discover import _json, _read, _toml

NOTE_TTL_DAYS = 14
SKIP_DIRS = {"node_modules", ".git", "target", "dist", "build", ".next", ".venv", "venv", "__pycache__", ".worktrees"}


@dataclass
class Part:
    kind: str
    stack: str
    dir: str
    start: str | None = None
    build: str | None = None
    port: int | None = None
    ready_path: str | None = None
    env_example: str | None = None
    env_keys: list[str] = field(default_factory=list)
    db: list[str] = field(default_factory=list)
    scripts: list[str] = field(default_factory=list)
    auth: str | None = None
    bin: str | None = None
    hint: str | None = None


def _rel(root: Path, d: Path) -> str:
    return os.path.relpath(d, root)


def _globs(root: Path, patterns: list[str]) -> list[Path]:
    out = []
    for pat in patterns:
        if not isinstance(pat, str) or pat.startswith("!"):
            continue
        out += [Path(p) for p in sorted(glob.glob(str(root / pat))) if Path(p).is_dir()]
    return out


def _pnpm_globs(root: Path) -> list[str]:
    text = _read(root / "pnpm-workspace.yaml")
    m = re.search(r"^packages:\s*\n((?:\s+-.*\n?)+)", text, re.M)
    return re.findall(r"-\s*['\"]?([^'\"\n#]+?)['\"]?\s*$", m.group(1), re.M) if m else []


def candidate_dirs(root: Path) -> list[Path]:
    """The root, the workspace members of pnpm, npm and Cargo, and the usual app folders."""
    pkg = _json(root / "package.json")
    ws = pkg.get("workspaces")
    npm = ws if isinstance(ws, list) else (ws or {}).get("packages", []) if isinstance(ws, dict) else []
    cargo = _toml(root / "Cargo.toml").get("workspace", {})
    members = cargo.get("members", []) if isinstance(cargo, dict) else []
    dirs = [root] + _globs(root, _pnpm_globs(root) + list(npm) + list(members))
    dirs += _globs(root, ["apps/*", "services/*", "crates/*", "src-tauri"])
    seen, out = set(), []
    for d in dirs:
        r = d.resolve()
        if (
            r not in seen
            and r.is_relative_to(root.resolve())
            and not set(r.relative_to(root.resolve()).parts) & SKIP_DIRS
        ):
            seen.add(r)
            out.append(d)
    return out


def package_runner(root: Path, d: Path) -> str:
    for p in [d, *d.parents]:
        if (p / "pnpm-lock.yaml").is_file():
            return "pnpm"
        if (p / "yarn.lock").is_file():
            return "yarn"
        if (p / "bun.lock").is_file() or (p / "bun.lockb").is_file():
            return "bun"
        if p == root:
            break
    return "npm"


def _port(script: str, default: int | None) -> int | None:
    m = re.search(r"(?:-p|--port)[ =](\d{2,5})|PORT=(\d{2,5})", script or "")
    return int(m.group(1) or m.group(2)) if m else default


_PLACEHOLDER = re.compile(r"^(|[\"']{2}|<.*>|your[-_].*|changeme|change-me|xxx+|todo|\.\.\.)$", re.I)


def env_facts(root: Path, d: Path) -> tuple[str | None, list[str]]:
    """The env example of the part (else of the root), and its keys without a usable value."""
    names = (".env.example", ".env.local.example", ".env.sample", ".env.template", "example.env")
    for base in dict.fromkeys([d, root]):
        for n in names:
            p = base / n
            if p.is_file():
                keys = []
                for line in _read(p).splitlines():
                    m = re.match(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*(?:#.*)?$", line)
                    if m and _PLACEHOLDER.match(m.group(2)):
                        keys.append(m.group(1))
                return _rel(root, p), keys
    return None, []


def compose_services(path: Path) -> list[str]:
    m = re.search(r"^services:\s*\n((?:[ \t].*\n?|\s*\n)+)", _read(path), re.M)
    if not m:
        return []
    indent = re.search(r"^([ \t]+)\S", m.group(1), re.M)
    if not indent:
        return []
    return re.findall(rf"^{indent.group(1)}([A-Za-z0-9][\w.-]*)\s*:", m.group(1), re.M)


def db_facts(root: Path, d: Path) -> list[str]:
    out = []
    for base in dict.fromkeys([d, root]):
        for f in sorted({*base.glob("docker-compose*.y*ml"), *base.glob("compose*.y*ml")}):
            out += [f"{_rel(root, f)}: {s}" for s in compose_services(f)]
        for cfg in base.glob("drizzle.config.*"):
            out.append(f"drizzle: {_rel(root, cfg)}")
        if (base / "prisma" / "schema.prisma").is_file():
            out.append(f"prisma: {_rel(root, base / 'prisma' / 'schema.prisma')}")
        if (base / "supabase" / "config.toml").is_file():
            out.append(f"supabase: {_rel(root, base / 'supabase')}")
    return list(dict.fromkeys(out))


_AUTH = [("next-auth", "authjs"), ("@auth/core", "authjs"), ("better-auth", "better-auth"), ("@clerk/nextjs", "clerk")]
_SERVERS = ["hono", "express", "fastify", "elysia", "koa", "@nestjs/core"]


def node_part(root: Path, d: Path) -> Part | None:
    pkg = _json(d / "package.json")
    if not pkg:
        return None
    deps = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
    scripts = pkg.get("scripts") if isinstance(pkg.get("scripts"), dict) else {}
    pm = package_runner(root, d)
    run = f"{pm} run" if pm != "yarn" else "yarn"
    dev = next((s for s in ("dev", "start", "serve") if s in scripts), None)
    start = f"{run} {dev}" if dev else None
    build = f"{run} build" if "build" in scripts else None
    bins = pkg.get("bin")
    bin_path = bins if isinstance(bins, str) else next(iter(bins.values()), None) if isinstance(bins, dict) else None
    bin_start = f"node {bin_path}" if bin_path else None

    def web(stack: str, port: int | None) -> Part:
        return Part("web", stack, _rel(root, d), start, build, _port(scripts.get(dev or "", ""), port), "/")

    if (d / "src-tauri").is_dir() or "@tauri-apps/api" in deps or "@tauri-apps/cli" in deps:
        p = Part("desktop", "tauri", _rel(root, d), f"{run} tauri dev" if "tauri" in scripts else "cargo tauri dev")
    elif "electron" in deps:
        p = Part("desktop", "electron", _rel(root, d), start)
    elif "next" in deps:
        p = web("next", 3000)
    elif "astro" in deps:
        p = web("astro", 4321)
    elif "@sveltejs/kit" in deps or "vite" in deps:
        p = web("sveltekit" if "@sveltejs/kit" in deps else "vite", 5173)
    elif "ink" in deps:
        p = Part("tui", "ink", _rel(root, d), bin_start or start, build, bin=bin_path)
    elif any(s in deps for s in _SERVERS) and start:
        server = next(s for s in _SERVERS if s in deps)
        p = web("nest" if server == "@nestjs/core" else server, None)
        p.hint = "port not in the scripts: read the server entry file"
    elif bin_path:
        p = Part("cli", "node", _rel(root, d), bin_start, build, bin=bin_path)
    else:
        return None
    if p.kind == "web" and not start:
        return None  # a library of a monorepo, such as packages/ui
    p.scripts = [f"{run} {s}" for s in scripts if re.search(r"seed|migrat", s) or s == "db:up"]
    p.auth = next((a for dep, a in _AUTH if dep in deps), None)
    return p


def _py_deps(d: Path) -> str:
    text = " ".join(_read(d / n) for n in ("pyproject.toml", "requirements.txt", "setup.cfg", "Pipfile"))
    return text.lower()


def _has(deps: str, name: str) -> bool:
    return re.search(rf"(^|[\"'\s,\[]){re.escape(name)}([\[<>=~!;\"'\s,\]]|$)", deps, re.M) is not None


def _py_files(d: Path, depth: int = 3):
    for dirpath, dirnames, filenames in os.walk(d):
        dirnames[:] = [x for x in dirnames if x not in SKIP_DIRS and not x.startswith(".")]
        if len(Path(dirpath).relative_to(d).parts) >= depth:
            dirnames[:] = []
        for f in filenames:
            if f.endswith(".py"):
                yield Path(dirpath) / f


def asgi_app(d: Path, ctor: str) -> str | None:
    """`module:var` of the first `var = FastAPI(` or `Litestar(` in the part. The only source read of detect."""
    pat = re.compile(rf"^(\w+)\s*=\s*{ctor}\(", re.M)
    for f in sorted(_py_files(d), key=lambda p: (len(p.parts), str(p))):
        m = pat.search(_read(f))
        if m:
            rel = f.relative_to(d).with_suffix("")
            parts = rel.parts[1:] if rel.parts[0] == "src" else rel.parts
            return ".".join(parts) + ":" + m.group(1)
    return None


def python_part(root: Path, d: Path) -> Part | None:
    markers = ("pyproject.toml", "requirements.txt", "setup.cfg", "Pipfile")
    if not any((d / m).is_file() for m in markers):
        return None
    deps = _py_deps(d)
    pyproject = _toml(d / "pyproject.toml")
    tool = pyproject.get("tool", {}) if isinstance(pyproject.get("tool"), dict) else {}
    if (d / "uv.lock").is_file() or (root / "uv.lock").is_file() or "uv" in tool:
        pre = "uv run "
    elif (d / "poetry.lock").is_file() or "poetry" in tool:
        pre = "poetry run "
    else:
        pre = ""
    project = pyproject.get("project", {}) if isinstance(pyproject.get("project"), dict) else {}
    scripts = project.get("scripts") or (tool.get("poetry", {}) or {}).get("scripts") or {}
    script = f"{pre}{next(iter(scripts))}" if isinstance(scripts, dict) and scripts else None
    rel = _rel(root, d)
    for name, ctor in (("fastapi", "FastAPI"), ("litestar", "Litestar")):
        if _has(deps, name):
            app = asgi_app(d, ctor)
            start = f"{pre}uvicorn {app} --port 8000" if app else None
            p = Part("web", name, rel, start, port=8000, ready_path="/docs" if name == "fastapi" else "/")
            p.hint = None if app else f"no `= {ctor}(` found: find the app object"
            return p
    if _has(deps, "django") and (d / "manage.py").is_file():
        return Part("web", "django", rel, f"{pre}python manage.py runserver 8000", port=8000, ready_path="/")
    if _has(deps, "flask"):
        return Part("web", "flask", rel, f"{pre}flask run --port 5000", port=5000, ready_path="/", hint="set FLASK_APP")
    if _has(deps, "streamlit"):
        return Part("web", "streamlit", rel, None, port=8501, ready_path="/", hint="streamlit run <file>.py")
    if _has(deps, "textual"):
        return Part("tui", "textual", rel, script, hint=None if script else "no [project.scripts]: find the App")
    if script:
        return Part("cli", "python", rel, script)
    return None


_DESKTOP_RS = ["gpui", "iced", "eframe", "egui", "slint", "dioxus"]
_TUI_RS = ["ratatui", "cursive", "tui"]
_WEB_RS = ["axum", "actix-web", "rocket", "poem"]


def rust_part(root: Path, d: Path) -> Part | None:
    manifest = _toml(d / "Cargo.toml")
    pkg = manifest.get("package")
    if not isinstance(pkg, dict):
        return None
    deps = set((manifest.get("dependencies") or {}).keys())
    bins = [b.get("name") for b in manifest.get("bin", []) if isinstance(b, dict) and b.get("name")]
    has_main = (d / "src" / "main.rs").is_file() or bool(bins)
    name = pkg.get("name", d.name)
    in_ws = d != root and isinstance(_toml(root / "Cargo.toml").get("workspace"), dict)
    sel = f" -p {name}" if in_ws else (f" --manifest-path {_rel(root, d)}/Cargo.toml" if d != root else "")
    binsel = f" --bin {bins[0]}" if len(bins) > 1 else ""
    start, build = f"cargo run{sel}{binsel} --", f"cargo build{sel}"
    target = os.environ.get("CARGO_TARGET_DIR") or "target"
    binary = f"{target}/debug/{bins[0] if bins else name}"
    rel = _rel(root, d)
    if "tauri" in deps:
        if d.name == "src-tauri" and (d.parent / "package.json").is_file():
            return None
        return Part("desktop", "tauri", rel, "cargo tauri dev", build)
    if not has_main:
        return None
    if hit := next((x for x in _DESKTOP_RS if x in deps), None):
        return Part("desktop", hit, rel, start, build, bin=binary)
    if hit := next((x for x in _TUI_RS if x in deps), None):
        return Part("tui", hit, rel, start, build, bin=binary)
    if hit := next((x for x in _WEB_RS if x in deps), None):
        return Part("web", hit, rel, start, build, hint="port not in Cargo.toml: read main.rs")
    return Part("cli", "rust", rel, start, build, bin=binary)


def shell_part(root: Path, d: Path) -> Part | None:
    if d != root or (d / "package.json").is_file() or (d / "Cargo.toml").is_file():
        return None
    exes = (
        sorted(p for p in (d / "bin").glob("*") if p.is_file() and os.access(p, os.X_OK))
        if (d / "bin").is_dir()
        else []
    )
    return Part("cli", "shell", ".", f"bin/{exes[0].name}") if exes else None


def desktop_shell_part(root: Path, d: Path) -> Part | None:
    manifest = _json(d / "manifest.json")
    rel = _rel(root, d)
    if "schemaVersion" in manifest and isinstance(manifest.get("entryPoints"), dict):
        p = Part("desktop", "omarchy-plugin", rel, "./install.sh" if (d / "install.sh").is_file() else None)
        p.hint = (
            "the plugin loads into the live Omarchy shell: ask the owner before install. Capture: --layer omarchy-bar"
        )
        return p
    for shell in [d / "shell.qml", *sorted(d.glob("*/shell.qml"))]:
        if shell.is_file():
            return Part("desktop", "quickshell", rel, f"qs -p {_rel(root, shell.parent)}")
    return None


def claude_config_part(root: Path, d: Path) -> Part | None:
    settings = _json(d / "settings.json")
    if d == root and "hooks" in settings and (d / "skills").is_dir() and (d / "CLAUDE.md").is_file():
        return Part("claude-config", "claude-code", ".", hint="the skill's references/claude-config.md")
    return None


EXCLUSIVE = [claude_config_part, desktop_shell_part]
FINDERS = [node_part, python_part, rust_part, shell_part]


def detect(root: Path) -> dict:
    parts = []
    for d in candidate_dirs(root):
        alone = next((p for f in EXCLUSIVE if (p := f(root, d))), None)
        for p in [alone] if alone else [p for f in FINDERS if (p := f(root, d))]:
            if p.kind != "claude-config":
                p.env_example, p.env_keys = env_facts(root, d)
            if p.kind == "web":
                p.db = db_facts(root, d)
            parts.append(p)
    return {"root": str(root), "note": note_facts(root), "parts": [_clean(p) for p in parts]}


def note_path(root: Path) -> Path:
    """One verify note for each main checkout, in the cache: linked worktrees share it, git never sees it."""
    out = git(root, "worktree", "list", "--porcelain", check=False)
    base = Path(out.splitlines()[0].removeprefix("worktree ")) if out.startswith("worktree ") else root
    slug = str(base.resolve()).strip("/").replace("/", "-")
    return log_dir() / "verify" / f"{slug}.md"


def note_facts(root: Path) -> dict:
    path = note_path(root)
    if not path.is_file():
        return {"path": str(path), "exists": False}
    age = (time.time() - path.stat().st_mtime) / 86400
    return {"path": str(path), "exists": True, "age_days": round(age, 1), "stale": age > NOTE_TTL_DAYS}


def _clean(p: Part) -> dict:
    return {k: v for k, v in asdict(p).items() if v not in (None, [], "")}


BROWSERS = ("chromium", "chromium-browser", "google-chrome-stable", "google-chrome")


def _out(out: str | None, stem: str) -> Path:
    if out:
        return Path(out).resolve()
    base = log_dir() / "shots"
    base.mkdir(parents=True, exist_ok=True)
    return base / f"{stem}-{datetime.now():%Y%m%d-%H%M%S-%f}.png"


def shot(url: str, out: str | None, size: str, wait_ms: int) -> Path:
    exe = next((shutil.which(b) for b in BROWSERS if shutil.which(b)), None)
    if not exe:
        raise DevflowError(f"no browser found: install one of {', '.join(BROWSERS)}")
    w, h = _size(size)
    path = _out(out, "page")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)  # Chromium writes nothing when the page fails, so an old file must not pass
    with tempfile.TemporaryDirectory() as profile:
        argv = [
            exe,
            "--headless=new",
            "--disable-gpu",
            "--no-first-run",
            "--hide-scrollbars",
            f"--user-data-dir={profile}",
            f"--window-size={w},{h}",
            f"--virtual-time-budget={wait_ms}",
            f"--screenshot={path}",
            url,
        ]
        r = subprocess.run(argv, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=90)
    if not path.is_file() or path.stat().st_size == 0:
        raise DevflowError(f"{Path(exe).name} wrote no screenshot (exit {r.returncode}): {r.stderr.strip()[-400:]}")
    return path


def _size(size: str) -> tuple[int, int]:
    m = re.fullmatch(r"(\d+)x(\d+)", size)
    if not m:
        raise DevflowError(f"size must be WxH, got {size!r}")
    return int(m.group(1)), int(m.group(2))


SOCKET = "devflow"
_NAME = re.compile(r"[A-Za-z0-9_-]+")


def _tmux(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    if not shutil.which("tmux"):
        raise DevflowError("tmux is not installed")
    r = subprocess.run(["tmux", "-L", SOCKET, "-f", "/dev/null", *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        raise DevflowError(f"tmux {args[0]}: {r.stderr.strip()}")
    return r


def _session(name: str) -> str:
    """Exact tmux target: a bare name also matches a longer session name by prefix."""
    if not _NAME.fullmatch(name):
        raise DevflowError(f"tui name must be letters, digits, '-' or '_', got {name!r}")
    return f"={name}"


def tui_start(cwd: Path, name: str, size: str, argv: list[str]) -> str:
    w, h = _size(size)
    target = _session(name)
    if _tmux("has-session", "-t", target, check=False).returncode == 0:
        raise DevflowError(f"tui session {name!r} exists: stop it first")
    line = argv[0] if len(argv) == 1 else shlex.join(argv)
    env = ["-e", "TERM=xterm-256color", "-e", "COLORTERM=truecolor"]
    new = ["new-session", "-d", "-s", name, "-x", str(w), "-y", str(h), "-c", str(cwd), *env, line]
    # One tmux call: remain-on-exit must be set before the server sees an app that exits at once.
    _tmux(*new, ";", "set-option", "-t", f"{target}:", "remain-on-exit", "on")
    return f"started tui {name!r} ({w}x{h}) on tmux socket {SOCKET}\n"


def tui_send(name: str, keys: list[str], literal: bool) -> str:
    _tmux("send-keys", "-t", f"{_session(name)}:", *(["-l"] if literal else []), "--", *keys)
    return ""


def tui_shot(name: str, wait: float) -> str:
    time.sleep(wait)
    pane = f"{_session(name)}:"
    screen = _tmux("capture-pane", "-p", "-t", pane).stdout.rstrip("\n")
    fmt = "#{pane_dead}|#{pane_dead_status}|#{pane_dead_signal}"
    dead, status, signal = _tmux("display-message", "-p", "-t", pane, fmt).stdout.strip().split("|")
    if dead != "1":
        return screen + "\n"
    how = f"exited with {status}" if status else f"was killed by signal {signal}"
    return f"{screen}\n[devflow: the app {how}]\n"


def tui_stop(name: str) -> str:
    _tmux("kill-session", "-t", _session(name))
    return f"stopped tui {name!r}\n"


def _hypr(what: str):
    if not shutil.which("hyprctl"):
        raise DevflowError("hyprctl is not installed: winshot needs Hyprland")
    r = subprocess.run(["hyprctl", what, "-j"], capture_output=True, text=True)
    if r.returncode != 0:
        raise DevflowError(f"hyprctl {what}: {r.stderr.strip() or r.stdout.strip()}")
    return json.loads(r.stdout)


def layers(data: dict) -> list[dict]:
    return [s for mon in data.values() for level in mon.get("levels", {}).values() for s in level]


def visible_workspaces(monitors: list[dict]) -> set[int]:
    ids = {m["activeWorkspace"]["id"] for m in monitors}
    return ids | {m["specialWorkspace"]["id"] for m in monitors if m.get("specialWorkspace", {}).get("id")}


def find_layer(layer_data: dict, namespace: str):
    """`(x, y, w, h, label)` of the first layer whose namespace matches the glob."""
    for s in layers(layer_data):
        if fnmatch.fnmatch(s.get("namespace", ""), namespace):
            return s["x"], s["y"], s["w"], s["h"], f"layer {s['namespace']}"
    return None


def find_client(clients: list[dict], visible: set[int], cls=None, pid=None, title=None):
    """`(area, hidden)`: the area of the first match on a visible workspace, else the workspace of a hidden match.

    grim captures the screen, so a window on a workspace that no monitor shows gives the pixels of another window.
    """
    hidden = None
    for c in clients:
        names = (c.get("class", ""), c.get("initialClass", ""))
        if cls and not any(cls.lower() in n.lower() for n in names):
            continue
        if pid and c.get("pid") != pid:
            continue
        if title and title.lower() not in c.get("title", "").lower():
            continue
        ws = c.get("workspace", {}).get("id")
        if ws not in visible:
            hidden = hidden or ws
            continue
        (x, y), (w, h) = c["at"], c["size"]
        return (x, y, w, h, f"window {c.get('class', '')} {c.get('title', '')!r}"), None
    return None, hidden


def winshot(out: str | None, cls=None, pid=None, title=None, layer=None, wait: float = 15) -> tuple[Path, str]:
    if not (cls or pid or title or layer):
        raise DevflowError(
            "winshot needs --class, --pid, --title or --layer: a full-screen capture can show private windows"
        )
    if not shutil.which("grim"):
        raise DevflowError("grim is not installed")
    path = _out(out, "window")
    path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + wait
    while True:
        if layer:
            area, hidden = find_layer(_hypr("layers"), layer), None
        else:
            area, hidden = find_client(_hypr("clients"), visible_workspaces(_hypr("monitors")), cls, pid, title)
        if area:
            break
        if hidden is not None:
            raise DevflowError(f"the window is on workspace {hidden}, which no monitor shows: ask the owner to show it")
        if pid and not os.path.exists(f"/proc/{pid}"):
            raise DevflowError(f"pid {pid} exited before its window appeared: read the app log")
        if time.monotonic() > deadline:
            raise DevflowError(
                f"no window or layer matched in {wait:.0f}s: see `hyprctl clients -j` and `hyprctl layers -j`"
            )
        time.sleep(0.5)
    x, y, w, h, label = area
    subprocess.run(["grim", "-g", f"{x},{y} {w}x{h}", str(path)], check=True)
    return path, label
