"""E2E suite runs in any repo: step events in, one report out, owner-set criteria, a guarded break test, a flake lint.

The repo holds `verification/flows.json` (flows and steps, Claude writes it) and `verification/criteria.json`
(thresholds that only the owner sets; the devflow hook asks the owner before each write). docs/specs/e2e-harness.md.
"""

import hashlib
import json
import math
import os
import platform
import re
import shlex
import shutil
import socket
import statistics
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple

from . import E2E_CRITERIA, FAIL, OK, DevflowError, command, git, redact, tail, toplevel

FLOWS = "verification/flows.json"
CRITERIA = E2E_CRITERIA
REPORTS = "verification/reports"
SCHEMA = 1
SCOPES = ("flow", "p95", "ratio")
PASS, FAILED, NOT_REACHED = "pass", "fail", "not reached"
MAX_BREAK_LINES = 10

_CONFIG_GLOBS = (
    "playwright.config.*",
    "vitest.config.*",
    "jest.config.*",
    ".mocharc*",
    "pytest.ini",
    "pyproject.toml",
    "setup.cfg",
    "tox.ini",
    "package.json",
    ".config/nextest.toml",
)
_RETRY = [
    ("retry", re.compile(r"""\bretr(?:y|ies)["']?\s*[:=]\s*(?!0\b)[^\s,}]""")),
    ("retry", re.compile(r"--retr(?:y|ies)[= ]+[1-9]|\.retries\(\s*[1-9]|\bretryTimes\(")),
    ("retry", re.compile(r"\breruns\b|rerunfailures|@pytest\.mark\.flaky|@flaky\b")),
]
_TEST_ONLY = [
    ("skip", re.compile(r"\b(?:test|it|describe)(?:\.describe)?\.(?:skip|fixme)\b")),
    ("skip", re.compile(r"\b(?:xit|xtest|xdescribe)\(")),
    ("skip", re.compile(r"@pytest\.mark\.(?:skip|skipif|xfail)\b|\bpytest\.skip\(|@unittest\.skip|\.skipTest\(")),
    ("skip", re.compile(r"#\[ignore\]|\bt\.Skip(?:Now|f)?\(")),
    ("focus", re.compile(r"\b(?:test|it|describe)(?:\.describe)?\.only\b|\b(?:fit|fdescribe)\(")),
    ("sleep", re.compile(r"\.waitForTimeout\(|\btime\.[sS]leep\(|\basyncio\.sleep\(\s*[\d.]|(?:thread|time)::sleep\(")),
    ("sleep", re.compile(r"new Promise\([^)]*setTimeout|^\s*sleep\s+[\d.]+|(?<![\w.:])sleep\(\s*[\d.]+\s*\)")),
]
_SKIP_DIRS = {"node_modules", ".git", "target", "dist", ".next", "__pycache__", ".venv"}


class Outcome(NamedTuple):
    code: int
    markdown: str
    json_path: Path
    md_path: Path


def repo_path(root: Path, base: Path, path: str) -> str:
    """`path` (relative to `base` or absolute) as a path relative to the repo root."""
    try:
        return (base / path).resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        raise DevflowError(f"{path} is outside the repo {root}") from None


