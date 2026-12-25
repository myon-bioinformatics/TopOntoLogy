"""Declarative CI entry points for TopOntoLogy inference, expected-output checks, coverage, and follow-main checks."""

from __future__ import annotations

import argparse, difflib, hashlib, importlib, json, os, re, shutil, subprocess, sys, tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from topolib import load_cli_args

cli_args = load_cli_args()
expected_json = cli_args.load_vendored("topontology_expected_json", ROOT / "scripts/expected_json.py")
GITHUB = "https://github.com/"
OWNER = "myon-bioinformatics"
DEPENDENCIES = ("ONTO", "TaxOntOy", "OnTautoLogy")
# First-parent commits searched, from main's tip. Single-parent commits are not inferred to be releases.
HISTORY = 100
# TaxOntOy #92 is a verified squash-merged public release, also pinned by CI parity.
# Its TOON original is required; older two-parent merges contain only the retired JSON.
REVIEWED_SQUASH_RELEASES = {"TaxOntOy": "bc3f6c1b847c4f5131493c89104220a01dd19d80"}
# One pinned sparse checkout provides checkout_scope_report and its locked gh_identity observer.
NAGOYA_PROVIDER = {
    "commit": "fcb802d2bb90502cfe9b8451315893f478a76822",
    "tree": "9a571e79c0820db7555a401c74010ad4f3fcc038",
    "paths": ("/nagoyaction.py", "/nagoyalib/__init__.py", "/nagoyalib/role_tests.py", "/nagoyalib/parallel.py",
              "/vendor/gh_identity.py"),
}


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
    """Verify sibling checkout inference through the isolated stdlib CLI."""
    clean_env = os.environ.copy()
    for key in ("ONTO_ROOT", "TAXONTOY_ROOT", "OTL_ROOT", "PYTHONPATH"):
        clean_env.pop(key, None)
    res = cli_args.run_command_bytes(cli_args.Command([
        sys.executable, "-S", str(root / "topontology.py"),
        "tests/fixtures/graph.json", "concepts", "--format", "canonical",
    ]), cwd=root, env=clean_env)
    report = json.loads(res.stdout.decode("utf-8"))
    table = (root / "TaxOntOy/otl-relations.toon").read_bytes()
    assert report["provenance"]["classification"]["path"].endswith("TaxOntOy/otl-relations.toon")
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
    """Verify classification using the sibling TaxOntOy table and negative profile rejection."""
    table_path = root / "TaxOntOy/otl-relations.toon"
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
        coveragerc.write_text("[run]\nbranch = true\nsource = topontology,topolib\nomit = */topolib/onto_path.py,*/topolib/relation_mermaid.py\nparallel = true\nrelative_files = true\n", encoding="utf-8")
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


def _git(cwd: Path, *args: str) -> str:
    """Run one checked Git command and return its stripped text output."""
    return cli_args.run_command_bytes(cli_args.Command(("git", *args)), cwd=cwd).stdout.decode("utf-8").strip()


def _fetch(checkout: Path, name: str, commit: str, depth: int, paths: tuple[str, ...] = ()) -> None:
    """Fetch one commit with its shallow, blob-less history; a nonempty paths selects a sparse checkout."""
    checkout.mkdir(parents=True)
    _git(checkout, "init", "-q")
    _git(checkout, "remote", "add", "origin", f"{GITHUB}{OWNER}/{name}")
    if paths:
        _git(checkout, "sparse-checkout", "set", "--no-cone", "--", *paths)
    _git(checkout, "-c", "protocol.version=2", "fetch", "-q", "--no-tags", "--no-recurse-submodules", f"--depth={depth}",
         "--filter=blob:none", "origin", commit)


def _remote_head(name: str) -> str:
    """The full lowercase SHA-1 of a dependency's remote HEAD, through the shared cli_args.ls_remote."""
    tip = cli_args.ls_remote(f"{OWNER}/{name}")
    if tip is None:
        raise ValueError("no unique remote HEAD: " + name)
    if tip == "0" * 40 or re.fullmatch(r"[0-9a-f]{40}", tip) is None:
        raise ValueError("remote HEAD is not a full lowercase SHA-1: " + name)
    return tip


