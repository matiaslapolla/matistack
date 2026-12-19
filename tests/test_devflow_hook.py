import json
import time
import unittest
from unittest import mock
from pathlib import Path

from devflow_helpers import Sandbox, gate_json

from devflow.hook import ASK, BLOCK, commit_dirs, limits, strip_heredocs

CWD = Path("/w/repo")


def dirs(command: str) -> list[str]:
    return [str(d) for d in commit_dirs(command, CWD)]


class ParseTests(unittest.TestCase):
    def test_plain_and_chained_commits(self):
        self.assertEqual(dirs("git commit -m 'x'"), ["/w/repo"])
        self.assertEqual(dirs("git add . && git commit -qm x"), ["/w/repo"])
        self.assertEqual(dirs("npm test; git commit -am x | tail -1"), ["/w/repo"])
        self.assertEqual(dirs("ls\ngit commit -m x"), ["/w/repo"])

    def test_git_dash_c_and_cd(self):
        self.assertEqual(dirs("git -C ../other commit -m x"), ["/w/other"])
        self.assertEqual(dirs("git -c core.x=y -C /abs --no-pager commit"), ["/abs"])
        self.assertEqual(dirs("cd sub && git commit -m x"), ["/w/repo/sub"])
        self.assertEqual(dirs("cd /a && git commit -m x && cd /b && git commit -m y"), ["/a", "/b"])

    def test_env_prefix_and_amend(self):
        self.assertEqual(dirs("GIT_AUTHOR_DATE=now git commit --amend --no-edit"), ["/w/repo"])
        self.assertEqual(dirs("env FOO=1 /usr/bin/git commit"), ["/w/repo"])

    def test_not_commits(self):
        for c in [
            "git status",
            "git log --grep commit",
            "echo git commit",
            "git commit-tree abc",
            "grep -r 'git commit' .",
            "git show HEAD:commit",
        ]:
            self.assertEqual(dirs(c), [], c)

    def test_message_text_with_operators_stays_in_its_token(self):
        self.assertEqual(dirs('git commit -m "a && cd /x; b"'), ["/w/repo"])

    def test_heredoc_message_with_unbalanced_quote(self):
        cmd = "cd sub && git commit -F - <<'EOF'\nDon't break\ngit commit inside the body\nEOF\necho done"
        self.assertEqual(dirs(cmd), ["/w/repo/sub"])
        self.assertEqual(strip_heredocs(cmd), "cd sub && git commit -F - <<'EOF'\necho done")

    def test_cat_heredoc_inside_command_substitution(self):
        cmd = "git commit -m \"$(cat <<'EOF'\nSubject\n\nIt's here.\nEOF\n)\""
        self.assertEqual(dirs(cmd), ["/w/repo"])

    def test_comment_keeps_the_newline_separator(self):
        self.assertEqual(dirs("cd sub # go\ngit commit -m x"), ["/w/repo/sub"])
        self.assertEqual(dirs("echo a # note\ngit commit -m x"), ["/w/repo"])
        self.assertEqual(dirs("# git commit -m x\nls"), [])
        self.assertEqual(dirs("git commit -m 'fix #12' && echo a#b"), ["/w/repo"])

    def test_cd_inside_a_subshell_does_not_leak(self):
        self.assertEqual(dirs("(cd ../other && make) && git commit -m x"), ["/w/repo"])
        self.assertEqual(dirs("(cd ../other && git commit -m x)"), ["/w/other"])
        self.assertEqual(dirs("{ cd sub; git commit -m x; }"), ["/w/repo/sub"])

    def test_every_heredoc_form_is_data(self):
        for cmd in [
            "cat > s.sh <<\\EOF\ngit commit -m y\nEOF",
            "cat > s.sh <<'END-X'\ngit commit -m y\nEND-X",
            'cat > s.sh <<"EOF"\ngit commit -m y\nEOF',
            "cat > s.sh <<-EOF\n\tgit commit -m y\n\tEOF",
            "echo it's; cat > f <<EOF\ngit commit\nEOF",
        ]:
            self.assertEqual(dirs(cmd), [], cmd)

    def test_unbalanced_quotes_fall_back_to_a_regex(self):
        self.assertEqual(dirs('git -C /x commit -m "oops'), ["/x"])
        self.assertEqual(dirs('echo "oops'), [])


