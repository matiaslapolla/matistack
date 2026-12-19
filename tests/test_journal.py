import shutil
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import journal  # noqa: E402

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "journal"


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def backdate(path: Path, seconds: float):
    t = time.time() - seconds
    os.utime(path, (t, t))


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        git(self.repo, "config", "user.email", "t@t")
        git(self.repo, "config", "user.name", "t")
        (self.repo / "a.txt").write_text("a")
        git(self.repo, "add", ".")
        subprocess.run(
            ["git", "commit", "-qm", "init"],
            cwd=self.repo,
            check=True,
            env={**os.environ, "GIT_COMMITTER_DATE": "2020-01-01T00:00:00"},
        )
        backdate(self.repo / "a.txt", 3600)
        self.cache = self.tmp / "cache"
        self.payload = {"session_id": "s1", "cwd": str(self.repo)}
        self.journal = self.repo / ".claude" / "JOURNAL.md"

    def commit(self, name="a.txt", text="changed"):
        (self.repo / name).write_text(text)
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", name)

    def start(self):
        return journal.session_start(self.payload, self.cache)

    def write_journal(self, log_entries: int):
        self.journal.parent.mkdir(exist_ok=True)
        log = [f"09-{i:02d} 10:00 — entry {i}" for i in range(log_entries)]
        self.journal.write_text("<!-- v1 -->\n## HEAD\nnext: do x\n\n## LOG\n" + "\n".join(log) + "\n")

    def test_outside_git_does_nothing(self):
        p = {"session_id": "s", "cwd": str(self.tmp)}
        self.assertEqual(journal.session_start(p, self.cache), "")
        self.assertIsNone(journal.stop(p, self.cache))

    def test_start_injects_head_and_newest_log_entries(self):
        self.write_journal(12)
        out = self.start()
        self.assertIn("next: do x", out)
        self.assertIn("entry 7", out)
        self.assertNotIn("entry 8", out)

    def test_start_trims_log_to_newest_entries(self):
        self.write_journal(40)
        self.start()
        text = self.journal.read_text()
        self.assertIn("entry 29", text)
        self.assertNotIn("entry 30", text)

    def test_conversation_only_never_blocks(self):
        self.start()
        self.assertIsNone(journal.stop(self.payload, self.cache))

    def test_preexisting_dirty_tree_does_not_block(self):
        (self.repo / "old.txt").write_text("x")
        backdate(self.repo / "old.txt", 600)
        self.start()
        self.assertIsNone(journal.stop(self.payload, self.cache))

    def test_uncommitted_edits_never_block(self):
        self.start()
        (self.cache / "s1.start").write_text(str(time.time() - 5))
        (self.repo / "a.txt").write_text("changed")
        (self.repo / "new.txt").write_text("n")
        self.assertIsNone(journal.stop(self.payload, self.cache))

    def test_commit_without_journal_creates_it_from_the_template(self):
        self.start()
        (self.cache / "s1.start").write_text(str(time.time() - 5))
        self.commit()
        reason = journal.stop(self.payload, self.cache)
        self.assertIn("created the file from the template", reason)
        head, log = self.sections()
        self.assertIn("next: <one concrete action, doable now>", head)
        self.assertEqual(len(log), 1)
        self.assertRegex(log[0], r"^\d\d-\d\d \d\d:\d\d [0-9a-f]{7,} a\.txt$")

    def sections(self):
        text = self.journal.read_text()
        head, _, log = text.partition("## LOG\n")
        return head, [l for l in log.splitlines() if l.strip()]

    def short(self):
        return subprocess.run(
            ["git", "log", "-1", "--format=%h"], cwd=self.repo, capture_output=True, text=True
        ).stdout.strip()

    def test_stop_writes_the_log_line_without_a_model_turn(self):
        self.write_journal(2)
        self.start()
        (self.cache / "s1.start").write_text(str(time.time() - 5))
        backdate(self.journal, 10)
        self.commit("b.txt", "b")
        reason = journal.stop(self.payload, self.cache)
        self.assertIn("already wrote the LOG lines", reason)
        self.assertIn("Rewrite HEAD only", reason)
        _, log = self.sections()
        ct = int(
            subprocess.run(["git", "log", "-1", "--format=%ct"], cwd=self.repo, capture_output=True, text=True).stdout
        )
        self.assertEqual(log[0], f"{time.strftime('%m-%d %H:%M', time.localtime(ct))} {self.short()} b.txt")
        self.assertEqual(log[1:], ["09-00 10:00 — entry 0", "09-01 10:00 — entry 1"])
        self.assertIn("next: do x", self.journal.read_text())

    def test_each_new_commit_gets_a_line_newest_first_and_old_ones_none(self):
        self.write_journal(0)
        self.start()
        (self.cache / "s1.start").write_text(str(time.time() - 5))
        backdate(self.journal, 10)
        self.commit("b.txt", "b")
        self.commit("c.txt", "c")
        journal.stop(self.payload, self.cache)
        _, log = self.sections()
        self.assertEqual([l.split(maxsplit=3)[3] for l in log], ["c.txt", "b.txt"])

    def test_a_line_already_in_log_is_not_written_twice(self):
        self.write_journal(0)
        self.start()
        (self.cache / "s1.start").write_text(str(time.time() - 5))
        backdate(self.journal, 10)
        self.commit("b.txt", "b")
        text = self.journal.read_text() + f"10-24 09:00 {self.short()} written by the model\n"
        self.journal.write_text(text)
        backdate(self.journal, 10)
        journal.stop(self.payload, self.cache)
        _, log = self.sections()
        self.assertEqual(log, [f"10-24 09:00 {self.short()} written by the model"])

    def test_log_line_keeps_log_keep(self):
        self.write_journal(journal.LOG_KEEP)
        self.start()
        (self.cache / "s1.start").write_text(str(time.time() - 5))
        backdate(self.journal, 10)
        self.commit("b.txt", "b")
        journal.stop(self.payload, self.cache)
        _, log = self.sections()
        self.assertEqual(len(log), journal.LOG_KEEP)
        self.assertTrue(log[0].endswith(" b.txt"))

    def test_journal_without_log_section_gets_one(self):
        self.journal.parent.mkdir(exist_ok=True)
        self.journal.write_text("## HEAD\nnext: x\n")
        self.start()
        (self.cache / "s1.start").write_text(str(time.time() - 5))
        backdate(self.journal, 10)
        self.commit("b.txt", "b")
        journal.stop(self.payload, self.cache)
        _, log = self.sections()
        self.assertEqual(len(log), 1)

    def session(self):
        self.write_journal(0)
        self.start()
        (self.cache / "s1.start").write_text(str(time.time() - 5))
        backdate(self.journal, 10)

    def subjects(self):
        return [l.split(maxsplit=3)[3] for l in self.sections()[1]]

    def test_amend_replaces_the_line_of_the_old_commit(self):
        self.session()
        self.commit("b.txt", "b")
        journal.stop(self.payload, self.cache)
        git(self.repo, "commit", "-q", "--amend", "-m", "b amended")
        self.assertIsNotNone(journal.stop(self.payload, self.cache))
        self.assertEqual(self.subjects(), ["b amended"])

    def test_commits_by_others_and_old_author_dates_are_not_logged(self):
        self.session()
        (self.repo / "u.txt").write_text("u")
        git(self.repo, "add", ".")
        subprocess.run(
            ["git", "commit", "-qm", "upstream"],
            cwd=self.repo,
            check=True,
            env={**os.environ, "GIT_AUTHOR_EMAIL": "someone@else"},
        )
        (self.repo / "o.txt").write_text("o")
        git(self.repo, "add", ".")
        subprocess.run(
            ["git", "commit", "-qm", "rebased old work"],
            cwd=self.repo,
            check=True,
            env={**os.environ, "GIT_AUTHOR_DATE": "2020-01-02T00:00:00"},
        )
        self.assertIsNotNone(journal.stop(self.payload, self.cache))
        self.assertEqual(self.subjects(), [])

    def test_journal_edit_after_the_commit_still_gets_the_line_without_a_block(self):
        self.session()
        self.commit("b.txt", "b")
        backdate(self.journal, -5)
        self.assertIsNone(journal.stop(self.payload, self.cache))
        self.assertEqual(self.subjects(), ["b.txt"])

    def test_branch_switch_keeps_lines_of_commits_on_other_branches(self):
        self.session()
        git(self.repo, "checkout", "-q", "-b", "x")
        self.commit("b.txt", "b")
        journal.stop(self.payload, self.cache)
        git(self.repo, "checkout", "-q", "-")
        journal.stop(self.payload, self.cache)
        self.assertEqual(self.subjects(), ["b.txt"])

    def test_no_change_does_not_rewrite_the_journal(self):
        self.session()
        self.commit("b.txt", "b")
        journal.stop(self.payload, self.cache)
        backdate(self.journal, 100)
        before = self.journal.stat().st_mtime
        journal.stop(self.payload, self.cache)
        self.assertEqual(self.journal.stat().st_mtime, before)

    def test_blocked_sha_writes_nothing_more(self):
        self.write_journal(0)
        self.start()
        (self.cache / "s1.start").write_text(str(time.time() - 5))
        backdate(self.journal, 10)
        self.commit("b.txt", "b")
        journal.stop(self.payload, self.cache)
        before = self.journal.read_text()
        self.assertIsNone(journal.stop(self.payload, self.cache))
        self.assertEqual(self.journal.read_text(), before)

    def test_commit_in_same_second_as_journal_blocks(self):
        self.write_journal(1)
        self.start()
        (self.cache / "s1.start").write_text(str(time.time() - 5))
        self.commit()
        ct = int(
            subprocess.run(["git", "log", "-1", "--format=%ct"], cwd=self.repo, capture_output=True, text=True).stdout
        )
        os.utime(self.journal, (ct + 0.5, ct + 0.5))
        self.assertIsNotNone(journal.stop(self.payload, self.cache))

    def test_same_commit_blocks_once(self):
        self.start()
        (self.cache / "s1.start").write_text(str(time.time() - 5))
        self.commit()
        self.assertIsNotNone(journal.stop(self.payload, self.cache))
        self.assertIsNone(journal.stop(self.payload, self.cache))
        self.commit("b.txt", "b")
        self.assertIsNotNone(journal.stop(self.payload, self.cache))

    def test_updated_journal_clears_staleness(self):
        self.write_journal(1)
        self.start()
        (self.cache / "s1.start").write_text(str(time.time() - 5))
        backdate(self.journal, 10)
        self.commit()
        reason = journal.stop(self.payload, self.cache)
        self.assertIsNotNone(reason)
        self.assertNotIn("template", reason)
        (self.cache / "s1.blocked").unlink()
        backdate(self.journal, -5)
        self.assertIsNone(journal.stop(self.payload, self.cache))

    def test_compact_keeps_session_baseline(self):
        self.start()
        (self.cache / "s1.start").write_text(str(time.time() - 5))
        self.commit()
        self.start()
        self.assertIsNotNone(journal.stop(self.payload, self.cache))

    def test_stop_hook_active_never_blocks(self):
        self.start()
        (self.cache / "s1.start").write_text(str(time.time() - 5))
        self.commit()
        self.assertIsNone(journal.stop({**self.payload, "stop_hook_active": True}, self.cache))

    def test_injection_respects_cap_on_line_boundary(self):
        self.journal.parent.mkdir(exist_ok=True)
        self.journal.write_text("## HEAD\n" + ("x" * 999 + "\n") * 10 + "## LOG\n")
        out = self.start()
        self.assertLessEqual(len(out), journal.INJECT_CAP)
        self.assertTrue(out.endswith("x\n"))

    def test_cli_blocks_with_exit_2(self):
        cache = self.tmp / "claude-journal"
        cache.mkdir()
        (cache / "s1.start").write_text(str(time.time() - 5))
        self.commit()
        r = subprocess.run(
            [sys.executable, str(SCRIPT), "stop"],
            input=json.dumps(self.payload),
            text=True,
            capture_output=True,
            env={**os.environ, "XDG_CACHE_HOME": str(self.tmp)},
        )
        self.assertEqual(r.returncode, 2)
        self.assertIn("JOURNAL.md", r.stderr)


if __name__ == "__main__":
    unittest.main()
