"""Exercise real TopOntoLogy output under xprobe deletion, relocation and rename.

The providers (ONTO, OnTautoLogy and the owners it names) are pinned copies under vendor/; no checkout beside the program is read.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_topontology import ROOT

from topolib import load_cli_args

cli_args = load_cli_args()
xprobe = cli_args.load_vendored("topontology_xprobe", ROOT / "vendor/xprobe.py")
PROVIDERS = ("vendor/onto.py", "vendor/ontolib/graph_algorithms.py", "vendor/tautolib/ontautology_graphs.py",
             "vendor/pythlib/conditions.py", "vendor/gh_identity.py", "vendor/xprobe.py")


class ProviderRelocationTests(unittest.TestCase):
    def test_pinned_origin_matches_the_declared_module_path(self):
        import importlib.util
        from unittest.mock import patch
        import topolib

        with tempfile.TemporaryDirectory() as directory, patch.dict(sys.modules), patch.object(sys, "path", sys.path.copy()):
            root = Path(directory).resolve()
            vendor = root / "vendor"
            with patch.object(topolib, "_ROOT", root):
                for module in ("onto", "ontolib.graph_algorithms", "tautolib.ontautology_graphs"):
                    expected = vendor.joinpath(*module.split(".")).with_suffix(".py")
                    cases = (
                        (expected, True),
                        (expected.with_stem(expected.stem + "_old"), False),
                        (vendor / "decoy" / expected.name, False),
                        (root / "outside" / expected.name, False),
                    )
                    for path, accepted in cases:
                        with self.subTest(module=module, path=path.relative_to(root)):
                            path.parent.mkdir(parents=True, exist_ok=True)
                            path.write_text("marker = 42\n", encoding="utf-8")
                            spec = importlib.util.spec_from_file_location(module, path)
                            loaded = importlib.util.module_from_spec(spec)
                            spec.loader.exec_module(loaded)
                            with patch.dict(sys.modules, {module: loaded}):
                                if accepted:
                                    self.assertEqual(topolib.pinned(module, "marker"), (42,))
                                else:
                                    with self.assertRaisesRegex(ImportError, module):
                                        topolib.pinned(module, "marker")

    def test_pinned_rejects_missing_or_invalid_origin(self):
        from types import ModuleType
        from unittest.mock import patch
        import topolib

        with tempfile.TemporaryDirectory() as directory, patch.object(sys, "path", sys.path.copy()):
            root = Path(directory).resolve()
            (root / "vendor").mkdir()
            with patch.object(topolib, "_ROOT", root):
                for module in ("onto", "ontolib.graph_algorithms", "tautolib.ontautology_graphs"):
                    expected = (root / "vendor").joinpath(*module.split(".")).with_suffix(".py")
                    expected.parent.mkdir(parents=True, exist_ok=True)
                    expected.write_text("marker = 42\n", encoding="utf-8")
                    for origin in (None, 17, ..., expected):
                        with self.subTest(module=module, origin=origin):
                            loaded = ModuleType(module)
                            loaded.marker = 42
                            if origin is not ...:
                                loaded.__file__ = origin
                            with patch.dict(sys.modules, {module: loaded}):
                                if origin == expected:
                                    self.assertEqual(topolib.pinned(module, "marker"), (42,))
                                else:
                                    with self.assertRaisesRegex(ImportError, module):
                                        topolib.pinned(module, "marker")
                                self.assertIs(sys.modules[module], loaded)

    def test_cli_runs_on_its_pinned_copies_and_ignores_checkouts_beside_it(self):
        with tempfile.TemporaryDirectory() as directory:
            stage = Path(directory)
            for name in ("topontology.py", "tests/fixtures/graph.json", "tests/fixtures/classes.json"):
                dest = stage / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / name, dest)
            # 📦 vendor/ carries every provider and the table reader; topolib/ is this repository's own package.
            for name in ("topolib", "vendor"):
                shutil.copytree(ROOT / name, stage / name, ignore=shutil.ignore_patterns("__pycache__"))
            # Checkouts of the former layout beside the program. Nothing may read them: every file fails on import.
            decoy = ["ONTO/onto.py", "ONTO/ontolib/__init__.py", "ONTO/ontolib/knowledgegraph.py", "ONTO/ontolib/graph_algorithms.py",
                     "OnTautoLogy/tautolib/__init__.py", "OnTautoLogy/tautolib/ontautology_graphs.py", "TaxOntOy/otl-relations.toon"]
            for name in decoy:
                dest = stage / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text("raise RuntimeError('a checkout beside the program was read')\n", encoding="utf-8")
            names = sorted(p.relative_to(stage).as_posix() for p in stage.rglob("*") if p.is_file())
            layout = {name: name for name in names}
            clean = {name: name for name in layout if name not in decoy}

            def observe(workspace, placements):
                # The consumer's working directory moves with its declared inputs.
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
                    "demo", "--classification", "tests/fixtures/classes.json", "--format", "canonical"]), cwd=cwd,
                    env=env, timeout=30, max_output_bytes=1_000_000)
                self.assertEqual(json.loads(result.stdout)["classes"]["hierarchy"]["independent_cycles"], 1)
                return result.stdout

            # The checkouts beside the program can disappear: the report is byte-identical.
            result = xprobe.relocation_probe(stage, layout, observe=observe, delete_files=decoy)
            self.assertEqual(result["status"], "pass", result)
            self.assertEqual(result["baseline_sha256"], result["candidate_sha256"])
            self.assertTrue(result["candidate_attempted"])
            self.assertEqual(result["mutation_plan"]["files_removed"], len(decoy))

            # Rename the launcher, and rename an internal function and its call sites,
            # under the same clean baseline. Each candidate runs in a fresh workspace.
            entry_only = {**clean, "topontology.py": "renamed_entry.py"}
            original_cli = (stage / "topontology.py").read_bytes()
            options = {"python_renames": {"topontology.py": {"_resolve_classification": "_probe_classification"}}}
            report, moved_entry, renamed_clean, renamed_moved = xprobe.relocation_probe_batch(stage, [
                {"files": clean}, {"files": entry_only}, {"files": clean, **options}, {"files": entry_only, **options},
            ], observe=observe)
            self.assertEqual([r["baseline_reused"] for r in (report, moved_entry, renamed_clean, renamed_moved)],
                             [False, True, True, True])
            self.assertEqual(report["status"], "pass", report)
            self.assertEqual(report["baseline_sha256"], result["candidate_sha256"])
            self.assertEqual(moved_entry["status"], "pass", moved_entry)
            self.assertEqual(moved_entry["relocated_sha256"], report["baseline_sha256"])
            self.assertEqual(moved_entry["mutation_plan"]["relative_paths_changed"], 1)
            self.assertEqual(moved_entry["mutation_plan"]["contents_changed"], 0)
            for renamed, moved in ((renamed_clean, 0), (renamed_moved, 1)):
                with self.subTest(relative_paths_changed=moved):
                    self.assertEqual(renamed["status"], "pass", renamed)
                    self.assertTrue(renamed["candidate_attempted"])
                    self.assertEqual(renamed["baseline_sha256"], renamed["relocated_sha256"])
                    self.assertEqual(renamed["mutation_plan"]["contents_changed"], 1)
                    self.assertEqual(renamed["mutation_plan"]["relative_paths_changed"], moved)
                    self.assertEqual((stage / "topontology.py").read_bytes(), original_cli)

            # Deliberately retain one dynamic string reference in an isolated
            # copy of the real CLI. The baseline still works, but a coordinated
            # internal rename must expose that hidden reference.
            launcher = stage / "topontology.py"
            call = b"        args.classification = _resolve_classification(args.classification)"
            dynamic = b'        args.classification = globals()["_resolve_classification"](args.classification)'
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
                    python_renames={"topontology.py": {"_resolve_classification": "__debug__"}})
            self.assertEqual(calls, [])
            invalid = original_cli + b"\nreturn 1\n"
            try:
                launcher.write_bytes(invalid)
                with self.assertRaisesRegex(ValueError, "rename source does not compile"):
                    xprobe.relocation_probe(stage, clean, observe=unexpected, **options)
                with self.assertRaisesRegex(ValueError, "deletion source does not compile"):
                    xprobe.relocation_probe(
                        stage, clean, observe=unexpected,
                        python_deletions={"topontology.py": ["_resolve_classification"]})
                self.assertEqual(calls, [])
                self.assertEqual(launcher.read_bytes(), invalid)
            finally:
                launcher.write_bytes(original_cli)
            self.assertEqual(launcher.read_bytes(), original_cli)

            # 📦 The pinned copies are what runs: without any one of them the CLI fails, checkouts beside it or not.
            for provider in PROVIDERS:
                with self.subTest(provider=provider):
                    removed = xprobe.relocation_probe(stage, layout, observe=observe, delete_files=[provider])
                    self.assertTrue(removed["candidate_attempted"], removed)
                    self.assertEqual(removed["status"], "deletion_failed", removed)

            # Removing the import of the loader is a different fault from a missing copy. Check the error itself.
            failures = []

            def observe_import_deletion(workspace, placements):
                try:
                    return observe(workspace, placements)
                except subprocess.CalledProcessError as error:
                    failures.append((error.returncode, error.stderr))
                    raise

            removed = xprobe.relocation_probe(
                stage, clean, observe=observe_import_deletion,
                python_import_deletions={"topontology.py": ["pinned"]})
            self.assertEqual(removed["status"], "deletion_failed", removed)
            self.assertTrue(removed["candidate_attempted"])
            self.assertEqual(removed["deleted_imports"], {"topontology.py": ["pinned"]})
            self.assertEqual(removed["error_type"], "CalledProcessError")
            self.assertEqual(len(failures), 1)
            self.assertEqual(failures[0][0], 1)
            self.assertIn(b"NameError", failures[0][1])
            self.assertIn(b"pinned", failures[0][1])
            self.assertEqual((stage / "topontology.py").read_bytes(), original_cli)


if __name__ == "__main__":
    unittest.main()
