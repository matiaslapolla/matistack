import fcntl
import json
import unittest

from devflow_helpers import Sandbox


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()
        self.state = self.sb.tmp / "state"
        self.sb.env["XDG_STATE_HOME"] = str(self.state)
        self.store = self.state / "devflow" / "queue"
        self.repo = self.sb.repo(files={".gitignore": ".worktrees/\n", "a.txt": "a\n"})

    def q(self, cwd, *args):
        return self.sb.run(cwd, "queue", *args)

    def jobs(self):
        return [json.loads(line) for line in (self.store / "jobs.jsonl").read_text().splitlines()]

    def test_add_from_a_worktree_records_the_primary_checkout_and_the_branch_once(self):
        self.assertEqual(self.sb.run(self.repo, "wt", "new", "feat", "--no-install").returncode, 0)
        wt = self.repo / ".worktrees" / "feat"
        r = self.q(wt, "add", "--why", "w", "--", "echo", "hi")
        self.assertEqual(r.returncode, 0, r.stderr)
        again = self.q(wt, "add", "--why", "w", "--", "echo", "hi")
        self.assertIn("already queued", again.stdout)
        [job] = self.jobs()
        self.assertEqual((job["repo"], job["branch"], job["cmd"]), (str(self.repo), "feat", "echo hi"))

    def test_list_shows_the_repo_of_the_cwd_and_all_shows_every_repo(self):
        other = self.sb.repo("other")
        self.q(self.repo, "add", "--why", "w", "--", "echo one")
        self.q(other, "add", "--why", "w", "--", "echo two")
        mine = self.q(self.repo, "list").stdout
        self.assertIn("echo one", mine)
        self.assertNotIn("echo two", mine)
        both = self.q(self.repo, "list", "--all").stdout
        self.assertIn("echo one", both)
        self.assertIn("echo two", both)

    def test_run_goes_in_kind_order_logs_and_a_failed_check_skips_the_rest(self):
        self.q(self.repo, "add", "--kind", "test", "--why", "w", "--", "echo test >> order.log")
        self.q(self.repo, "add", "--kind", "check", "--why", "w", "--", "echo check >> order.log; exit 3")
        r = self.q(self.repo, "run")
        self.assertEqual(r.returncode, 1)
        self.assertEqual((self.repo / "order.log").read_text(), "check\n")
        status = {j["kind"]: j["status"] for j in self.jobs()}
        self.assertEqual(status, {"check": "fail", "test": "skipped"})
        self.assertTrue((self.store / "logs" / "2.log").is_file())

    def test_run_passes_and_keeps_going(self):
        self.q(self.repo, "add", "--kind", "check", "--why", "w", "--", "exit 1")
        self.q(self.repo, "add", "--why", "w", "--", "true")
        r = self.q(self.repo, "run", "--keep-going")
        self.assertEqual(r.returncode, 1)
        self.assertEqual([j["status"] for j in self.jobs()], ["fail", "pass"])

    def test_run_refuses_a_dirty_primary_checkout_and_keeps_the_jobs_pending(self):
        self.q(self.repo, "add", "--why", "w", "--", "true")
        (self.repo / "a.txt").write_text("changed\n")
        r = self.q(self.repo, "run")
        self.assertEqual(r.returncode, 1)
        self.assertIn("uncommitted changes", r.stdout)
        self.assertEqual(self.jobs()[0]["status"], "pending")

    def test_run_refuses_a_checkout_off_its_default_branch(self):
        self.q(self.repo, "add", "--why", "w", "--", "true")
        self.sb.git(self.repo, "switch", "-qc", "side")
        r = self.q(self.repo, "run")
        self.assertIn("is not on master", r.stdout)
        self.assertEqual(self.jobs()[0]["status"], "pending")

    def test_a_second_run_while_the_lock_is_held_exits_1(self):
        self.q(self.repo, "add", "--why", "w", "--", "true")
        self.store.mkdir(parents=True, exist_ok=True)
        with (self.store / "run.lock").open("a+") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            r = self.q(self.repo, "run")
        self.assertEqual(r.returncode, 1)
        self.assertIn("in progress", r.stdout)
        self.assertEqual(self.jobs()[0]["status"], "pending")

    def test_gate_off_runs_only_the_formatter_on_commit_checks_and_on_restores(self):
        self.sb.write(self.repo, {"Makefile": "test:\n\texit 1\n"})
        self.assertIn("gate off", self.q(self.repo, "gate", "off").stdout)
        gate = self.repo / ".git" / "devflow" / "gate.json"
        self.assertEqual(json.loads(gate.read_text())["fast"][0]["cmd"], "true")
        self.assertEqual(self.sb.run(self.repo, "check", "--fast").returncode, 0)
        self.q(self.repo, "gate", "on")
        self.assertFalse(gate.exists())
        self.assertEqual(self.sb.run(self.repo, "check", "--fast").returncode, 1)

    def test_import_moves_an_old_store(self):
        old = self.repo / ".git" / "devflow" / "queue"
        old.mkdir(parents=True)
        (old / "jobs.jsonl").write_text(
            json.dumps(
                {
                    "id": 7,
                    "branch": "main",
                    "kind": "test",
                    "cmd": "cargo test",
                    "why": "w",
                    "added": "2026-12-04T17:09:56",
                    "status": "pass",
                }
            )
            + "\n"
        )
        (old / "events.log").write_text("2026-12-04T17:10:00 add        id=7\n")
        r = self.q(self.repo, "import", str(old))
        self.assertEqual(r.returncode, 0, r.stderr)
        [job] = self.jobs()
        self.assertEqual((job["id"], job["repo"], job["status"]), (1, str(self.repo), "pass"))
        self.assertIn("id=7", (self.store / "events.log").read_text())
        self.assertFalse((old / "jobs.jsonl").exists())


if __name__ == "__main__":
    unittest.main()
