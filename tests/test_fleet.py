"""🚢 Fleet contracts through the parent's shared checks (vendor/fleet_check.py): its locked bytes, and scripts."""
import unittest
from pathlib import Path

from topolib import load_cli_args

ROOT = Path(__file__).resolve().parents[1]
cli_args = load_cli_args()
fleet = cli_args.load_vendored("topontology_fleet_check", ROOT / "vendor/fleet_check.py")
ci_checks = cli_args.load_vendored("topontology_ci_checks", ROOT / "scripts/ci_checks.py")


class VendorLock(unittest.TestCase):
    def test_fleet_check_is_the_accepted_parent_commit(self):
        fleet.check_lock(ROOT, sources={
            "vendor/fleet_check.py": (fleet.PARENT, "tools/fleet_check.py"),
            "AGENTS.md": (fleet.PARENT, "templates/agents/TopOntoLogy.md"),
            "vendor/cli_args.py": ("myon-bioinformatics/cli_args", "cli_args.py"),
            "vendor/cli_args-LICENSE": ("myon-bioinformatics/cli_args", "LICENSE"),
            "vendor/cacherecycle.py": ("myon-bioinformatics/CaChereCyCle", "cccc.py"),
            "vendor/CCCC-LICENSE": ("myon-bioinformatics/CaChereCyCle", "LICENSE"),
            "tests/xprobe.py": ("myon-bioinformatics/xprobe", "xprobe.py"),
            "tests/xprobe-LICENSE": ("myon-bioinformatics/xprobe", "LICENSE"),
            "topolib/onto_path.py": ("myon-bioinformatics/ONTO", "ontolib/onto_path.py"),
            "topolib/ONTO-LICENSE": ("myon-bioinformatics/ONTO", "LICENSE"),
            "topolib/relation_mermaid.py": ("myon-bioinformatics/DRAgoWing", "dragolib/relation_mermaid.py"),
            "topolib/DRAgoWing-LICENSE": ("myon-bioinformatics/DRAgoWing", "LICENSE"),
            "formal/lean-toolchain": (fleet.PARENT, "tests/fixtures/lean/lean-toolchain"),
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
    def test_single_native_junit_suite_and_failure_handoff(self):
        job = fleet.workflow_job(ROOT, "test")
        self.assertEqual(job.count("scripts/ci_checks.py coverage --junitxml=reports/junit.xml"), 1)
        self.assertIn("name: Run tests with native JUnit and coverage", job)
        self.assertIn("--with pytest==9.1.1 --with pytest-xdist==3.9.0 --with coverage==7.13.1", job)
        self.assertNotIn("-m pytest", job)
        self.assertEqual(job.count("scripts/ci_checks.py coverage"), 1)
        self.assertNotIn("-m unittest discover", job)
        self.assertNotIn("steps.stdlib.outcome", job)
        self.assertIn("python -S scripts/ci_checks.py inference", job)
        inference = (ROOT / "scripts/ci_checks.py").read_text(encoding="utf-8").split("def cmd_inference(", 1)[1].split("\ndef ", 1)[0]
        self.assertNotIn('"-m", "unittest"', inference)
        self.assertEqual(inference.count('sys.executable, "-S"'), 1)
        self.assertIn("python -S scripts/ci_checks.py regenerate", job)
        self.assertNotIn("continue-on-error: true", job)
        upload = job.split("name: Preserve raw JUnit (including failed tests)", 1)[1]
        self.assertIn("if: ${{ !cancelled() }}", upload)
        self.assertIn("name: junit-py${{ matrix.python }}", upload)
        self.assertIn("path: reports/junit.xml", upload)
        self.assertIn("if-no-files-found: error", upload)
        self.assertIn("retention-days: 14", upload)
        parity = fleet.workflow_job(ROOT, "python-result-parity")
        self.assertIn("github.event_name == 'pull_request' || github.event_name == 'push'", parity)
        self.assertIn('candidate-versions: "3.12"', parity)
        self.assertIn("compare-python-results@main", parity)
        lint = fleet.workflow_job(ROOT, "actionlint")
        self.assertIn("reusable-actionlint.yml@main", lint)
        self.assertIn("enforce-rfp: true", lint)
        # pushes land the tree the PR already linted; the daily schedule keeps a main-side lint
        self.assertIn("if: github.event_name == 'pull_request' || github.event.schedule == '51 20 * * *'", lint)
        collector = fleet.workflow_job(ROOT, "failure-identity")
        for expected in ("needs: [follow-main, test, actionlint, python-result-parity]",
                         "if: ${{ !cancelled() }}",
                         "producer-failed: ${{ contains(needs.*.result, 'failure') }}",
                         "commit-sha: ${{ needs.test.outputs.commit-sha }}", "junit-py3.x/junit.xml",
                         "reusable-junit-identity.yml@main", "contents: read", "actions: read"):
            self.assertIn(expected, collector)
        self.assertNotIn(": write", collector)

    def test_candidate_junit_uses_separate_scope_and_handoff(self):
        follow = fleet.workflow_job(ROOT, "follow-main")
        self.assertIn("junit-report: true", follow)
        self.assertIn("--with pytest==9.1.1 python -S scripts/ci_checks.py follow-main-check", follow)
        self.assertIn('--junitxml="$RUNNER_TEMP/follow-main-junit.xml"', follow)
        ordinary = fleet.workflow_job(ROOT, "failure-identity")
        self.assertNotIn("follow-main-junit", ordinary)  # the producer is a need; its report scope stays separate
        candidate = fleet.workflow_job(ROOT, "follow-main-failure-identity")
        for expected in ("needs: [follow-main]", "if: ${{ !cancelled() && contains(needs.*.result, 'failure') }}",
                         "producer-failed: ${{ contains(needs.*.result, 'failure') }}",
                         "commit-sha: ${{ needs.follow-main.outputs.tested-commit-sha }}",
                         'junit-follow-main-{0}/follow-main-junit.xml',
                         "follow-main-failure-identity-{0}", "github.run_attempt",
                         "reusable-junit-identity.yml@main", "contents: read", "actions: read"):
            self.assertIn(expected, candidate)
        self.assertNotIn("github.sha", candidate)
        self.assertNotIn(": write", candidate)

    def _assert_sentinel_gate(self, job):
        # 🐺 Err-o-RoadRunner watches the one measured suite run; 🎭 the parent's shared sentinel action fetches the
        # providers (own sources follow main) and gates the declared propositions on its observation.
        deps, facts = "build/sentinel-deps", "reports/sentinel/sentinel-facts.json"
        action = "uses: myon-bioinformatics/myon-bioinformatics/.github/actions/sentinel@main"
        suite = ("uv run --no-project --python \"${{ matrix.python == '3.x' && '3' || matrix.python }}\" --with pytest==9.1.1"
                 " --with pytest-xdist==3.9.0 --with coverage==7.13.1 python scripts/ci_checks.py coverage --junitxml=reports/junit.xml")
        observed = "        if: ${{ !cancelled() && hashFiles('reports/sentinel/sentinel-facts.json') != '' }}"
        steps = job.split("\n      - ")
        run = next(i for i, step in enumerate(steps) if "          " + suite in step.splitlines())
        folded = lambda step: " ".join(line.strip() for line in step.split("        run: >-\n", 1)[1].splitlines() if line.startswith("          "))
        self.assertEqual(folded(steps[run]), (  # default --exit-mode child: the step's exit code is the suite's
            f"uv run --no-project python -S {deps}/erroroadrunner/erroroadrunner.py run --timeout 480 --summary"
            f" --junit reports/junit.xml --report-json reports/sentinel/sentinel.json --facts-json {facts}"
            ' --require "finishes=timed_out == false" --require "not_hung=hung == false"'
            f' --expect "keeps_talking=longest_silence_seconds < 120" -- {suite}'))
        fetch = [step for step in steps[:run] if action in (line.strip() for line in step.splitlines())]
        self.assertEqual(len(fetch), 1)
        self.assertIn("          stage: fetch", fetch[0].splitlines())
        self.assertNotIn("path:", fetch[0])  # the action's default build/sentinel-deps
        gate = steps[run + 1]
        self.assertIn(observed, gate.splitlines())
        self.assertNotIn("continue-on-error", gate)
        # Not junit-*: the collector's expected reports stay exact.
        for expected in (action, "stage: gate", "observation: reports/sentinel",
                         "scope: ${{ github.run_id }}/attempt-${{ github.run_attempt }}/py${{ matrix.python }}",
                         "artifact: sentinel-py${{ matrix.python }}"):
            self.assertIn(expected, (line.strip() for line in gate.splitlines()))

    def test_suite_runs_under_the_sentinel_and_its_propositions_gate_the_job(self):
        job = fleet.workflow_job(ROOT, "test")
        self._assert_sentinel_gate(job)
        # build/ is left out of the vendor-import scan (fleet_check) and of git: the fetched providers are not this repo's sources.
        self.assertIn("build/", (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines())
        self.assertIn("timeout-minutes: 30", job)
        gate_if = ("      - name: Gate and preserve the suite observation\n"
                   "        if: ${{ !cancelled() && hashFiles('reports/sentinel/sentinel-facts.json') != '' }}")
        for old, new in (
                (' --require "not_hung=hung == false"', ""),
                ("run --timeout 480 --summary", "run --timeout 480 --summary --exit-mode signal"),
                (gate_if, gate_if + "\n        continue-on-error: true"),
                ("observation: reports/sentinel", "observation: reports/other"),
                ("artifact: sentinel-py${{ matrix.python }}", "artifact: junit-sentinel-py${{ matrix.python }}"),
                ("coverage --junitxml=reports/junit.xml\n", "coverage --junitxml=reports/junit.xml || true\n"),
                ("stage: fetch", "stage: fetch\n          path: .deps")):
            with self.subTest(broken=new or old):
                mutated = job.replace(old, new)
                self.assertNotEqual(job, mutated)
                with self.assertRaises((AssertionError, StopIteration)):
                    self._assert_sentinel_gate(mutated)


class ParityDependencyTests(unittest.TestCase):
    def test_parity_uses_pinned_onto_and_declarative_ci_scripts(self):
        workflow = fleet.workflow_job(ROOT, "python-result-parity")
        self.assertIn("repository: myon-bioinformatics/ONTO\n          ref: a2cfc00c23fa3a7fc5096888774487cecd3fe27c # ONTO #98 merged and verified\n          path: ONTO", workflow)
        self.assertIn("repository: myon-bioinformatics/OnTautoLogy\n          ref: main\n          path: OnTautoLogy", workflow)
        self.assertIn("compare-python-results@main", workflow)
        self.assertIn("repository: myon-bioinformatics/TaxOntOy", workflow)
        self.assertIn("sparse-checkout: otl-relations.toon", workflow)
        self.assertIn("uv run --no-project --managed-python --python 3.12 -- python -B -S -m unittest discover -s tests -p test_onto_relocation.py -v", workflow)
        ci_text = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        for subcommand in ("inference", "regenerate", "taxontoy-table", "coverage", "follow-main-check"):
            self.assertIn(f"scripts/ci_checks.py {subcommand}", ci_text)



class CoverageExecutionTests(unittest.TestCase):
    def test_same_execution_emits_junit_and_measures_only_fresh_data(self):
        import contextlib
        import io
        import json
        import tempfile
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            for name in ("test_b.py", "test_a.py", "helper.py"):
                (root / "tests" / name).touch()
            old_data = root / ".coverage.old"
            old_data.write_text("do not combine", encoding="utf-8")
            output = root / "reports/junit.xml"
            calls = []
            summary = {"covered_lines": 3, "excluded_lines": 0, "missing_lines": 0,
                       "num_statements": 3, "num_branches": 2, "covered_branches": 2,
                       "missing_branches": 0}
            document = {"files": {"topontology.py": {"summary": summary}}}

            def run(command, **kwargs):
                argv = command.argv
                calls.append((argv, kwargs))
                self.assertEqual(kwargs["cwd"], root)
                self.assertTrue(kwargs["check"])
                data = Path(kwargs["env"]["COVERAGE_FILE"])
                self.assertEqual(data.parent, Path(kwargs["env"]["COVERAGE_PROCESS_START"]).parent)
                self.assertNotEqual(data.parent, root)
                if argv[3] == "run":
                    config = Path(kwargs["env"]["COVERAGE_PROCESS_START"]).read_text(encoding="utf-8")
                    self.assertIn("source = topontology,topolib\n", config)
                    self.assertIn("omit = */topolib/onto_path.py,*/topolib/relation_mermaid.py\n", config)
                    self.assertEqual(argv[6:],
                                     ("-m", "pytest", "-q", "--noconftest",
                                      "--junitxml=" + str(output), "tests/test_a.py", "tests/test_b.py", "-n", "auto"))
                    output.write_text('<testsuite><testcase><properties><property name="GRAPH_XRAY_EVIDENCE" value="{}"/>'
                                      '<property name="other" value="x"/></properties></testcase></testsuite>', encoding="utf-8")
                elif argv[3] == "json":
                    Path(argv[-1]).write_text(json.dumps(document), encoding="utf-8")

            with patch.object(cli_args, "run_command", side_effect=run):
                with contextlib.redirect_stdout(io.StringIO()) as log:
                    self.assertEqual(ci_checks.cmd_coverage(root, Path("reports/junit.xml")), 0)
                # 🧾 Evidence recorded as JUnit properties by xdist workers reaches the log; other properties do not.
                self.assertIn("GRAPH_XRAY_EVIDENCE {}\n", log.getvalue())
                self.assertNotIn("other", log.getvalue())
                self.assertEqual([argv[3] for argv, _ in calls], ["run", "combine", "json"])
                self.assertTrue(output.is_file())
                self.assertEqual(old_data.read_text(encoding="utf-8"), "do not combine")
                summary.update(covered_branches=1, missing_branches=1)
                with self.assertRaisesRegex(SystemExit, "branches coverage gap"):
                    ci_checks.cmd_coverage(root, Path("reports/junit.xml"))
                document["files"] = {}
                with self.assertRaisesRegex(SystemExit, "coverage evidence is empty"):
                    ci_checks.cmd_coverage(root, Path("reports/junit.xml"))


class CanonicalCommandTests(unittest.TestCase):
    def test_one_provider_and_bootstrap_fail_closed(self):
        import importlib.util
        import sys
        import tempfile
        from types import SimpleNamespace
        from unittest.mock import patch
        import topolib
        import test_topontology

        name = "topontology_cli_args"
        self.assertIs(load_cli_args(), cli_args)
        self.assertIs(test_topontology.cli_args, cli_args)
        self.assertIs(ci_checks.cli_args, cli_args)
        for decoy in (SimpleNamespace(), SimpleNamespace(__file__=__file__)):
            with patch.dict(sys.modules, {name: decoy}):
                with self.assertRaisesRegex(ImportError, "another source"):
                    load_cli_args()
        with tempfile.TemporaryDirectory() as tmp, patch.dict(sys.modules):
            source = Path(tmp) / "vendor/cli_args.py"
            source.parent.mkdir()
            sys.modules.pop(name, None)
            with patch.object(topolib, "_ROOT", Path(tmp)):
                source.write_text("raise RuntimeError('broken provider')\n", encoding="utf-8")
                with self.assertRaisesRegex(RuntimeError, "broken provider"):
                    load_cli_args()
                self.assertNotIn(name, sys.modules)
                source.write_bytes((ROOT / "vendor/cli_args.py").read_bytes() + b"\nimport sys\nsys.modules[__name__] = None\n")
                with self.assertRaisesRegex(ImportError, "registered identity"):
                    load_cli_args()
                self.assertNotIn(name, sys.modules)

    def test_retired_loader_alias_is_detected(self):
        xprobe = cli_args.load_vendored("topontology_xprobe", ROOT / "tests/xprobe.py")
        options = {"names": ("runpy.run_path",),
                   "argument_patterns": ("cli_args.py", "*/cli_args.py", "*/xprobe.py"),
                   "resolve_imports": True}
        for path in ("scripts/ci_checks.py", "tests/test_topontology.py",
                     "tests/test_fleet.py", "tests/test_onto_relocation.py"):
            source = (ROOT / path).read_text(encoding="utf-8")
            with self.subTest(path=path):
                self.assertEqual(xprobe.python_call_references(source, **options), [])
                mutant = source + '\nimport runpy as retired_probe\nretired_probe.run_path("vendor/cli_args.py")\n'
                self.assertTrue(xprobe.python_call_references(mutant, **options))

    def test_retired_loader_mutation_plan_is_bound_to_live_source(self):
        probe = cli_args.load_vendored("topontology_xprobe", ROOT / "tests/xprobe.py")
        source = (ROOT / "scripts/ci_checks.py").read_text(encoding="utf-8")
        options = {"names": ("runpy.run_path",),
                   "argument_patterns": ("cli_args.py", "*/cli_args.py"),
                   "resolve_imports": True}
        context = {"source": source, "seed": 42, "count": 2,
                   "replacements": [
                       ("cli_args = load_cli_args()",
                        'import runpy as retired_probe\ncli_args = retired_probe.run_path("vendor/cli_args.py")'),
                       ("cli_args = load_cli_args()",
                        'from runpy import run_path as retired_loader\ncli_args = retired_loader("vendor/cli_args.py")'),
                   ]}

        def accepts(text):
            return not probe.python_call_references(text, **options)

        receipt = probe.probe_reference_mutations(**context, check=accepts)
        probe.verify_reference_mutation_receipt(receipt, context=context)
        self.assertEqual(receipt["candidate_total"], 2)
        self.assertEqual(receipt["detected"], 2, receipt)
        self.assertTrue(receipt["passed"], receipt)
        self.assertEqual(receipt, probe.probe_reference_mutations(**context, check=accepts))
        with self.assertRaisesRegex(ValueError, "plan digest"):
            probe.verify_reference_mutation_receipt(receipt, context=dict(context, count=3))
        with self.assertRaisesRegex(ValueError, "plan digest"):
            probe.verify_reference_mutation_receipt(
                dict(receipt, plan_sha256="0" * 64), context=context)
        partial_context = dict(context, count=1)
        partial = probe.probe_reference_mutations(**partial_context, check=accepts)
        probe.verify_reference_mutation_receipt(partial, context=partial_context)
        self.assertEqual(partial["selected_count"], 1)
        self.assertFalse(partial["passed"], partial)

    def test_follow_main_checks_candidate_bytes_without_deleting_neighbours(self):
        import json
        import sys
        import tempfile
        import xml.etree.ElementTree as ET
        from types import SimpleNamespace
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp)
            root = parent / "TopOntoLogy"
            root.mkdir()
            (root / "candidate.txt").write_text("pending update", encoding="utf-8")
            (root / "tests").mkdir()
            (root / "tests/test_candidate.py").touch()
            (root / "untracked.txt").touch()
            output = parent / "candidate.xml"
            neighbour = parent / "ONTO"
            neighbour.mkdir()
            sentinel = neighbour / "uncommitted.txt"
            sentinel.write_text("keep", encoding="utf-8")
            calls = []
            recorded = []
            evidence = {"report": {"gate": "passed", "verdicts": {"ONTO": True}}, "selection": []}

            def record(checked, parent_dir):
                self.assertEqual(checked, root)
                for name in ("ONTO", "TaxOntOy", "OnTautoLogy"):
                    (parent_dir / name).mkdir()
                recorded.append(parent_dir)
                return evidence

            def run(command, **kwargs):
                calls.append(command.argv)
                candidate = Path(kwargs["cwd"])
                self.assertNotEqual(candidate, root)
                self.assertEqual((candidate / "candidate.txt").read_text(encoding="utf-8"), "pending update")
                self.assertFalse((candidate / "untracked.txt").exists())
                self.assertEqual(command.argv, (sys.executable, "-m", "pytest", "-q",
                                                 "--noconftest", "--junitxml=" + str(output),
                                                 "tests/test_candidate.py"))
                for name in ("ONTO", "TaxOntOy", "OnTautoLogy"):
                    self.assertTrue((candidate.parent / name).is_dir())
                self.assertNotIn("ONTO_ROOT", kwargs["env"])
                self.assertNotIn("PYTEST_ADDOPTS", kwargs["env"])
                self.assertEqual(kwargs["env"]["PYTEST_DISABLE_PLUGIN_AUTOLOAD"], "1")
                output.write_text('<testsuites><testsuite name="pytest" tests="1" failures="0"><testcase name="t"/></testsuite></testsuites>',
                                  encoding="utf-8")

            with patch.object(cli_args, "run_command_bytes",
                              return_value=SimpleNamespace(stdout=b"candidate.txt\0tests/test_candidate.py\0")), patch.object(
                                  cli_args, "run_command", side_effect=run), patch.object(
                                      ci_checks, "_record_checkout_scope", side_effect=record):
                self.assertEqual(ci_checks.cmd_follow_main_check(root, output), 0)
                with self.assertRaises(FileExistsError):
                    ci_checks.cmd_follow_main_check(root, output)
            self.assertEqual(len(calls), 1)
            self.assertEqual(len(recorded), 1)
            suite, = ET.parse(output).getroot().iter("testsuite")
            self.assertEqual((suite.get("tests"), suite.get("failures")), ("2", "0"))
            scope = suite.findall("testcase")[-1]
            self.assertEqual(scope.get("name"), "checkout_scope")
            self.assertEqual(json.loads(scope.find("system-out").text), evidence)
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep")
            self.assertFalse(recorded[0].exists())

    def test_candidate_native_junit_survives_failed_test_and_setup_failure_is_missing(self):
        import subprocess
        import sys
        import tempfile
        import xml.etree.ElementTree as ET
        from types import SimpleNamespace
        from unittest.mock import patch

        # The real native test runner is already available in the ordinary
        # pytest lane. The independent -S unittest lane has no test dependency.
        if "pytest" not in sys.modules:
            self.skipTest("real native JUnit is exercised in the pytest lane")
        actual_run = cli_args.run_command
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp)
            root = parent / "TopOntoLogy"
            (root / "tests").mkdir(parents=True)
            fixture = root / "tests/test_candidate.py"
            report = parent / "candidate.xml"
            suite_runs = []
            setup_failed = False

            def record(checked, parent_dir):
                if setup_failed:
                    raise subprocess.CalledProcessError(7, ("git",))
                return {"report": {"gate": "passed", "verdicts": {}}, "selection": []}

            def run(command, **kwargs):
                suite_runs.append(command.argv)
                self.assertNotEqual(kwargs["cwd"], root)
                self.assertTrue(kwargs["check"])
                return actual_run(command, **kwargs)

            with patch.object(cli_args, "run_command_bytes",
                              return_value=SimpleNamespace(stdout=b"tests/test_candidate.py\0")), patch.object(
                                  cli_args, "run_command", side_effect=run), patch.object(
                                      ci_checks, "_record_checkout_scope", side_effect=record):
                for success in (True, False):
                    fixture.write_text("def test_observed():\n    assert " + str(success) + "\n",
                                       encoding="utf-8")
                    if success:
                        self.assertEqual(ci_checks.cmd_follow_main_check(root, report), 0)
                    else:
                        with self.assertRaises(subprocess.CalledProcessError) as failed:
                            ci_checks.cmd_follow_main_check(root, report)
                        self.assertEqual(failed.exception.returncode, 1)
                    suite = ET.parse(report).getroot().find("testsuite")
                    cases = {case.attrib["name"]: case for case in suite.iter("testcase")}
                    self.assertEqual(sorted(cases), ["checkout_scope", "test_observed"])
                    self.assertEqual(cases["test_observed"].find("failure") is None, success)
                    self.assertIsNone(cases["checkout_scope"].find("failure"))
                    self.assertEqual((suite.get("tests"), suite.get("failures")), ("2", "0" if success else "1"))
                    report.unlink()
                setup_failed = True
                with self.assertRaises(subprocess.CalledProcessError) as failed:
                    ci_checks.cmd_follow_main_check(root, report)
                self.assertEqual(failed.exception.returncode, 7)
                self.assertFalse(report.exists())
                self.assertEqual(len(suite_runs), 2)

    def test_ci_preserves_binary_results_and_allowed_status(self):
        import subprocess
        import sys
        self.assertFalse(hasattr(ci_checks, "_run"))
        self.assertFalse(hasattr(ci_checks, "_cli_args"))
        self.assertIs(ci_checks.cli_args, cli_args)
        binary = cli_args.run_command_bytes
        command = cli_args.Command([sys.executable, "-c",
            "import sys; sys.stdout.buffer.write(b'\\xff\\r\\n'); raise SystemExit(2)"])
        result = binary(command, allowed_codes=(0, 2))
        self.assertEqual(result.stdout, b"\xff\r\n")
        self.assertEqual(result.returncode, 2)
        with self.assertRaises(subprocess.CalledProcessError) as failure:
            binary(command)
        self.assertEqual(failure.exception.returncode, 2)
