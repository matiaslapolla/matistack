import json
import os
import shutil
import socket
import subprocess
import sys
import time
import unittest
from pathlib import Path

from devflow_helpers import Sandbox

from devflow import app


def pkg(deps=None, scripts=None, **extra) -> str:
    return json.dumps({"name": "x", "dependencies": deps or {}, "scripts": scripts or {}, **extra})


def only(root: Path) -> dict:
    parts = app.detect(root)["parts"]
    if len(parts) != 1:
        raise AssertionError(f"expected one part, got {parts}")
    return parts[0]


class DetectTests(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()

    def tree(self, files: dict[str, str]) -> Path:
        return self.sb.repo(files=files)

    def test_next_with_drizzle_authjs_compose_env_and_seed(self):
        root = self.tree(
            {
                "package.json": pkg(
                    {"next": "16", "next-auth": "5", "drizzle-orm": "1"},
                    {"dev": "next dev -p 3100", "build": "next build", "db:seed": "tsx seed.ts", "lint": "eslint"},
                ),
                "pnpm-lock.yaml": "",
                "drizzle.config.ts": "",
                "compose.e2e.yaml": "services:\n  postgres:\n    image: postgres\n  redis:\n    image: redis\n",
                ".env.example": "DATABASE_URL=postgres://localhost/x\nAUTH_SECRET=\nAPI_KEY=your-key\nPORT=3100\n",
            }
        )
        p = only(root)
        self.assertEqual((p["kind"], p["stack"], p["port"], p["start"]), ("web", "next", 3100, "pnpm run dev"))
        self.assertEqual(p["env_keys"], ["AUTH_SECRET", "API_KEY"])
        self.assertEqual(
            p["db"], ["compose.e2e.yaml: postgres", "compose.e2e.yaml: redis", "drizzle: drizzle.config.ts"]
        )
        self.assertEqual(p["scripts"], ["pnpm run db:seed"])
        self.assertEqual(p["auth"], "authjs")

    def test_vite_and_astro_default_ports(self):
        vite = only(self.tree({"package.json": pkg({"vite": "7"}, {"dev": "vite"})}))
        self.assertEqual((vite["stack"], vite["port"], vite["start"]), ("vite", 5173, "npm run dev"))
        astro = self.sb.repo("astro", {"package.json": pkg({"astro": "5"}, {"dev": "astro dev"})})
        self.assertEqual((only(astro)["stack"], only(astro)["port"]), ("astro", 4321))

    def test_ink_tui_starts_from_its_bin(self):
        p = only(self.tree({"package.json": pkg({"ink": "7"}, {"build": "tsc"}, bin={"pw": "dist/cli.js"})}))
        self.assertEqual(
            (p["kind"], p["stack"], p["start"], p["build"]), ("tui", "ink", "node dist/cli.js", "npm run build")
        )

    def test_node_bin_is_a_cli(self):
        p = only(self.tree({"package.json": pkg({"commander": "1"}, bin="bin/x.js")}))
        self.assertEqual((p["kind"], p["start"]), ("cli", "node bin/x.js"))

    def test_tauri_app_is_one_desktop_part(self):
        root = self.tree(
            {
                "package.json": pkg({"@tauri-apps/api": "2", "vite": "7"}, {"dev": "vite", "tauri": "tauri"}),
                "src-tauri/Cargo.toml": '[package]\nname = "app"\n[dependencies]\ntauri = "2"\n',
                "src-tauri/src/main.rs": "fn main() {}\n",
            }
        )
        p = only(root)
        self.assertEqual((p["kind"], p["stack"], p["start"]), ("desktop", "tauri", "npm run tauri dev"))

    def test_fastapi_finds_the_app_object(self):
        root = self.tree(
            {
                "pyproject.toml": '[project]\nname = "svc"\ndependencies = ["fastapi>=0.1", "uvicorn"]\n',
                "uv.lock": "",
                "src/svc/main.py": "from fastapi import FastAPI\napp = FastAPI()\n",
            }
        )
        p = only(root)
        self.assertEqual((p["kind"], p["stack"]), ("web", "fastapi"))
        self.assertEqual(p["start"], "uv run uvicorn svc.main:app --port 8000")
        self.assertEqual(p["ready_path"], "/docs")

    def test_textual_tui_and_python_cli(self):
        tui = self.tree(
            {"pyproject.toml": '[project]\nname = "t"\ndependencies = ["textual"]\n[project.scripts]\nt = "t:main"\n'}
        )
        self.assertEqual((only(tui)["kind"], only(tui)["stack"], only(tui)["start"]), ("tui", "textual", "t"))
        cli = self.sb.repo(
            "cli",
            {"pyproject.toml": '[project]\nname = "c"\ndependencies = ["typer"]\n[project.scripts]\nc = "c:app"\n'},
        )
        self.assertEqual((only(cli)["kind"], only(cli)["stack"]), ("cli", "python"))

    def test_rust_workspace_cli_tui_and_desktop(self):
        root = self.tree(
            {
                "Cargo.toml": '[workspace]\nmembers = ["crates/*"]\n',
                "crates/cli/Cargo.toml": '[package]\nname = "my-cli"\n[dependencies]\nclap = "4"\n',
                "crates/cli/src/main.rs": "fn main() {}\n",
                "crates/tui/Cargo.toml": '[package]\nname = "my-tui"\n[dependencies]\nratatui = { workspace = true }\n',
                "crates/tui/src/main.rs": "fn main() {}\n",
                "crates/gui/Cargo.toml": '[package]\nname = "my-gui"\n[dependencies]\ngpui = "0"\n',
                "crates/gui/src/main.rs": "fn main() {}\n",
                "crates/lib/Cargo.toml": '[package]\nname = "my-lib"\n',
                "crates/lib/src/lib.rs": "",
            }
        )
        parts = {p["dir"]: p for p in app.detect(root)["parts"]}
        self.assertEqual(set(parts), {"crates/cli", "crates/tui", "crates/gui"})
        self.assertEqual(parts["crates/cli"]["start"], "cargo run -p my-cli --")
        self.assertEqual(parts["crates/cli"]["bin"], "target/debug/my-cli")
        self.assertEqual((parts["crates/tui"]["kind"], parts["crates/tui"]["stack"]), ("tui", "ratatui"))
        self.assertEqual((parts["crates/gui"]["kind"], parts["crates/gui"]["stack"]), ("desktop", "gpui"))

    def test_quickshell_and_omarchy_plugin(self):
        qs = only(self.tree({"widget/shell.qml": "ShellRoot {}\n"}))
        self.assertEqual((qs["kind"], qs["stack"], qs["start"]), ("desktop", "quickshell", "qs -p widget"))
        plugin = self.sb.repo(
            "plugin",
            {
                "manifest.json": '{"schemaVersion": 1, "entryPoints": {"barWidget": "B.qml"}}',
                "install.sh": "",
                "B.qml": "",
            },
        )
        p = only(plugin)
        self.assertEqual((p["stack"], p["start"]), ("omarchy-plugin", "./install.sh"))
        self.assertIn("ask the owner", p["hint"])

    def test_shell_scripts_in_bin(self):
        root = self.tree({"bin/tm": "#!/bin/sh\n", "README.md": ""})
        (root / "bin" / "tm").chmod(0o755)
        self.assertEqual(only(root)["start"], "bin/tm")

    def test_claude_config(self):
        root = self.tree({"settings.json": '{"hooks": {}}', "CLAUDE.md": "", "skills/a/SKILL.md": ""})
        self.assertEqual(only(root)["kind"], "claude-config")

    def test_pnpm_monorepo_skips_libraries(self):
        root = self.tree(
            {
                "package.json": pkg(scripts={"dev": "pnpm --filter web dev"}),
                "pnpm-workspace.yaml": "packages:\n  - 'apps/*'\n  - \"packages/*\"\n",
                "pnpm-lock.yaml": "",
                "apps/web/package.json": pkg({"next": "16"}, {"dev": "next dev"}),
                "apps/api/pyproject.toml": '[project]\nname = "api"\ndependencies = ["fastapi"]\n',
                "apps/api/api/main.py": "app = FastAPI()\n",
                "packages/ui/package.json": pkg({"next": "16"}),
            }
        )
        out = app.detect(root)
        got = {(p["dir"], p["stack"], p.get("start")) for p in out["parts"]}
        self.assertEqual(
            got,
            {("apps/web", "next", "pnpm run dev"), ("apps/api", "fastapi", "uvicorn api.main:app --port 8000")},
        )

    def test_note_lives_in_the_cache_and_ages(self):
        root = self.tree({"bin/x": "#!/bin/sh\n"})
        cache = self.sb.tmp / "cache"
        old = os.environ.get("XDG_CACHE_HOME")
        os.environ["XDG_CACHE_HOME"] = str(cache)
        self.addCleanup(
            lambda: os.environ.__setitem__("XDG_CACHE_HOME", old) if old else os.environ.pop("XDG_CACHE_HOME")
        )
        note = app.detect(root)["note"]
        self.assertFalse(note["exists"])
        path = Path(note["path"])
        self.assertTrue(path.is_relative_to(cache / "devflow" / "verify"))
        self.assertFalse((root / ".claude").exists())
        path.parent.mkdir(parents=True)
        path.write_text("# Verify\n")
        self.assertEqual(app.detect(root)["note"]["stale"], False)
        old_time = time.time() - (app.NOTE_TTL_DAYS + 1) * 86400
        os.utime(path, (old_time, old_time))
        self.assertEqual(app.detect(root)["note"]["stale"], True)

    def test_worktrees_share_the_note_of_the_main_checkout(self):
        root = self.tree({"a": "a"})
        wt = self.sb.tmp / "wt"
        self.sb.git(root, "worktree", "add", "-q", str(wt))
        self.assertEqual(app.note_path(wt), app.note_path(root))

    def test_each_submodule_has_its_own_note(self):
        lib = self.sb.repo("lib", {"a": "a"})
        sup = self.sb.repo("sup", {"b": "b"})
        for name in ("one", "two"):
            self.sb.git(sup, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(lib), name)
        self.assertNotEqual(app.note_path(sup / "one"), app.note_path(sup / "two"))

    def test_cli_prints_json(self):
        root = self.tree({"bin/x": "#!/bin/sh\n"})
        (root / "bin" / "x").chmod(0o755)
        r = self.sb.run(root, "app", "detect")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["parts"][0]["start"], "bin/x")