class HookTests(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()

    def hook(self, command: str, cwd: Path, tool="Bash"):
        payload = {
            "session_id": "s",
            "cwd": str(cwd),
            "hook_event_name": "PreToolUse",
            "tool_name": tool,
            "tool_input": {"command": command, "description": "d"},
        }
        return self.sb.run(cwd, "hook", stdin=json.dumps(payload))

    def test_failing_check_blocks_with_the_failing_line_on_stderr(self):
        repo = self.sb.repo(
            files={
                ".claude/gate.json": gate_json(
                    [
                        ("typecheck", "echo \"src/a.ts(3,1): error TS2322: Type 'string' is not assignable\"; exit 2"),
                        ("lint", "true"),
                    ]
                )
            }
        )
        r = self.hook("git add -A && git commit -m x", repo)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stdout, "")
        self.assertIn("error TS2322", r.stderr)
        self.assertIn("typecheck  FAIL", r.stderr)
        self.assertNotIn("lint  ok", r.stderr)
        self.assertIn("commit was blocked", r.stderr)

    def test_passing_check_allows(self):
        repo = self.sb.repo(files={".claude/gate.json": gate_json([("lint", "true")])})
        r = self.hook("git commit -m x", repo)
        self.assertEqual((r.returncode, r.stderr), (0, ""))

    def test_commit_in_another_repo_checks_that_repo(self):
        bad = self.sb.repo(name="bad", files={".claude/gate.json": gate_json([("lint", "exit 1")])})
        good = self.sb.repo(name="good", files={".claude/gate.json": gate_json([("lint", "true")])})
        self.assertEqual(self.hook(f"git -C {bad} commit -m x", good).returncode, 2)
        self.assertEqual(self.hook(f"cd {good} && git commit -m x", bad).returncode, 0)

    def test_other_commands_allow_without_checks(self):
        repo = self.sb.repo(files={".claude/gate.json": gate_json([("lint", "exit 1")])})
        for cmd in [
            "git status",
            "ls",
        ]:
            r = self.hook(cmd, repo)
            self.assertEqual((r.returncode, r.stderr), (0, ""), cmd)
        self.assertFalse((repo / ".git" / "devflow").exists())

    def test_repo_without_checks_allows_fast(self):
        repo = self.sb.repo(files={"README.md": "x\n"})
        start = time.monotonic()
        r = self.hook("git commit -m x", repo)
        self.assertEqual(r.returncode, 0)
        self.assertLess(time.monotonic() - start, 5)

    def test_outside_a_repo_and_other_tools_allow(self):
        self.assertEqual(self.hook("git commit -m x", self.sb.tmp).returncode, 0)
        self.assertEqual(self.hook("git commit -m x", self.sb.tmp, tool="Edit").returncode, 0)

    def test_bad_payload_never_blocks(self):
        r = self.sb.run(self.sb.tmp, "hook", stdin="not json")
        self.assertEqual(r.returncode, 1)
        self.assertNotEqual(r.returncode, 2)
        self.assertEqual(self.sb.run(self.sb.tmp, "hook", stdin="[]").returncode, 0)


def actions(command: str, cwd=CWD, protected=None) -> list[int]:
    return [action for action, _ in limits(command, cwd, protected)]


class LimitTests(unittest.TestCase):
    def test_cli_deploys_block(self):
        for c in [
            "vercel deploy",
            "vercel --prod",
            "vercel",
            "vercel ./dist",
            "vercel deploy --prebuilt --prod",
            "vercel --cwd apps/web deploy",
            "vercel promote my-url",
            "vercel rollback",
            "vercel redeploy my-url",
            "wrangler deploy",
            "wrangler pages deploy dist",
            "wrangler --config w.toml deploy",
            "wrangler versions deploy",
            "wrangler rollback",
            "npx vercel@latest deploy",
            "pnpm dlx wrangler deploy",
            "pnpm wrangler deploy",
            "yarn vercel deploy",
            "npx -y wrangler pages deploy out",
            "cd app && VERCEL_ORG_ID=x vercel --prod --yes",
            "pnpm build && vercel deploy | tail -1",
            "if pnpm build; then vercel deploy; fi",
            'URL="$(vercel deploy --prod)"',
            "URL=$(vercel deploy)",
            "URL=`vercel deploy`",
            "timeout 300 vercel deploy",
            "bash -c 'vercel --prod'",
            "vercel \\\n  --prod",
            "echo $((1 << 3))\nvercel deploy",
            'python3 -c "print(1 << 3)"\nwrangler deploy',
        ]:
            self.assertEqual(actions(c), [BLOCK], c)

    def test_not_deploys(self):
        for c in [
            'echo "vercel deploy"',
            "grep -r 'wrangler deploy' .",
            "vercel env pull",
            "vercel logs my-app",
            "vercel build --prod",
            "vercel --version",
            "vercel deploy --help",
            "vercel --cwd app ls",
            "wrangler pages project list",
            "wrangler deploy --dry-run",
            "wrangler dev",
            "pnpm deploy-docs",
            "cat <<'EOF'\nvercel --prod\nEOF",
            "# vercel deploy",
            "pnpm add -D vercel",
            "which vercel",
            'git commit -m "docs: name \\`vercel deploy\\` and \\`git push\\`"',
            "git commit -m 'docs: name `vercel deploy` and $(git push)'",
            "git commit -m \"$(cat <<'EOF'\nfix the vercel deploy and git push text\nEOF\n)\"",
        ]:
            self.assertEqual(actions(c), [], c)

    def test_push_pull_request_and_deploy_script_ask(self):
        for c in [
            "git push",
            "git -C ../x push origin main",
            "git add . && git push -u origin feat",
            "gh pr create --fill",
            "gh pr -R o/r create",
            "gh pr  create",
            "python3 scripts/devflow gh-org --account me pr create --title x",
            "for r in a b; do git push; done",
            "timeout 60 git push",
            "sudo -E git push",
            "bash -c 'git push'",
            "git \\\npush",
            'python3 -c "print(1 << 3)"\ngit push',
            "pnpm run deploy",
            "pnpm deploy",
            "npm run deploy",
        ]:
            self.assertEqual(actions(c), [ASK], c)
        for c in [
            "git stash push -m x",
            "gh pr view 3",
            "gh pr list",
            "echo git push",
            "gh repo create x",
            "pnpm run build",
        ]:
            self.assertEqual(actions(c), [], c)

    def test_git_commands_that_delete_work_ask(self):
        for command in (
            "git reset --hard",
            "git reset --hard HEAD~1",
            "git -C ../x reset --hard origin/main",
            "git clean -fd",
            "git clean -xdf",
            "git clean --force",
            "git branch -D feat",
            "git branch --delete --force feat",
            "git checkout .",
            "git checkout -- .",
            "git restore .",
            "git stash && git restore --source HEAD~1 .",
            "bash -c 'git reset --hard'",
            "git reset --hard 'unclosed",
        ):
            self.assertEqual(actions(command), [ASK], command)
        for command in (
            "git reset HEAD~1",
            "git reset --soft HEAD~1",
            "git clean -n",
            "git clean -nfd",
            "git branch -d feat",
            "git branch --list",
            "git checkout .worktrees/x/file.py",
            "git restore src/a.py",
            "git restore --staged .",
            "npm run clean",
            "echo git reset --hard",
        ):
            self.assertEqual(actions(command), [], command)

    def test_unparseable_text_still_meets_the_limits(self):
        self.assertEqual(actions("vercel deploy 'unclosed"), [BLOCK])
        self.assertEqual(actions("git push 'unclosed"), [ASK])
        self.assertEqual(actions("echo 'unclosed; gh pr create"), [ASK])


