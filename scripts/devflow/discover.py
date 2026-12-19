"""Which checks a repo needs, decided only from its file tree."""

import configparser
import json
import re
import subprocess
import tomllib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Check:
    name: str
    cmd: str


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _json(path: Path) -> dict:
    try:
        data = json.loads(_read(path))
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _toml(path: Path) -> dict:
    try:
        return tomllib.loads(_read(path))
    except tomllib.TOMLDecodeError:
        return {}


def _local_override(root: Path) -> Path | None:
    """`<git common dir>/devflow/gate.json`: never committed, and every worktree of the repo reads it."""
    r = subprocess.run(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=root, capture_output=True, text=True
    )
    return Path(r.stdout.strip()) / "devflow" / "gate.json" if r.returncode == 0 else None


def override(root: Path, fast: bool = False) -> list[Check] | None:
    """The checks of `.claude/gate.json`, else of the local file in the git common dir.

    A `fast` list replaces `checks` for `--fast` runs. A file with only `fast` leaves the full run to discovery.
    """
    cfg = next((p for p in (root / ".claude" / "gate.json", _local_override(root)) if p and p.is_file()), None)
    if cfg is None:
        return None
    data = _json(cfg)
    key = "fast" if fast and "fast" in data else "checks"
    if key == "checks" and "checks" not in data and "fast" in data:
        return None
    checks = data.get(key)
    if not isinstance(checks, list):
        raise ValueError(f'{cfg}: expected {{"checks": [{{"name", "cmd"}}], "fast"?: [...]}}')
    out = []
    for c in checks:
        if not (isinstance(c, dict) and isinstance(c.get("name"), str) and isinstance(c.get("cmd"), str)):
            raise ValueError(f'{cfg}: every check needs string "name" and "cmd"')
        out.append(Check(c["name"], c["cmd"]))
    return out


def makefile(root: Path, fast: bool) -> list[Check]:
    text = next((_read(root / n) for n in ("GNUmakefile", "makefile", "Makefile") if (root / n).is_file()), "")
    targets = set(re.findall(r"^([A-Za-z][\w.-]*)\s*:(?!=)", text, re.M))
    if "check" in targets:
        return [Check("make check", "make check")]
    wanted = ["typecheck", "lint", "test"] + ([] if fast else ["build"])
    return [Check(f"make {t}", f"make {t}") for t in wanted if t in targets]


_NPM_PLACEHOLDER = 'echo "Error: no test specified" && exit 1'


def node(root: Path, fast: bool) -> list[Check]:
    pkg = _json(root / "package.json")
    if not (root / "package.json").is_file():
        return []
    if (root / "pnpm-lock.yaml").is_file():
        run, exe = "pnpm run", "pnpm exec"
    elif (root / "yarn.lock").is_file():
        run, exe = "yarn run", "yarn"
    elif (root / "bun.lockb").is_file() or (root / "bun.lock").is_file():
        run, exe = "bun run", "bunx"
    else:
        run, exe = "npm run", "npx --no-install"
    scripts = pkg.get("scripts") if isinstance(pkg.get("scripts"), dict) else {}
    checks = []
    tc = next((s for s in ("typecheck", "type-check") if s in scripts), None)
    if tc:
        checks.append(Check("typecheck", f"{run} {tc}"))
    elif (root / "tsconfig.json").is_file():
        checks.append(Check("typecheck", f"{exe} tsc --noEmit"))
    if "lint" in scripts:
        checks.append(Check("lint", f"{run} lint"))
    if "test" in scripts and scripts["test"].strip() != _NPM_PLACEHOLDER:
        checks.append(Check("test", f"CI=1 {run} test"))
    if "build" in scripts and not fast:
        checks.append(Check("build", f"{run} build"))
    return checks


