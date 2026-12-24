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
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

from topolib import load_cli_args

ROOT = Path(__file__).resolve().parents[1]
cli_args = load_cli_args()
ci_checks = cli_args.load_vendored("topontology_ci_checks", ROOT / "scripts/ci_checks.py")
xprobe = cli_args.load_vendored("topontology_xprobe", ROOT / "tests/xprobe.py")

# The stub models equality and scope only. Malformed object IDs are setup errors in the real provider.
PROVIDER_STUB = '''def checkout_scope_report(declared, observed, *, expected_scope, observed_scope):
    if expected_scope != observed_scope:
        raise ValueError("checkout attempt scope mismatch")
    same = declared == observed
    return {"gate": "passed" if same else "failed", "scope": expected_scope,
            "declared": declared, "observed": observed,
            "verdicts": {row["id"]: row in observed for row in declared}}
'''
REAL_PIN = dict(ci_checks.NAGOYA_PROVIDER)
PROVIDER_FILES = {
    "nagoyaction.py": "",
    "nagoyalib/__init__.py": "",
    "nagoyalib/parallel.py": "",
    "nagoyalib/role_tests.py": PROVIDER_STUB,
    "vendor/gh_identity.py": '''import os, subprocess
def checkout_tree_identity(root):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=root, text=True).strip()
    return {"repository": git("config", "--get", "remote.origin.url").removeprefix("https://github.com/"),
            "commit_sha": git("rev-parse", "HEAD"), "root_tree_sha": git("rev-parse", "HEAD^{tree}"),
            "schema": "gh-identity-checkout-tree/1"}
def actions_environment_identity():
    return {"run_id": {"123": "123"}.get(os.getenv("GITHUB_RUN_ID")),
            "run_attempt": {"1": "1", "2": "2"}.get(os.getenv("GITHUB_RUN_ATTEMPT"))}
''',
}
PYTEST_REPORT = ('<?xml version="1.0" encoding="utf-8"?><testsuites name="pytest tests">'
                 '<testsuite name="pytest" errors="0" failures="1" skipped="0" tests="3">'
                 '<testcase classname="tests.test_a" name="test_a" time="0.1"><failure message="x"/></testcase>'
                 '</testsuite></testsuites>')