def _hash(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def _read_json(path: Path, what: str):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        raise DevflowError(f"no {what} at {path}") from None
    except json.JSONDecodeError as e:
        raise DevflowError(f"{path} is not valid JSON: {e}") from None


def load_flows(root: Path) -> dict:
    """The flows file, with `tests` as paths relative to the repo root."""
    data = _read_json(root / FLOWS, f"{FLOWS} (flows and their ordered steps)")
    flows, tests = data.get("flows"), data.get("tests")
    if not isinstance(flows, dict) or not flows:
        raise DevflowError(f'{FLOWS} needs "flows": {{"<flow>": ["<step>", ...]}}')
    for name, steps in flows.items():
        if not isinstance(steps, list) or not steps or not all(isinstance(s, str) and s for s in steps):
            raise DevflowError(f"{FLOWS}: flow {name!r} needs a list of step names")
        if len(set(steps)) != len(steps):
            raise DevflowError(f"{FLOWS}: flow {name!r} names a step twice")
    if not isinstance(tests, list) or not tests or not all(isinstance(t, str) and t for t in tests):
        raise DevflowError(f'{FLOWS} needs "tests": the paths of the suite files, for the flake lint')
    data["tests"] = [repo_path(root, root, t) for t in tests]
    missing = [t for t in data["tests"] if not (root / t).exists()]
    if missing:
        raise DevflowError(f"{FLOWS}: test paths not found: {', '.join(missing)}")
    return data


def _nulls(value, path="") -> list[str]:
    if value is None:
        return [path or "(root)"]
    if isinstance(value, dict):
        return [n for k, v in value.items() for n in _nulls(v, f"{path}.{k}" if path else k)]
    if isinstance(value, list):
        return [n for i, v in enumerate(value) for n in _nulls(v, f"{path}[{i}]")]
    return []


def load_criteria(root: Path, flows: dict) -> dict:
    path = root / CRITERIA
    if not path.exists():
        raise DevflowError(
            f"no {CRITERIA}. The owner sets the criteria: ask them for each flow's thresholds "
            '(an empty list means pass or fail only), in the form {"flows": {"<flow>": [criterion, ...]}}'
        )
    data = _read_json(path, CRITERIA)
    nulls = _nulls(data)
    if nulls:
        raise DevflowError(f"{CRITERIA} has placeholders that only the owner can fill: {', '.join(nulls)}")
    per_flow = data.get("flows")
    if not isinstance(per_flow, dict):
        raise DevflowError(f'{CRITERIA} needs "flows": {{"<flow>": [criterion, ...]}}')
    unknown = sorted(set(per_flow) - set(flows))
    if unknown:
        raise DevflowError(f"{CRITERIA} names flows that {FLOWS} does not have: {', '.join(unknown)}")
    absent = [f for f in flows if f not in per_flow]
    if absent:
        raise DevflowError(
            f"{CRITERIA} has no entry for: {', '.join(absent)}. Ask the owner. An empty list means pass or fail only"
        )
    for flow, items in per_flow.items():
        if not isinstance(items, list):
            raise DevflowError(f"{CRITERIA}: flow {flow!r} needs a list of criteria")
        for i, c in enumerate(items):
            where = f"{CRITERIA}: {flow}[{i}]"
            if not isinstance(c, dict) or not isinstance(c.get("metric"), str):
                raise DevflowError(f'{where} needs "metric"')
            if c.get("scope") not in SCOPES:
                raise DevflowError(f'{where}: "scope" is one of {", ".join(SCOPES)}')
            bounds = [b for b in ("max", "min") if b in c]
            if len(bounds) != 1 or not _number(c[bounds[0]]):
                raise DevflowError(f'{where} needs one number in "max" or "min"')
            if "step" in c and c["step"] not in flows[flow]:
                raise DevflowError(f"{where}: step {c['step']!r} is not a step of {flow!r} in {FLOWS}")
            if "runs" in c and not (isinstance(c["runs"], int) and c["runs"] >= 1):
                raise DevflowError(f'{where}: "runs" is a whole number of 1 or more')
    return data


def _number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _bound(c: dict) -> tuple[str, float]:
    """("max", limit) or ("min", limit) of a criterion."""
    return ("max", c["max"]) if "max" in c else ("min", c["min"])


def read_events(path: Path) -> tuple[list[dict], list[str]]:
    events, problems = [], []
    if not path.exists():
        return events, problems
    for n, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
        if not line.strip():
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            problems.append(f"{path.name} line {n} is not JSON")
            continue
        if not isinstance(ev, dict):
            problems.append(f"{path.name} line {n} is not an object")
            continue
        events.append(ev)
    return events, problems


def playwright_events(path: Path) -> list[dict]:
    """Playwright's JSON reporter: the test title is the flow, each top-level `test.step` is a step."""
    if not path.exists():
        return []
    events = []

    def walk(suite):
        for spec in suite.get("specs") or []:
            for t in spec.get("tests") or []:
                for r in t.get("results") or []:
                    notes = (t.get("annotations") or []) + (r.get("annotations") or [])
                    events.extend(_playwright_result(spec.get("title", ""), r, notes))
        for child in suite.get("suites") or []:
            walk(child)

    for s in json.loads(path.read_text()).get("suites") or []:
        walk(s)
    return events


def _playwright_result(flow: str, r: dict, notes: list[dict]) -> list[dict]:
    """`e2e-metric` annotations carry "<step> <name>=<number>", `e2e-model` the model name."""
    metrics, model = {}, None
    for a in notes:
        desc = str(a.get("description") or "")
        if a.get("type") == "e2e-metric":
            step, _, pair = desc.rpartition(" ")
            name, _, value = pair.partition("=")
            try:
                metrics.setdefault(step, {})[name] = float(value)
            except ValueError:
                continue
        elif a.get("type") == "e2e-model":
            model = desc or None
    out, failed = [], False
    for st in r.get("steps") or []:
        err = (st.get("error") or {}).get("message")
        failed = failed or bool(err)
        ev = {
            "flow": flow,
            "step": st.get("title"),
            "status": FAILED if err else PASS,
            "duration_ms": st.get("duration"),
            "metrics": metrics.get(st.get("title"), {}),
            "error": err,
        }
        out.append(ev | ({"model": model} if model else {}))
    evidence = [a["path"] for a in r.get("attachments") or [] if a.get("path")]
    status = r.get("status")
    flow_event = {"flow": flow, "step": None, "evidence": evidence}
    if status == "skipped":
        flow_event |= {"status": FAILED, "error": "the test was skipped"}
    elif status != "passed" and not failed:
        msg = (r.get("error") or {}).get("message") or f"test status {status}"
        flow_event |= {"status": FAILED, "error": "failed outside a step: " + msg}
    out.append(flow_event)
    return out


def _clean(text) -> str | None:
    if not text:
        return None
    text = text if isinstance(text, str) else json.dumps(text)
    return redact(re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text)).strip()[:600]


