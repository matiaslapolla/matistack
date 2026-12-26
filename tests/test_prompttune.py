import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import prompttune  # noqa: E402

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "prompttune"


class PromptTuneTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.cache, self.state, self.bin = self.tmp / "cache", self.tmp / "state", self.tmp / "bin"
        self.bin.mkdir()
        self.settings = self.tmp / "settings.json"
        self.settings.write_text(json.dumps({"model": "fable"}))
        self.calls = self.tmp / "calls"
        self.clip = self.tmp / "clip"
        self.stdin = self.tmp / "stdin"
        self.fake("claude", f'printf "%s\\n" "$@" >> "{self.calls}"; cat > "{self.stdin}"; echo "REWRITTEN"')
        self.fake("wl-copy", f'cat > "{self.clip}"')
        env = {"PATH": f"{self.bin}:/usr/bin:/bin", "HOME": str(self.tmp)}
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def fake(self, name, body):
        path = self.bin / name
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(path.stat().st_mode | stat.S_IEXEC)

    def tune(self, prompt):
        out = prompttune.tune({"session_id": "s1", "prompt": prompt}, self.cache, self.settings)
        return json.loads(out) if out else None

    def test_prompt_without_prefix_gives_no_output_and_no_model_call(self):
        self.assertIsNone(self.tune("fix the login bug"))
        self.assertIsNone(self.tune("a ++ in the middle"))
        self.assertIsNone(self.tune("++   "))
        self.assertFalse(self.calls.exists())

    def test_prefixed_prompt_is_blocked_with_the_rewrite_and_copied(self):
        out = self.tune("++ fix the login bug")
        self.assertEqual(out["decision"], "block")
        self.assertIn("REWRITTEN", out["reason"])
        self.assertIn("wl-copy", out["reason"])
        self.assertEqual(self.clip.read_text(), "REWRITTEN")
        args = self.calls.read_text().splitlines()
        self.assertEqual(self.stdin.read_text(), "fix the login bug")
        self.assertNotIn("fix the login bug", args)
        for flag in ("--tools", "--strict-mcp-config", "--disable-slash-commands", "--setting-sources"):
            self.assertIn(flag, args)
        self.assertEqual(args[args.index("--model") + 1], "sonnet")

    def test_rewriter_model_comes_from_the_environment(self):
        with mock.patch.dict(os.environ, {"PROMPTTUNE_MODEL": "haiku"}):
            self.tune("++ x")
        args = self.calls.read_text().splitlines()
        self.assertEqual(args[args.index("--model") + 1], "haiku")

    def test_prompt_that_looks_like_an_option_or_has_bad_characters_is_still_rewritten(self):
        for prompt in ("++ --version", "++ - fix login", "++ fix \ud83d", "++ a\x00b"):
            out = self.tune(prompt)
            self.assertIn("REWRITTEN", out["reason"], prompt)
        self.assertNotIn("--version", self.calls.read_text().splitlines())

    def test_active_marker_stops_the_hook(self):
        with mock.patch.dict(os.environ, {prompttune.ACTIVE: "1"}):
            self.assertIsNone(self.tune("++ fix the login bug"))
        self.assertFalse(self.calls.exists())

    def test_child_gets_the_active_marker(self):
        self.fake("claude", f'echo "${prompttune.ACTIVE}" > "{self.calls}"; echo ok')
        self.tune("++ x")
        self.assertEqual(self.calls.read_text().strip(), "1")

    def test_model_comes_from_cache_then_transcript_then_settings(self):
        payload = {"session_id": "s1"}
        self.assertEqual(prompttune.session_model(payload, self.cache, self.settings), "fable")
        transcript = self.tmp / "t.jsonl"
        rows = [
            {"type": "assistant", "message": {"model": "claude-opus-5-5"}},
            {"type": "user", "message": {"content": "hi"}},
            "not json",
            [1, 2],
        ]
        text = "\n".join(r if isinstance(r, str) else json.dumps(r) for r in rows)
        transcript.write_bytes(text.encode() + b"\n\xff\xfe not utf-8")
        payload["transcript_path"] = str(transcript)
        self.assertEqual(prompttune.session_model(payload, self.cache, self.settings), "claude-opus-5-5")
        prompttune.remember({"session_id": "s1", "to_model": "claude-haiku-5-5"}, self.cache, self.state)
        self.assertEqual(prompttune.session_model(payload, self.cache, self.settings), "claude-haiku-5-5")

    def test_profile_by_id_prefix_then_family_then_shared_only(self):
        shared = json.loads(prompttune.PROFILES.read_text())["all"]
        write, remove = prompttune.guidance("claude-fable-5-2[1m]")
        self.assertTrue(any("approved" in line for line in write))
        self.assertTrue(any("never" in line for line in remove))
        self.assertTrue(any("completion condition" in line for line in prompttune.guidance("opus")[0]))
        self.assertEqual(prompttune.guidance("some-other-model"), (shared["write"], shared["remove"]))
        self.assertEqual(prompttune.guidance(""), (shared["write"], shared["remove"]))

    def test_family_alias_gets_the_newest_profile(self):
        self.assertEqual(prompttune.guidance("opus"), prompttune.guidance("claude-opus-5-6"))
        self.assertEqual(prompttune.guidance("sonnet"), prompttune.guidance("claude-sonnet-5-6"))
        self.assertNotEqual(prompttune.guidance("claude-opus-5-5"), prompttune.guidance("claude-opus-5-6"))

    def test_new_model_reminds_once_at_session_start(self):
        first = prompttune.remember({"session_id": "s1", "model": "claude-fable-5-2"}, self.cache, self.state)
        self.assertIn("/doctor prompt-audit", json.loads(first)["systemMessage"])
        again = prompttune.remember({"session_id": "s2", "model": "claude-fable-5-2"}, self.cache, self.state)
        self.assertEqual(again, "")
        self.assertEqual(prompttune.remember({"session_id": "s3"}, self.cache, self.state), "")

    def test_model_switch_stores_the_model_and_leaves_the_reminder_to_the_next_session(self):
        switch = prompttune.remember({"session_id": "s1", "to_model": "claude-opus-5-5"}, self.cache, self.state)
        self.assertEqual(switch, "")
        self.assertEqual((self.cache / "s1.model").read_text(), "claude-opus-5-5")

    def test_old_session_files_are_removed(self):
        self.cache.mkdir()
        old = self.cache / "old.model"
        old.write_text("claude-opus-5-5")
        long_ago = time.time() - (prompttune.CACHE_DAYS + 1) * 86400
        os.utime(old, (long_ago, long_ago))
        prompttune.remember({"session_id": "s1", "model": "claude-fable-5-2"}, self.cache, self.state)
        self.assertEqual([f.name for f in self.cache.iterdir()], ["s1.model"])
        start = prompttune.remember({"session_id": "s2", "model": "claude-opus-5-5"}, self.cache, self.state)
        self.assertIn("claude-opus-5-5", json.loads(start)["systemMessage"])

    def test_failed_rewriter_blocks_with_the_error_and_copies_nothing(self):
        self.fake("claude", "echo boom >&2; exit 3")
        out = self.tune("++ fix the login bug")
        self.assertEqual(out["decision"], "block")
        self.assertIn("boom", out["reason"])
        self.assertIn("without `++`", out["reason"])
        self.assertFalse(self.clip.exists())

    def test_cli_reads_the_payload_from_stdin(self):
        env = {**os.environ, "XDG_CACHE_HOME": str(self.cache), "XDG_STATE_HOME": str(self.state)}

        def cli(event, stdin):
            run = subprocess.run(
                [sys.executable, str(SCRIPT), event], input=stdin, capture_output=True, text=True, env=env
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            return run.stdout

        self.assertIn(
            "REWRITTEN", json.loads(cli("prompt", json.dumps({"session_id": "s1", "prompt": "++ hola"})))["reason"]
        )
        self.assertEqual(cli("prompt", json.dumps({"session_id": "s1", "prompt": "hola"})), "")
        self.assertEqual(cli("model", "not json"), "")


if __name__ == "__main__":
    unittest.main()
