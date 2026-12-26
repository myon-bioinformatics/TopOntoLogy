"""Declarative CI entry points for TopOntoLogy inference, expected-output checks, coverage, and follow-main checks."""

from __future__ import annotations

import argparse, difflib, hashlib, json, os, shutil, subprocess, sys, tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from topolib import load_cli_args

cli_args = load_cli_args()
expected_json = cli_args.load_vendored("topontology_expected_json", ROOT / "scripts/expected_json.py")


def _compare_output(committed: Path, actual: bytes, *, golden: dict[str, bytes]) -> None:
    if committed.suffix == ".json":
        expected = golden[committed.name]
        if expected == actual:
            return
        old_lines = expected.decode("utf-8").splitlines(keepends=True)
        new_lines = actual.decode("utf-8").splitlines(keepends=True)
    else:
        old_lines = committed.read_text(encoding="utf-8").splitlines(keepends=True)
        # Match Path.read_text's universal-newline handling without a temporary file.
        new_lines = actual.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n").splitlines(keepends=True)
    diff = list(difflib.unified_diff(old_lines, new_lines, fromfile=str(committed), tofile="generated/" + committed.name))
    if diff:
        sys.stdout.writelines(diff)
        raise SystemExit(1)


def cmd_inference(root: Path) -> int:
    """Verify that the isolated stdlib CLI needs no environment: the pinned copies and table under vendor/ are enough."""
    clean_env = os.environ.copy()
    for key in ("ONTO_ROOT", "TAXONTOY_ROOT", "OTL_ROOT", "PYTHONPATH"):
        clean_env.pop(key, None)
    res = cli_args.run_command_bytes(cli_args.Command([
        sys.executable, "-S", str(root / "topontology.py"),
        "tests/fixtures/graph.json", "concepts", "--format", "canonical",
    ]), cwd=root, env=clean_env)
    report = json.loads(res.stdout.decode("utf-8"))
    table = (root / "vendor/otl-relations.toon").read_bytes()
    assert report["provenance"]["classification"]["path"].endswith("vendor/otl-relations.toon")
    assert report["provenance"]["classification"]["sha256"] == hashlib.sha256(table).hexdigest()
    assert report["provenance"]["profile"] == "concepts"
    assert report["classes"]["hierarchy"]["independent_cycles"] == 1
    assert report["unclassified_edges"] == 1
    return 0


