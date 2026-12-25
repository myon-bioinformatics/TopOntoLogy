"""Exercise real TopOntoLogy output under xprobe deletion, relocation and rename."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_paths import REAL_ONTO, OTL_GRAPH_PROVIDER, OTL_CONDITIONS_PROVIDER, copy_otl_graph_sources
from test_topontology import ROOT

from topolib import load_cli_args

cli_args = load_cli_args()
xprobe = cli_args.load_vendored("topontology_xprobe", ROOT / "tests/xprobe.py")


class OntoRelocationTests(unittest.TestCase):
    def test_cli_rejects_old_layout_dependency(self):
        with tempfile.TemporaryDirectory() as directory:
            stage = Path(directory)
            for name in ("topontology.py", "topolib/__init__.py", "topolib/onto_path.py", "topolib/relation_mermaid.py",
                         "topolib/checkout-roots.json", "tests/fixtures/graph.json",
                         "tests/fixtures/classes.json"):
                dest = stage / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / name, dest)
            # 📜 The table reader (Ironmate's json_structure and its TOON codec) and cli_args ship under vendor/.
            shutil.copytree(ROOT / "vendor", stage / "vendor", ignore=shutil.ignore_patterns("__pycache__"))
            for name in ("__init__.py", "knowledgegraph.py", "ontology.py", "graph_algorithms.py"):
                dest = stage / "ONTO/ontolib" / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(REAL_ONTO / "ontolib" / name, dest)
            copy_otl_graph_sources(stage / "OnTautoLogy")
            shutil.copyfile(REAL_ONTO / "onto.py", stage / "ONTO/onto.py")
            legacy = ["ONTO/" + name for name in ("knowledgegraph.py", "ontology.py", "typed_graph.py")]
            # Legacy files exist only in the test baseline. Never ship them.
            for name in legacy:
                original = stage / "ONTO/onto.py" if name.endswith("/typed_graph.py") else stage / "ONTO/ontolib" / Path(name).name
                shutil.copyfile(original, stage / name)
            names = sorted(p.relative_to(stage).as_posix() for p in stage.rglob("*") if p.is_file())
            layout = {name: name for name in names}

            def observe(workspace, placements):
                # The consumer's working directory moves with its declared inputs.
                # Keep the public provenance paths relative to that directory.
                cwd = placements["topontology.py"].parent
                # Only OS bootstrap variables are inherited, never tokens, provider
                # roots or Python search paths. Temporary writes stay in the snapshot.
                env = cli_args.build_env({
                    **{key: os.environ[key] for key in ("SystemRoot", "WINDIR")
                       if key in os.environ},
                    "TMP": str(workspace), "TEMP": str(workspace), "TMPDIR": str(workspace),
                }, inherit=False)
                result = cli_args.run_command_bytes(cli_args.Command([
                    sys.executable, "-E", "-s", "-S", "-B", "-X", "utf8",
                    str(placements["topontology.py"]), "tests/fixtures/graph.json",
                    "demo", "--classification", "tests/fixtures/classes.json", "--format", "canonical",
                    "--onto-root", os.path.relpath(placements["ONTO/ontolib/__init__.py"].parents[1], cwd),
                    "--otl-root", os.path.relpath(placements["OnTautoLogy/tautolib/__init__.py"].parents[1], cwd)]), cwd=cwd,
                    env=env, timeout=30, max_output_bytes=1_000_000)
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
            # Move the provider roots, rename the launcher, and rename an
            # internal function under the same declared clean baseline. Each
            # candidate still runs a fresh isolated subprocess and workspace.
            moved_paths = sum(name.startswith(("ONTO/", "OnTautoLogy/")) for name in clean)
            entry_only = {**clean, "topontology.py": "renamed_entry.py"}
            combined = {
                name: (target if name.startswith(("ONTO/", "OnTautoLogy/"))
                       else "consumer/" + entry_only[name])
                for name, target in relocated.items()
            }
            original_cli = (stage / "topontology.py").read_bytes()
            options = {"python_renames": {"topontology.py": {"_load_graph_api": "_probe_graph_api"}}}
            report, moved_entry, moved_combined, renamed_clean, renamed_relocated = (
                xprobe.relocation_probe_batch(stage, [
                    {"files": relocated}, {"files": entry_only}, {"files": combined},
                    {"files": clean, **options}, {"files": relocated, **options},
                ], observe=observe))
            self.assertEqual([r["baseline_reused"] for r in
                              (report, moved_entry, moved_combined, renamed_clean, renamed_relocated)],
                             [False, True, True, True, True])
            self.assertEqual(report["status"], "pass", report)
            self.assertTrue(report["candidate_attempted"])
            self.assertEqual(report["baseline_sha256"], report["relocated_sha256"])
            self.assertEqual(report["mutation_plan"]["relative_paths_changed"], moved_paths)
            for placement, moved in ((entry_only, moved_entry), (combined, moved_combined)):
                with self.subTest(launcher=placement["topontology.py"]):
                    self.assertEqual(moved["status"], "pass", moved)
                    self.assertTrue(moved["candidate_attempted"])
                    self.assertEqual(moved["baseline_snapshot_sha256"], report["baseline_snapshot_sha256"])
                    self.assertEqual(moved["baseline_sha256"], report["baseline_sha256"])
                    self.assertEqual(moved["relocated_sha256"], report["baseline_sha256"])
                    self.assertEqual(moved["mutation_plan"]["relative_paths_changed"],
                                     sum(name != target for name, target in placement.items()))
                    self.assertEqual(moved["mutation_plan"]["contents_changed"], 0)

            # Rename an internal function and its real call site together. Public
            # CLI arguments, the provider contracts and canonical JSON stay fixed.
            for renamed, moved in ((renamed_clean, 0), (renamed_relocated, moved_paths)):
                with self.subTest(relative_paths_changed=moved):
                    self.assertEqual(renamed["status"], "pass", renamed)
                    self.assertTrue(renamed["candidate_attempted"])
                    self.assertEqual(renamed["baseline_sha256"], report["baseline_sha256"])
                    self.assertEqual(renamed["baseline_sha256"], renamed["relocated_sha256"])
                    self.assertEqual(renamed["mutation_plan"]["contents_changed"], 1)
                    self.assertEqual(renamed["mutation_plan"]["relative_paths_changed"], moved)
                    self.assertEqual((stage / "topontology.py").read_bytes(), original_cli)

            # Deliberately retain one dynamic string reference in an isolated
            # copy of the real CLI. The baseline still works, but a coordinated
            # internal rename must expose that hidden reference.
            launcher = stage / "topontology.py"
            call = b"    return _load_graph_api()"
            dynamic = b'    return globals()["_load_graph_api"]()'
            self.assertEqual(original_cli.count(call), 1)
            try:
                launcher.write_bytes(original_cli.replace(call, dynamic))
                injected = xprobe.relocation_probe(stage, clean, observe=observe, **options)
                self.assertTrue(injected["candidate_attempted"], injected)
                self.assertEqual(injected["baseline_sha256"], report["baseline_sha256"])
                self.assertEqual(injected["status"], "relocated_failed", injected)
                self.assertEqual(injected["mutation_plan"]["contents_changed"], 1)
            finally:
                launcher.write_bytes(original_cli)
            self.assertEqual(launcher.read_bytes(), original_cli)

            # A compiler-invalid rename or source is a configuration error,
            # not detected coupling. Neither snapshot may be executed.
            calls = []

            def unexpected(*args):
                calls.append(args)
                return b"unexpected"

            with self.assertRaisesRegex(ValueError, "rename candidate does not compile"):
                xprobe.relocation_probe(
                    stage, clean, observe=unexpected,
                    python_renames={"topontology.py": {"_load_graph_api": "__debug__"}})
            self.assertEqual(calls, [])
            invalid = original_cli + b"\nreturn 1\n"
            try:
                launcher.write_bytes(invalid)
                with self.assertRaisesRegex(ValueError, "rename source does not compile"):
                    xprobe.relocation_probe(stage, clean, observe=unexpected, **options)
                # Definition deletion must also reject compiler-invalid sources
                # before any baseline or candidate observation can run.
                with self.assertRaisesRegex(ValueError, "deletion source does not compile"):
                    xprobe.relocation_probe(
                        stage, clean, observe=unexpected,
                        python_deletions={"topontology.py": ["_load_graph_api"]})
                self.assertEqual(calls, [])
                self.assertEqual(launcher.read_bytes(), invalid)
            finally:
                launcher.write_bytes(original_cli)
            self.assertEqual(launcher.read_bytes(), original_cli)

            result = xprobe.relocation_probe(stage, layout, observe=observe,
                                      delete_files=["ONTO/ontolib/knowledgegraph.py"])
            self.assertEqual(result["status"], "deletion_failed", result)
            result = xprobe.relocation_probe(stage, clean, observe=observe,
                                      delete_files=["ONTO/ontolib/graph_algorithms.py"])
            self.assertEqual(result["status"], "deletion_failed", result)
            # OTL's ONTO kernel is a genuine transitive import dependency, not
            # a substitute for the separate ONTO checkout above.
            for provider in (OTL_GRAPH_PROVIDER, OTL_CONDITIONS_PROVIDER):
                with self.subTest(provider=provider):
                    result = xprobe.relocation_probe(stage, clean, observe=observe,
                                                    delete_files=["OnTautoLogy/" + provider])
                    self.assertTrue(result["candidate_attempted"], result)
                    self.assertEqual(result["status"], "deletion_failed", result)
            # Removing the actual resolver import is a different fault from
            # removing the old layout. Check the error, not just any failure.
            failures = []

            def observe_import_deletion(workspace, placements):
                try:
                    return observe(workspace, placements)
                except subprocess.CalledProcessError as error:
                    failures.append((error.returncode, error.stderr))
                    raise

            for trial_layout, deletion in ((clean, {}), (layout, {"delete_files": legacy})):
                with self.subTest(remove_legacy=bool(deletion)):
                    failures.clear()
                    removed = xprobe.relocation_probe(
                        stage, trial_layout, observe=observe_import_deletion,
                        python_import_deletions={"topontology.py": ["onto_path"]}, **deletion)
                    self.assertEqual(removed["status"], "deletion_failed", removed)
                    self.assertTrue(removed["candidate_attempted"])
                    self.assertEqual(removed["baseline_sha256"], report["baseline_sha256"])
                    self.assertEqual(removed["deleted_imports"], {"topontology.py": ["onto_path"]})
                    self.assertEqual(removed["mutation_plan"]["contents_changed"], 1)
                    self.assertEqual(removed["mutation_plan"]["files_removed"], len(deletion.get("delete_files", ())))
                    self.assertEqual(removed["error_type"], "CalledProcessError")
                    self.assertEqual(len(failures), 1)
                    self.assertEqual(failures[0][0], 1)
                    self.assertIn(b"NameError", failures[0][1])
                    self.assertIn(b"onto_path", failures[0][1])
                    self.assertEqual((stage / "topontology.py").read_bytes(), original_cli)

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