class BranchLimitTests(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()
        self.repo = self.sb.repo()
        self.sb.git(self.repo, "branch", "other")
        self.wt = self.repo / ".worktrees" / "feat"
        self.sb.git(self.repo, "worktree", "add", "-q", "-b", "feat", str(self.wt))

    def test_branch_change_blocks_in_the_protected_checkout(self):
        for c in [
            "git switch other",
            "git switch -c new",
            "git checkout other",
            "git checkout -b new",
            "git checkout -",
            "git checkout only-on-the-remote",
            f"git -C {self.repo} switch other",
            "echo 'unclosed; git switch other",
        ]:
            self.assertEqual(actions(c, self.repo, self.repo), [BLOCK], c)
        self.assertEqual(actions(f"cd {self.repo} && git switch other", self.wt, self.repo), [BLOCK])
        with mock.patch.dict("os.environ", {"CONFIG_REPO": str(self.repo)}):
            self.assertEqual(actions('git -C "$CONFIG_REPO" switch other', self.wt, self.repo), [BLOCK])

    def test_file_restores_and_other_checkouts_pass(self):
        for c in [
            "git checkout -- a.txt",
            "git checkout a.txt",
            "git checkout other -- a.txt",
            "git status",
            "git checkout HEAD a.txt",
        ]:
            self.assertEqual(actions(c, self.repo, self.repo), [], c)
        for c in ["git checkout .", "git checkout HEAD ."]:  # no branch change, but the files lose their edits
            self.assertEqual(actions(c, self.repo, self.repo), [ASK], c)
        self.assertEqual(actions("git switch other", self.wt, self.repo), [])
        other = self.sb.repo(name="product")
        self.assertEqual(actions("git switch -c x", other, self.repo), [])


class HookLimitTests(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()
        self.repo = self.sb.repo()

    def hook(self, command: str):
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(self.repo)})
        return self.sb.run(self.repo, "hook", stdin=payload)

    def test_deploy_exits_2_with_the_reason(self):
        r = self.hook("vercel deploy --prod")
        self.assertEqual(r.returncode, 2)
        self.assertIn("CLI deploy", r.stderr)

    def test_push_prints_the_ask_decision_and_exits_0(self):
        r = self.hook("git push origin master")
        self.assertEqual(r.returncode, 0)
        out = json.loads(r.stdout)["hookSpecificOutput"]
        self.assertEqual((out["hookEventName"], out["permissionDecision"]), ("PreToolUse", "ask"))
        self.assertIn("git push", out["permissionDecisionReason"])

    def test_a_failed_commit_check_keeps_the_ask_on_the_push(self):
        self.sb.write(self.repo, {".claude/gate.json": json.dumps({"checks": "nope"})})
        r = self.hook("git commit -m x && git push")
        self.assertEqual(r.returncode, 0)
        reason = json.loads(r.stdout)["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("git push", reason)
        self.assertIn("did not run", reason)

    def test_quoted_text_passes(self):
        r = self.hook('echo "vercel deploy and git push"')
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))


if __name__ == "__main__":
    unittest.main()
