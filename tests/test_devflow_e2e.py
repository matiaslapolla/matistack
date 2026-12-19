import json
import subprocess
import sys
import unittest
from pathlib import Path

from devflow_helpers import SCRIPT, Sandbox

from devflow import hook

STEP = f"{sys.executable} {SCRIPT} e2e step"
FLOWS = {"tests": ["e2e"], "flows": {"checkout": ["open", "pay", "confirm"], "answer": ["ask", "grade"]}}
CRITERIA = {
    "flows": {
        "checkout": [{"metric": "duration_ms", "scope": "flow", "max": 3000}],
        "answer": [],
    }
}
GREEN = f"""set -e
echo shot > "$E2E_EVIDENCE/cart.png"
{STEP} --flow checkout --step open --status pass --duration-ms 500 --evidence cart.png
{STEP} --flow checkout --step pay --status pass --duration-ms 900 --metric latency_ms=640
{STEP} --flow checkout --step confirm --status pass --duration-ms 300
echo '{{"q":1}}' > "$E2E_EVIDENCE/answer.json"
{STEP} --flow answer --step ask --status pass --duration-ms 50 --evidence answer.json --model claude-haiku-5-5 \
  --metric tokens_in=1200 --metric tokens_out=300
{STEP} --flow answer --step grade --status pass --duration-ms 20 --metric rubric_pass=1
"""