def cmd_regenerate(root: Path) -> int:
    """Regenerate expected outputs and fail on any diff against committed expectations."""
    cases: list[tuple[str, list[str]]] = [
        ("summary.json", ["tests/fixtures/graph.json", "demo", "--classification", "tests/fixtures/classes.json", "--format", "canonical"]),
        ("hierarchy.mmd", ["tests/fixtures/graph.json", "demo", "--classification", "tests/fixtures/classes.json", "--format", "mermaid", "--class", "hierarchy"]),
        ("compare.json", ["tests/fixtures/graph.json", "demo", "--classification", "tests/fixtures/classes.json", "--compare", "tests/fixtures/graph-extended.json", "--format", "canonical"]),
        ("anomalies.json", ["tests/fixtures/sigma-star.json", "demo", "--classification", "tests/fixtures/sigma-classes.json", "--anomalies", "--format", "canonical"]),
        ("boundary.json", ["tests/fixtures/graph.json", "demo", "--classification", "tests/fixtures/classes.json", "--merge", "hierarchy", "--merge", "similarity", "--into", "linked", "--format", "canonical"]),
        ("series.json", ["series", "demo", "--classification", "tests/fixtures/classes.json", "--snapshot", "one=tests/fixtures/series-one.json", "--snapshot", "two=tests/fixtures/series-two.json", "--snapshot", "three=tests/fixtures/series-three.json", "--format", "canonical"]),
        ("series-locks.json", [
            "series", "demo", "--classification", "tests/fixtures/vendor-classes.json", "--graph-format", "vendor-lock",
            "--snapshot", "c8184924634965e38c89420c61ef8f3c14a6e2ff=tests/fixtures/aoi-history/c8184924634965e38c89420c61ef8f3c14a6e2ff.json",
            "--snapshot", "37950ed9ecc10ee0d65dea57fa8223cbb711367c=tests/fixtures/aoi-history/37950ed9ecc10ee0d65dea57fa8223cbb711367c.json",
            "--snapshot", "bf753d89f797c534292b09bad631ed24d1a9af5a=tests/fixtures/aoi-history/bf753d89f797c534292b09bad631ed24d1a9af5a.json",
            "--snapshot", "b4d91f117729396c9443a7f86f587ec46f6347f7=tests/fixtures/aoi-history/b4d91f117729396c9443a7f86f587ec46f6347f7.json",
            "--snapshot", "673fc7b11d94ccad16740c0998683618f2e86254=tests/fixtures/aoi-history/673fc7b11d94ccad16740c0998683618f2e86254.json",
            "--snapshot", "014afdc6063b8db17135731b24c624e19d3c410f=tests/fixtures/aoi-history/014afdc6063b8db17135731b24c624e19d3c410f.json",
            "--snapshot", "44a0a39a14e49ea938a3c83c8dbe4b3fba9e4143=tests/fixtures/aoi-history/44a0a39a14e49ea938a3c83c8dbe4b3fba9e4143.json",
            "--format", "canonical",
        ]),
        ("excluded.json", ["excluded", "tests/fixtures/excluded-graph.json", "audit", "--classification", "tests/fixtures/excluded-relations.json", "--format", "canonical"]),
        ("vendor-lock.json", ["tests/fixtures/vendor-lock.json", "demo", "--classification", "tests/fixtures/vendor-classes.json", "--graph-format", "vendor-lock", "--format", "canonical"]),
        ("impact.json", [
            "impact",
            "--lock", "myon-bioinformatics/Aoi=tests/fixtures/aoi-locks/aoi.json",
            "--lock", "myon-bioinformatics/BlueProbe=tests/fixtures/aoi-locks/blueprobe.json",
            "--lock", "myon-bioinformatics/DRAgoWing=tests/fixtures/aoi-locks/dragowing.json",
            "--lock", "myon-bioinformatics/NagoyAction=tests/fixtures/aoi-locks/nagoyaction.json",
            "--lock", "myon-bioinformatics/PythDRagoras=tests/fixtures/aoi-locks/pythdragoras.json",
            "--lock", "myon-bioinformatics/QueRyu=tests/fixtures/aoi-locks/queryu.json",
            "--lock", "myon-bioinformatics/SakAnalytics=tests/fixtures/aoi-locks/sakanalytics.json",
            "--format", "canonical",
        ]),
        ("siblings-declared.json", ["tests/fixtures/siblings/aoi.py", "siblings", "--classification", "tests/fixtures/sibling-classes.json", "--graph-format", "aoi-siblings", "--format", "canonical"]),
        ("siblings-imports.json", ["tests/fixtures/siblings/py-imports.json", "siblings", "--classification", "tests/fixtures/sibling-classes.json", "--graph-format", "py-imports", "--format", "canonical"]),
        ("siblings-deps.json", [
            "deps",
            "--declared", "tests/fixtures/siblings/aoi.py",
            "--import-map", "tests/fixtures/siblings/import-map.json",
            "--source", "dragowing=tests/fixtures/siblings/dragowing",
            "--source", "queryu=tests/fixtures/siblings/queryu",
            "--format", "canonical",
        ]),
    ]
    names = tuple(filename for filename, _ in cases if filename.endswith(".json"))
    if len(names) != len(expected_json.EXPECTED_NAMES) or set(names) != expected_json.EXPECTED_NAMES:
        raise ValueError("regeneration cases differ from the golden JSON inventory")
    golden = expected_json.read_expected_many(names, directory=root / "tests/expected/archive")
    for filename, arguments in cases:
        res = cli_args.run_command_bytes(cli_args.Command([sys.executable, "-S", str(root / "topontology.py"), *arguments]), cwd=root)
        _compare_output(root / "tests/expected" / filename, res.stdout, golden=golden)
    return 0


