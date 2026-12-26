"""Where the CLI finds what it needs: the pinned copies and the default table under vendor/. No checkout is resolved."""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

from test_topontology import ROOT, cli_args, _traced_command, run_cli

TABLE = "vendor/otl-relations.toon"
PROVIDERS = {
    "vendor/onto.py": ("ONTO", "onto.py"),
    "vendor/ontolib/graph_algorithms.py": ("ONTO", "ontolib/graph_algorithms.py"),
    "vendor/tautolib/ontautology_graphs.py": ("OnTautoLogy", "tautolib/ontautology_graphs.py"),
    "vendor/pythlib/conditions.py": ("PythDRagoras", "pythlib/conditions.py"),
    "vendor/gh_identity.py": ("gh_identity", "gh_identity.py"),
    "vendor/xprobe.py": ("xprobe", "xprobe.py"),
    TABLE: ("TaxOntOy", "otl-relations.toon"),
}


def _cleared_env():
    env = os.environ.copy()
    for key in ("ONTO_ROOT", "TAXONTOY_ROOT", "OTL_ROOT", "PYTHONPATH"):
        env.pop(key, None)
    return env


class LayoutTests(unittest.TestCase):
    def test_providers_are_locked_copies_and_the_resolver_is_gone(self):
        lock = json.loads((ROOT / "vendor.lock.json").read_text(encoding="utf-8"))
        rows = {row["destination"]: row for row in lock["files"]}
        for destination, (repository, source) in PROVIDERS.items():
            with self.subTest(destination=destination):
                row = rows[destination]
                self.assertEqual((row["repository"], row["source"]), ("myon-bioinformatics/" + repository, source))
                self.assertEqual(hashlib.sha256((ROOT / destination).read_bytes()).hexdigest(), row["sha256"])
        onto = {row["commit"] for row in lock["files"] if row["repository"] == "myon-bioinformatics/ONTO"}
        self.assertEqual(len(onto), 1)   # one ONTO revision, not a mix
        for retired in ("topolib/onto_path.py", "topolib/checkout-roots.json", "tests/xprobe.py"):
            self.assertFalse((ROOT / retired).exists(), retired)
        source = (ROOT / "topontology.py").read_text(encoding="utf-8")
        for retired in ("onto_path", "ONTO_ROOT", "--onto-root", "--otl-root", "--taxontoy-root"):
            self.assertNotIn(retired, source)


