"""install.sh and the hooks of settings.json work from a checkout at any path."""

import json
import os
import shutil
import subprocess
import unittest

from devflow_helpers import SCRIPTS, Sandbox

ROOT = SCRIPTS.parent


class InstallTest(unittest.TestCase):
    def setUp(self):
        self.box = Sandbox()
        self.home = self.box.tmp / "home"
        self.home.mkdir()
        self.claude = self.home / ".claude"
        self.checkout = self.copy("some where/stack")

    def copy(self, name):
        ignore = shutil.ignore_patterns(".git", ".worktrees", "__pycache__", "themes", "synced")
        return shutil.copytree(ROOT, self.box.tmp / name, ignore=ignore)

    def sh(self, *args, stdin=""):
        env = {**self.box.env, "HOME": str(self.home)}
        return subprocess.run(args, env=env, input=stdin, capture_output=True, text=True, cwd=self.home)

    def test_a_checkout_at_any_path_runs_the_hooks(self):
        r = self.sh(str(self.checkout / "install.sh"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.claude / "themes").is_dir())
        self.assertEqual(self.sh(str(self.home / ".local/bin/devflow"), "--help").returncode, 0)
        hooks = json.loads((self.claude / "settings.json").read_text())["hooks"]
        guard = next(h["hooks"][0]["command"] for h in hooks["PreToolUse"] if h["matcher"] == "Bash")
        payload = {"tool_name": "Bash", "tool_input": {"command": "git push"}, "cwd": str(self.box.repo())}
        r = self.sh("sh", "-c", guard, stdin=json.dumps(payload))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('"ask"', r.stdout)

    def test_a_second_run_changes_nothing_and_a_moved_checkout_is_relinked(self):
        self.sh(str(self.checkout / "install.sh"))
        self.assertEqual(self.sh(str(self.checkout / "install.sh")).stdout, "")
        moved = self.checkout.rename(self.box.tmp / "moved")
        r = self.sh(str(moved / "install.sh"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(os.readlink(self.claude / "matistack"), str(moved.resolve()))
        self.assertTrue((self.claude / "skills/writing/SKILL.md").is_file())

    def test_a_file_of_the_user_is_kept(self):
        self.claude.mkdir()
        (self.claude / "settings.json").write_text("{}")
        r = self.sh(str(self.checkout / "install.sh"))
        self.assertEqual(r.returncode, 1)
        self.assertIn("settings.json", r.stderr)
        self.assertEqual((self.claude / "settings.json").read_text(), "{}")

    def test_no_tracked_setting_names_a_checkout_path(self):
        self.assertNotIn("dev/personal", json.dumps(json.loads((ROOT / "settings.json").read_text())["hooks"]))


if __name__ == "__main__":
    unittest.main()