class Base(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()
        self.sb.tool("systemd-run", "exit 1\n")
        self.root = self.sb.repo(
            files={
                "app.py": "def pay():\n    return True\n",
                "e2e/suite.sh": GREEN,
                "verification/flows.json": json.dumps(FLOWS),
                "verification/criteria.json": json.dumps(CRITERIA),
            }
        )

    def suite(self, body: str):
        (self.root / "e2e/suite.sh").write_text(body)

    def criteria(self, data):
        (self.root / "verification/criteria.json").write_text(json.dumps(data))

    def run_e2e(self, *flags, cmd="bash e2e/suite.sh"):
        return self.sb.run(self.root, "e2e", "run", *flags, "--", cmd)

    def report(self, r) -> dict:
        line = next(ln for ln in r.stdout.splitlines() if ln.startswith("data:"))
        return json.loads(Path(line.split(maxsplit=1)[1]).read_text())


class RunTests(Base):
    def test_green_run_writes_both_reports_with_all_fields(self):
        r = self.run_e2e("--env", "staging")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        rep = self.report(r)
        self.assertEqual(rep["verdict"], "pass")
        m = rep["meta"]
        self.assertEqual(m["commit"], self.sb.git(self.root, "rev-parse", "HEAD"))
        self.assertEqual((m["env"], m["branch"], m["repeat"]), ("staging", "master", 1))
        self.assertEqual(m["models"], ["claude-haiku-5-5"])
        for key in ("date", "host", "os", "command", "duration_ms", "criteria_sha", "dirty"):
            self.assertIn(key, m)
        steps = rep["runs"][0]["flows"]["checkout"]["steps"]
        self.assertEqual([s["status"] for s in steps], ["pass"] * 3)
        self.assertEqual(steps[0]["evidence"], ["cart.png"])
        self.assertTrue(rep["criteria"][0]["ok"])
        self.assertEqual(rep["criteria"][0]["value"], 1700)
        self.assertEqual(rep["totals"], {"latency_ms": 640, "tokens_in": 1200, "tokens_out": 300, "rubric_pass": 1})
        md = Path(r.stdout.split("report: ")[1].split()[0]).read_text()
        self.assertIn("**Verdict: PASS**", md)
        self.assertIn("| checkout | pay | pass | 900 ms |", md)
        self.assertIn("duration_ms flow ≤ 3.00 s | 1.70 s | pass", md)
        self.assertEqual((self.root / "verification/reports/.gitignore").read_text(), "*\n")
        self.assertEqual(self.sb.git(self.root, "status", "--porcelain"), "")

    def md(self, r) -> str:
        return Path(r.stdout.split("report: ")[1].split()[0]).read_text()

    def test_markdown_counts_the_evidence_past_the_first_five(self):
        shots = "".join(f'echo s > "$E2E_EVIDENCE/s{i}.png"\n' for i in range(7))
        ev = " ".join(f"--evidence s{i}.png" for i in range(7))
        self.suite(GREEN.replace("--evidence cart.png", ev).replace("set -e\n", "set -e\n" + shots))
        r = self.run_e2e()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("s4.png", self.md(r))
        self.assertIn("and 2 more in the JSON report", self.md(r))

    def test_markdown_shows_the_log_tail_when_the_suite_fails_before_any_step(self):
        self.suite("echo 'build failed: missing module x' >&2\nexit 3\n")
        r = self.run_e2e()
        self.assertEqual(r.returncode, 1)
        md = self.md(r)
        self.assertIn("## Log tail (run 1)", md)
        self.assertIn("build failed: missing module x", md)

    def test_threshold_breach_fails_the_run(self):
        self.criteria({"flows": {"checkout": [{"metric": "duration_ms", "scope": "flow", "max": 1000}], "answer": []}})
        r = self.run_e2e()
        self.assertEqual(r.returncode, 1)
        self.assertFalse(self.report(r)["criteria"][0]["ok"])

    def test_missing_step_is_not_reached_and_names_the_first_failure(self):
        self.suite(GREEN.replace(f"{STEP} --flow checkout --step confirm --status pass --duration-ms 300\n", ""))
        r = self.run_e2e()
        self.assertEqual(r.returncode, 1)
        rep = self.report(r)
        self.assertEqual(rep["runs"][0]["flows"]["checkout"]["steps"][2]["status"], "not reached")
        self.assertIn("first failure `checkout/confirm`", r.stdout)

    def test_unknown_step_and_a_step_reported_twice_fail(self):
        self.suite(
            GREEN + f"{STEP} --flow checkout --step refund --status pass\n"
            f"{STEP} --flow answer --step grade --status pass --metric rubric_pass=1\n"
        )
        rep = self.report(self.run_e2e())
        problems = " ".join(rep["runs"][0]["problems"])
        self.assertIn("unknown step checkout/refund", problems)
        self.assertIn("answer/grade reported more than once", problems)
        self.assertEqual(rep["verdict"], "fail")

    def test_a_flow_without_evidence_fails(self):
        self.suite(GREEN.replace(" --evidence cart.png", ""))
        rep = self.report(self.run_e2e())
        self.assertIn("no evidence", rep["runs"][0]["flows"]["checkout"]["errors"][0])

    def test_listed_evidence_that_does_not_exist_fails_the_step(self):
        self.suite(GREEN.replace("--evidence cart.png", "--evidence gone.png"))
        rep = self.report(self.run_e2e())
        self.assertEqual(rep["runs"][0]["flows"]["checkout"]["steps"][0]["status"], "fail")

    def test_nonzero_exit_with_all_steps_green_fails(self):
        self.suite(GREEN + "exit 3\n")
        r = self.run_e2e()
        self.assertEqual(r.returncode, 1)
        self.assertIn("exited 3 with all steps passed", " ".join(self.report(r)["runs"][0]["problems"]))


class CriteriaFileTests(Base):
    def test_refuses_without_a_criteria_file(self):
        (self.root / "verification/criteria.json").unlink()
        r = self.run_e2e()
        self.assertEqual(r.returncode, 2)
        self.assertIn("The owner sets the criteria", r.stderr)
        self.assertFalse((self.root / "verification/reports").exists())

    def test_refuses_a_null_placeholder(self):
        self.criteria({"flows": {"checkout": [{"metric": "duration_ms", "scope": "flow", "max": None}], "answer": []}})
        r = self.run_e2e()
        self.assertEqual(r.returncode, 2)
        self.assertIn("flows.checkout[0].max", r.stderr)

    def test_refuses_a_flow_without_an_entry(self):
        self.criteria({"flows": {"checkout": []}})
        r = self.run_e2e()
        self.assertEqual(r.returncode, 2)
        self.assertIn("no entry for: answer", r.stderr)

    def test_refuses_an_unknown_step_and_a_bad_scope(self):
        self.criteria(
            {"flows": {"checkout": [{"metric": "x", "scope": "flow", "max": 1, "step": "nope"}], "answer": []}}
        )
        self.assertIn("'nope' is not a step", self.run_e2e().stderr)
        self.criteria({"flows": {"checkout": [{"metric": "x", "scope": "mean", "max": 1}], "answer": []}})
        self.assertIn('"scope" is one of', self.run_e2e().stderr)


class ScopeTests(Base):
    """Run N passes rubric_pass=1 when N is in the pass list, else 0; latency grows with the run index.

    The events are written with printf: one process per run keeps 20-run tests fast."""

    def rubric_suite(self, passing: list[int]):
        runs = " ".join(map(str, passing))
        ev = 'printf \'{"flow":"%s","step":"%s","status":"pass","duration_ms":%s,"evidence":[%s],"metrics":{%s}}\\n\''
        self.suite(
            f"""R=0; for i in {runs}; do if [ "$i" = "$E2E_RUN" ]; then R=1; fi; done
echo x > "$E2E_EVIDENCE/e.txt"
{{
{ev} checkout open 500 '"e.txt"' ''
{ev} checkout pay 900 '' "\\"latency_ms\\":$((E2E_RUN * 100))"
{ev} checkout confirm 300 '' ''
{ev} answer ask 50 '"e.txt"' ''
{ev} answer grade 20 '' "\\"rubric_pass\\":$R"
}} >> "$E2E_EVENTS"
"""
        )

    def test_ratio_meets_9_of_10_and_misses_8_of_10(self):
        crit = {"metric": "rubric_pass", "scope": "ratio", "min": 0.9, "runs": 10}
        self.criteria({"flows": {"checkout": [], "answer": [crit]}})
        self.rubric_suite(list(range(1, 10)))
        r = self.run_e2e()
        rep = self.report(r)
        self.assertEqual((r.returncode, rep["meta"]["repeat"], rep["criteria"][0]["value"]), (0, 10, 0.9))
        self.rubric_suite(list(range(1, 9)))
        r = self.run_e2e()
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.report(r)["criteria"][0]["value"], 0.8)

    def test_runs_in_a_criterion_sets_the_repeat_count(self):
        crit = {"metric": "rubric_pass", "scope": "ratio", "min": 0.5, "runs": 3}
        self.criteria({"flows": {"checkout": [], "answer": [crit]}})
        self.rubric_suite([1, 2, 3])
        self.assertEqual(self.report(self.run_e2e())["meta"]["repeat"], 3)

    def test_p95_and_step_scope(self):
        crit = {"metric": "latency_ms", "scope": "p95", "max": 1900, "step": "pay"}
        self.criteria({"flows": {"checkout": [crit], "answer": []}})
        self.rubric_suite(list(range(1, 21)))
        rep = self.report(self.run_e2e("--repeat", "20"))
        self.assertEqual(rep["criteria"][0]["value"], 1900)
        self.assertTrue(rep["criteria"][0]["ok"])

    def test_a_step_that_changes_result_between_runs_is_flaky(self):
        self.suite(
            GREEN.replace(
                "--step confirm --status pass",
                '--step confirm --status $([ "$E2E_RUN" = 2 ] && echo fail || echo pass)',
            )
        )
        r = self.run_e2e("--repeat", "3")
        rep = self.report(r)
        self.assertEqual(rep["flaky"], ["checkout/confirm"])
        self.assertEqual(r.returncode, 1)
        self.assertIn("| checkout | confirm | 2/3 pass |", r.stdout)


