import unittest

from devflow_helpers import Sandbox

from devflow.wt import install_commands


class WtTests(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()
        self.repo = self.sb.repo(
            files={
                ".gitignore": ".worktrees/\n.env*\n!.env.example\nnode_modules/\n",
                ".env.example": "tracked\n",
                "pnpm-lock.yaml": "",
                "apps/web/page.txt": "p\n",
                "a.txt": "a\n",
            }
        )
        self.sb.write(
            self.repo,
            {
                ".env": "SECRET=1\n",
                "apps/web/.env.local": "X=2\n",
                "apps/new/.env": "N=3\n",
                "apps/new/.next/.env": "no\n",
                "dist/.env": "no\n",
                ".env.example": "local edit\n",
                "node_modules/.env": "no\n",
            },
        )
        self.marker = self.sb.tmp / "pnpm-called"
        self.sb.tool("pnpm", f'echo "$PWD $*" > {self.marker}\n')
        self.wt = self.repo / ".worktrees" / "feat"

    def new(self, *args, cwd=None):
        return self.sb.run(cwd or self.repo, "wt", "new", *args)

    def test_new_copies_env_and_installs(self):
        r = self.new("feat")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.sb.git(self.wt, "branch", "--show-current"), "feat")
        self.assertEqual((self.wt / ".env").read_text(), "SECRET=1\n")
        self.assertEqual((self.wt / "apps/web/.env.local").read_text(), "X=2\n")
        self.assertEqual((self.wt / ".env.example").read_text(), "tracked\n")
        self.assertEqual((self.wt / "apps/new/.env").read_text(), "N=3\n")
        self.assertFalse((self.wt / "node_modules").exists())
        self.assertFalse((self.wt / "apps/new/.next").exists())
        self.assertFalse((self.wt / "dist").exists())
        self.assertEqual(self.marker.read_text().strip(), f"{self.wt} install --frozen-lockfile")
        self.assertIn("copied .env\n", r.stdout)
        self.assertTrue(r.stdout.endswith(f"cd {self.wt}\n"))

    def test_new_skips_env_files_of_other_checkouts_inside_the_repo(self):
        self.sb.write(
            self.repo,
            {
                ".claude/worktrees/agent-1/.git": "gitdir: elsewhere\n",
                ".claude/worktrees/agent-1/.env.example": "other\n",
                "vendor/lib/.git/HEAD": "ref: refs/heads/main\n",
                "vendor/lib/.env": "other\n",
            },
        )
        r = self.new("feat", "--no-install")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse((self.wt / ".claude").exists())
        self.assertFalse((self.wt / "vendor").exists())
        self.assertNotIn("worktrees/agent-1", r.stdout)

    def test_new_no_install(self):
        self.assertEqual(self.new("feat", "--no-install").returncode, 0)
        self.assertFalse(self.marker.exists())

    def test_install_failure_exits_1_and_keeps_the_worktree(self):
        self.sb.tool("pnpm", "echo 'ERR_PNPM_LOCKFILE'; exit 1\n")
        r = self.new("feat")
        self.assertEqual(r.returncode, 1)
        self.assertIn("ERR_PNPM_LOCKFILE", r.stderr)
        self.assertTrue(self.wt.is_dir())

    def test_new_refuses_when_worktrees_not_ignored(self):
        repo = self.sb.repo(name="plain")
        r = self.sb.run(repo, "wt", "new", "feat")
        self.assertEqual(r.returncode, 1)
        self.assertIn(".worktrees/ is not ignored", r.stderr)
        self.assertFalse((repo / ".worktrees").exists())

    def test_new_from_inside_a_worktree_uses_the_primary_checkout(self):
        self.new("feat", "--no-install")
        r = self.new("other", "--no-install", cwd=self.wt)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.repo / ".worktrees" / "other").is_dir())

    def test_slash_slug_and_base_and_existing_branch(self):
        self.sb.git(self.repo, "branch", "old")
        self.sb.commit(self.repo, {"a.txt": "newer\n"})
        r = self.new("feat/x", "old", "--no-install")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.repo / ".worktrees" / "feat-x" / "a.txt").read_text(), "a\n")
        self.assertEqual(self.new("old", "master", "--no-install").returncode, 1)
        self.assertEqual(self.new("old", "--no-install").returncode, 0)

    def test_bad_slug(self):
        self.assertEqual(self.new("../x").returncode, 2)

    def test_finish_merges_removes_and_deletes(self):
        self.new("feat", "--no-install")
        self.sb.commit(self.wt, {"b.txt": "b\n"}, "add b")
        r = self.sb.run(self.repo, "wt", "finish", "feat")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(self.wt.exists())
        self.assertEqual(self.sb.git(self.repo, "branch", "--list", "feat"), "")
        parents = self.sb.git(self.repo, "log", "-1", "--format=%P").split()
        self.assertEqual(len(parents), 2)
        self.assertTrue((self.repo / "b.txt").is_file())
        self.assertIn("pruned", r.stdout)

    def test_finish_with_message_adds_trailer(self):
        self.new("feat", "--no-install")
        self.sb.commit(self.wt, {"b.txt": "b\n"})
        self.assertEqual(self.sb.run(self.repo, "wt", "finish", "feat", "-m", "Merge feat").returncode, 0)
        self.assertTrue(
            self.sb.git(self.repo, "log", "-1", "--format=%B").endswith(
                "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
            )
        )

    def test_finish_refuses_uncommitted_changes(self):
        self.new("feat", "--no-install")
        self.sb.commit(self.wt, {"b.txt": "b\n"})
        (self.wt / "c.txt").write_text("wip\n")
        r = self.sb.run(self.repo, "wt", "finish", "feat")
        self.assertEqual(r.returncode, 1)
        self.assertIn("uncommitted changes", r.stderr)
        self.assertIn("c.txt", r.stderr)
        self.assertTrue(self.wt.is_dir())
        self.assertEqual(self.sb.git(self.repo, "log", "-1", "--format=%s"), "init")

    def test_finish_conflict_aborts_and_keeps_worktree(self):
        self.new("feat", "--no-install")
        self.sb.commit(self.wt, {"a.txt": "theirs\n"})
        self.sb.commit(self.repo, {"a.txt": "ours\n"})
        r = self.sb.run(self.repo, "wt", "finish", "feat")
        self.assertEqual(r.returncode, 1)
        self.assertIn("aborted", r.stderr)
        self.assertTrue(self.wt.is_dir())
        self.assertFalse((self.repo / ".git" / "MERGE_HEAD").exists())
        self.assertEqual((self.repo / "a.txt").read_text(), "ours\n")

    def test_finish_refuses_primary_branch_and_unknown_branch(self):
        self.assertEqual(self.sb.run(self.repo, "wt", "finish", "master").returncode, 1)
        self.assertEqual(self.sb.run(self.repo, "wt", "finish", "nope").returncode, 1)

    def test_finish_from_inside_the_worktree(self):
        self.new("feat", "--no-install")
        self.sb.commit(self.wt, {"b.txt": "b\n"})
        r = self.sb.run(self.wt, "wt", "finish", "feat")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"cd {self.repo}", r.stdout)

    def test_install_commands_one_per_ecosystem(self):
        root = self.sb.tmp / "locks"
        self.sb.write(root, {"yarn.lock": "", "package-lock.json": "", "uv.lock": "", "composer.lock": ""})
        self.assertEqual(install_commands(root), ["yarn install", "uv sync", "composer install"])


if __name__ == "__main__":
    unittest.main()
