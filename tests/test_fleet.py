"""🚢 Fleet contracts through the parent's shared checks (vendor/fleet_check.py): its locked bytes, and scripts."""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("topontology_fleet_check", ROOT / "vendor/fleet_check.py")
fleet = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fleet)
ACCEPTED = {"vendor/fleet_check.py", "vendor/cli_args.py", "vendor/cli_args-LICENSE"}  # 🔁 locked destinations; they follow main


class VendorLock(unittest.TestCase):
    def test_fleet_check_is_the_accepted_parent_commit(self):
        fleet.check_lock(ROOT, sources={
            "vendor/fleet_check.py": (fleet.PARENT, "fleet_check.py"),
            "vendor/cli_args.py": ("myon-bioinformatics/cli_args", "cli_args.py"),
            "vendor/cli_args-LICENSE": ("myon-bioinformatics/cli_args", "LICENSE"),
        })


# 🧰 Scripts: 📝 each one describes itself and ⌨️ one that reads sys.argv declares its arguments (argparse /
# cli_args). Read with ast, never run; the portfolio's script catalog reads the same facts.

class ScriptsDescribeThemselves(unittest.TestCase):
    def test_every_script_has_a_description_and_declared_arguments(self):
        fleet.check_scripts(ROOT)

    def test_pull_request_ci_stays_quick(self):
        # ⏱ push limited to branches, superseded PR runs cancelled, every job timed (fleet_check.check_ci)
        fleet.check_ci(fleet.repo_root(__file__))

    def test_root_scripts_import_only_the_standard_library(self):
        root = fleet.repo_root(__file__)
        for path in sorted(root.glob("*.py")):
            if path.name != "conftest.py":
                fleet.check_imports(root, path.name)

    def test_no_top_level_vendor_package_imports(self):
        # 📦 vendored modules load by path under a repo-unique name (cli_args README: Loading a vendored copy)
        # CI checks out ONTO / TaxOntOy / OnTautoLogy under the workspace (ci.yml); they are not this repo's sources
        self.assertEqual(fleet.check_no_vendor_package_imports(ROOT, skip=('ONTO', 'TaxOntOy', 'OnTautoLogy')), [])


class SharedJUnitHandoffTests(unittest.TestCase):
    def test_native_junit_preserves_stdlib_gate_and_failure_handoff(self):
        job = fleet.workflow_job(ROOT, "test")
        self.assertIn("run: uv run --no-project python -S -m unittest discover -s tests -v", job)
        self.assertIn("id: stdlib", job)
        self.assertIn("if: ${{ !cancelled() && (steps.stdlib.outcome == 'success' || steps.stdlib.outcome == 'failure') }}", job)
        self.assertIn("uv run --no-project --python \"${{ matrix.python == '3.x' && '3' || matrix.python }}\" --with pytest==9.1.1 python -m pytest --noconftest -q tests/test_*.py --junitxml=reports/junit.xml", job)
        self.assertNotIn("continue-on-error: true", job)
        upload = job.split("name: Preserve raw JUnit (including failed tests)", 1)[1]
        self.assertIn("if: ${{ !cancelled() }}", upload)
        self.assertIn("name: junit-py${{ matrix.python }}", upload)
        self.assertIn("path: reports/junit.xml", upload)
        self.assertIn("if-no-files-found: error", upload)
        self.assertIn("retention-days: 14", upload)
        self.assertFalse((ROOT / ".github/workflows/python-result-parity.yml").exists())
        parity = fleet.workflow_job(ROOT, "python-result-parity")
        self.assertIn("github.event_name == 'pull_request' || github.event_name == 'push'", parity)
        self.assertIn('candidate-versions: "3.12"', parity)
        self.assertIn("compare-python-results@main", parity)
        lint = fleet.workflow_job(ROOT, "actionlint")
        self.assertIn("reusable-actionlint.yml@main", lint)
        self.assertIn("enforce-rfp: true", lint)
        collector = fleet.workflow_job(ROOT, "failure-identity")
        for expected in ("needs: [test, actionlint, python-result-parity, follow-main]", "if: ${{ !cancelled() }}",
                         "producer-failed: ${{ contains(needs.*.result, 'failure') }}",
                         "commit-sha: ${{ github.sha }}", "junit-py3.x/junit.xml",
                         "reusable-junit-identity.yml@main", "contents: read", "actions: read"):
            self.assertIn(expected, collector)
        self.assertNotIn(": write", collector)


class ParityDependencyTests(unittest.TestCase):
    def test_parity_uses_main_sibling_checkouts_and_declarative_ci_scripts(self):
        workflow = fleet.workflow_job(ROOT, "python-result-parity")
        self.assertIn("repository: myon-bioinformatics/OnTautoLogy\n          ref: main\n          path: .parity/OnTautoLogy", workflow)
        self.assertIn("compare-python-results@main", workflow)
        ci_text = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        for subcommand in ("inference", "regenerate", "taxontoy-table", "coverage", "follow-main-check"):
            self.assertIn(f"scripts/ci_checks.py {subcommand}", ci_text)