def _evidence(paths, run_dir: Path) -> tuple[list[str], list[str]]:
    """Evidence paths relative to the run dir. A file outside it is copied in, so the report keeps it."""
    kept, missing = [], []
    for p in paths:
        src = Path(p) if Path(p).is_absolute() else run_dir / p
        if not src.is_file():
            missing.append(str(p))
            continue
        try:
            kept.append(src.resolve().relative_to(run_dir.resolve()).as_posix())
        except ValueError:
            dest = run_dir / "evidence" / src.name
            dest.parent.mkdir(exist_ok=True)
            i = 1
            while dest.exists():
                dest = dest.with_name(f"{src.stem}-{i}{src.suffix}")
                i += 1
            shutil.copy2(src, dest)
            kept.append(dest.relative_to(run_dir).as_posix())
    return kept, missing


def _event_problem(ev: dict) -> str | None:
    if not isinstance(ev.get("flow"), str):
        return f"an event has no flow name: {json.dumps(ev)[:120]}"
    if ev.get("step") is not None and not isinstance(ev["step"], str):
        return f"{ev['flow']}: an event has a step that is not a name: {ev['step']!r}"
    if not isinstance(ev.get("metrics") or {}, dict):
        return f"{ev['flow']}/{ev.get('step')}: metrics is not an object"
    evidence = ev.get("evidence") or []
    if not isinstance(evidence, list) or not all(isinstance(p, str) for p in evidence):
        return f"{ev['flow']}/{ev.get('step')}: evidence is not a list of paths"
    return None


def evaluate_run(flows: dict, events: list[dict], run_dir: Path) -> tuple[dict, list[str]]:
    problems, by_step, flow_level = [], {}, {f: [] for f in flows}
    for ev in events:
        bad = _event_problem(ev)
        f, s = ev.get("flow"), ev.get("step")
        if bad:
            problems.append(bad)
        elif f not in flows:
            problems.append(f"unknown flow {f!r}")
        elif s is None:
            flow_level[f].append(ev)
        elif s not in flows[f]:
            problems.append(f"unknown step {f}/{s}")
        elif (f, s) in by_step:
            problems.append(f"{f}/{s} reported more than once: a retry or a loop")
        elif ev.get("status") not in (PASS, FAILED):
            problems.append(f'{f}/{s}: status is "pass" or "fail", not {ev.get("status")!r}')
        else:
            by_step[(f, s)] = ev
    out = {}
    for f, steps in flows.items():
        rows, errors, evidence = [], [], []
        for s in steps:
            ev = by_step.get((f, s))
            if ev is None:
                rows.append({"step": s, "status": NOT_REACHED, "duration_ms": None, "metrics": {}, "evidence": []})
                continue
            kept, missing = _evidence(ev.get("evidence") or [], run_dir)
            error, status = ev.get("error"), ev["status"]
            if missing and status == PASS:
                status, error = FAILED, f"evidence not found: {', '.join(missing)}"
            dur = ev.get("duration_ms")
            rows.append(
                {
                    "step": s,
                    "status": status,
                    "duration_ms": dur if _number(dur) else None,
                    "metrics": {k: v for k, v in (ev.get("metrics") or {}).items() if _number(v)},
                    "evidence": kept,
                    "error": _clean(error),
                    **({"model": ev["model"]} if isinstance(ev.get("model"), str) else {}),
                }
            )
            evidence += kept
        for ev in flow_level[f]:
            kept, missing = _evidence(ev.get("evidence") or [], run_dir)
            evidence += kept
            if missing:
                errors.append(f"evidence not found: {', '.join(missing)}")
            if ev.get("status") == FAILED:
                errors.append(_clean(ev.get("error")) or "failed")
        steps_ok = all(r["status"] == PASS for r in rows)
        if steps_ok and not evidence:
            errors.append("no evidence: each flow needs a screenshot, a response or a log")
        status = PASS if steps_ok and not errors else FAILED
        out[f] = {"status": status, "steps": rows, "errors": errors, "evidence": evidence}
    return out, problems


