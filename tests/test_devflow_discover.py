import atexit
import shutil
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from devflow import redact  # noqa: E402
from devflow.discover import Check, discover  # noqa: E402


def tree(files: dict[str, str]) -> Path:
    root = Path(tempfile.mkdtemp())
    atexit.register(shutil.rmtree, root, ignore_errors=True)
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return root


def cmds(root: Path, fast=False) -> list[str]:
    return [c.cmd for c in discover(root, "MB", fast)]


class DiscoverTests(unittest.TestCase):
    def test_pnpm_repo(self):
        root = tree(
            {
                "package.json": json.dumps(
                    {"scripts": {"type-check": "tsc", "lint": "eslint .", "test": "vitest", "build": "next build"}}
                ),
                "pnpm-lock.yaml": "",
                "yarn.lock": "",
                "tsconfig.json": "{}",
            }
        )
        self.assertEqual(
            cmds(root),
            [
                "pnpm run type-check",
                "pnpm run lint",
                "CI=1 pnpm run test",
                "pnpm run build",
                "git diff --check MB HEAD",
            ],
        )
        self.assertNotIn("pnpm run build", cmds(root, fast=True))

    def test_npm_without_typecheck_script_uses_tsc_and_skips_placeholder_test(self):
        root = tree(
            {
                "package.json": json.dumps({"scripts": {"test": 'echo "Error: no test specified" && exit 1'}}),
                "package-lock.json": "{}",
                "tsconfig.json": "{}",
            }
        )
        self.assertEqual(cmds(root), ["npx --no-install tsc --noEmit", "git diff --check MB HEAD"])

    def test_python_unittest_repo_like_this_one(self):
        root = tree({"tests/test_x.py": "", "tests/helpers.py": "", "scripts/a/__init__.py": ""})
        self.assertEqual(cmds(root), ["python3 -m unittest discover -s tests -q", "git diff --check MB HEAD"])

    def test_this_repo(self):
        self.assertIn("python3 -m unittest discover -s tests -q", cmds(Path(__file__).resolve().parents[1]))

    def test_python_uv_pytest_ruff_mypy(self):
        root = tree(
            {
                "pyproject.toml": "[project]\nname='x'\n[tool.pytest.ini_options]\n[tool.ruff]\n[tool.mypy]\n",
                "uv.lock": "",
            }
        )
        self.assertEqual(
            cmds(root), ["uv run pytest -q", "uv run ruff check .", "uv run mypy .", "git diff --check MB HEAD"]
        )

    def test_poetry_pyright(self):
        root = tree({"pyproject.toml": "[tool.poetry]\nname='x'\n", "pyrightconfig.json": "{}", "tests/test_a.py": ""})
        self.assertEqual(
            cmds(root),
            ["poetry run python -m unittest discover -s tests -q", "poetry run pyright", "git diff --check MB HEAD"],
        )

    def test_cargo_and_tauri(self):
        root = tree(
            {
                "Cargo.toml": "[package]\n",
                "src-tauri/Cargo.toml": "[package]\n",
                "package.json": json.dumps({"scripts": {"build": "vite build"}}),
                "bun.lock": "",
            }
        )
        self.assertEqual(
            cmds(root),
            [
                "bun run build",
                "cargo check --all-targets",
                "cargo clippy --all-targets -- -D warnings",
                "cargo test",
                "cargo check --manifest-path src-tauri/Cargo.toml --all-targets",
                "cargo clippy --manifest-path src-tauri/Cargo.toml --all-targets -- -D warnings",
                "cargo test --manifest-path src-tauri/Cargo.toml",
                "git diff --check MB HEAD",
            ],
        )

    def test_laravel(self):
        root = tree(
            {
                "composer.json": json.dumps(
                    {"require": {"laravel/framework": "^11"}, "require-dev": {"laravel/pint": "^1"}}
                ),
                "artisan": "",
                "phpstan.neon": "",
                "phpunit.xml": "",
                "package.json": json.dumps({"scripts": {"build": "vite build"}}),
                "package-lock.json": "{}",
            }
        )
        self.assertEqual(
            cmds(root),
            [
                "npm run build",
                "vendor/bin/pint --test",
                "vendor/bin/phpstan analyse --no-progress",
                "php artisan test",
                "git diff --check MB HEAD",
            ],
        )

    def test_php_pest_without_artisan(self):
        root = tree({"composer.json": json.dumps({"require-dev": {"pestphp/pest": "^2"}})})
        self.assertEqual(cmds(root), ["vendor/bin/pest", "git diff --check MB HEAD"])

    def test_composer_requires_as_lists(self):
        root = tree({"composer.json": json.dumps({"require": ["laravel/pint"], "require-dev": ["pestphp/pest"]})})
        self.assertEqual(cmds(root), ["git diff --check MB HEAD"])

    def test_makefile_targets(self):
        root = tree(
            {"Makefile": "lint:\n\truff .\ntest: lint\n\tpytest\nbuild:\n\tx\nVAR := 1\n", "pyproject.toml": ""}
        )
        self.assertEqual(cmds(root), ["make lint", "make test", "make build", "git diff --check MB HEAD"])
        root = tree({"Makefile": "check:\n\tall\ntest:\n\tt\n"})
        self.assertEqual(cmds(root), ["make check", "git diff --check MB HEAD"])

    def test_gate_json_override(self):
        root = tree(
            {
                ".claude/gate.json": json.dumps({"checks": [{"name": "unit", "cmd": "./run-tests"}]}),
                "package.json": json.dumps({"scripts": {"test": "jest"}}),
            }
        )
        self.assertEqual(
            discover(root, "MB"), [Check("unit", "./run-tests"), Check("diff-check", "git diff --check MB HEAD")]
        )
        bad = tree({".claude/gate.json": json.dumps({"checks": [{"name": "x"}]})})
        with self.assertRaises(ValueError):
            discover(bad, "MB")

    def test_gate_json_fast_list(self):
        both = {"checks": [{"name": "full", "cmd": "make all"}], "fast": [{"name": "lint", "cmd": "make lint"}]}
        root = tree({".claude/gate.json": json.dumps(both)})
        self.assertEqual(discover(root, "MB", fast=True)[0], Check("lint", "make lint"))
        self.assertEqual(discover(root, "MB")[0], Check("full", "make all"))
        only_fast = tree(
            {
                ".claude/gate.json": json.dumps({"fast": [{"name": "lint", "cmd": "make lint"}]}),
                "package.json": json.dumps({"scripts": {"build": "next build"}}),
            }
        )
        self.assertEqual(discover(only_fast, "MB", fast=True)[0], Check("lint", "make lint"))
        self.assertEqual(discover(only_fast, "MB")[0], Check("build", "npm run build"))


class RedactTests(unittest.TestCase):
    def test_patterns(self):
        cases = {
            "key sk-ant-api03-abcdefghijklmnopqrstuv end": "sk-ant",
            "ghp_abcdefghijklmnopqrstuvwxyz0123456789": "ghp_abc",
            "gho_abcdefghijklmnopqrstuvwxyz0123456789": "gho_abc",
            "github_pat_11ABCDEFG0123456789_abcdefghijk": "github_pat_11",
            "AKIAIOSFODNN7EXAMPLE": "IOSFODNN7",
            "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload": "eyJhbG",
            "curl -d password=hunter2&user=x": "hunter2",
            "export API_TOKEN='abc123xyz'": "abc123xyz",
            "secret: s3cr3tvalue": "s3cr3tvalue",
        }
        for text, leaked in cases.items():
            with self.subTest(text=text):
                out = redact(text)
                self.assertNotIn(leaked, out)
                self.assertIn("REDACTED", out)
        self.assertEqual(redact("plain text, no secrets"), "plain text, no secrets")


if __name__ == "__main__":
    unittest.main()