def cmd_taxontoy_table(root: Path) -> int:
    """Verify classification using TaxOntOy's pinned table (vendor.lock.json) and negative profile rejection."""
    table_path = root / "vendor/otl-relations.toon"
    res = cli_args.run_command_bytes(cli_args.Command([
        sys.executable, "-S", str(root / "topontology.py"),
        "tests/fixtures/graph.json", "concepts", "--classification", str(table_path), "--format", "canonical",
    ]), cwd=root)
    report = json.loads(res.stdout)
    assert report["provenance"]["classification"]["sha256"] == hashlib.sha256(table_path.read_bytes()).hexdigest()
    assert report["tool"]["name"] == "topontology"
    row = report["classes"]["hierarchy"]
    assert row["weakly_connected_components"]["count"] == 1
    assert row["independent_cycles"] == 1
    assert row["independent_cycles"] == row["edges"] - row["incident_nodes"] + row["weakly_connected_components"]["count"]
    assert report["classes"]["similarity"]["edges"] == 1
    assert report["classes"]["similarity"]["independent_cycles"] == 0
    assert len(report["collapsed_edges"]) == 1
    assert report["unclassified_edges"] == 1

    neg = cli_args.run_command(cli_args.Command([
        sys.executable, "-S", str(root / "topontology.py"),
        "tests/fixtures/graph.json", "properties", "--classification", str(table_path), "--format", "canonical",
    ]), cwd=root, capture=True)
    if neg.returncode is None or neg.returncode == 0:
        raise SystemExit("properties was accepted as a profile")
    assert "unknown profile: properties" in neg.stderr
    return 0


def _native_test_command(root: Path, junitxml: Path):
    """Use one test selection and the canonical cli_args pytest command."""
    targets = sorted(path.relative_to(root).as_posix() for path in (root / "tests").glob("test_*.py"))
    if not targets:
        raise ValueError("no test modules for native JUnit")
    junitxml.parent.mkdir(parents=True, exist_ok=True)
    return cli_args.pytest_command(targets, quiet=True,
                                  extra=("--noconftest", "--junitxml=" + str(junitxml)))


def cmd_coverage(root: Path, junitxml: Path) -> int:
    """Collect native JUnit and complete coverage from the same pytest execution."""
    tests = _native_test_command(root, root / junitxml)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        coveragerc = tmp_dir / "coveragerc.ini"
        coveragerc.write_text("[run]\nbranch = true\nsource = topontology,topolib\nomit = */topolib/relation_mermaid.py\nparallel = true\nrelative_files = true\n", encoding="utf-8")
        env = os.environ.copy()
        env["COVERAGE_PROCESS_START"] = str(coveragerc)
        # Combine only this execution's data (never a leftover .coverage.*).
        env["COVERAGE_FILE"] = str(tmp_dir / ".coverage")
        # 🧵 pytest-xdist spreads the suite over the runner's cores; coverage's .pth hook measures each worker.
        command = cli_args.Command([sys.executable, "-m", "coverage", "run", "--rcfile", str(coveragerc),
                                    *tests.argv[1:], "-n", "auto"])
        cli_args.run_command(command, cwd=root, env=env, capture=False, check=True)
        # 🧾 Worker stdout never reaches the log, so the evidence tests record JUnit properties and they are printed here.
        for prop in ET.parse(root / junitxml).iter("property"):
            if prop.get("name", "").endswith("_EVIDENCE"):
                print(prop.get("name"), prop.get("value"), flush=True)
        cli_args.run_command(cli_args.Command([sys.executable, "-m", "coverage", "combine", "--rcfile", str(coveragerc)]), cwd=root, env=env, capture=False, check=True)
        cov_json = tmp_dir / "coverage.json"
        cli_args.run_command(cli_args.Command([sys.executable, "-m", "coverage", "json", "--rcfile", str(coveragerc), "-o", str(cov_json)]), cwd=root, env=env, capture=False, check=True)
        report = json.loads(cov_json.read_text(encoding="utf-8"))

        def check(kind: str, executed: int, excluded: int, unexecuted: int, total: int) -> None:
            print(f"{kind} executed={executed} excluded={excluded} unexecuted={unexecuted} total={total}")
            if executed + excluded + unexecuted != total or unexecuted != 0 or excluded != 0:
                raise SystemExit(f"{kind} coverage gap")

        sex = sexc = sun = stot = bex = bexc = bun = btot = 0
        for name, info in report["files"].items():
            if info["summary"]["missing_lines"] or info["summary"].get("missing_branches", 0):
                print(f"{name}: missing lines {info.get('missing_lines', [])}; "
                      f"missing branches {info.get('missing_branches', [])}")
            summary = info["summary"]
            sex += summary["covered_lines"]
            sexc += summary["excluded_lines"]
            sun += summary["missing_lines"]
            stot += summary["num_statements"] + summary["excluded_lines"]
            covered_branches = summary.get("covered_branches", summary["num_branches"] - summary["missing_branches"])
            bex += covered_branches
            bexc += summary.get("excluded_branches", 0)
            bun += summary["missing_branches"]
            btot += summary["num_branches"] + summary.get("excluded_branches", 0)
        if stot == 0 or btot == 0:
            raise SystemExit("coverage evidence is empty")
        check("statements", sex, sexc, sun, stot)
        check("branches", bex, bexc, bun, btot)
    return 0