def _row(run: dict, flow: str, step: str) -> dict:
    return next(r for r in run["flows"][flow]["steps"] if r["step"] == step)


def first_failure(flows: dict, run: dict) -> tuple[str, str] | None:
    for f in flows:
        for r in run["flows"][f]["steps"]:
            if r["status"] != PASS:
                return f, r["step"]
        if run["flows"][f]["status"] != PASS:
            return f, ""
    return None


def met_expected_failure(run: dict, flow: str, step: str) -> bool:
    """The named step failed after all earlier steps of its flow passed, and the run had no other problem."""
    if run["problems"]:
        return False
    for r in run["flows"][flow]["steps"]:
        if r["step"] == step:
            return r["status"] == FAILED
        if r["status"] != PASS:
            return False
    return False


def _value(row: dict, metric: str):
    return row["duration_ms"] if metric == "duration_ms" else row["metrics"].get(metric)


def check_criterion(flow: str, c: dict, flows: dict, runs: list[dict]) -> dict:
    steps = [c["step"]] if "step" in c else flows[flow]
    per_run = []
    for run in runs:
        vals = [_value(_row(run, flow, s), c["metric"]) for s in steps]
        if c["metric"] != "duration_ms":
            vals = [v for v in vals if v is not None]  # only some steps report a custom metric
        complete = run["flows"][flow]["status"] == PASS and vals and all(_number(v) for v in vals)
        if c["scope"] == "ratio":
            per_run.append(1 if complete and all(v == 1 for v in vals) else 0)
        else:
            per_run.append(sum(vals) if complete else None)
    bound, limit = _bound(c)
    within = (lambda v: v <= limit) if bound == "max" else (lambda v: v >= limit)
    result = {"flow": flow, **c, "values": per_run}
    if c["scope"] == "ratio":
        value = sum(per_run) / len(per_run)
        return result | {"value": value, "ok": within(value)}
    if any(v is None for v in per_run):
        missing = [i + 1 for i, v in enumerate(per_run) if v is None]
        return result | {"value": None, "ok": False, "reason": f"no {c['metric']} in run {missing}"}
    if c["scope"] == "p95":
        value = sorted(per_run)[math.ceil(0.95 * len(per_run)) - 1]
        return result | {"value": value, "ok": within(value)}
    value = max(per_run) if bound == "max" else min(per_run)
    return result | {"value": value, "ok": all(within(v) for v in per_run)}


def runs_needed(criteria: dict) -> int:
    return max([c.get("runs", 1) for items in criteria["flows"].values() for c in items] or [1])


def flaky_steps(flows: dict, runs: list[dict]) -> list[str]:
    out = []
    for f, steps in flows.items():
        for s in steps:
            seen = {_row(run, f, s)["status"] for run in runs}
            if PASS in seen and len(seen) > 1:
                out.append(f"{f}/{s}")
    return out


def _files(root: Path, rel: str):
    p = root / rel
    if p.is_file():
        yield p
        return
    for f in sorted(p.rglob("*")):
        if f.is_file() and not _SKIP_DIRS & set(f.relative_to(root).parts):
            yield f


def lint(root: Path, tests: list[str]) -> list[str]:
    """Findings as `file:line: rule: text`. `tests` are paths relative to the repo root."""
    missing = [t for t in tests if not (root / t).exists()]
    if missing:
        raise DevflowError(f"lint paths not found: {', '.join(missing)}")
    found = []

    def scan(path: Path, rules):
        try:
            text = path.read_text()
        except (UnicodeDecodeError, OSError):
            return
        for n, line in enumerate(text.splitlines(), 1):
            for rule, rx in rules:
                if rx.search(line):
                    found.append(f"{path.relative_to(root)}:{n}: {rule}: {line.strip()[:120]}")
                    break

    seen = set()
    for rel in tests:
        for f in _files(root, rel):
            if f not in seen:
                seen.add(f)
                scan(f, _RETRY + _TEST_ONLY)
    for pattern in _CONFIG_GLOBS:
        for f in sorted(root.glob(pattern)):
            if f.is_file() and f not in seen:
                seen.add(f)
                scan(f, _RETRY)
    return found


