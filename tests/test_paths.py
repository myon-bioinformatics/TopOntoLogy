"""Resolution order for ONTO and TaxOntOy; shared resolver regressions live in ONTO."""
import ast
import hashlib
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import _clear_roots
import topontology
from topolib import onto_path
from test_topontology import ROOT, cli_args, _traced_command, run_cli

MARKER = "ontolib/knowledgegraph.py"
MODULE = "ontolib.knowledgegraph"
TABLE = "otl-relations.toon"


@contextmanager
def _cleared_roots():
    with patch.dict(os.environ, {}, clear=False):
        os.environ.pop(onto_path.ONTO_ENV, None)
        os.environ.pop(onto_path.TAXONTOY_ENV, None)
        os.environ.pop(onto_path.OTL_ENV, None)
        yield


def _real_root(name):
    """The checkout this suite reads. A bad environment value falls back to inference."""
    try:
        return onto_path.resolve_root(name, anchor=ROOT)
    except onto_path.RootError:
        with _cleared_roots():
            return onto_path.resolve_root(name, anchor=ROOT)


REAL_ONTO = _real_root("ONTO")
REAL_TAX = _real_root("TaxOntOy")
REAL_OTL = _real_root("OnTautoLogy")

# Stage the provider's package boundary, not a second list of its internal imports.
OTL_GRAPH_PROVIDER = "ontautology_shared/_onto/graph_algorithms.py"
OTL_CONDITIONS_PROVIDER = "ontautology_shared/pyth_conditions.py"


def copy_otl_graph_sources(destination):
    """Stage OTL's actual packages, including their pinned shared providers."""
    for name in ("tautolib", "ontautology_shared"):
        shutil.copytree(REAL_OTL / name, destination / name,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"))


def _touch(path, text="marker\n"):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.name == "knowledgegraph.py" and path.parent.name == "ontolib":
        (path.parent / "__init__.py").touch()
    path.write_text(text, encoding="utf-8")
    return path


def _forget_onto_module():
    sys.modules.pop(MODULE, None)
    sys.modules.pop("ontolib", None)


class LayoutTests(unittest.TestCase):
    def test_locked_common_resolver_and_local_profile(self):
        lock = json.loads((ROOT / "vendor.lock.json").read_text(encoding="utf-8"))
        entry = next(row for row in lock["files"] if row["destination"] == "topolib/onto_path.py")
        self.assertEqual(entry["repository"], "myon-bioinformatics/ONTO")
        self.assertEqual(entry["source"], "ontolib/onto_path.py")
        self.assertEqual(hashlib.sha256(Path(onto_path.__file__).read_bytes()).hexdigest(), entry["sha256"])
        self.assertEqual(list(onto_path.ROOTS), ["ONTO", "TaxOntOy", "OnTautoLogy"])
        self.assertEqual(onto_path.FLAGS, (("--onto-root", "ONTO"), ("--taxontoy-root", "TaxOntOy"), ("--otl-root", "OnTautoLogy"),))
        self.assertEqual(onto_path.ONTO_DIRNAME, "ONTO")
        self.assertEqual(onto_path.ONTO_MARKER, MARKER)
        self.assertEqual(onto_path.ONTO_MODULES, (MODULE,))

class OriginTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(sys, "path", sys.path.copy()))
        self.enterContext(patch.dict(sys.modules))
        self.enterContext(patch.dict(onto_path.RESOLVED))

    def test_cycle_and_order_use_canonical_provider(self):
        from ontolib import graph_algorithms, knowledgegraph
        self.assertIs(topontology.relation_cycles, graph_algorithms.relation_cycles)
        self.assertIs(topontology.topological_order, graph_algorithms.topological_order)
        self.assertFalse(hasattr(knowledgegraph, "relation_cycles"))
        self.assertFalse(hasattr(knowledgegraph, "topological_order"))

    def test_nested_otl_module_origin_must_match_checkout(self):
        name = "tautolib.ontautology_graphs"
        self.assertEqual(onto_path.OTL_MARKER, "tautolib/ontautology_graphs.py")
        self.assertEqual(onto_path.OTL_MODULES, (name,))
        self.assertEqual(onto_path.verify_origin(REAL_OTL, (name,), onto_path.OTL_ENV), REAL_OTL)
        self.assertEqual(Path(sys.modules[name].__file__).resolve(), REAL_OTL / onto_path.OTL_MARKER)
        fake = types.ModuleType(name)
        fake.__file__ = str(REAL_OTL / "foreign/ontautology_graphs.py")
        sys.modules[name] = fake
        with self.assertRaises(onto_path.RootError):
            onto_path.verify_origin(REAL_OTL, (name,), onto_path.OTL_ENV)