def _first_parent_merge(checkout: Path, name: str, tip: str) -> tuple[str, int]:
    """The newest merge commit on the first-parent history of tip, and how many newer commits were passed over.

    A single-parent tip is never inferred to be a PR release. Only an exact reviewed squash release may qualify.
    """
    rows = [line.split() for line in _git(checkout, "rev-list", "--first-parent", "--parents",
                                          f"--max-count={HISTORY}", tip).splitlines()]
    for skipped, row in enumerate(rows):
        if len(row) > 2 or row[0] == REVIEWED_SQUASH_RELEASES.get(name):
            return row[0], skipped
    raise ValueError(f"no first-parent merge commit within {HISTORY} commits of {name} HEAD {tip}")


def _checkout_identity(checkout: Path, name: str, ghi) -> dict[str, str]:
    identity = ghi.checkout_tree_identity(checkout)
    return {"id": name, **{key: identity[key] for key in ("repository", "commit_sha", "root_tree_sha")}}


def _provider_identity(checkout: Path) -> dict[str, str]:
    """Verify the provider independently before executing its code."""
    name = "NagoyAction"
    return {"id": name, "repository": _git(checkout, "config", "--get", "remote.origin.url").removeprefix(GITHUB),
            "commit_sha": _git(checkout, "rev-parse", "HEAD"), "root_tree_sha": _git(checkout, "rev-parse", "HEAD^{tree}")}


def _declared_identity(checkout: Path, name: str, commit: str) -> dict[str, str]:
    """Declare the selected commit, with the tree read from its raw commit header."""
    header = _git(checkout, "cat-file", "commit", commit).split("\n", 1)[0]
    return {"id": name, "repository": f"{OWNER}/{name}", "commit_sha": commit, "root_tree_sha": header.removeprefix("tree ")}


def _candidate_scope(root: Path, ghi) -> tuple[str, dict[str, str]]:
    """Keep local checks commit-scoped. Actions metadata describes the attempt, never the candidate SHA."""
    scope = "follow-main-check/" + _git(root, "rev-parse", "HEAD")
    if (os.environ.get("GITHUB_ACTIONS") != "true" and "GITHUB_RUN_ID" not in os.environ
            and "GITHUB_RUN_ATTEMPT" not in os.environ):
        return scope, {}
    identity = ghi.actions_environment_identity()
    run, attempt = identity["run_id"], identity["run_attempt"]
    if not run or not attempt:
        raise ValueError("missing or invalid GITHUB_RUN_ID or GITHUB_RUN_ATTEMPT")
    return f"{scope}/run-{run}/attempt-{attempt}", {"run_id": run, "run_attempt": attempt}


def _record_checkout_scope(root: Path, parent: Path) -> dict:
    """Fetch the dependency checkouts beside the candidate and reconcile their actual commit and tree identities.

    Each dependency is pinned to the newest first-parent merge or exact reviewed squash release of its remote HEAD, resolved before the exact
    fetch so a later main move is not mixed in. The pinned NagoyAction provider supplies checkout_scope_report.
    Equality of identities only: not authenticity, worktree cleanliness or native test success.
    Returns the report with, per dependency, the tip and the number of newer commits passed over.
    """
    provider = parent / "providers/NagoyAction"
    _fetch(provider, "NagoyAction", NAGOYA_PROVIDER["commit"], 1, NAGOYA_PROVIDER["paths"])
    _git(provider, "checkout", "-q", "--detach", NAGOYA_PROVIDER["commit"])
    declared = [{"id": "NagoyAction", "repository": f"{OWNER}/NagoyAction",
                 "commit_sha": NAGOYA_PROVIDER["commit"], "root_tree_sha": NAGOYA_PROVIDER["tree"]}]
    observed = [_provider_identity(provider)]
    if observed != declared:
        raise RuntimeError("NagoyAction provider differs from its pin")
    ghi = cli_args.load_vendored("topontology_gh_identity", provider / "vendor/gh_identity.py")
    expected_scope, _ = _candidate_scope(root, ghi)
    selection = []
    for name in DEPENDENCIES:
        tip = _remote_head(name)
        checkout = parent / name
        _fetch(checkout, name, tip, HISTORY + 1)
        merge, skipped = _first_parent_merge(checkout, name, tip)
        _git(checkout, "checkout", "-q", "--detach", merge)
        selection.append({"id": name, "tip": tip, "selected": merge, "skipped_first_parent": skipped})
        declared.append(_declared_identity(checkout, name, merge))
        observed.append(_checkout_identity(checkout, name, ghi))
    sys.path.insert(0, str(provider))
    try:
        report_for = importlib.import_module("nagoyalib.role_tests").checkout_scope_report
    finally:
        sys.path.remove(str(provider))
    observed_scope, attempt = _candidate_scope(root, ghi)
    report = report_for(declared, observed, expected_scope=expected_scope, observed_scope=observed_scope)
    return {"report": report, "selection": selection, **attempt}