class LintTests(Base):
    def test_each_pattern_is_found(self):
        bad = {
            "e2e/a.spec.ts": "await page.waitForTimeout(500)\ntest.skip('x')\ntest.only('y')\n"
            "await new Promise(r => setTimeout(r, 100))\ntest.describe.fixme('z')\n",
            "e2e/b_test.py": "time.sleep(1)\n@pytest.mark.skip\n@pytest.mark.flaky(reruns=2)\n",
            "e2e/c.rs": "#[ignore]\nstd::thread::sleep(d);\n",
            "e2e/d.sh": "sleep 2\n",
            "playwright.config.ts": "export default { retries: process.env.CI ? 2 : 0 }\n",
        }
        self.sb.write(self.root, bad)
        r = self.sb.run(self.root, "e2e", "lint")
        self.assertEqual(r.returncode, 1)
        for where in (
            "a.spec.ts:1: sleep",
            "a.spec.ts:2: skip",
            "a.spec.ts:3: focus",
            "a.spec.ts:4: sleep",
            "a.spec.ts:5: skip",
            "b_test.py:1: sleep",
            "b_test.py:2: skip",
            "b_test.py:3: retry",
            "c.rs:1: skip",
            "c.rs:2: sleep",
            "d.sh:1: sleep",
            "playwright.config.ts:1: retry",
        ):
            self.assertIn(where, r.stdout)

    def test_clean_code_passes_and_retries_zero_is_fine(self):
        self.sb.write(self.root, {"playwright.config.ts": "export default { retries: 0, timeout: 5000 }\n"})
        r = self.sb.run(self.root, "e2e", "lint")
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_run_stops_on_a_finding(self):
        self.sb.write(self.root, {"e2e/x.spec.ts": "await page.waitForTimeout(1)\n"})
        r = self.run_e2e()
        self.assertEqual(r.returncode, 2)
        self.assertIn("x.spec.ts:1: sleep", r.stderr)


