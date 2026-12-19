import json
import shutil
import unittest

from devflow_helpers import Sandbox

from devflow.gh_org import owner

# A fake gh: logs every call, gives a token per account, and records the GH_TOKEN that the child saw.
FAKE_GH = r"""
state="$FAKE_GH"
echo "$*" >> "$state/calls"
if [ "$1 $2" = "auth token" ]; then
  [ -f "$state/no-token" ] && exit 1
  echo "gho_SECRET_$6"; exit 0
fi
printf '%s' "${GH_TOKEN-unset}" > "$state/child-token"
echo "gh ran: $*"
exit "${FAKE_GH_EXIT:-0}"
"""


class GhOrgTests(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()
        self.state = self.sb.tmp / "ghstate"
        self.state.mkdir()
        fake = self.sb.tool("gh", FAKE_GH)
        self.assertEqual(shutil.which("gh", path=self.sb.env["PATH"]), str(fake), "the real gh must never run")
        self.repo = self.sb.repo()
        self.config = self.sb.tmp / "gh-accounts.json"
        self.config.write_text(json.dumps({"default": "matiaslapolla", "owners": {"AcmeCorp": "work-account"}}))

    def origin(self, url):
        self.sb.git(self.repo, "remote", "add", "origin", url)

    def gh(self, *args, exit_code=0, cwd=None, token=""):
        return self.sb.run(
            cwd or self.repo,
            "gh-org",
            *args,
            env={
                "FAKE_GH": str(self.state),
                "FAKE_GH_EXIT": str(exit_code),
                "GH_TOKEN": token,
                "DEVFLOW_GH_ACCOUNTS": str(self.config),
            },
        )

    def calls(self):
        return (self.state / "calls").read_text().splitlines()

    def child_token(self):
        return (self.state / "child-token").read_text()

    def test_org_repo_runs_with_the_org_token_and_never_switches(self):
        self.origin("git@github.com:acmecorp/app.git")
        r = self.gh("pr", "create", "--fill", exit_code=1)
        self.assertEqual(r.returncode, 1)
        self.assertIn("gh ran: pr create --fill", r.stdout)
        self.assertEqual(self.child_token(), "gho_SECRET_work-account")
        self.assertIn("auth token --hostname github.com --user work-account", self.calls())
        self.assertFalse(any(c.startswith("auth switch") for c in self.calls()))

    def test_personal_and_unknown_owners_use_the_default_account(self):
        self.origin("https://github.com/someone/x")
        self.assertEqual(self.gh("repo", "view").returncode, 0)
        self.assertEqual(self.child_token(), "gho_SECRET_matiaslapolla")

    def test_no_origin_and_outside_a_repo_use_the_default(self):
        self.gh("api", "user")
        self.assertEqual(self.child_token(), "gho_SECRET_matiaslapolla")
        self.gh("api", "user", cwd=self.sb.tmp)
        self.assertEqual(self.child_token(), "gho_SECRET_matiaslapolla")

    def test_account_flag_uses_any_account_and_is_not_passed_to_gh(self):
        self.origin("git@github.com:acmecorp/app.git")
        r = self.gh("--account", "teammate", "pr", "list", "--author", "--account")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(self.child_token(), "gho_SECRET_teammate")
        self.assertIn("gh ran: pr list --author --account", r.stdout)
        self.gh("--account=other", "api", "user")
        self.assertEqual(self.child_token(), "gho_SECRET_other")

    def test_account_flag_without_a_name_is_an_error(self):
        r = self.gh("--account")
        self.assertEqual(r.returncode, 2)
        self.assertIn("--account needs", r.stderr)

    def test_a_token_the_caller_set_is_used_as_given(self):
        self.origin("git@github.com:acmecorp/app.git")
        self.gh("pr", "list", token="ghp_GIVEN")
        self.assertEqual(self.child_token(), "ghp_GIVEN")
        self.assertFalse(any(c.startswith("auth token") for c in self.calls()))

    def test_no_config_runs_gh_with_its_active_account(self):
        self.config.unlink()
        self.origin("git@github.com:acmecorp/app.git")
        self.assertEqual(self.gh("pr", "list").returncode, 0)
        self.assertEqual(self.child_token(), "unset")
        self.assertFalse(any(c.startswith("auth token") for c in self.calls()))

    def test_a_broken_config_is_an_error(self):
        self.config.write_text("{not json")
        r = self.gh("pr", "list")
        self.assertEqual(r.returncode, 2)
        self.assertIn("cannot read", r.stderr)

    def test_never_prints_the_token(self):
        self.origin("git@github.com:acmecorp/app.git")
        r = self.gh("pr", "list")
        self.assertNotIn("gho_SECRET", r.stdout + r.stderr)

    def test_missing_token_is_an_error_and_runs_nothing(self):
        (self.state / "no-token").write_text("")
        r = self.gh("pr", "list")
        self.assertEqual(r.returncode, 2)
        self.assertIn("gh auth login", r.stderr)
        self.assertNotIn("pr list", self.calls())

    def test_owner_parsing(self):
        self.assertEqual(owner("git@github.com:AcmeCorp/app.git"), "acmecorp")
        self.assertEqual(owner("ssh://git@github.com/acmecorp/app"), "acmecorp")
        self.assertEqual(owner("https://github.com/matiaslapolla/x.git"), "matiaslapolla")
        self.assertIsNone(owner("/srv/git/x.git"))


if __name__ == "__main__":
    unittest.main()