def _break_state(root: Path) -> Path:
    return root / git(root, "rev-parse", "--git-path", "devflow-e2e-break.json")


def _dirty(root: Path) -> dict[str, str | None]:
    """Changed and untracked paths, with a hash of their content (None when deleted)."""
    status = subprocess.run(
        ["git", "status", "--porcelain", "-uall", "-z"], cwd=root, capture_output=True, text=True, check=True
    ).stdout  # not `git()`: its strip would cut the leading space of the first status code
    return {
        line[3:]: _hash(root / line[3:])
        for line in status.split("\0")
        if line and not line[3:].startswith(REPORTS + "/")
    }


def _is_test(rel: str, tests: list[str]) -> bool:
    if any(rel == t or rel.startswith(t + "/") for t in tests):
        return True
    name = Path(rel).name
    parts = set(Path(rel).parts[:-1])
    return bool(
        re.search(r"\.(?:spec|test)\.\w+$|^test_.*\.py$|_test\.(?:py|go|rs)$", name)
        or parts & {"tests", "test", "e2e", "__tests__"}
    )


def break_start(root: Path, file: str) -> str:
    state = _break_state(root)
    if state.exists():
        active = json.loads(state.read_text())["file"]
        raise DevflowError(f"a break is already active on {active}. Restore it first: devflow e2e break restore")
    tests = load_flows(root)["tests"]
    rel = repo_path(root, Path.cwd(), file)
    if not git(root, "ls-files", "--", rel):
        raise DevflowError(f"{rel} is not tracked by git, so it cannot be restored from HEAD")
    if _is_test(rel, tests):
        raise DevflowError(f"{rel} is a test file. Break the product code on the path of the step, not the suite")
    dirty = _dirty(root)
    if rel in dirty:
        raise DevflowError(f"{rel} has uncommitted changes. Ask the owner to commit them. The break restores from HEAD")
    state.write_text(json.dumps({"file": rel, "head": git(root, "rev-parse", "HEAD"), "others": dirty}))
    return f"break started on {rel}. Make a one-line break, then: devflow e2e run --expect-fail FLOW/STEP -- <cmd>\n"


def break_check(root: Path) -> dict:
    state = _break_state(root)
    if not state.exists():
        raise DevflowError("--expect-fail needs a break: devflow e2e break start FILE, then edit FILE")
    s = json.loads(state.read_text())
    now = _dirty(root)
    if s["file"] not in now:
        raise DevflowError(f"{s['file']} has no change yet: make the break first")
    others = {k: v for k, v in now.items() if k != s["file"]}
    if others != s["others"]:
        changed = sorted(k for k in set(others) | set(s["others"]) if others.get(k) != s["others"].get(k))
        raise DevflowError(f"the break must change only {s['file']}. These changed too: {', '.join(changed)}")
    diff = git(root, "diff", "HEAD", "--", s["file"])
    body = diff.splitlines()[4:]
    changed = max(sum(ln.startswith("+") for ln in body), sum(ln.startswith("-") for ln in body))
    if changed > MAX_BREAK_LINES:
        raise DevflowError(f"the break changes {changed} lines. Keep it at {MAX_BREAK_LINES} or less")
    return {"file": s["file"], "diff": diff}


def break_restore(root: Path) -> str:
    state = _break_state(root)
    if not state.exists():
        return "no active break"
    s = json.loads(state.read_text())
    if git(root, "rev-parse", "HEAD") != s["head"]:
        raise DevflowError(f"HEAD moved since the break started. Restore {s['file']} by hand from {s['head'][:7]}")
    git(root, "checkout", s["head"], "--", s["file"])
    state.unlink()
    return f"restored {s['file']} from HEAD"