class BreakBase(Base):
    def setUp(self):
        super().setUp()
        self.suite(
            GREEN.replace(
                f"{STEP} --flow checkout --step pay --status pass",
                f'if grep -q "return True" app.py; then S=pass; else S=fail; fi\n{STEP} --flow checkout --step pay --status $S',
            )
        )
        self.sb.git(self.root, "commit", "-qam", "suite")


class BreakTests(BreakBase):
    def test_break_fails_at_the_named_step_and_restores_the_file(self):
        self.assertEqual(self.sb.run(self.root, "e2e", "break", "start", "app.py").returncode, 0)
        (self.root / "app.py").write_text("def pay():\n    return False\n")
        r = self.run_e2e("--expect-fail", "checkout/pay")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        rep = self.report(r)
        self.assertTrue(rep["expect_fail"]["met"])
        self.assertIn("+    return False", rep["meta"]["break"]["diff"])
        self.assertIn("return True", (self.root / "app.py").read_text())
        self.assertEqual(self.sb.git(self.root, "status", "--porcelain"), "")
        self.assertIn("restored app.py from HEAD.", r.stdout)
        self.assertEqual(self.run_e2e().returncode, 0)

    def test_failure_at_a_later_or_earlier_step_does_not_meet_the_target(self):
        for target in ("checkout/confirm", "checkout/open"):
            self.sb.run(self.root, "e2e", "break", "start", "app.py")
            (self.root / "app.py").write_text("def pay():\n    return False\n")
            r = self.run_e2e("--expect-fail", target)
            self.assertEqual(r.returncode, 1, target)
            self.assertFalse(self.report(r)["expect_fail"]["met"])
            self.assertIn("return True", (self.root / "app.py").read_text())

    def test_refuses_a_dirty_file_a_test_file_and_other_changes(self):
        (self.root / "app.py").write_text("owner work\n")
        r = self.sb.run(self.root, "e2e", "break", "start", "app.py")
        self.assertIn("uncommitted changes", r.stderr)
        self.assertEqual((self.root / "app.py").read_text(), "owner work\n")
        self.sb.git(self.root, "checkout", "app.py")
        self.assertIn("is a test file", self.sb.run(self.root, "e2e", "break", "start", "e2e/suite.sh").stderr)
        self.sb.run(self.root, "e2e", "break", "start", "app.py")
        (self.root / "app.py").write_text("def pay():\n    return False\n")
        (self.root / "e2e/suite.sh").write_text("exit 1\n")
        r = self.run_e2e("--expect-fail", "checkout/pay")
        self.assertEqual(r.returncode, 2)
        self.assertIn("These changed too: e2e/suite.sh", r.stderr)

    def test_plain_run_refuses_while_a_break_is_active_and_restore_ends_it(self):
        self.sb.run(self.root, "e2e", "break", "start", "app.py")
        (self.root / "app.py").write_text("broken\n")
        self.assertIn("a break is active", self.run_e2e().stderr)
        self.assertIn("restored app.py", self.sb.run(self.root, "e2e", "break", "restore").stdout)
        self.assertIn("return True", (self.root / "app.py").read_text())

    def test_owner_changes_in_other_files_survive(self):
        self.sb.write(self.root, {"notes.txt": "owner wip\n"})
        self.sb.run(self.root, "e2e", "break", "start", "app.py")
        (self.root / "app.py").write_text("def pay():\n    return False\n")
        self.assertEqual(self.run_e2e("--expect-fail", "checkout/pay").returncode, 0)
        self.assertEqual((self.root / "notes.txt").read_text(), "owner wip\n")


