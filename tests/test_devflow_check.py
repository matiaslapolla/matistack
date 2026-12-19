import json
import os
import shutil
import unittest
from unittest import mock
from pathlib import Path

from devflow_helpers import Sandbox, gate_json

from devflow import check
from devflow.discover import Check


class CheckTests(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()

    def test_failing_lint_exits_1_in_10_lines_or_less(self):
        repo = self.sb.repo(
            files={
                ".claude/gate.json": gate_json(
                    [
                        ("typecheck", "true"),
                        (
                            "lint",
                            "for i in $(seq 1 49); do echo \"src/f$i.ts:1:1 warning\"; done; echo 'src/a.ts:3:1 no-unused-vars'; exit 1",
                        ),
                        ("test", "echo ran"),
                    ]
                )
            }
        )
        r = self.sb.run(repo, "check")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        lines = r.stdout.splitlines()
        self.assertLessEqual(len(lines), 10)
        self.assertRegex(lines[0], r"^typecheck  ok  \d+\.\ds$")
        self.assertIn("lint  FAIL (exit 1)", r.stdout)
        self.assertIn("src/a.ts:3:1 no-unused-vars", r.stdout)
        self.assertNotIn("ran", r.stdout)
        self.assertIn("diff-check  ok", r.stdout)

    def test_all_pass_exits_0(self):
        repo = self.sb.repo(files={".claude/gate.json": gate_json([("lint", "echo noisy")])})
        r = self.sb.run(repo, "check")
        self.assertEqual(r.returncode, 0)
        self.assertNotIn("noisy", r.stdout)

    def test_no_checks_exits_0_with_a_note(self):
        repo = self.sb.repo(files={"README.md": "x\n"})
        r = self.sb.run(repo, "check")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout, f"check: no checks found in {repo}\n")

    def test_empty_gate_json_turns_checks_off(self):
        repo = self.sb.repo(files={".claude/gate.json": gate_json([]), "tests/test_x.py": ""})
        self.assertIn("no checks found", self.sb.run(repo, "check").stdout)

    def test_tail_is_last_6_lines_and_the_log_has_all(self):
        repo = self.sb.repo(files={".claude/gate.json": gate_json([("test", "seq 1 100; exit 3")])})
        out = self.sb.run(repo, "check").stdout
        self.assertEqual(out.splitlines()[1:7], [str(i) for i in range(95, 101)])
        log = out.splitlines()[0].split("  log ")[1]
        self.assertIn("\n1\n", Path(log).read_text())

    def test_timeout_fails(self):
        repo = self.sb.repo(files={".claude/gate.json": gate_json([("slow", "sleep 5")])})
        r = self.sb.run(repo, "check", "--timeout", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("slow  FAIL (timeout)", r.stdout)

    def test_diff_check_sees_uncommitted_whitespace(self):
        repo = self.sb.repo(files={".claude/gate.json": gate_json([("lint", "true")])})
        (repo / "a.txt").write_text("trailing   \n")
        self.sb.git(repo, "add", "a.txt")
        r = self.sb.run(repo, "check")
        self.assertEqual(r.returncode, 1)
        self.assertIn("diff-check  FAIL", r.stdout)

    def test_branch_diff_check_uses_merge_base(self):
        repo = self.sb.repo(files={".claude/gate.json": gate_json([("lint", "true")])})
        self.sb.git(repo, "checkout", "-q", "-b", "feat")
        self.sb.commit(repo, {"b.txt": "x \n"})
        self.assertIn("diff-check  FAIL", self.sb.run(repo, "check").stdout)

    def test_merge_in_progress_diff_check_ignores_the_merged_branch(self):
        repo = self.sb.repo(files={".claude/gate.json": gate_json([("lint", "true")])})
        self.sb.git(repo, "checkout", "-q", "-b", "feat")
        self.sb.commit(repo, {"b.txt": "b\n"})
        self.sb.git(repo, "checkout", "-q", "master")
        self.sb.commit(repo, {"c.txt": "c \n"})
        self.sb.git(repo, "checkout", "-q", "feat")
        self.sb.git(repo, "merge", "--no-ff", "--no-commit", "master")
        r = self.sb.run(repo, "check")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("diff-check  ok", r.stdout)

    def test_devflow_base_config_picks_the_pr_base(self):
        repo = self.sb.repo(files={".claude/gate.json": gate_json([("lint", "true")])})
        self.sb.git(repo, "checkout", "-q", "-b", "development")
        self.sb.commit(repo, {"c.txt": "c \n"})
        self.sb.git(repo, "checkout", "-q", "-b", "feat")
        self.sb.commit(repo, {"b.txt": "b\n"})
        self.assertIn("diff-check  FAIL", self.sb.run(repo, "check").stdout)
        self.sb.git(repo, "config", "devflow.base", "development")
        self.assertIn("diff-check  ok", self.sb.run(repo, "check").stdout)

    def test_local_gate_json_is_shared_by_worktrees_and_gets_the_base(self):
        repo = self.sb.repo()
        local = repo / ".git" / "devflow" / "gate.json"
        local.parent.mkdir(parents=True)
        local.write_text(gate_json([("base", 'test "$DEVFLOW_BASE" = "$(git rev-parse master)"')]))
        wt = self.sb.tmp / "wt"
        self.sb.git(repo, "worktree", "add", "-q", "-b", "feat", str(wt))
        r = self.sb.run(wt, "check")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("base  ok", r.stdout)

    def test_bad_gate_json_is_an_error(self):
        repo = self.sb.repo(files={".claude/gate.json": json.dumps({"checks": "nope"})})
        r = self.sb.run(repo, "check")
        self.assertEqual(r.returncode, 2)
        self.assertIn("gate.json", r.stderr)

    def test_fast_skips_build(self):
        repo = self.sb.repo(files={"Makefile": "lint:\n\ttrue\nbuild:\n\tfalse\n"})
        self.assertEqual(self.sb.run(repo, "check").returncode, 1)
        r = self.sb.run(repo, "check", "--fast")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertNotIn("build", r.stdout)


class AffectedTestsTests(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()

    def node(self, test_script: str, lock: str) -> list[str]:
        repo = self.sb.repo(
            name=f"r{len(list(self.sb.tmp.iterdir()))}",
            files={"package.json": json.dumps({"scripts": {"test": test_script, "build": "next build"}}), lock: ""},
        )
        return [c.cmd for c in check.plan(repo, fast=True)]

    def test_plain_vitest_uses_changed_mode(self):
        self.assertEqual(self.node("vitest", "pnpm-lock.yaml")[0], "CI=1 pnpm exec vitest run --changed")
        self.assertEqual(self.node("vitest run", "package-lock.json")[0], "CI=1 npx --no-install vitest run --changed")

    def test_plain_jest_uses_only_changed(self):
        self.assertEqual(self.node("jest", "yarn.lock")[0], "CI=1 yarn jest --onlyChanged")

    def test_other_test_scripts_run_in_full(self):
        self.assertEqual(self.node("vitest --config x.ts", "pnpm-lock.yaml")[0], "CI=1 pnpm run test")
        self.assertEqual(self.node("node --test", "pnpm-lock.yaml")[0], "CI=1 pnpm run test")

    def test_full_mode_keeps_the_script(self):
        repo = self.sb.repo(files={"package.json": json.dumps({"scripts": {"test": "vitest"}})})
        self.assertEqual([c.cmd for c in check.plan(repo, fast=False)][0], "CI=1 npm run test")

    def test_coetus_map_replaces_the_test_check_in_fast_mode(self):
        repo = self.sb.repo(
            files={
                "coetus.toml": "version = 1\n",
                ".claude/gate.json": gate_json([("lint", "true"), ("test", "pnpm -r test"), ("build", "true")]),
            }
        )
        self.sb.tool("coetus", "echo coetus ran")
        with mock.patch.dict(os.environ, {"PATH": self.sb.env["PATH"]}):
            self.assertEqual(
                [(c.name, c.cmd) for c in check.plan(repo, fast=True)][:3],
                [("lint", "true"), ("test (coetus)", "coetus run"), ("build", "true")],
            )
            self.assertIn(("test", "pnpm -r test"), [(c.name, c.cmd) for c in check.plan(repo, fast=False)])

    def test_coetus_map_without_coetus_keeps_the_test_check(self):
        repo = self.sb.repo(
            files={"coetus.toml": "version = 1\n", ".claude/gate.json": gate_json([("test", "pnpm -r test")])}
        )
        with mock.patch("shutil.which", return_value=None):
            self.assertEqual(check.plan(repo, fast=True)[0].cmd, "pnpm -r test")

    def test_coetus_failure_fails_the_check(self):
        repo = self.sb.repo(files={"coetus.toml": "version = 1\n", ".claude/gate.json": gate_json([("test", "true")])})
        self.sb.tool("coetus", "echo 'FAIL a.test.ts:3  ranks'; exit 1")
        r = self.sb.run(repo, "check", "--fast")
        self.assertEqual(r.returncode, 1)
        self.assertIn("test (coetus)  FAIL (exit 1)", r.stdout)
        self.assertIn("FAIL a.test.ts:3  ranks", r.stdout)

    def workspace(self, name="repo") -> Path:
        return self.sb.repo(
            name=name,
            files={
                "package.json": json.dumps({"scripts": {"test": "pnpm -r test"}}),
                "pnpm-lock.yaml": "",
                "pnpm-workspace.yaml": "packages: ['packages/*']\n",
                "packages/a/src/x.ts": "1\n",
                "docs/notes.md": "a\n",
            },
        )

    def test_pnpm_workspace_tests_the_changed_packages_one_at_a_time(self):
        repo = self.workspace()
        self.sb.write(repo, {"packages/a/src/x.ts": "2\n", "docs/notes.md": "b\n"})
        self.assertEqual(
            check.plan(repo, fast=True)[0],
            Check(
                "test (changed packages)",
                f'CI=1 pnpm -r --workspace-concurrency=1 --filter "...[{check.base(repo)}]" --filter "!{{.}}" test',
            ),
        )

    def test_pnpm_workspace_root_file_tests_every_package_one_at_a_time(self):
        for root_file in ("pnpm-lock.yaml", "tsconfig.base.json", "vitest.config.ts"):
            with self.subTest(root_file):
                repo = self.workspace(name=root_file)
                self.sb.write(repo, {root_file: "changed\n"})
                self.sb.git(repo, "add", root_file)
                self.assertEqual(
                    check.plan(repo, fast=True)[0],
                    Check("test (all packages)", "CI=1 pnpm -r --workspace-concurrency=1 test"),
                )

    def test_pnpm_workspace_with_if_present_tests_the_changed_packages(self):
        repo = self.sb.repo(
            name="ifp",
            files={
                "package.json": json.dumps({"scripts": {"test": "pnpm -r --if-present test"}}),
                "pnpm-lock.yaml": "",
                "packages/a/src/x.ts": "1\n",
            },
        )
        self.sb.write(repo, {"packages/a/src/x.ts": "2\n"})
        self.assertEqual(
            check.plan(repo, fast=True)[0],
            Check(
                "test (changed packages)",
                f'CI=1 pnpm -r --if-present --workspace-concurrency=1 --filter "...[{check.base(repo)}]" '
                '--filter "!{.}" test',
            ),
        )

    def test_pnpm_recursive_scripts(self):
        for script, want in (
            ("pnpm -r test", True),
            ("pnpm --recursive run test", True),
            ("pnpm -r --if-present test", True),
            ("pnpm test", False),
            ("pnpm -r --parallel test", False),
            ("pnpm -r test --coverage", False),
        ):
            with self.subTest(script):
                self.assertIs(check.pnpm_recursive(script), want)

    def test_non_node_test_unchanged(self):
        c = Check("test", "pytest -q")
        self.assertIs(check.affected_tests(self.sb.tmp, c), c)


@unittest.skipUnless(shutil.which("cargo"), "cargo is not installed")
class CargoTestsTests(unittest.TestCase):
    """A workspace of three crates: `b` depends on `a`, and `c` stands alone."""

    def setUp(self):
        self.sb = Sandbox()
        crate = '[package]\nname = "{0}"\nversion = "0.1.0"\nedition = "2021"\n[dependencies]\n{1}'
        self.repo = self.sb.repo(
            files={
                "Cargo.toml": '[workspace]\nmembers = ["crates/*"]\nresolver = "2"\n',
                "crates/a/Cargo.toml": crate.format("a", ""),
                "crates/a/src/lib.rs": "",
                "crates/b/Cargo.toml": crate.format("b", 'a = { path = "../a" }\n'),
                "crates/b/src/lib.rs": "",
                "crates/c/Cargo.toml": crate.format("c", ""),
                "crates/c/src/lib.rs": "",
                "docs/notes.md": "a\n",
            }
        )

    def cargo_test(self) -> Check | None:
        return next((c for c in check.plan(self.repo, fast=True) if c.name.startswith("cargo test")), None)

    def test_a_changed_crate_tests_it_and_its_users(self):
        self.sb.write(self.repo, {"crates/a/src/lib.rs": "pub fn f() {}\n"})
        self.assertEqual(self.cargo_test(), Check("cargo test (changed crates)", "cargo test -p a -p b"))

    def test_a_crate_with_no_users_tests_alone(self):
        self.sb.write(self.repo, {"crates/c/src/lib.rs": "pub fn f() {}\n"})
        self.assertEqual(self.cargo_test(), Check("cargo test (changed crates)", "cargo test -p c"))

    def test_earlier_commits_of_the_branch_are_not_tested_again(self):
        self.sb.git(self.repo, "checkout", "-qb", "feature")
        self.sb.commit(
            self.repo,
            {
                "Cargo.toml": '[workspace]\nmembers = ["crates/*"]\nresolver = "2"\n\n',
                "crates/a/src/lib.rs": "pub fn f() {}\n",
            },
        )
        self.sb.write(self.repo, {"crates/c/src/lib.rs": "pub fn f() {}\n"})
        self.sb.git(self.repo, "add", "-A")
        self.assertEqual(self.cargo_test(), Check("cargo test (changed crates)", "cargo test -p c"))

    def test_no_changed_crate_skips_cargo_test(self):
        self.sb.write(self.repo, {"docs/notes.md": "b\n"})
        self.assertIsNone(self.cargo_test())
        self.assertIn("clippy", [c.name for c in check.plan(self.repo, fast=True)])

    def test_a_root_cargo_file_tests_the_workspace(self):
        self.sb.write(self.repo, {"Cargo.toml": '[workspace]\nmembers = ["crates/*"]\nresolver = "2"\n\n'})
        self.assertEqual(self.cargo_test(), Check("cargo test", "cargo test"))

    def test_full_mode_tests_the_workspace(self):
        self.sb.write(self.repo, {"crates/c/src/lib.rs": "pub fn f() {}\n"})
        self.assertIn(Check("cargo test", "cargo test"), check.plan(self.repo, fast=False))


if __name__ == "__main__":
    unittest.main()