def append_step(
    flow: str,
    step: str,
    status: str,
    duration_ms: float | None = None,
    evidence: list[str] | None = None,
    metrics: list[str] | None = None,
    model: str | None = None,
    error: str | None = None,
) -> None:
    """Append one event to $E2E_EVENTS. `metrics` are NAME=NUMBER strings."""
    path = os.environ.get("E2E_EVENTS")
    if not path:
        raise DevflowError("E2E_EVENTS is not set: call `devflow e2e step` from inside `devflow e2e run`")
    values = {}
    for m in metrics or []:
        k, sep, v = m.partition("=")
        try:
            values[k] = float(v)
        except ValueError:
            raise DevflowError(f"--metric needs NAME=NUMBER, not {m!r}") from None
        if not sep or not k:
            raise DevflowError(f"--metric needs NAME=NUMBER, not {m!r}")
    ev = {"flow": flow, "step": step, "status": status, "duration_ms": duration_ms}
    ev |= {"evidence": evidence or [], "metrics": values, "error": error}
    if model:
        ev["model"] = model
    with open(path, "a") as f:
        f.write(json.dumps(ev) + "\n")


def wait(argv: list[str], timeout: float, every: float = 0.1) -> tuple[int, str]:
    """Poll a condition command until it exits 0. A test waits on a state, never on a fixed time."""
    deadline = time.monotonic() + timeout
    while True:
        left = deadline - time.monotonic()
        try:
            last = subprocess.run(command(argv), capture_output=True, text=True, timeout=max(left, 0.01))
        except subprocess.TimeoutExpired:
            return FAIL, f"e2e wait: the condition command did not end in {timeout:g}s\n"
        if last.returncode == 0:
            return OK, ""
        if time.monotonic() >= deadline:
            out = "\n".join(tail(last.stdout + last.stderr, 10))
            return FAIL, f"e2e wait: the condition did not hold in {timeout:g}s\n{out}\n"
        time.sleep(every)