class PlaywrightTests(Base):
    def test_json_report_maps_tests_to_flows_and_steps(self):
        shot = self.sb.tmp / "pw-shot.png"
        shot.write_bytes(b"png")
        pw = {
            "suites": [
                {
                    "title": "checkout.spec.ts",
                    "specs": [
                        {
                            "title": "checkout",
                            "tests": [
                                {
                                    "results": [
                                        {
                                            "status": "failed",
                                            "steps": [
                                                {"title": "open", "duration": 400},
                                                {
                                                    "title": "pay",
                                                    "duration": 700,
                                                    "error": {"message": "\x1b[31mexpected 200\x1b[0m"},
                                                },
                                            ],
                                            "attachments": [{"name": "screenshot", "path": str(shot)}],
                                        }
                                    ]
                                }
                            ],
                        }
                    ],
                }
            ]
        }
        self.sb.write(self.root, {"e2e/pw.json": json.dumps(pw)})
        flows = {"tests": ["e2e"], "flows": {"checkout": ["open", "pay", "confirm"]}}
        (self.root / "verification/flows.json").write_text(json.dumps(flows))
        self.criteria({"flows": {"checkout": []}})
        r = self.run_e2e(cmd='cp e2e/pw.json "$PLAYWRIGHT_JSON_OUTPUT_NAME"; exit 1')
        rep = self.report(r)
        steps = rep["runs"][0]["flows"]["checkout"]["steps"]
        self.assertEqual([s["status"] for s in steps], ["pass", "fail", "not reached"])
        self.assertEqual(steps[1]["error"], "expected 200")
        self.assertEqual(rep["runs"][0]["flows"]["checkout"]["evidence"], ["evidence/pw-shot.png"])
        self.assertIn("first failure `checkout/pay`: expected 200", r.stdout)


class LimitTests(Base):
    def test_wraps_the_suite_with_limits(self):
        args = self.sb.tmp / "systemd-args"
        self.sb.tool(
            "systemd-run",
            f'[ "$5" = "true" ] || echo "$*" > {args}\nwhile [ "$1" != "--" ]; do shift; done; shift; exec "$@"\n',
        )
        r = self.run_e2e("--cpu", "200%", "--mem", "2G")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("-p CPUQuota=200% -p MemoryMax=2G --", args.read_text())

    def test_falls_back_without_systemd_run(self):
        r = self.run_e2e()
        self.assertEqual(r.returncode, 0)
        self.assertIn("without CPU and memory limits", r.stderr)


class StepTests(unittest.TestCase):
    def test_step_needs_the_run_env(self):
        r = subprocess.run(
            [sys.executable, str(SCRIPT), "e2e", "step", "--flow", "f", "--step", "s", "--status", "pass"],
            capture_output=True,
            text=True,
            env={"PATH": "/usr/bin:/bin"},
        )
        self.assertEqual(r.returncode, 2)
        self.assertIn("E2E_EVENTS is not set", r.stderr)