def cmd_follow_main_check(root: Path, junitxml: Path) -> int:
    """Check candidate bytes once and preserve native JUnit outside the temporary layout."""
    junitxml = (root / junitxml).absolute()
    if os.path.lexists(junitxml):
        raise FileExistsError("candidate JUnit output already exists: " + str(junitxml))
    tracked = cli_args.run_command_bytes(cli_args.Command(["git", "ls-files", "-z"]), cwd=root)
    with tempfile.TemporaryDirectory(prefix="topontology-check.") as tmp:
        parent = Path(tmp)
        candidate = parent / "TopOntoLogy"
        candidate.mkdir()
        # Copy working-tree bytes (including pending vendor updates), not HEAD.
        # Do not copy unrelated local files or symlinks. The providers are tracked copies under vendor/, so the
        # candidate is complete by itself: nothing is fetched or checked out beside it.
        for raw in tracked.stdout.split(b"\0"):
            if not raw:
                continue
            relative = Path(os.fsdecode(raw))
            source = root / relative
            if source.is_symlink() or not source.resolve().is_relative_to(root.resolve()):
                raise ValueError("nonlocal tracked source: " + str(relative))
            target = candidate / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        env = os.environ.copy()
        for key in ("ONTO_ROOT", "TAXONTOY_ROOT", "OTL_ROOT", "PYTHONPATH",
                    "PYTEST_ADDOPTS", "PYTEST_PLUGINS"):
            env.pop(key, None)
        env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
        cli_args.run_command(_native_test_command(candidate, junitxml),
                             cwd=candidate, env=env, capture=False, check=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("inference", help="Verify the stdlib CLI without env vars.")
    sub.add_parser("regenerate", help="Re-run CLI cases and fail when tests/expected outputs drift.")
    sub.add_parser("taxontoy-table", help="Verify the pinned TaxOntOy table classification and unknown-profile rejection.")
    coverage = sub.add_parser("coverage", help="Collect JUnit and branch/statement coverage in one pytest run.")
    coverage.add_argument("--junitxml", required=True, type=Path)
    follow = sub.add_parser("follow-main-check", help="Check the isolated candidate once and write native JUnit.")
    follow.add_argument("--junitxml", required=True, type=Path)
    args = parser.parse_args(argv)
    if args.command == "inference":
        return cmd_inference(ROOT)
    if args.command == "regenerate":
        return cmd_regenerate(ROOT)
    if args.command == "taxontoy-table":
        return cmd_taxontoy_table(ROOT)
    if args.command == "coverage":
        return cmd_coverage(ROOT, args.junitxml)
    if args.command == "follow-main-check":
        return cmd_follow_main_check(ROOT, args.junitxml)
    raise SystemExit(2)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except subprocess.CalledProcessError as error:
        if isinstance(error.stderr, bytes):
            sys.stderr.buffer.write(error.stderr)
        elif error.stderr:
            sys.stderr.write(error.stderr)
        raise SystemExit(error.returncode) from None