@unittest.skipUnless(shutil.which("tmux"), "tmux is not installed")
class TuiTests(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()
        self.name = f"t{os.getpid()}-{time.monotonic_ns()}"
        self.addCleanup(
            subprocess.run, ["tmux", "-L", app.SOCKET, "kill-session", "-t", self.name], capture_output=True
        )

    def dev(self, *args):
        r = self.sb.run(self.sb.tmp, "app", "tui", *args)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_start_send_shot_and_exit_code(self):
        script = self.sb.tmp / "fake_tui.py"
        script.write_text(
            "print('screen A', flush=True)\nk = input()\nprint('screen B got ' + k, flush=True)\nraise SystemExit(3)\n"
        )
        self.dev("start", self.name, "--size", "60x10", "--", f"{sys.executable} {script}")
        self.assertIn("screen A", self.dev("shot", self.name, "--wait", "1"))
        self.dev("send", self.name, "--literal", "q")
        self.dev("send", self.name, "Enter")
        screen = self.dev("shot", self.name, "--wait", "1")
        self.assertIn("screen B got q", screen)
        self.assertIn("[devflow: the app exited with 3]", screen)
        self.assertIn("stopped", self.dev("stop", self.name))

    def test_names_are_exact_not_prefixes(self):
        longer = self.name + "-2"
        self.addCleanup(
            subprocess.run, ["tmux", "-L", app.SOCKET, "kill-session", "-t", "=" + longer], capture_output=True
        )
        self.dev("start", longer, "--", "sleep 30")
        self.dev("start", self.name, "--", "sleep 30")
        self.dev("stop", self.name)
        alive = subprocess.run(["tmux", "-L", app.SOCKET, "has-session", "-t", "=" + longer], capture_output=True)
        self.assertEqual(alive.returncode, 0)

    def test_a_name_with_a_dot_is_refused(self):
        r = self.sb.run(self.sb.tmp, "app", "tui", "start", "my.app", "--", "sleep 1")
        self.assertEqual(r.returncode, 2)
        self.assertIn("letters, digits", r.stderr)

    def test_an_app_killed_by_a_signal(self):
        self.dev("start", self.name, "--", "sleep 30")
        pid = subprocess.run(
            ["tmux", "-L", app.SOCKET, "display-message", "-p", "-t", f"={self.name}:", "#{pane_pid}"],
            capture_output=True,
            text=True,
        ).stdout.strip()
        os.kill(int(pid), 9)
        self.assertIn("[devflow: the app was killed by signal 9]", self.dev("shot", self.name, "--wait", "1"))

    def test_literal_text_after_a_double_dash(self):
        script = self.sb.tmp / "echo_tui.py"
        script.write_text("print('got ' + input(), flush=True)\nimport time; time.sleep(5)\n")
        self.dev("start", self.name, "--", f"{sys.executable} {script}")
        self.dev("send", self.name, "--literal", "--", "--help")
        self.dev("send", self.name, "Enter")
        self.assertIn("got --help", self.dev("shot", self.name, "--wait", "1"))

    def test_start_refuses_a_live_name(self):
        self.dev("start", self.name, "--", "sleep 30")
        r = self.sb.run(self.sb.tmp, "app", "tui", "start", self.name, "--", "sleep 30")
        self.assertEqual(r.returncode, 2)
        self.assertIn("exists", r.stderr)


@unittest.skipUnless(any(shutil.which(b) for b in app.BROWSERS), "no Chromium")
class ShotTests(unittest.TestCase):
    def test_png_of_a_local_page(self):
        sb = Sandbox()
        (sb.tmp / "www").mkdir()
        (sb.tmp / "www" / "index.html").write_text("<h1>hello</h1>")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        srv = subprocess.Popen(
            [sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1", "-d", str(sb.tmp / "www")],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.addCleanup(srv.wait)
        self.addCleanup(srv.kill)
        time.sleep(0.5)
        out = sb.tmp / "page.png"
        r = sb.run(sb.tmp, "app", "shot", f"http://127.0.0.1:{port}/", "--out", str(out), "--wait-ms", "500")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(out.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        srv.kill()
        srv.wait()
        r = sb.run(sb.tmp, "app", "shot", f"http://127.0.0.1:{port}/", "--out", str(out), "--wait-ms", "500")
        self.assertEqual(r.returncode, 2, "an old PNG must not pass when the server is down")


def fake_hyprctl(sb: Sandbox, clients: list, monitors: list) -> None:
    sb.tool(
        "hyprctl",
        f"case \"$1\" in clients) echo '{json.dumps(clients)}';; monitors) echo '{json.dumps(monitors)}';; *) echo '{{}}';; esac\n",
    )


class WinshotTests(unittest.TestCase):
    CLIENTS = [
        {"class": "kitty", "title": "zsh", "pid": 10, "at": [0, 0], "size": [800, 600], "workspace": {"id": 1}},
        {
            "class": "org.app.Voidlink",
            "initialClass": "voidlink",
            "title": "Voidlink",
            "pid": 42,
            "at": [5, 6],
            "size": [7, 8],
            "workspace": {"id": 1},
        },
        {"class": "omawrite", "title": "notes", "pid": 7, "at": [0, 0], "size": [9, 9], "workspace": {"id": 3}},
    ]
    MONITORS = [{"activeWorkspace": {"id": 1}, "specialWorkspace": {"id": 0}}]
    LAYERS = {"eDP-1": {"levels": {"2": [{"namespace": "omarchy-bar", "x": 0, "y": 0, "w": 2048, "h": 40, "pid": 1}]}}}

    def test_find_client_by_class_pid_title_and_find_layer(self):
        visible = app.visible_workspaces(self.MONITORS)
        self.assertEqual(app.find_client(self.CLIENTS, visible, cls="voidlink")[0][:4], (5, 6, 7, 8))
        self.assertEqual(app.find_client(self.CLIENTS, visible, pid=42)[0][:4], (5, 6, 7, 8))
        self.assertEqual(app.find_client(self.CLIENTS, visible, title="zsh")[0][:4], (0, 0, 800, 600))
        self.assertEqual(app.find_client(self.CLIENTS, visible, cls="nope"), (None, None))
        self.assertEqual(app.find_layer(self.LAYERS, "omarchy-*")[:4], (0, 0, 2048, 40))

    def test_a_window_on_a_hidden_workspace_is_not_captured(self):
        self.assertEqual(app.find_client(self.CLIENTS, {1}, cls="omawrite"), (None, 3))
        sb = Sandbox()
        fake_hyprctl(sb, self.CLIENTS, self.MONITORS)
        sb.tool("grim", "exit 1\n")
        r = sb.run(sb.tmp, "app", "winshot", "--class", "omawrite", "--out", str(sb.tmp / "w.png"))
        self.assertEqual(r.returncode, 2)
        self.assertIn("workspace 3, which no monitor shows", r.stderr)

    def test_cli_calls_grim_with_the_window_area(self):
        sb = Sandbox()
        log = sb.tmp / "grim.log"
        fake_hyprctl(sb, self.CLIENTS, self.MONITORS)
        sb.tool("grim", f'echo "$@" > {log}\nprintf png > "${{@: -1}}"\n')
        out = sb.tmp / "w.png"
        r = sb.run(sb.tmp, "app", "winshot", "--class", "voidlink", "--out", str(out))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(log.read_text().split()[:3], ["-g", "5,6", "7x8"])
        self.assertIn("window org.app.Voidlink", r.stdout)

    def test_cli_refuses_a_full_screen_capture(self):
        sb = Sandbox()
        sb.tool("grim", "exit 1\n")
        r = sb.run(sb.tmp, "app", "winshot")
        self.assertEqual(r.returncode, 2)
        self.assertIn("full-screen capture", r.stderr)

    def test_cli_fails_at_once_when_the_pid_exited(self):
        sb = Sandbox()
        fake_hyprctl(sb, [], self.MONITORS)
        sb.tool("grim", "exit 0\n")
        dead = subprocess.Popen(["true"])
        dead.wait()
        start = time.monotonic()
        r = sb.run(sb.tmp, "app", "winshot", "--pid", str(dead.pid), "--wait", "30")
        self.assertEqual(r.returncode, 2)
        self.assertIn("exited before its window appeared", r.stderr)
        self.assertLess(time.monotonic() - start, 10)

    def test_cli_fails_when_nothing_matches(self):
        sb = Sandbox()
        fake_hyprctl(sb, [], self.MONITORS)
        sb.tool("grim", "exit 0\n")
        r = sb.run(sb.tmp, "app", "winshot", "--class", "nope", "--wait", "0")
        self.assertEqual(r.returncode, 2)
        self.assertIn("no window or layer matched", r.stderr)


class OutTests(unittest.TestCase):
    def test_two_default_paths_in_the_same_second_differ(self):
        self.assertNotEqual(app._out(None, "page"), app._out(None, "page"))


if __name__ == "__main__":
    unittest.main()