class CriteriaHookTests(unittest.TestCase):
    def test_asks_before_a_write_or_a_shell_command_on_the_criteria(self):
        for payload in (
            {"tool_name": "Write", "tool_input": {"file_path": "/r/verification/criteria.json"}},
            {"tool_name": "Edit", "tool_input": {"file_path": "/r/verification/criteria.json"}},
            {
                "tool_name": "Bash",
                "tool_input": {"command": "sed -i s/3000/9000/ verification/criteria.json"},
                "cwd": "/",
            },
        ):
            action, reason = hook.run(payload)
            self.assertEqual(action, hook.ASK, payload)
            self.assertIn("only the owner sets them", reason)

    def test_other_files_pass(self):
        for path in ("/r/verification/flows.json", "/r/criteria.json"):
            self.assertEqual(hook.run({"tool_name": "Write", "tool_input": {"file_path": path}}), (hook.ALLOW, ""))


class WaitTests(unittest.TestCase):
    def test_wait_returns_when_the_condition_holds_and_fails_after_the_timeout(self):
        sb = Sandbox()
        flag = sb.tmp / "ready"
        writer = subprocess.Popen(["bash", "-c", f"for i in $(seq 2000); do :; done; touch {flag}"])
        r = sb.run(sb.tmp, "e2e", "wait", "--timeout", "10", "--", f"test -e {flag}")
        writer.wait()
        self.assertEqual(r.returncode, 0, r.stderr)
        r = sb.run(sb.tmp, "e2e", "wait", "--timeout", "0.3", "--", "echo not yet; false")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not yet", r.stderr)


class PlaywrightAnnotationTests(unittest.TestCase):
    def test_metric_and_model_annotations_reach_their_step(self):
        from devflow.e2e import _playwright_result

        notes = [
            {"type": "e2e-metric", "description": "grade rubric_pass=1"},
            {"type": "e2e-metric", "description": "ask tokens_in=900"},
            {"type": "e2e-model", "description": "claude-sonnet-5-5"},
        ]
        r = {"status": "passed", "steps": [{"title": "ask", "duration": 5}, {"title": "grade", "duration": 2}]}
        ask, grade, _ = _playwright_result("answer", r, notes)
        self.assertEqual((ask["metrics"], grade["metrics"]), ({"tokens_in": 900.0}, {"rubric_pass": 1.0}))
        self.assertEqual(grade["model"], "claude-sonnet-5-5")