def _systemd_run_works() -> bool:
    try:
        r = subprocess.run(
            ["systemd-run", "--user", "--scope", "-q", "--", "true"],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0


def limited(argv: list[str], cpu: str, mem: str) -> list[str]:
    cmd = command(argv)
    if _systemd_run_works():
        return ["systemd-run", "--user", "--scope", "-q", "-p", f"CPUQuota={cpu}", "-p", f"MemoryMax={mem}", "--", *cmd]
    sys.stderr.write("devflow: systemd-run --user --scope failed. The suite runs without CPU and memory limits\n")
    return cmd


def _report_dir(root: Path, sha7: str, suffix: str) -> tuple[str, Path]:
    reports = root / REPORTS
    if not reports.exists():
        reports.mkdir(parents=True)
        (reports / ".gitignore").write_text("*\n")
    base = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{sha7}{suffix}"
    for i in range(1000):
        rid = base if i == 0 else f"{base}-{i}"
        try:
            (reports / rid).mkdir()
            return rid, reports / rid
        except FileExistsError:
            continue
    raise DevflowError(f"no free report id for {base}")


def _one_run(flows: dict, cmd: list[str], cwd: Path, out_dir: Path, index: int) -> dict:
    run_dir = out_dir / f"run-{index}"
    run_dir.mkdir()
    events_path, pw_path, log_path = run_dir / "events.jsonl", run_dir / "playwright.json", run_dir / "output.log"
    env = os.environ | {
        "E2E_EVENTS": str(events_path),
        "E2E_EVIDENCE": str(run_dir),
        "E2E_RUN": str(index),
        "PLAYWRIGHT_JSON_OUTPUT_NAME": str(pw_path),
        "PLAYWRIGHT_JSON_OUTPUT_FILE": str(pw_path),
    }
    t0 = time.monotonic()
    with open(log_path, "w") as log:
        code = subprocess.run(cmd, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT).returncode
    events, problems = read_events(events_path)
    try:
        events += playwright_events(pw_path)
    except (json.JSONDecodeError, AttributeError, TypeError) as e:
        problems.append(f"playwright.json is not a Playwright JSON report: {e}")
    result, more = evaluate_run(flows, events, run_dir)
    problems += more
    flows_ok = all(f["status"] == PASS for f in result.values())
    if code != 0 and flows_ok:
        problems.append(f"the command exited {code} with all steps passed")
    ok = code == 0 and not problems and flows_ok
    return {
        "index": index,
        "status": PASS if ok else FAILED,
        "exit_code": code,
        "duration_ms": round((time.monotonic() - t0) * 1000),
        "log": log_path.relative_to(out_dir).as_posix(),
        "log_tail": [] if ok else tail(log_path.read_text(errors="replace"), 15),
        "problems": problems,
        "flows": result,
    }


def run(
    cwd: Path,
    argv: list[str],
    *,
    repeat: int = 1,
    env_name: str = "local",
    expect: str | None = None,
    cpu: str = "800%",
    mem: str = "12G",
) -> Outcome:
    """Lint, run the suite `repeat` times (at least the `runs` of the criteria), and write the report.

    With `expect` (FLOW/STEP), this is a break test: the broken file is restored before this returns or raises.
    """
    root = toplevel(cwd)
    if not expect:
        if _break_state(root).exists():
            raise DevflowError("a break is active: run with --expect-fail FLOW/STEP, or `devflow e2e break restore`")
        return _run(root, cwd, argv, repeat, env_name, None, cpu, mem)
    try:
        return _run(root, cwd, argv, repeat, env_name, expect, cpu, mem)
    except BaseException:
        break_restore(root)  # on success `_run` already restored and wrote the result into the report
        raise


def _run(root, cwd, argv, repeat, env_name, expect, cpu, mem) -> Outcome:
    flows_doc = load_flows(root)
    flows = flows_doc["flows"]
    criteria = load_criteria(root, flows)
    findings = lint(root, flows_doc["tests"])
    if findings:
        raise DevflowError(
            "the flake lint found sleeps, retries, skips or focus in the suite. Wait on a condition, "
            "fix the cause, never hide it:\n  " + "\n  ".join(findings)
        )
    target = None
    if expect:
        flow, _, step = expect.rpartition("/")
        if flow not in flows or step not in flows[flow]:
            raise DevflowError(f"--expect-fail {expect}: not a FLOW/STEP of {FLOWS}")
        target = (flow, step)
    brk = break_check(root) if target else None

    head = git(root, "rev-parse", "HEAD", check=False)
    n = max(repeat, runs_needed(criteria))
    rid, out_dir = _report_dir(root, head[:7] or "nohead", "-expect-fail" if target else "")
    criteria_hash = _hash(root / CRITERIA)
    meta = {
        "commit": head,
        "dirty": bool(_dirty(root)),
        "branch": git(root, "branch", "--show-current", check=False),
        "date": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "host": socket.gethostname(),
        "os": platform.platform(),
        "env": env_name,
        "command": shlex.join(argv) if len(argv) > 1 else argv[0],
        "cwd": os.path.relpath(cwd, root),
        "repeat": n,
        "criteria_sha": criteria_hash[:12] if criteria_hash else None,
        "criteria_committed": not git(root, "status", "--porcelain", "--", CRITERIA),
        "break": brk,
    }
    started = time.monotonic()
    cmd = limited(argv, cpu, mem)
    runs = [_one_run(flows, cmd, cwd, out_dir, i + 1) for i in range(n)]
    meta["duration_ms"] = round((time.monotonic() - started) * 1000)
    meta["models"] = sorted(
        {r["model"] for run in runs for f in run["flows"].values() for r in f["steps"] if r.get("model")}
    )

    verdicts = [check_criterion(f, c, flows, runs) for f, items in criteria["flows"].items() for c in items]
    flaky = flaky_steps(flows, runs)
    report = {"schema": SCHEMA, "id": rid, "meta": meta, "flows": flows, "runs": runs}
    report |= {"criteria": verdicts, "flaky": flaky, "totals": _totals(runs)}
    if target:
        try:
            restored, is_restored = break_restore(root), True
        except DevflowError as e:
            restored, is_restored = f"NOT restored: {e}", False
        met = all(met_expected_failure(r, *target) for r in runs)
        report["expect_fail"] = {"target": "/".join(target), "met": met, "restored": restored}
        report["verdict"] = PASS if met and is_restored else FAILED
    else:
        good = all(r["status"] == PASS for r in runs) and all(v["ok"] for v in verdicts) and not flaky
        report["verdict"] = PASS if good else FAILED

    json_path, md_path = out_dir.with_suffix(".json"), out_dir.with_suffix(".md")
    json_path.write_text(json.dumps(report, indent=2) + "\n")
    md = render_md(report)
    md_path.write_text(md)
    return Outcome(OK if report["verdict"] == PASS else FAIL, md, json_path, md_path)


def _totals(runs: list[dict]) -> dict:
    sums = {}
    for r in runs:
        for f in r["flows"].values():
            for row in f["steps"]:
                for k, v in row["metrics"].items():
                    sums[k] = sums.get(k, 0) + v
    return sums


def _ms(v) -> str:
    if v is None:
        return "–"
    return f"{v / 1000:.2f} s" if v >= 1000 else f"{v:.0f} ms"


def _fmt(v, metric: str) -> str:
    if v is None:
        return "–"
    if metric.endswith("_ms"):
        return _ms(v)
    return f"{v:.2f}".rstrip("0").rstrip(".") if isinstance(v, float) else str(v)


def render_md(rep: dict) -> str:
    m, runs, rid = rep["meta"], rep["runs"], rep["id"]
    n = len(runs)
    title = "Break test" if "expect_fail" in rep else "E2E report"
    out = [f"# {title} · {m['env']} · {m['commit'][:7]}", ""]
    verdict = f"**Verdict: {rep['verdict'].upper()}**"
    if "expect_fail" in rep:
        ef = rep["expect_fail"]
        said = "failed at" if ef["met"] else "did NOT fail first at"
        verdict += f": the suite {said} `{ef['target']}`. {ef['restored']}."
    out += [verdict, ""]
    dirty = " (uncommitted changes)" if m["dirty"] else ""
    crit = "" if m["criteria_committed"] else " (uncommitted)"
    out += [
        "| | |",
        "|---|---|",
        f"| commit | `{m['commit'][:7]}`{dirty} on `{m['branch']}` |",
        f"| date | {m['date']} |",
        f"| environment | {m['env']} · {m['host']} |",
        f"| command | `{m['command']}` |",
        f"| runs | {n} · {_ms(m['duration_ms'])} |",
        f"| criteria | `{m['criteria_sha']}`{crit} |",
    ]
    if m["models"]:
        out.append(f"| models | {', '.join(m['models'])} |")
    out.append("")
    if m.get("break"):
        out += [f"Break in `{m['break']['file']}`:", "", "```diff", m["break"]["diff"], "```", ""]

    out += ["## Steps", "", "| Flow | Step | Result | Duration |", "|---|---|---|---|"]
    for flow, steps in rep["flows"].items():
        for s in steps:
            rows = [_row(run, flow, s) for run in runs]
            passed = sum(r["status"] == PASS for r in rows)
            result = rows[0]["status"] if n == 1 else f"{passed}/{n} pass"
            durs = [r["duration_ms"] for r in rows if r["duration_ms"] is not None]
            dur = _ms(statistics.median(durs)) if durs else "–"
            out.append(f"| {flow} | {s} | {result} | {dur} |")
    out.append("")

    out += ["## Evidence (run 1)", ""]
    for flow in rep["flows"]:
        files = runs[0]["flows"][flow]["evidence"]
        links = ", ".join(f"[{Path(e).name}]({rid}/run-1/{e})" for e in files[:5]) or "none"
        more = f", and {len(files) - 5} more in the JSON report" if len(files) > 5 else ""
        out.append(f"- {flow}: {links}{more}")
    out.append("")

    if rep["criteria"]:
        out += ["## Criteria", "", "| Flow | Criterion | Value | Result |", "|---|---|---|---|"]
        for v in rep["criteria"]:
            bound, limit = _bound(v)
            where = f"{v['step']} " if "step" in v else ""
            sign = "≤" if bound == "max" else "≥"
            label = f"{where}{v['metric']} {v['scope']} {sign} {_fmt(limit, v['metric'])}"
            value = f"{v['value']:.0%}" if v["scope"] == "ratio" else _fmt(v["value"], v["metric"])
            ok = "pass" if v["ok"] else f"FAIL{': ' + v['reason'] if v.get('reason') else ''}"
            out.append(f"| {v['flow']} | {label} | {value} | {ok} |")
        out.append("")

    if rep["totals"]:
        out += ["## Totals", "", " · ".join(f"{k}: {_fmt(v, k)}" for k, v in sorted(rep["totals"].items())), ""]

    issues = [f"- flaky: `{s}` changed result between runs" for s in rep["flaky"]]
    for r in runs:
        if r["status"] == PASS:
            continue
        ff = first_failure(rep["flows"], r)
        if ff:
            flow, step = ff
            row = _row(r, flow, step) if step else {}
            why = row.get("error") or "; ".join(r["flows"][flow]["errors"]) or row.get("status")
            issues.append(f"- run {r['index']}: first failure `{flow}/{step or '(flow)'}`: {why}")
        issues += [f"- run {r['index']}: {p}" for p in r["problems"]]
        if r["exit_code"]:
            issues.append(f"- run {r['index']}: exit {r['exit_code']}, log `{rid}/{r['log']}`")
    if issues:
        out += ["## Failures", "", *issues[:20], ""]
    failed = next((r for r in runs if r["log_tail"]), None)
    if failed:
        out += [f"## Log tail (run {failed['index']})", "", "```", *failed["log_tail"], "```", ""]
    return "\n".join(out)