def python(root: Path, fast: bool) -> list[Check]:
    pyproject = _toml(root / "pyproject.toml")
    tool = pyproject.get("tool", {}) if isinstance(pyproject.get("tool"), dict) else {}
    tests = list((root / "tests").glob("test_*.py")) + list((root / "test").glob("test_*.py"))
    markers = ("pyproject.toml", "setup.py", "setup.cfg", "requirements.txt")
    if not tests and not any((root / m).is_file() for m in markers):
        return []

    if (root / "uv.lock").is_file() or "uv" in tool:
        prefix, py = "uv run ", "uv run python"
    elif (root / "poetry.lock").is_file() or "poetry" in tool:
        prefix, py = "poetry run ", "poetry run python"
    else:
        prefix, py = "", "python3"

    setup_cfg = configparser.ConfigParser()
    try:
        setup_cfg.read_string(_read(root / "setup.cfg"))
    except configparser.Error:
        pass
    tox = _read(root / "tox.ini")
    deps = _read(root / "pyproject.toml") + _read(root / "requirements.txt") + _read(root / "requirements-dev.txt")

    checks = []
    pytest = (
        "pytest" in tool
        or (root / "pytest.ini").is_file()
        or (root / "conftest.py").is_file()
        or (root / "tests" / "conftest.py").is_file()
        or setup_cfg.has_section("tool:pytest")
        or "[pytest]" in tox
        or re.search(r"\bpytest\b", deps)
    )
    if pytest:
        checks.append(Check("test", f"{prefix}pytest -q"))
    elif tests:
        start = tests[0].parent.name
        checks.append(Check("test", f"{py} -m unittest discover -s {start} -q"))
    if "ruff" in tool or (root / "ruff.toml").is_file() or (root / ".ruff.toml").is_file():
        checks.append(Check("lint", f"{prefix}ruff check ."))
    if "mypy" in tool or (root / "mypy.ini").is_file() or setup_cfg.has_section("mypy"):
        checks.append(Check("typecheck", f"{prefix}mypy ."))
    elif "pyright" in tool or (root / "pyrightconfig.json").is_file():
        checks.append(Check("typecheck", f"{prefix}pyright"))
    return checks


def rust(root: Path, fast: bool) -> list[Check]:
    checks = []
    for sub in ("", "src-tauri"):
        manifest = root / sub / "Cargo.toml"
        if not manifest.is_file():
            continue
        mp = f" --manifest-path {sub}/Cargo.toml" if sub else ""
        tag = f" ({sub})" if sub else ""
        checks += [
            Check(f"cargo check{tag}", f"cargo check{mp} --all-targets"),
            Check(f"clippy{tag}", f"cargo clippy{mp} --all-targets -- -D warnings"),
            Check(f"cargo test{tag}", f"cargo test{mp}"),
        ]
    return checks


def php(root: Path, fast: bool) -> list[Check]:
    if not (root / "composer.json").is_file():
        return []
    composer = _json(root / "composer.json")
    reqs = {k for key in ("require", "require-dev") if isinstance(composer.get(key), dict) for k in composer[key]}
    checks = []
    if "laravel/pint" in reqs or (root / "pint.json").is_file():
        checks.append(Check("pint", "vendor/bin/pint --test"))
    if any((root / n).is_file() for n in ("phpstan.neon", "phpstan.neon.dist", "phpstan.dist.neon")):
        checks.append(Check("phpstan", "vendor/bin/phpstan analyse --no-progress"))
    if (root / "artisan").is_file():
        checks.append(Check("test", "php artisan test"))
    elif "pestphp/pest" in reqs:
        checks.append(Check("test", "vendor/bin/pest"))
    elif (root / "phpunit.xml").is_file() or (root / "phpunit.xml.dist").is_file():
        checks.append(Check("test", "vendor/bin/phpunit"))
    return checks


def discover(root: Path, base: str, fast: bool = False) -> list[Check]:
    """Ordered checks for `root`; `base` is the merge-base sha the diff check compares against."""
    checks = override(root, fast)
    if checks is None:
        checks = makefile(root, fast)
        if not checks:
            checks = node(root, fast) + python(root, fast) + rust(root, fast) + php(root, fast)
    return checks + [Check("diff-check", f"git diff --check {base} HEAD")]