class ReviewRegressionTests(BreakBase):
    """Findings of the code review of a803277, each reproduced first."""

    def test_a_dot_slash_test_path_still_protects_the_suite(self):
        flows = dict(FLOWS, tests=["./suite/run.sh"])
        self.sb.commit(self.root, {"suite/run.sh": "true\n", "verification/flows.json": json.dumps(flows)})
        r = self.sb.run(self.root, "e2e", "break", "start", "suite/run.sh")
        self.assertIn("is a test file", r.stderr)

    def test_a_path_outside_the_repo_is_a_clean_error(self):
        r = self.sb.run(self.root, "e2e", "break", "start", "/etc/hostname")
        self.assertEqual(r.returncode, 2)
        self.assertIn("is outside the repo", r.stderr)

    def test_lint_paths_are_relative_to_cwd_and_a_missing_path_is_an_error(self):
        self.sb.write(self.root, {"sub/t.py": "time.sleep(1)\n"})
        r = self.sb.run(self.root / "sub", "e2e", "lint", "t.py")
        self.assertEqual(r.returncode, 1)
        self.assertIn("sub/t.py:1: sleep", r.stdout)
        r = self.sb.run(self.root, "e2e", "lint", "nope.py")
        self.assertEqual(r.returncode, 2)
        self.assertIn("not found: nope.py", r.stderr)

    def test_bad_event_fields_are_problems_and_the_report_is_written(self):
        self.suite(
            GREEN
            + """cat >> "$E2E_EVENTS" <<'X'
{"flow": ["f"], "step": "s", "status": "pass"}
{"flow": "checkout", "step": "open", "status": "pass", "metrics": [1]}
{"flow": "answer", "step": "ask", "status": "pass", "evidence": "a.json"}
X
"""
        )
        r = self.run_e2e()
        self.assertEqual(r.returncode, 1, r.stderr)
        problems = " ".join(self.report(r)["runs"][0]["problems"])
        self.assertIn("no flow name", problems)
        self.assertIn("metrics is not an object", problems)
        self.assertIn("evidence is not a list", problems)

    def test_an_error_object_is_kept_as_text(self):
        self.suite(
            GREEN.replace("--step confirm --status pass", "--step confirm --status pass").replace(
                f"{STEP} --flow answer --step grade --status pass --duration-ms 20 --metric rubric_pass=1\n",
                'echo \'{"flow":"answer","step":"grade","status":"fail","error":{"message":"boom"}}\' >> "$E2E_EVENTS"\n',
            )
        )
        rep = self.report(self.run_e2e())
        self.assertIn("boom", rep["runs"][0]["flows"]["answer"]["steps"][1]["error"])

    def test_a_flow_name_with_a_slash_can_be_the_target(self):
        flows = {"tests": ["e2e"], "flows": {"checkout/guest": ["open", "pay"]}}
        body = (
            'echo x > "$E2E_EVIDENCE/e.txt"\n'
            f"{STEP} --flow checkout/guest --step open --status pass --evidence e.txt\n"
            'if grep -q "return True" app.py; then S=pass; else S=fail; fi\n'
            f"{STEP} --flow checkout/guest --step pay --status $S\n"
        )
        self.sb.commit(
            self.root,
            {
                "verification/flows.json": json.dumps(flows),
                "e2e/suite.sh": body,
                "verification/criteria.json": json.dumps({"flows": {"checkout/guest": []}}),
            },
        )
        self.sb.run(self.root, "e2e", "break", "start", "app.py")
        (self.root / "app.py").write_text("def pay():\n    return False\n")
        r = self.run_e2e("--expect-fail", "checkout/guest/pay")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_refused_break_run_still_restores_the_file(self):
        self.sb.run(self.root, "e2e", "break", "start", "app.py")
        (self.root / "app.py").write_text("def pay():\n    return False\n")
        self.sb.write(self.root, {"stray.txt": "x\n"})
        r = self.run_e2e("--expect-fail", "checkout/pay")
        self.assertIn("These changed too: stray.txt", r.stderr)
        self.assertIn("return True", (self.root / "app.py").read_text())
        self.assertIn("no active break", self.sb.run(self.root, "e2e", "break", "restore").stdout)

    def test_head_moving_during_a_break_run_still_writes_a_failing_report(self):
        self.suite(
            (self.root / "e2e/suite.sh").read_text()
            + "git -c user.email=t@t -c user.name=t commit -q --allow-empty -m moved\n"
        )
        self.sb.git(self.root, "commit", "-qam", "suite moves head")
        self.sb.run(self.root, "e2e", "break", "start", "app.py")
        (self.root / "app.py").write_text("def pay():\n    return False\n")
        r = self.run_e2e("--expect-fail", "checkout/pay")
        self.assertEqual(r.returncode, 1, r.stderr)
        rep = self.report(r)
        self.assertIn("NOT restored", rep["expect_fail"]["restored"])
        self.assertEqual(rep["verdict"], "fail")

    def test_run_problems_fail_a_break_test(self):
        self.suite((self.root / "e2e/suite.sh").read_text() + f"{STEP} --flow checkout --step refund --status pass\n")
        self.sb.git(self.root, "commit", "-qam", "unknown step")
        self.sb.run(self.root, "e2e", "break", "start", "app.py")
        (self.root / "app.py").write_text("def pay():\n    return False\n")
        self.assertEqual(self.run_e2e("--expect-fail", "checkout/pay").returncode, 1)

    def test_a_six_line_change_is_within_the_break_limit(self):
        self.sb.commit(
            self.root, {"app.py": "".join(f"x{i} = {i}\n" for i in range(6)) + "def pay():\n    return True\n"}
        )
        self.sb.run(self.root, "e2e", "break", "start", "app.py")
        (self.root / "app.py").write_text("".join(f"y{i} = {i}\n" for i in range(6)) + "def pay():\n    return False\n")
        r = self.run_e2e("--expect-fail", "checkout/pay")
        self.assertEqual(r.returncode, 0, r.stderr)