class CliResolutionTests(unittest.TestCase):
    def test_short_form_infers_the_classification(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / "app"
            project.mkdir()
            onto = root / "ONTO"
            tax = root / "TaxOntOy"
            onto.mkdir()
            tax.mkdir()
            (onto / "ontolib").mkdir()
            shutil.copy(REAL_ONTO / "ontolib/__init__.py", onto / "ontolib/__init__.py")
            shutil.copy(REAL_ONTO / MARKER, onto / MARKER)
            shutil.copy(REAL_ONTO / "onto.py", onto / "onto.py")
            shutil.copy(REAL_ONTO / "ontolib/graph_algorithms.py", onto / "ontolib/graph_algorithms.py")
            table = tax / TABLE
            shutil.copy(REAL_TAX / TABLE, table)
            otl = root / "OnTautoLogy"
            copy_otl_graph_sources(otl)
            for name in ("topolib", "vendor"):
                shutil.copytree(ROOT / name, project / name, ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copy(ROOT / "topontology.py", project / "topontology.py")
            graph = ROOT / "tests/fixtures/graph.json"
            code, out, err = _run_script(
                project / "topontology.py",
                [str(graph), "concepts"],
                {"ONTO_ROOT": None, "TAXONTOY_ROOT": None, "OTL_ROOT": None, "PYTHONPATH": None},
            )
            self.assertEqual(code, 0, err)
            body = json.loads(out)
            self.assertEqual((ROOT / body["provenance"]["classification"]["path"]).resolve(), table.resolve())
            self.assertEqual(
                body["provenance"]["classification"]["sha256"],
                hashlib.sha256(table.read_bytes()).hexdigest(),
            )
            self.assertEqual(body["provenance"]["profile"], "concepts")
            self.assertEqual(body["classes"]["hierarchy"]["independent_cycles"], 1)
            self.assertEqual(body["unclassified_edges"], 1)

    def test_option_beats_env_and_env_does_not_fall_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad"
            bad.mkdir()
            code, out, err = run_cli(
                "tests/fixtures/graph.json", "concepts",
                "--onto-root", str(bad),
                env={onto_path.ONTO_ENV: str(REAL_ONTO), onto_path.TAXONTOY_ENV: str(REAL_TAX)},
            )
            self.assertEqual(code, 1)
            self.assertEqual(out, "")
            self.assertIn("ONTO_ROOT", err)
            self.assertNotIn("Traceback", err)
            code, out, err = run_cli(
                "tests/fixtures/graph.json", "concepts",
                env={onto_path.ONTO_ENV: str(bad), onto_path.TAXONTOY_ENV: str(REAL_TAX), "PYTHONPATH": None},
            )
            self.assertEqual(code, 1)
            self.assertIn("ONTO_ROOT", err)
            self.assertIn(str(bad.resolve()), err)
            self.assertNotIn("Traceback", err)
            code, out, err = run_cli(
                "tests/fixtures/graph.json", "concepts",
                "--onto-root", str(REAL_ONTO),
                "--taxontoy-root", str(REAL_TAX),
                env={onto_path.ONTO_ENV: str(bad), onto_path.TAXONTOY_ENV: str(bad)},
            )
            self.assertEqual(code, 0, err)
            code, out, err = run_cli("--onto-root")
            self.assertEqual(code, 1)
            self.assertIn("ONTO_ROOT", err)
            self.assertNotIn("Traceback", err)

    def test_a_wrong_root_env_does_not_block_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = str(Path(tmp) / "bad")
            Path(bad).mkdir()
            env = os.environ.copy()
            env.pop("COVERAGE_PROCESS_START", None)
            env.update({
                onto_path.ONTO_ENV: bad,
                onto_path.TAXONTOY_ENV: bad,
                onto_path.OTL_ENV: bad,
            })
            completed = cli_args.run_command(
                cli_args.Command((sys.executable, "-S", "-c",
                 "import os, sys\n"
                 "os.environ['ONTO_ROOT'] = sys.argv[1]\n"
                 "os.environ['TAXONTOY_ROOT'] = sys.argv[1]\n"
                 "os.environ['OTL_ROOT'] = sys.argv[1]\n"
                 "sys.path.insert(0, sys.argv[2])\n"
                 "import _clear_roots\n"
                 "import topontology\n"
                 "print(topontology.__version__)\n",
                 bad, str(ROOT / "tests"))),
                cwd=ROOT, env=env,
            )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn(topontology.__version__, completed.stdout)
        self.assertNotIn("Traceback", completed.stderr)

    def test_classification_requires_the_explicit_option(self):
        graph = "tests/fixtures/graph.json"
        table = "tests/fixtures/classes.json"
        code, out, err = run_cli(graph, "demo", "--classification", table)
        self.assertEqual(code, 0, err)
        body = json.loads(out)
        self.assertEqual((ROOT / body["provenance"]["classification"]["path"]).resolve(), ROOT / table)
        self.assertEqual(body["provenance"]["profile"], "demo")
        for command in ([], ["series"], ["excluded"], ["properties"]):
            args = command + ([] if command == ["series"] else [graph])
            with self.subTest(command=command):
                code, out, err = run_cli(*args, table, "demo")
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertIn("unrecognized arguments", err)
                self.assertNotIn("Traceback", err)

    def test_pythonpath_cannot_hide_the_resolved_onto(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "fake"
            fake.mkdir()
            _touch(fake / MARKER,
                "def build_graph(*_a, **_k):\n"
                "    raise RuntimeError('WRONG_ONTO')\n",
            )
            _touch(fake / "ontolib/graph_algorithms.py",
                "def relation_cycles(*_a, **_k):\n"
                "    raise RuntimeError('WRONG_ONTO')\n"
                "def topological_order(*_a, **_k):\n"
                "    raise RuntimeError('WRONG_ONTO')\n",
            )
            code, out, err = run_cli(
                "tests/fixtures/graph.json", "demo", "--classification", "tests/fixtures/classes.json",
                env={"PYTHONPATH": str(fake), onto_path.ONTO_ENV: str(REAL_ONTO)},
            )
            self.assertEqual(code, 0, err)
            self.assertNotIn("WRONG_ONTO", err)
            self.assertNotIn("WRONG_ONTO", out)

    def test_library_boot_reraises_a_bad_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {onto_path.ONTO_ENV: tmp}):
                with self.assertRaises(onto_path.RootError) as raised:
                    topontology._boot()
            self.assertIn("ONTO_ROOT", str(raised.exception))
            self.assertIn(str(Path(tmp).resolve()), str(raised.exception))

    def test_help_needs_no_sibling_checkout_and_a_real_run_still_does(self):
        """ℹ️ An installed copy with no ONTO beside it (olnm's pinned route) still explains itself; reading a graph still fails."""
        import subprocess

        with tempfile.TemporaryDirectory() as directory:
            shutil.copy(ROOT / "topontology.py", directory)
            shutil.copytree(ROOT / "topolib", Path(directory) / "topolib")
            env = {k: v for k, v in os.environ.items() if not k.endswith("_ROOT") and k != "PYTHONPATH"}
            console = "import sys, topontology; sys.exit(topontology.main())"

            def run(*argv, script=True, extra_env=None):
                launch = [sys.executable, "topontology.py"] if script else [sys.executable, "-c", console]
                return subprocess.run([*launch, *argv], cwd=directory, env={**env, **(extra_env or {})},
                                      capture_output=True, text=True, timeout=60)

            beside = subprocess.run([sys.executable, str(ROOT / "topontology.py"), "--help"], capture_output=True, text=True, timeout=60)
            self.assertEqual(beside.returncode, 0, beside.stderr)
            for script in (True, False):          # python topontology.py, and the installed console script
                shown = run("--help", script=script)
                self.assertEqual((shown.returncode, shown.stdout), (0, beside.stdout), shown.stderr)
                for command in ("series", "properties", "excluded", "deps", "impact"):
                    with self.subTest(command=command, script=script):
                        shown = run(command, "-h", script=script)
                        self.assertEqual(shown.returncode, 0, shown.stderr)
                        self.assertIn(f"{command}", shown.stdout)
                refused = run("graph.json", script=script)
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn("ONTO", refused.stderr)
                self.assertEqual(refused.stdout, "")
            # An empty variable is still an explicit root claim, not default discovery.
            for name in (onto_path.ONTO_ENV, onto_path.OTL_ENV, onto_path.TAXONTOY_ENV):
                with self.subTest(empty_root=name):
                    refused = run("--help", extra_env={name: ""})
                    self.assertEqual((refused.returncode, refused.stdout), (1, ""), refused.stderr)
                    self.assertIn(onto_path.ONTO_ENV, refused.stderr)  # first missing module root
                    self.assertEqual(refused.stderr.count("\n"), 1)
                    self.assertNotIn("Traceback", refused.stderr)
        # The stand-ins exist only for --help with nothing named; if one were ever called it raises the original error.
        error = onto_path.RootError("ONTO が見つからない")
        with patch.object(sys, "argv", ["topontology", "--help"]), patch.object(topontology, "_ROOT_GIVEN", False):
            first, second = topontology._help_only(error, 2)
            with self.assertRaises(onto_path.RootError) as raised:
                second("graph", key=1)
            self.assertIs(raised.exception, error)
            with patch.object(topontology, "_ROOT_GIVEN", True):
                self.assertIsNone(topontology._help_only(error, 2))
        with patch.object(sys, "argv", ["topontology", "graph.json"]), patch.object(topontology, "_ROOT_GIVEN", False):
            self.assertIsNone(topontology._help_only(error, 2))

    def test_commands_with_an_explicit_table_do_not_need_taxontoy(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "not-a-checkout"
            bad.mkdir()
            env = {
                onto_path.ONTO_ENV: None,
                onto_path.TAXONTOY_ENV: str(bad),
                "PYTHONPATH": None,
            }
            onto = ("--onto-root", str(REAL_ONTO))
            cases = (
                ("--help", *onto),
                ("impact", "--help", *onto),
                ("deps", "--help", *onto),
                (
                    "tests/fixtures/graph.json", "demo",
                    "--classification", "tests/fixtures/classes.json",
                    *onto,
                ),
                (
                    "impact",
                    "--lock", "child=tests/fixtures/aoi-locks/blueprobe.json",
                    *onto,
                ),
                (
                    "deps",
                    "--declared", "tests/fixtures/siblings/aoi.py",
                    "--source", "queryu=tests/fixtures/siblings/queryu",
                    *onto,
                ),
            )
            for args in cases:
                code, out, err = run_cli(*args, env=env)
                self.assertEqual(code, 0, (args, err))
                self.assertNotIn("TAXONTOY_ROOT", err)
                self.assertNotIn("Traceback", err)
            code, out, err = run_cli(
                "tests/fixtures/graph.json", "concepts", *onto, env=env,
            )
            self.assertEqual(code, 1)
            self.assertIn("TAXONTOY_ROOT", err)
            self.assertNotIn("Traceback", err)

    def test_incomplete_onto_root_is_one_line_on_the_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            empty = Path(tmp) / "onto"
            empty.mkdir()
            _touch(empty / MARKER, "")
            code, out, err = run_cli(
                "--help",
                "--onto-root", str(empty),
                env={onto_path.ONTO_ENV: None, onto_path.TAXONTOY_ENV: None, "PYTHONPATH": None},
            )
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertNotIn("Traceback", err)
        self.assertEqual(err.count("\n"), 1)
        self.assertIn("onto", err)  # the marker alone: no onto.py beside it

    def test_help_rejects_explicit_missing_otl_root(self):
        # The no-checkout help exception must not turn a named bad root into success.
        with tempfile.TemporaryDirectory(prefix="topology-移設-") as tmp:
            missing = Path(tmp) / "missing-otl"
            # Let existing adjacent checkouts supply the other roots. The OTL
            # input must be the only explicit claim, not masked by ONTO_ROOT.
            clean = {onto_path.ONTO_ENV: None, onto_path.TAXONTOY_ENV: None,
                     onto_path.OTL_ENV: None, "PYTHONPATH": None}
            commands = (("--help",), *((name, "-h") for name in ("series", "properties", "excluded", "deps", "impact")))
            for command in commands:
                self.assertEqual(run_cli(*command, env=clean)[0], 0)
                for via in ("flag", "equals", "environment"):
                    with self.subTest(command=command, via=via):
                        args = command
                        env = dict(clean)
                        if via == "flag":
                            args = (*command, "--otl-root", str(missing))
                        elif via == "equals":
                            args = (*command, f"--otl-root={missing}")
                        else:
                            env[onto_path.OTL_ENV] = str(missing)
                        code, out, err = run_cli(*args, env=env)
                        self.assertEqual(code, 1, err)
                        self.assertEqual(out, "")
                        self.assertIn(onto_path.OTL_ENV, err)
                        self.assertIn(str(missing.resolve()), err)
                        self.assertNotIn("Traceback", err)
                        self.assertEqual(err.count("\n"), 1)
            self.assertFalse(missing.exists())

    def test_import_error_reraises_off_the_cli(self):
        self.enterContext(patch.dict(sys.modules))
        saved_module = sys.modules.get(MODULE)
        saved_path = list(sys.path)
        _forget_onto_module()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                _touch(Path(tmp) / MARKER, "")
                _touch(Path(tmp) / "onto.py", "")  # an ONTO without Graph, first on the path
                sys.modules.pop("onto", None)
                sys.path.insert(0, tmp)
                with self.assertRaises(ImportError):
                    topontology._load_graph_api()
        finally:
            sys.path[:] = saved_path
            if saved_module is None:
                _forget_onto_module()
            else:
                sys.modules[MODULE] = saved_module


class ConftestTests(unittest.TestCase):
    def test_pytest_does_not_collect_sibling_checkouts(self):
        tree = ast.parse((ROOT / "conftest.py").read_text(encoding="utf-8"))
        found = None
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == "collect_ignore":
                        found = ast.literal_eval(node.value)
        self.assertEqual(found, ["ONTO", "TaxOntOy", "OnTautoLogy", "otl", "build"])

    def test_usage_error_names_the_env_var_and_checks_origin(self):
        self.enterContext(patch.dict(sys.modules))
        stub = types.ModuleType("pytest")

        class UsageError(Exception):
            pass

        stub.UsageError = UsageError
        saved_pytest = sys.modules.get("pytest")
        saved_module = sys.modules.get(MODULE)
        saved_otl = sys.modules.get("tautolib.ontautology_graphs")
        saved_package = sys.modules.get("tautolib")
        saved_path = list(sys.path)
        sys.modules["pytest"] = stub
        try:
            spec = importlib.util.spec_from_file_location("tol_conftest_under_test", ROOT / "conftest.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            with _cleared_roots():
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    missing = root / "nowhere"
                    missing.mkdir()
                    with self.assertRaises(UsageError) as raised:
                        module.activate(missing / "missing.py")
                    self.assertIn("ONTO_ROOT", str(raised.exception))
                    onto = root / "ONTO"
                    tax = root / "TaxOntOy"
                    otl = root / "OnTautoLogy"
                    _touch(onto / MARKER, "marker = True\n")
                    _touch(tax / TABLE, "{}\n")
                    _touch(otl / "tautolib/__init__.py", "")
                    _touch(otl / onto_path.OTL_MARKER, "")
                    anchor = _touch(root / "app" / "tool.py", "")
                    _forget_onto_module()
                    sys.modules.pop("tautolib.ontautology_graphs", None)
                    sys.modules.pop("tautolib", None)
                    found = module.activate(anchor)
                    self.assertEqual(found["ONTO"], onto.resolve())
                    self.assertEqual(found["TaxOntOy"], tax.resolve())
                    self.assertEqual(found["OnTautoLogy"], otl.resolve())
                    fake = types.ModuleType(MODULE)
                    fake.__file__ = str(root / "other" / MARKER)
                    sys.modules[MODULE] = fake
                    with self.assertRaises(UsageError) as raised:
                        module.activate(anchor)
                    self.assertIn("出どころ", str(raised.exception))
                    self.assertIn("ONTO_ROOT", str(raised.exception))
        finally:
            if saved_pytest is None:
                sys.modules.pop("pytest", None)
            else:
                sys.modules["pytest"] = saved_pytest
            sys.path[:] = saved_path
            if saved_module is None:
                _forget_onto_module()
            else:
                sys.modules[MODULE] = saved_module
            if saved_otl is None:
                sys.modules.pop("tautolib.ontautology_graphs", None)
            else:
                sys.modules["tautolib.ontautology_graphs"] = saved_otl
            if saved_package is None:
                sys.modules.pop("tautolib", None)
            else:
                sys.modules["tautolib"] = saved_package


def _run_script(script, args, env):
    """Run a copied script. Do not measure it; the copy is outside the repo."""
    merged = os.environ.copy()
    merged.pop("COVERAGE_PROCESS_START", None)
    for key, value in env.items():
        if value is None:
            merged.pop(key, None)
        else:
            merged[key] = value
    completed = cli_args.run_command(_traced_command(script, args, merged), cwd=ROOT, env=merged)
    return completed.returncode, completed.stdout, completed.stderr

if __name__ == "__main__":
    unittest.main()