class CliResolutionTests(unittest.TestCase):
    def test_short_form_uses_the_pinned_table_whatever_the_environment_says(self):
        """📦 ONTO_ROOT / OTL_ROOT / TAXONTOY_ROOT name nothing any more; the default table is TaxOntOy's pinned copy."""
        with tempfile.TemporaryDirectory() as tmp:
            env = {"ONTO_ROOT": tmp, "OTL_ROOT": tmp, "TAXONTOY_ROOT": tmp, "PYTHONPATH": None}
            code, out, err = run_cli("tests/fixtures/graph.json", "concepts", "--format", "canonical", env=env)
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        table = (ROOT / TABLE).read_bytes()
        self.assertEqual(Path(report["provenance"]["classification"]["path"]), ROOT / TABLE)
        self.assertEqual(report["provenance"]["classification"]["sha256"], hashlib.sha256(table).hexdigest())
        self.assertEqual(report["classes"]["hierarchy"]["independent_cycles"], 1)

    def test_retired_root_options_are_rejected(self):
        for option in ("--onto-root", "--otl-root", "--taxontoy-root"):
            for args in (["tests/fixtures/graph.json", "demo", "--classification", "tests/fixtures/classes.json", option, "x"],
                         ["series", "demo", option, "x"], ["excluded", "g.json", "audit", option, "x"]):
                with self.subTest(option=option, command=args[0]):
                    code, out, err = run_cli(*args)
                    self.assertEqual((code, out), (2, ""))
                    self.assertIn(option, err)
                    self.assertNotIn("Traceback", err)

    def test_help_needs_nothing_beside_the_program(self):
        for args in (["--help"], ["series", "-h"], ["properties", "-h"], ["excluded", "-h"], ["deps", "-h"], ["impact", "-h"]):
            with self.subTest(args=args):
                code, out, err = run_cli(*args, env={"ONTO_ROOT": "/no/such", "PYTHONPATH": None})
                self.assertEqual(code, 0, err)
                self.assertNotIn("-root", out)

    def test_pythonpath_cannot_replace_a_pinned_provider(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp)
            (fake / "ontolib").mkdir()
            (fake / "ontolib/__init__.py").touch()
            for name in ("onto.py", "ontolib/graph_algorithms.py"):
                (fake / name).write_text("raise RuntimeError('WRONG_ONTO')\n", encoding="utf-8")
            code, out, err = run_cli("tests/fixtures/graph.json", "demo", "--classification", "tests/fixtures/classes.json",
                                     "--format", "canonical", env={"PYTHONPATH": str(fake)})
        self.assertEqual(code, 0, err)
        self.assertNotIn("WRONG_ONTO", out + err)

    def test_a_relocated_copy_runs_with_nothing_beside_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "TopOntoLogy"
            project.mkdir()
            shutil.copy(ROOT / "topontology.py", project / "topontology.py")
            for name in ("topolib", "vendor"):
                shutil.copytree(ROOT / name, project / name, ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copy(ROOT / "tests/fixtures/graph.json", project / "graph.json")
            env = _cleared_env()
            done = cli_args.run_command(_traced_command(project / "topontology.py", ["graph.json", "concepts", "--format", "canonical"], env),
                                        cwd=project, env=env)
            self.assertEqual(done.returncode, 0, done.stderr)
            report = json.loads(done.stdout)
            self.assertEqual(Path(report["provenance"]["classification"]["path"]), (project / TABLE).resolve())
            (project / "vendor/tautolib/ontautology_graphs.py").unlink()
            broken = cli_args.run_command(_traced_command(project / "topontology.py", ["graph.json", "concepts"], env), cwd=project, env=env)
        self.assertNotEqual(broken.returncode, 0)
        self.assertEqual(broken.stdout, "")
        self.assertIn("tautolib", broken.stderr)


class InstalledLayoutTests(unittest.TestCase):
    """📦 What the wheel installs: topontology.py and topolib/ in site-packages, the pinned copies under PREFIX/share/topontology."""

    def test_an_installed_copy_finds_its_files_under_share(self):
        declared = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["setuptools"]["data-files"]
        tracked = set(cli_args.run_command(cli_args.Command(["git", "ls-files"]), cwd=ROOT, encoding="utf-8").stdout.split())
        shipped = {source for sources in declared.values() for source in sources}
        for destination in PROVIDERS:
            self.assertIn(destination, shipped)
        with tempfile.TemporaryDirectory() as tmp:
            site, prefix, work = Path(tmp) / "site-packages", Path(tmp) / "prefix", Path(tmp) / "work"
            site.mkdir()
            work.mkdir()
            shutil.copy(ROOT / "topontology.py", site / "topontology.py")
            shutil.copytree(ROOT / "topolib", site / "topolib", ignore=shutil.ignore_patterns("__pycache__"))
            for target, sources in declared.items():      # exactly what pyproject.toml tells setuptools to place
                self.assertTrue(target.startswith("share/topontology/"), target)
                self.assertFalse(tracked and set(sources) - tracked, target)   # a clean CI checkout has every declared file
                (prefix / target).mkdir(parents=True, exist_ok=True)
                for source in sources:
                    self.assertEqual(Path(target).relative_to("share/topontology") / Path(source).name, Path(source), source)
                    shutil.copy(ROOT / source, prefix / target / Path(source).name)
            shutil.copy(ROOT / "tests/fixtures/graph.json", work / "graph.json")
            launch = ("import os, runpy, sys\nsys.prefix = sys.argv.pop(1)\nsys.argv[0] = sys.argv.pop(1)\n"
                      "sys.path.insert(0, os.path.dirname(sys.argv[0]))\n"
                      "runpy.run_path(sys.argv[0], run_name='__main__')\n")

            def installed(*args):
                return cli_args.run_command(cli_args.Command(
                    [sys.executable, "-S", "-c", launch, str(prefix), str(site / "topontology.py"), *args]),
                    cwd=work, encoding="utf-8", env=_cleared_env())

            done = installed("graph.json", "concepts", "--format", "canonical")
            self.assertEqual(done.returncode, 0, done.stderr)
            report = json.loads(done.stdout)
            self.assertEqual(Path(report["provenance"]["classification"]["path"]), (prefix / "share/topontology" / TABLE).resolve())
            self.assertEqual(report["classes"]["hierarchy"]["independent_cycles"], 1)
            self.assertEqual(installed("--help").returncode, 0)
            # Without the share/ tree the same copy cannot load a provider: the declaration is what makes it run.
            shutil.rmtree(prefix / "share")
            self.assertNotEqual(installed("graph.json", "concepts").returncode, 0)


class ConftestTests(unittest.TestCase):
    def test_conftest_only_keeps_generated_and_test_only_checkouts_out_of_collection(self):
        namespace = {}
        exec(compile((ROOT / "conftest.py").read_text(encoding="utf-8"), "conftest.py", "exec"), namespace)
        self.assertEqual(namespace["collect_ignore"], ["TaxOntOy", "otl", "build"])
        self.assertNotIn("activate", namespace)


if __name__ == "__main__":
    unittest.main()