class ReviewLintTests(Base):
    def test_more_retry_and_sleep_forms_are_found(self):
        self.sb.write(
            self.root,
            {
                "vitest.config.ts": "export default { test: { retry: 3 } }\n",
                "e2e/m.spec.js": "this.retries(2)\n",
                "e2e/g_test.go": "time.Sleep(time.Second)\n",
                "e2e/t.rs": "tokio::time::sleep(d).await;\n",
                "e2e/p_test.py": "from time import sleep\nsleep(1)\n",
            },
        )
        out = self.sb.run(self.root, "e2e", "lint").stdout
        for where in (
            "vitest.config.ts:1: retry",
            "m.spec.js:1: retry",
            "g_test.go:1: sleep",
            "t.rs:1: sleep",
            "p_test.py:2: sleep",
        ):
            self.assertIn(where, out)


class ReviewPlaywrightTests(Base):
    def test_a_missing_attachment_fails_and_evidence_shows_in_the_markdown(self):
        shot = self.sb.tmp / "ok.png"
        shot.write_bytes(b"png")
        pw = {
            "suites": [
                {
                    "specs": [
                        {
                            "title": "checkout",
                            "tests": [
                                {
                                    "results": [
                                        {
                                            "status": "passed",
                                            "steps": [{"title": s, "duration": 5} for s in ("open", "pay", "confirm")],
                                            "attachments": [{"path": str(shot)}],
                                        }
                                    ]
                                }
                            ],
                        }
                    ]
                }
            ]
        }
        self.sb.write(self.root, {"e2e/pw.json": json.dumps(pw)})
        (self.root / "verification/flows.json").write_text(
            json.dumps({"tests": ["e2e"], "flows": {"checkout": ["open", "pay", "confirm"]}})
        )
        self.criteria({"flows": {"checkout": []}})
        r = self.run_e2e(cmd='cp e2e/pw.json "$PLAYWRIGHT_JSON_OUTPUT_NAME"')
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("- checkout: [ok.png]", r.stdout)
        pw["suites"][0]["specs"][0]["tests"][0]["results"][0]["attachments"].append({"path": "/nonexistent/x.png"})
        self.sb.write(self.root, {"e2e/pw.json": json.dumps(pw)})
        r = self.run_e2e(cmd='cp e2e/pw.json "$PLAYWRIGHT_JSON_OUTPUT_NAME"')
        self.assertEqual(r.returncode, 1)
        self.assertIn("evidence not found: /nonexistent/x.png", r.stdout)


class ReviewWaitTests(unittest.TestCase):
    def test_a_condition_that_hangs_stops_at_the_timeout(self):
        import time

        sb = Sandbox()
        t0 = time.monotonic()
        r = sb.run(sb.tmp, "e2e", "wait", "--timeout", "1", "--", "exec sleep 30")
        self.assertEqual(r.returncode, 1)
        self.assertLess(time.monotonic() - t0, 10)
        self.assertIn("did not end in 1s", r.stderr)


class ReviewHookTests(unittest.TestCase):
    def test_odd_paths_and_a_cd_still_ask(self):
        for payload in (
            {"tool_name": "Write", "tool_input": {"file_path": "/r/verification/./criteria.json"}},
            {"tool_name": "Write", "tool_input": {"file_path": "/r/verification//criteria.json"}},
            {"tool_name": "Bash", "tool_input": {"command": "cd verification && echo x > criteria.json"}, "cwd": "/"},
        ):
            self.assertEqual(hook.run(payload)[0], hook.ASK, payload)

    def test_both_settings_prefilters_route_any_criteria_json_to_the_hook(self):
        settings = json.loads((Path(__file__).resolve().parents[1] / "settings.json").read_text())
        for m in settings["hooks"]["PreToolUse"]:
            case = m["hooks"][0]["command"].split('case "$i" in ', 1)[1].split(")", 1)[0]
            self.assertIn("*criteria.json*", case.split("|"), m["matcher"])


if __name__ == "__main__":
    unittest.main()