def git(cwd, *args):
    return subprocess.run(("git", *args), cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def evidence_for(gate, verdicts):
    return {"report": {"gate": gate, "verdicts": verdicts, "schema": "nagoyaction-checkout-scope-report/1"},
            "selection": [{"id": "ONTO", "tip": "a" * 40, "selected": "b" * 40, "skipped_first_parent": 1}]}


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
        for key in ("GITHUB_ACTIONS", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT"):
            os.environ.pop(key, None)
        modules = patch.dict(sys.modules)
        modules.start()
        self.addCleanup(modules.stop)
        paths = patch.object(sys, "path", list(sys.path))
        paths.start()
        self.addCleanup(paths.stop)
        self.remotes = remotes / ci_checks.OWNER
        self.merges = {name: self.make_dependency(name, after=2) for name in ci_checks.DEPENDENCIES}
        remote = self.remotes / "NagoyAction"
        self.make_repository(remote, PROVIDER_FILES)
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
        git(path, "init", "-q", "-b", "main")
        for relative, text in files.items():
            (path / relative).parent.mkdir(parents=True, exist_ok=True)
            (path / relative).write_text(text, encoding="utf-8")
        git(path, "add", "-A")
        git(path, "commit", "-q", "-m", "fixture")
        git(path, "config", "uploadpack.allowFilter", "true")
        git(path, "config", "uploadpack.allowAnySHA1InWant", "true")
        return path

    def make_dependency(self, name, *, after, merged=True):
        """A remote whose newest pull request merge is followed by after plain (squash or bot) commits."""
        path = self.make_repository(self.remotes / name, {name + ".txt": name})
        if merged:
            git(path, "switch", "-q", "-c", "feature")
            (path / "feature.txt").write_text("feature", encoding="utf-8")
            git(path, "add", "-A")
            git(path, "commit", "-q", "-m", "feature")
            git(path, "switch", "-q", "main")
            git(path, "merge", "-q", "--no-ff", "-m", "Merge pull request #1", "feature")
        merge = git(path, "rev-parse", "HEAD")
        for number in range(after):
            (path / f"plain{number}.txt").write_text("plain", encoding="utf-8")
            git(path, "add", "-A")
            git(path, "commit", "-q", "-m", f"plain {number}")
        return merge

    def replace_dependency(self, name, **options):
        shutil.rmtree(self.remotes / name)
        self.merges[name] = self.make_dependency(name, **options)

    def test_newest_first_parent_merge_is_pinned_with_its_commit_and_tree(self):
        evidence = ci_checks._record_checkout_scope(self.candidate, self.parent)
        report = evidence["report"]
        self.assertEqual(report["gate"], "passed")
        self.assertEqual(report["scope"], "follow-main-check/" + git(self.candidate, "rev-parse", "HEAD"))
        self.assertNotIn("run_id", evidence)
        self.assertNotIn("run_attempt", evidence)
        self.assertEqual([row["id"] for row in report["declared"]], ["NagoyAction", *ci_checks.DEPENDENCIES])
        self.assertEqual(report["declared"], report["observed"])
        for row in report["observed"]:
            remote = self.remotes / row["id"]
            checkout = self.parent / ("providers/NagoyAction" if row["id"] == "NagoyAction" else row["id"])
            self.assertEqual(row["repository"], ci_checks.OWNER + "/" + row["id"])
            commit = self.merges.get(row["id"], self.pin["commit"])
            self.assertEqual(row["commit_sha"], commit)
            self.assertEqual(row["root_tree_sha"], git(remote, "rev-parse", commit + "^{tree}"))
            self.assertEqual(row["commit_sha"], git(checkout, "rev-parse", "HEAD"))
            self.assertEqual(row["root_tree_sha"], git(checkout, "rev-parse", "HEAD^{tree}"))
        for row in evidence["selection"]:
            with self.subTest(row["id"]):
                self.assertEqual(row["tip"], git(self.remotes / row["id"], "rev-parse", "HEAD"))
                self.assertNotEqual(row["tip"], row["selected"])  # the squash or bot tip is not the pin
                self.assertEqual(row["selected"], self.merges[row["id"]])
                self.assertEqual(row["skipped_first_parent"], 2)
        self.assertEqual([row["id"] for row in evidence["selection"]], list(ci_checks.DEPENDENCIES))
        self.assertFalse((self.parent / "ONTO/plain0.txt").exists())
        self.assertEqual((self.parent / "ONTO/feature.txt").read_text(encoding="utf-8"), "feature")
        self.assertEqual(sorted(path.name for path in (self.parent / "providers/NagoyAction").iterdir() if path.name != ".git"),
                         ["nagoyaction.py", "nagoyalib", "vendor"])
        self.assertNotIn(str(self.parent / "providers/NagoyAction"), sys.path)

    def test_run_attempt_binds_candidate_head_in_log_and_junit_on_gate_failure(self):
        head = git(self.candidate, "rev-parse", "HEAD")
        report = self.tmp / "candidate.xml"
        printed = io.StringIO()
        observe = ci_checks._checkout_identity

        def tampered(checkout, name, ghi):
            row = observe(checkout, name, ghi)
            return dict(row, root_tree_sha="f" * 40) if name == "TaxOntOy" else row

        with patch.dict(os.environ, GITHUB_ACTIONS="true", GITHUB_RUN_ID="123", GITHUB_RUN_ATTEMPT="2",
                        GITHUB_SHA="a" * 40), contextlib.redirect_stdout(printed), \
                patch.object(ci_checks, "_checkout_identity", tampered):
            with self.assertRaisesRegex(SystemExit, "candidate checkout scope failed"):
                ci_checks.cmd_follow_main_check(self.candidate, report)
        evidence = json.loads(printed.getvalue().removeprefix("checkout-scope "))
        self.assertEqual(evidence["report"]["gate"], "failed")
        self.assertEqual((evidence["run_id"], evidence["run_attempt"]), ("123", "2"))
        self.assertEqual(evidence["report"]["scope"], f"follow-main-check/{head}/run-123/attempt-2")
        self.assertEqual(json.loads(ET.parse(report).findtext(".//testcase/system-out")), evidence)

    def test_invalid_or_missing_attempt_stops_before_dependency_fetch_and_junit(self):
        report = self.tmp / "candidate.xml"
        for run, attempt in ((None, None), ("123", None), (None, "1"), ("0", "1"), ("123", "-1")):
            environment = {"GITHUB_ACTIONS": "true"}
            if run is not None:
                environment["GITHUB_RUN_ID"] = run
            if attempt is not None:
                environment["GITHUB_RUN_ATTEMPT"] = attempt
            with self.subTest(run=run, attempt=attempt), patch.dict(os.environ, environment), \
                    patch.dict(sys.modules), patch.object(ci_checks, "_remote_head") as resolve:
                with self.assertRaisesRegex(ValueError, "GITHUB_RUN_ID or GITHUB_RUN_ATTEMPT"):
                    ci_checks.cmd_follow_main_check(self.candidate, report)
                resolve.assert_not_called()
                self.assertFalse(report.exists())

    def test_changed_attempt_cannot_reuse_same_candidate_scope(self):
        resolve = ci_checks._remote_head

        def changed(name):
            os.environ["GITHUB_RUN_ATTEMPT"] = "2"
            return resolve(name)

        with patch.dict(os.environ, GITHUB_ACTIONS="true", GITHUB_RUN_ID="123", GITHUB_RUN_ATTEMPT="1"), \
                patch.object(ci_checks, "_remote_head", changed):
            with self.assertRaisesRegex(ValueError, "checkout attempt scope mismatch"):
                ci_checks._record_checkout_scope(self.candidate, self.parent)

    def test_a_tip_that_is_itself_a_merge_is_pinned_without_skipping(self):
        self.replace_dependency("TaxOntOy", after=0)
        with patch.dict(os.environ, GITHUB_ACTIONS="true", GITHUB_RUN_ID="123", GITHUB_RUN_ATTEMPT="1"):
            evidence = ci_checks._record_checkout_scope(self.candidate, self.parent)
        self.assertEqual(evidence["report"]["gate"], "passed")
        self.assertEqual((evidence["run_id"], evidence["run_attempt"]), ("123", "1"))
        row, = (row for row in evidence["selection"] if row["id"] == "TaxOntOy")
        self.assertEqual((row["tip"], row["selected"], row["skipped_first_parent"]),
                         (self.merges["TaxOntOy"],) * 2 + (0,))

    def test_reviewed_squash_release_is_selected_but_later_bot_tip_is_not(self):
        name = "TaxOntOy"
        remote = self.remotes / name
        release = git(remote, "rev-parse", "HEAD~1")
        tip = git(remote, "rev-parse", "HEAD")
        self.assertNotEqual(release, self.merges[name])
        with patch.object(ci_checks, "REVIEWED_SQUASH_RELEASES", {name: release}):
            evidence = ci_checks._record_checkout_scope(self.candidate, self.parent)
        row, = (row for row in evidence["selection"] if row["id"] == name)
        self.assertEqual((row["tip"], row["selected"], row["skipped_first_parent"]),
                         (tip, release, 1))
        self.assertEqual(git(self.parent / name, "rev-parse", "HEAD"), release)
        self.assertEqual(evidence["report"]["gate"], "passed")
        # The exception is not a first-parent heuristic or a permission to pin another repo.
        with patch.object(ci_checks, "REVIEWED_SQUASH_RELEASES", {"ONTO": release}):
            self.assertEqual(ci_checks._first_parent_merge(remote, name, tip),
                             (self.merges[name], 2))

    def test_history_without_a_merge_is_refused_not_pinned_at_the_tip(self):
        self.replace_dependency("TaxOntOy", after=3, merged=False)
        with self.assertRaisesRegex(ValueError, "no first-parent merge commit within 100 commits of TaxOntOy HEAD "):
            ci_checks._record_checkout_scope(self.candidate, self.parent)
        self.assertFalse((self.parent / "OnTautoLogy").exists())

    def test_a_merge_older_than_the_searched_history_is_refused(self):
        for name in ("TaxOntOy", "OnTautoLogy"):
            self.replace_dependency(name, after=1)
        with patch.object(ci_checks, "HISTORY", 2):
            with patch.dict(sys.modules), self.assertRaisesRegex(ValueError, "no first-parent merge commit within 2 commits of ONTO HEAD "):
                ci_checks._record_checkout_scope(self.candidate, self.parent)
            self.replace_dependency("ONTO", after=1)
            self.parent = self.tmp / "second"
            self.parent.mkdir()
            self.assertEqual(ci_checks._record_checkout_scope(self.candidate, self.parent)["selection"][0]["skipped_first_parent"], 1)

    def test_remote_head_is_a_full_lowercase_sha_or_nothing(self):
        for tip in ("0" * 40, "A" * 40, "a" * 39, "a" * 64, "g" * 40, ""):
            with self.subTest(tip=tip), patch.object(cli_args, "ls_remote", return_value=tip):
                with self.assertRaisesRegex(ValueError, "remote HEAD is not a full lowercase SHA-1: ONTO"):
                    ci_checks._remote_head("ONTO")
        with patch.object(cli_args, "ls_remote", return_value="a" * 40) as resolved:
            self.assertEqual(ci_checks._remote_head("ONTO"), "a" * 40)
        resolved.assert_called_once_with("myon-bioinformatics/ONTO")

    def test_remote_without_one_head_is_not_guessed(self):
        shutil.rmtree(self.remotes / "TaxOntOy")
        git(self.remotes, "init", "-q", "--bare", "TaxOntOy")
        with self.assertRaisesRegex(ValueError, "no unique remote HEAD: TaxOntOy"):
            ci_checks._record_checkout_scope(self.candidate, self.parent)

    def test_provider_that_differs_from_its_pin_is_never_imported(self):
        with patch.object(ci_checks, "NAGOYA_PROVIDER", dict(self.pin, tree="0" * 40)):
            with self.assertRaisesRegex(RuntimeError, "differs from its pin"):
                ci_checks._record_checkout_scope(self.candidate, self.parent)
        self.assertNotIn("nagoyalib.role_tests", sys.modules)

    def test_pin_is_a_full_commit_and_tree_with_the_provider_files(self):
        for key in ("commit", "tree"):
            with self.subTest(key=key):
                self.assertRegex(REAL_PIN[key], r"^[0-9a-f]{40}$")
                self.assertNotEqual(REAL_PIN[key], "0" * 40)
        self.assertEqual(set(REAL_PIN["paths"]), {"/" + name for name in PROVIDER_FILES})


class CheckoutScopeInJUnit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.report = Path(tmp.name) / "candidate.xml"

    def failures(self):
        return xprobe.cases_from_junit(ET.parse(self.report).getroot())["cases"]

    def test_a_failed_gate_becomes_a_failure_identity_in_a_new_report(self):
        evidence = evidence_for("incomplete", {"ONTO": None, "TaxOntOy": True})
        ci_checks._attach_checkout_scope(self.report, evidence, create=True)
        root = ET.parse(self.report).getroot()
        suite, = root.iter("testsuite")
        self.assertEqual((suite.get("tests"), suite.get("failures"), suite.get("errors")), ("1", "1", "0"))
        case, = root.iter("testcase")
        self.assertEqual(case.find("failure").get("message"), "checkout scope gate incomplete: ONTO")
        self.assertEqual(json.loads(case.find("system-out").text), evidence)
        failure, = self.failures()
        self.assertEqual(failure["value"], {"test": "checkout_scope", "class": "topontology.follow_main", "kind": "failure"})

    def test_a_passed_gate_is_kept_beside_the_native_results_without_a_failure(self):
        self.report.write_text(PYTEST_REPORT, encoding="utf-8")
        evidence = evidence_for("passed", {"ONTO": True})
        ci_checks._attach_checkout_scope(self.report, evidence, create=False)
        root = ET.parse(self.report).getroot()
        suite, = root.iter("testsuite")
        self.assertEqual((suite.get("tests"), suite.get("failures")), ("4", "1"))
        self.assertEqual([case.get("name") for case in root.iter("testcase")], ["test_a", "checkout_scope"])
        self.assertEqual([row["value"]["test"] for row in self.failures()], ["test_a"])
        scope = list(root.iter("testcase"))[-1]
        self.assertIsNone(scope.find("failure"))
        self.assertEqual(json.loads(scope.find("system-out").text), evidence)

    def test_a_missing_native_report_is_not_invented_unless_the_gate_stopped_the_tests(self):
        ci_checks._attach_checkout_scope(self.report, evidence_for("passed", {"ONTO": True}), create=False)
        self.assertFalse(self.report.exists())

    def test_an_unexpected_report_shape_is_refused_and_left_unchanged(self):
        for text in ("<testsuite/>", "<testsuites/>"):
            with self.subTest(text=text):
                self.report.write_text(text, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "unexpected candidate JUnit structure"):
                    ci_checks._attach_checkout_scope(self.report, evidence_for("passed", {}), create=False)
                self.assertEqual(self.report.read_text(encoding="utf-8"), text)

    def test_unreconciled_scope_is_printed_and_leaves_one_failed_case_before_the_tests(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "TopOntoLogy"
            root.mkdir()
            (root / "candidate.txt").write_text("candidate", encoding="utf-8")
            git(root, "init", "-q")
            git(root, "add", "-A")
            output = root / "candidate.xml"
            for gate in ("failed", "incomplete"):
                evidence = evidence_for(gate, {"ONTO": False})
                printed = io.StringIO()
                with patch.object(ci_checks, "_record_checkout_scope", return_value=evidence), \
                        patch.object(cli_args, "run_command") as run, contextlib.redirect_stdout(printed):
                    with self.assertRaisesRegex(SystemExit, "candidate checkout scope " + gate):
                        ci_checks.cmd_follow_main_check(root, output)
                run.assert_not_called()
                line = printed.getvalue()
                self.assertTrue(line.startswith("checkout-scope "), line)
                self.assertEqual(json.loads(line.removeprefix("checkout-scope ")), evidence)
                self.report = output
                failure, = self.failures()
                self.assertEqual(failure["value"]["test"], "checkout_scope")
                output.unlink()


if __name__ == "__main__":
    unittest.main()
