"""Exercise real TopOntoLogy output with obsolete ONTO paths removed by xprobe."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from test_paths import REAL_ONTO, REAL_OTL
from test_topontology import ROOT

from topolib import load_cli_args

cli_args = load_cli_args()
xprobe = cli_args.load_vendored("topontology_xprobe", ROOT / "tests/xprobe.py")


class OntoRelocationTests(unittest.TestCase):
    def test_cli_rejects_old_layout_dependency(self):
        with tempfile.TemporaryDirectory() as directory:
            stage = Path(directory)
            for name in ("topontology.py", "topolib/__init__.py", "topolib/onto_path.py",
                         "topolib/checkout-roots.json", "tests/fixtures/graph.json",
                         "tests/fixtures/classes.json"):
                dest = stage / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / name, dest)
            for name in ("__init__.py", "knowledgegraph.py", "ontology.py", "typed_graph.py"):
                dest = stage / "ONTO/ontolib" / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(REAL_ONTO / "ontolib" / name, dest)
            for name in ("__init__.py", "ontautology_graphs.py"):
                dest = stage / "OnTautoLogy/tautolib" / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(REAL_OTL / "tautolib" / name, dest)
            legacy = ["ONTO/" + name for name in ("knowledgegraph.py", "ontology.py", "typed_graph.py")]
            # Legacy files exist only in the test baseline. Never ship them.
            for name in legacy:
                shutil.copyfile(stage / "ONTO/ontolib" / Path(name).name, stage / name)
            names = sorted(p.relative_to(stage).as_posix() for p in stage.rglob("*") if p.is_file())
            layout = {name: name for name in names}

            def observe(workspace, placements):
                env = {k: v for k, v in os.environ.items() if k not in
                       ("ONTO_ROOT", "TAXONTOY_ROOT", "OTL_ROOT", "PYTHONPATH", "PYTHONHOME")}
                result = cli_args.run_command_bytes(cli_args.Command([
                    sys.executable, "-E", "-s", "-S",
                    str(placements["topontology.py"]), "tests/fixtures/graph.json",
                    "tests/fixtures/classes.json", "demo", "--format", "canonical",
                    "--onto-root", str(placements["ONTO/ontolib/__init__.py"].parents[1].relative_to(workspace)),
                    "--otl-root", str(placements["OnTautoLogy/tautolib/__init__.py"].parents[1].relative_to(workspace))]), cwd=workspace,
                    env=env, timeout=30)
                self.assertEqual(json.loads(result.stdout)["classes"]["hierarchy"]["independent_cycles"], 1)
                return result.stdout

            result = xprobe.relocation_probe(stage, layout, observe=observe, delete_files=legacy)
            self.assertEqual(result["status"], "pass", result)
            self.assertEqual(result["baseline_sha256"], result["candidate_sha256"])
            self.assertTrue(result["candidate_attempted"])
            self.assertEqual(result["mutation_plan"]["files_removed"], 3)

            # Both snapshots contain only the declared canonical files. Move the
            # provider roots together, updating only explicit CLI arguments.
            clean = {name: name for name in layout if name not in legacy}
            relocated = {name: ("providers/semantic/" + name[len("ONTO/"):]
                                if name.startswith("ONTO/") else
                                "providers/history/" + name[len("OnTautoLogy/"):]
                                if name.startswith("OnTautoLogy/") else name)
                         for name in clean}
            report = xprobe.relocation_probe(stage, relocated, observe=observe)
            self.assertEqual(report["status"], "pass", report)
            self.assertTrue(report["candidate_attempted"])
            self.assertEqual(report["baseline_sha256"], report["relocated_sha256"])
            self.assertEqual(report["mutation_plan"]["relative_paths_changed"], 6)

            result = xprobe.relocation_probe(stage, layout, observe=observe,
                                      delete_files=["ONTO/ontolib/knowledgegraph.py"])
            self.assertEqual(result["status"], "deletion_failed", result)
            resolver = stage / "topolib/onto_path.py"
            original = resolver.read_text(encoding="utf-8")
            mutant = original.replace('ONTO_MARKER = "ontolib/knowledgegraph.py"',
                                      'ONTO_MARKER = "knowledgegraph.py"').replace(
                'ONTO_MODULES = ("ontolib.knowledgegraph",)', 'ONTO_MODULES = ("knowledgegraph",)')
            self.assertNotEqual(original, mutant)
            resolver.write_text(mutant, encoding="utf-8")
            report = xprobe.relocation_probe(stage, layout, observe=observe, delete_files=legacy)
            self.assertEqual(report["status"], "deletion_failed", report)
            self.assertTrue(report["candidate_attempted"])