def _attach_checkout_scope(junitxml: Path, evidence: dict, *, create: bool) -> None:
    """Add the reconciliation to the candidate's native JUnit as one testcase, so a mismatch is a failure identity.

    The full evidence stays in the testcase's system-out of the preserved raw report. create starts a report when the
    gate stopped the candidate tests; otherwise an existing report is extended and a missing one stays missing.
    """
    report = evidence["report"]
    case = ET.Element("testcase", classname="topontology.follow_main", name="checkout_scope", time="0")
    unmatched = sorted(name for name, verdict in report["verdicts"].items() if verdict is not True)
    if report["gate"] != "passed":
        ET.SubElement(case, "failure", message="checkout scope gate " + report["gate"] + ": " + ", ".join(unmatched))
    ET.SubElement(case, "system-out").text = json.dumps(evidence, sort_keys=True, separators=(",", ":"))
    if os.path.lexists(junitxml):
        tree = ET.parse(junitxml)
    elif create:
        suite = ET.Element("testsuites", name="topontology follow-main")
        ET.SubElement(suite, "testsuite", name="checkout scope", tests="0", failures="0", errors="0", skipped="0")
        tree = ET.ElementTree(suite)
    else:
        return
    suite = tree.getroot().find("testsuite")
    if tree.getroot().tag != "testsuites" or suite is None:
        raise ValueError("unexpected candidate JUnit structure")
    suite.append(case)
    for key, counted in (("tests", True), ("failures", report["gate"] != "passed")):
        suite.set(key, str(int(suite.get(key, "0")) + counted))
    tree.write(junitxml, encoding="utf-8", xml_declaration=True)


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
        # Do not copy unrelated local files, symlinks or actual sibling checkouts.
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
        evidence = _record_checkout_scope(root, parent)
        print("checkout-scope " + json.dumps(evidence, sort_keys=True, separators=(",", ":")), flush=True)
        if evidence["report"]["gate"] != "passed":
            _attach_checkout_scope(junitxml, evidence, create=True)
            raise SystemExit("candidate checkout scope " + evidence["report"]["gate"])
        env = os.environ.copy()
        for key in ("ONTO_ROOT", "TAXONTOY_ROOT", "OTL_ROOT", "PYTHONPATH",
                    "PYTEST_ADDOPTS", "PYTEST_PLUGINS"):
            env.pop(key, None)
        env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
        try:
            cli_args.run_command(_native_test_command(candidate, junitxml),
                                 cwd=candidate, env=env, capture=False, check=True)
        finally:  # Failed candidate tests keep their native report, with the reconciliation beside them.
            _attach_checkout_scope(junitxml, evidence, create=False)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("inference", help="Verify sibling checkout inference without env vars.")
    sub.add_parser("regenerate", help="Re-run CLI cases and fail when tests/expected outputs drift.")
    sub.add_parser("taxontoy-table", help="Verify TaxOntOy table classification and unknown-profile rejection.")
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
