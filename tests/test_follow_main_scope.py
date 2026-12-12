"""Follow-main records the actual commit and root tree of each dependency checkout and reconciles them."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from topolib import load_cli_args

ROOT = Path(__file__).resolve().parents[1]
cli_args = load_cli_args()
ci_checks = cli_args.load_vendored("topontology_ci_checks", ROOT / "scripts/ci_checks.py")

# A faithful miniature of the provider call: equal identity and scope pass, anything else fails.
PROVIDER_STUB = '''def checkout_scope_report(declared, observed, *, expected_scope, observed_scope):
    same = declared == observed and expected_scope == observed_scope
    return {"gate": "passed" if same else "failed", "scope": expected_scope,
            "declared": declared, "observed": observed}
'''
REAL_PIN = dict(ci_checks.NAGOYA_PROVIDER)
PROVIDER_FILES = {
    "nagoyaction.py": "",
    "nagoyalib/__init__.py": "",
    "nagoyalib/parallel.py": "",
    "nagoyalib/role_tests.py": PROVIDER_STUB,
}


def git(cwd, *args):
    return subprocess.run(("git", *args), cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class FollowMainCheckoutScope(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        remotes = self.tmp / "remotes"
        config = self.tmp / "gitconfig"
        config.write_text(
            f'[user]\n\tname = test\n\temail = test@example.invalid\n[url "file://{remotes}/"]\n\tinsteadOf = {ci_checks.GITHUB}\n',
            encoding="utf-8")
        environment = patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": str(config), "GIT_CONFIG_NOSYSTEM": "1",
                                              "GIT_TERMINAL_PROMPT": "0"})
        environment.start()
        self.addCleanup(environment.stop)
        modules = patch.dict(sys.modules)
        modules.start()
        self.addCleanup(modules.stop)
        paths = patch.object(sys, "path", list(sys.path))
        paths.start()
        self.addCleanup(paths.stop)
        self.remotes = remotes / ci_checks.OWNER
        for name in ("NagoyAction", *ci_checks.DEPENDENCIES):
            self.make_repository(self.remotes / name, PROVIDER_FILES if name == "NagoyAction" else {name + ".txt": name})
        remote = self.remotes / "NagoyAction"
        git(remote, "config", "uploadpack.allowFilter", "true")
        git(remote, "config", "uploadpack.allowAnySHA1InWant", "true")
        pin = {"commit": git(remote, "rev-parse", "HEAD"), "tree": git(remote, "rev-parse", "HEAD^{tree}"),
               "paths": ci_checks.NAGOYA_PROVIDER["paths"]}
        pinned = patch.object(ci_checks, "NAGOYA_PROVIDER", pin)
        pinned.start()
        self.addCleanup(pinned.stop)
        self.pin = pin
        self.candidate = self.make_repository(self.tmp / "TopOntoLogy", {"candidate.txt": "candidate"})
        self.parent = self.tmp / "parent"
        self.parent.mkdir()

    @staticmethod
    def make_repository(path, files):
        path.mkdir(parents=True)
        git(path, "init", "-q")
        for relative, text in files.items():
            (path / relative).parent.mkdir(parents=True, exist_ok=True)
            (path / relative).write_text(text, encoding="utf-8")
        git(path, "add", "-A")
        git(path, "commit", "-q", "-m", "fixture")
        return path

    def test_actual_commit_and_tree_of_every_checkout_are_recorded(self):
        report = ci_checks._record_checkout_scope(self.candidate, self.parent)
        self.assertEqual(report["gate"], "passed")
        self.assertEqual(report["scope"], "follow-main-check/" + git(self.candidate, "rev-parse", "HEAD"))
        self.assertEqual([row["id"] for row in report["declared"]], ["NagoyAction", *ci_checks.DEPENDENCIES])
        self.assertEqual(report["declared"], report["observed"])
        for row in report["observed"]:
            remote = self.remotes / row["id"]
            checkout = self.parent / ("providers/NagoyAction" if row["id"] == "NagoyAction" else row["id"])
            self.assertEqual(row["repository"], ci_checks.OWNER + "/" + row["id"])
            self.assertEqual(row["commit_sha"], git(remote, "rev-parse", "HEAD"))
            self.assertEqual(row["root_tree_sha"], git(remote, "rev-parse", "HEAD^{tree}"))
            self.assertEqual(row["commit_sha"], git(checkout, "rev-parse", "HEAD"))
            self.assertEqual(row["root_tree_sha"], git(checkout, "rev-parse", "HEAD^{tree}"))
        self.assertEqual(sorted(path.name for path in (self.parent / "providers/NagoyAction").iterdir() if path.name != ".git"),
                         ["nagoyaction.py", "nagoyalib"])
        self.assertEqual((self.parent / "ONTO/ONTO.txt").read_text(encoding="utf-8"), "ONTO")
        self.assertNotIn(str(self.parent / "providers/NagoyAction"), sys.path)

    def test_a_differing_observation_fails_the_gate_instead_of_passing(self):
        observe = ci_checks._checkout_identity

        def tampered(checkout, name):
            row = observe(checkout, name)
            return dict(row, root_tree_sha="0" * 40) if name == "TaxOntOy" else row

        with patch.object(ci_checks, "_checkout_identity", tampered):
            report = ci_checks._record_checkout_scope(self.candidate, self.parent)
        self.assertEqual(report["gate"], "failed")

    def test_provider_that_differs_from_its_pin_is_never_imported(self):
        with patch.object(ci_checks, "NAGOYA_PROVIDER", dict(self.pin, tree="0" * 40)):
            with self.assertRaisesRegex(RuntimeError, "differs from its pin"):
                ci_checks._record_checkout_scope(self.candidate, self.parent)
        self.assertNotIn("nagoyalib.role_tests", sys.modules)

    def test_remote_without_one_head_is_not_guessed(self):
        shutil.rmtree(self.remotes / "TaxOntOy")
        git(self.remotes, "init", "-q", "--bare", "TaxOntOy")
        with self.assertRaisesRegex(ValueError, "ambiguous remote HEAD: TaxOntOy"):
            ci_checks._record_checkout_scope(self.candidate, self.parent)

    def test_unreconciled_scope_is_printed_and_stops_before_the_tests(self):
        output = self.tmp / "candidate.xml"
        for gate in ("failed", "incomplete"):
            report = {"gate": gate, "schema": "nagoyaction-checkout-scope-report/1"}
            printed = io.StringIO()
            with patch.object(ci_checks, "_record_checkout_scope", return_value=report), \
                    patch.object(cli_args, "run_command") as run, contextlib.redirect_stdout(printed):
                with self.assertRaisesRegex(SystemExit, "candidate checkout scope " + gate):
                    ci_checks.cmd_follow_main_check(self.candidate, output)
            run.assert_not_called()
            self.assertFalse(output.exists())
            line = printed.getvalue()
            self.assertTrue(line.startswith("checkout-scope "), line)
            self.assertEqual(json.loads(line.removeprefix("checkout-scope ")), report)

    def test_pin_is_a_full_commit_and_tree_with_the_provider_files(self):
        for key in ("commit", "tree"):
            with self.subTest(key=key):
                self.assertRegex(REAL_PIN[key], r"^[0-9a-f]{40}$")
        self.assertEqual(set(REAL_PIN["paths"]), {"/" + name for name in PROVIDER_FILES})



if __name__ == "__main__":
    unittest.main()
