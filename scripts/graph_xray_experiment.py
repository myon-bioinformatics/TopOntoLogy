"""Compare graph X-rays with ONTO reachability; run explicitly for measurements.

No new runtime dependencies. The default corpus uses simple unweighted graphs,
fixed sources, and reachability changes (not arbitrary edge mutations) as truth.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import statistics
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from topolib import load_cli_args
from topolib.graph_xray import (ReachabilityCache, detect_graph_shadows, exact_snapshot,
                                graph_class, graph_xray_wave, pair_changes)


@dataclass(frozen=True)
class Case:
    name: str
    reference: tuple[tuple[str, str], ...]
    observed: tuple[tuple[str, str], ...]
    sources: tuple[str, ...] = ("S",)
    directed: bool = True
    damping: float = 0.85


def chain(length):
    nodes = ["S", *(f"n{i}" for i in range(1, length + 1))]
    return tuple(zip(nodes, nodes[1:]))


def cases():
    short, long, beyond, faint = map(chain, (3, 8, 66, 6))
    redundant = (("S", "A"), ("A", "B"), ("A", "C"),
                 ("S", "B"), ("S", "C"))
    gain = (("S", "A"), ("S", "C"), ("S", "D"), ("X", "B"))
    wide = tuple(("S", f"w{i}") for i in range(128))
    cycle = (("S", "A"), ("A", "B"), ("B", "A"))
    return (
        Case("identical", short, short),
        Case("short_cut", short, short[:1]),
        Case("depth_7_cut", long, long[:6]),
        Case("delayed_route", (*long, ("S", "n8")), long),
        Case("depth_65_cut", beyond, beyond[:64]),
        Case("rounded_away", faint, faint[:-1], damping=0.01),
        Case("redundant_routes", redundant, redundant[:3]),
        Case("gain_only", gain, (*gain, ("S", "B"))),
        Case("source_swap", (("S", "A"), ("U", "B")),
             (("S", "B"), ("U", "A")), ("S", "U")),
        Case("unreachable_edit", (("S", "A"), ("X", "Y")),
             (("S", "A"), ("X", "Z"))),
        Case("cycle_edit", cycle, (*cycle[:2], ("B", "S"))),
        Case("directed_reverse", (("S", "A"),), (("A", "S"),)),
        Case("undirected_reverse", (("S", "A"),), (("A", "S"),), directed=False),
        Case("wide_cut", wide, wide[:-1]),
        Case("empty_edges", (), ()),
    )


def wave_snapshot(edges, case, steps):
    return graph_xray_wave(edges, case.sources, steps=steps, damping=case.damping,
                           directed=case.directed)


def source_support(edges, case, steps):
    # Separate sources so their reachability changes cannot cancel. The existing
    # nine-decimal node_energy representation can round real arrivals to zero.
    support = {}
    for source in case.sources:
        energy = graph_xray_wave(edges, (source,), steps=steps, damping=case.damping,
                                 directed=case.directed)["node_energy"]
        support[source] = sorted(n for n, value in energy.items()
                                 if n != source and value > 0.0)
    return support


def total_changed(before, after):
    # A one-unit last-digit rounding error is not structural evidence.
    return any(not math.isclose(a, b, rel_tol=0.0, abs_tol=1e-8)
               for source in before for a, b in zip(before[source], after[source], strict=True))


def confusion(expected, predicted, universe_size):
    return {"tp": len(expected & predicted), "fp": len(predicted - expected),
            "fn": len(expected - predicted),
            "tn": universe_size - len(expected | predicted)}


def timed(call, repeats, *, prepare=None):
    samples = []
    for _ in range(repeats):
        if prepare is not None:
            prepare()
        start = perf_counter_ns()
        result = call()
        samples.append(perf_counter_ns() - start)
    return result, {"median_ns": statistics.median(samples),
                    "min_ns": min(samples), "max_ns": max(samples),
                    "samples_ns": samples}


def pair_run(snapshot, compare, case, repeats):
    def cold():
        ref, obs = snapshot(case.reference), snapshot(case.observed)
        return (ref, obs), compare(ref, obs)
    (snapshots, prediction), timing = timed(cold, repeats)
    # In-memory comparison excludes all preprocessing, decoding and cache I/O.
    _, cached = timed(lambda: compare(*snapshots), repeats)
    return snapshots, prediction, timing, cached


def cache_measure(payload):
    cccc = load_cli_args().load_vendored("topontology_cacherecycle",
                                         ROOT / "vendor/cacherecycle.py")
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                     ensure_ascii=False, allow_nan=False).encode("utf-8")
    digest = hashlib.sha256(raw).hexdigest()
    with tempfile.TemporaryDirectory() as directory:
        cache = cccc.BinaryCache(directory)
        start = perf_counter_ns()
        cache[digest] = raw
        write_ns = perf_counter_ns() - start
        size = (Path(directory) / (digest + ".ccz")).stat().st_size
        start = perf_counter_ns()
        restored = cache.restore_verified(digest, sha256=digest, size=len(raw))
        restore_ns = perf_counter_ns() - start
        if restored != raw:
            raise AssertionError("CCCC round-trip changed payload")
    return {"raw_bytes": len(raw), "ccz_bytes": size, "sha256": digest,
            "cache_write_ns": write_ns, "cache_restore_ns": restore_ns}


def evaluate(case, steps, graph_type, *, repeats=1, cache=False, waveform_compare=None):
    if type(repeats) is not int or repeats < 1:
        raise ValueError("repeats must be a positive integer")
    # The two providers differ in duplicate-edge semantics. Keep the benchmark
    # on simple directed edge pairs, rather than silently comparing multigraphs.
    if any(len(set(edges)) != len(edges) for edges in (case.reference, case.observed)):
        raise ValueError("duplicate edge pairs are outside this experiment")
    if not case.sources or len(set(case.sources)) != len(case.sources):
        raise ValueError("sources must be nonempty and unique")
    nodes = sorted(set(case.sources) | {n for edges in (case.reference, case.observed)
                                       for edge in edges for n in edge})
    universe = len(case.sources) * (len(nodes) - 1)
    exact = lambda edges: exact_snapshot(edges, case.sources, case.directed, graph_type)
    bounded = lambda edges: exact_snapshot(edges, case.sources, case.directed, graph_type,
                                          max_depth=steps)
    totals = lambda edges: wave_snapshot(edges, case, steps)["step_waves"]
    support = lambda edges: source_support(edges, case, steps)
    metadata = {"sources": case.sources, "directed": case.directed,
                "damping": case.damping, "steps": steps, "predicate": "edge"}
    row = {"kind": "case", "case": case.name, **metadata,
           "nodes": len(nodes), "reference_edges": len(case.reference),
           "observed_edges": len(case.observed), "methods": {}}

    snapshots, truth, cold, warm = pair_run(exact, pair_changes, case, repeats)
    positive = any(truth.values())
    row["truth"] = {kind: sorted(pairs) for kind, pairs in truth.items()}

    def record(name, snapshots, prediction, cold, warm):
        pairs = prediction if isinstance(prediction, dict) else None
        flagged = any(pairs.values()) if pairs is not None else prediction
        result = {"flagged": flagged, "cold": cold, "cached_compare": warm,
                  "graph_confusion": confusion({0} if positive else set(),
                                               {0} if flagged else set(), 1),
                  "pair_confusion": None if pairs is None else {
                      kind: confusion(truth[kind], pairs[kind], universe)
                      for kind in truth},
                  "predicted_pairs": None if pairs is None else {
                      kind: sorted(values) for kind, values in pairs.items()}}
        if cache:
            result["storage"] = cache_measure(
                {**metadata, "representation": name,
                 "reference": snapshots[0], "observed": snapshots[1]})
        row["methods"][name] = result

    record("exact", snapshots, truth, cold, warm)
    for name, snapshot, compare in (
        ("bounded_exact", bounded, pair_changes),
        ("total_wave", totals, total_changed),
        ("source_wave_support", support, pair_changes),
    ):
        record(name, *pair_run(snapshot, compare, case, repeats))

    # Evaluate the production threshold detector unchanged. Its aggregate
    # node_energy is measured for storage; there is no public cached ratio
    # comparator, so do not invent one or claim a warm comparison time.
    detector, cold = timed(lambda: detect_graph_shadows(
        case.reference, case.observed, case.sources, steps=steps,
        damping=case.damping, directed=case.directed), repeats)
    ref_wave, obs_wave = (wave_snapshot(edges, case, steps)
                          for edges in (case.reference, case.observed))
    record("aggregate_detector", (ref_wave["node_energy"], obs_wave["node_energy"]),
           detector["anomaly_detected"], cold, None)
    row["aggregate_findings"] = {"shadow_nodes": detector["shadow_nodes"],
                                 "hotspot_nodes": detector["hotspot_nodes"]}
    if cache:
        row["input_storage"] = cache_measure(
            {**metadata, "representation": "edge_pairs",
             "reference": case.reference, "observed": case.observed})
    if waveform_compare is not None:
        row["ssis"] = {
            "step_totals": {source: waveform_compare(ref_wave["step_waves"][source],
                                                     obs_wave["step_waves"][source])
                            for source in case.sources},
            # Fixed node alignment is essential: absent nodes contribute zero.
            "aligned_node_energy": waveform_compare(
                [ref_wave["node_energy"].get(n, 0.0) for n in nodes],
                [obs_wave["node_energy"].get(n, 0.0) for n in nodes]),
        }
    return row


def cache_scale_cases():
    """Deterministic larger chains; cut once, vary source count independently."""
    for length in (128, 1024, 4096):
        edges = chain(length)
        cut = length // 2
        observed = (*edges[:cut], *edges[cut + 1:])
        for count in (1, 16):
            sources = ("S", *(f"n{i}" for i in range(1, count)))
            yield Case(f"chain_{length}_sources_{count}", edges, observed, sources)


def incremental_cases():
    """Vary graph size and the fraction of sources touched by a local edit."""
    for length in (8, 64, 256):
        components = [tuple((f"{group}:{n}", f"{group}:{n + 1}") for n in range(length))
                      for group in range(16)]
        sources = tuple(f"{group}:0" for group in range(16))
        reference = tuple(edge for component in components for edge in component)
        for cuts in (1, 16):
            observed = tuple(edge for group, component in enumerate(components)
                             for i, edge in enumerate(component)
                             if group >= cuts or i != length // 2)
            yield Case(f"partitioned_{len(reference)}_cut_{cuts}", reference, observed, sources)


def measure_incremental(case, graph_type, repeats=3):
    """One new observed graph, with an identical warm reference in each trial.

    The reference is prepared outside the timed interval for both modes.
    Ordinary comparison inserts the new observed snapshot into LRU;
    incremental comparison skips that insertion by contract.
    """
    truth = pair_changes(*(exact_snapshot(edges, case.sources, case.directed, graph_type)
                           for edges in (case.reference, case.observed)))
    methods = {}
    report = None
    for incremental in (False, True):
        cache = None
        def prepare():
            nonlocal cache
            cache = ReachabilityCache(memory_entries=2)
            cache.snapshot(case.reference, case.sources, directed=case.directed)
        def query():
            return cache.compare(case.reference, case.observed, case.sources,
                                 directed=case.directed, include_snapshots=False,
                                 incremental=incremental)
        result, timing = timed(query, repeats, prepare=prepare)
        if any(set(result[k]) != truth[k] for k in truth):
            raise AssertionError("incremental comparison changed exact reachability")
        if not result["reference"]["cache_hit"]:
            raise AssertionError("benchmark reference must be warm")
        methods["incremental" if incremental else "full"] = timing
        if incremental:
            report = result["incremental"]
    return {"case": case.name, "reference_edges": len(case.reference),
            "sources": len(case.sources), "changed_edges": report["changed_edges"],
            "recomputed_sources": len(report["recomputed_sources"]),
            "reused_sources": len(report["reused_sources"]), "methods": methods}


def measure_reachability_cache(case, graph_type, repeats=3):
    """Same input and exact diff for bare traversal and all three API modes."""
    def cold():
        return pair_changes(*(exact_snapshot(edges, case.sources, case.directed, graph_type)
                              for edges in (case.reference, case.observed)))
    truth, baseline = timed(cold, repeats)
    with tempfile.TemporaryDirectory() as directory:
        methods = {}
        for name, cache in (
            ("direct", ReachabilityCache()),
            ("memory", ReachabilityCache(memory_entries=2)),
            ("persistent", ReachabilityCache(directory)),
        ):
            def query():
                return cache.compare(case.reference, case.observed, case.sources,
                                     directed=case.directed)
            start = perf_counter_ns()
            first = query()
            first_ns = perf_counter_ns() - start
            warm, timing = timed(query, repeats)
            for result in (first, warm):
                if any(set(result[k]) != truth[k] for k in truth):
                    raise AssertionError("cache changed exact reachability")
            if any(warm[k]["cache_hit"] != (name != "direct")
                   for k in ("reference", "observed")):
                raise AssertionError("unexpected cache lookup status")
            def compact():
                return cache.compare(case.reference, case.observed, case.sources,
                                     directed=case.directed, include_snapshots=False)
            reduced, compact_timing = timed(compact, repeats)
            expected = {**warm, "reference": dict(warm["reference"]),
                        "observed": dict(warm["observed"])}
            for side in ("reference", "observed"):
                del expected[side]["reached"]
            if reduced != expected:
                raise AssertionError("compact comparison changed evidence")
            methods[name] = {"first_ns": first_ns, "repeat": timing,
                             "compact_repeat": compact_timing,
                             "full_bytes": len(json.dumps(warm, separators=(",", ":")).encode()),
                             "compact_bytes": len(json.dumps(reduced, separators=(",", ":")).encode())}
        paths = list(Path(directory).glob("*.ccz"))
        return {"case": case.name, "reference_edges": len(case.reference),
                "sources": len(case.sources), "uncached": baseline, "methods": methods,
                "ccz_files": len(paths), "ccz_bytes": sum(p.stat().st_size for p in paths)}


def summarize(rows, observed_proportion=None, paired_sample_summary=None):
    result = {}
    for name in rows[0]["methods"]:
        counts = {key: sum(row["methods"][name]["graph_confusion"][key] for row in rows)
                  for key in ("tp", "fp", "fn", "tn")}
        pairs = None
        if rows[0]["methods"][name]["pair_confusion"] is not None:
            pairs = {kind: {key: sum(row["methods"][name]["pair_confusion"][kind][key]
                                    for row in rows) for key in counts}
                     for kind in ("lost", "gained")}
        result[name] = {"graph_confusion": counts, "pair_confusion": pairs}
        if observed_proportion is not None:
            def rates(c):
                return {"precision": observed_proportion(c["tp"], c["tp"] + c["fp"],
                                                         sum(c.values())),
                        "recall": observed_proportion(c["tp"], c["tp"] + c["fn"],
                                                      sum(c.values()))}
            result[name]["graph_rates"] = rates(counts)
            if pairs is not None:
                result[name]["pair_rates"] = {kind: rates(c) for kind, c in pairs.items()}
        if paired_sample_summary is not None:
            result[name]["cold_ns_vs_exact"] = paired_sample_summary([
                (row["case"], row["methods"]["exact"]["cold"]["median_ns"],
                 row["methods"][name]["cold"]["median_ns"]) for row in rows])
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--steps", type=int, nargs="+", default=[6, 12, 64],
                        help="wave step counts, each 1..64 (default: 6 12 64)")
    parser.add_argument("--repeats", type=int, default=7,
                        help="timing repeats, at least 1 (default: %(default)s)")
    parser.add_argument("--reachability-cache", action="store_true",
                        help="also compare direct, bounded memory LRU and persistent CCZ, including larger chains")
    parser.add_argument("--sibling-metrics", action="store_true",
                        help="require SSIS and SakAnalytics checkouts on PYTHONPATH")
    args = parser.parse_args(argv)
    if args.repeats < 1 or any(not 1 <= step <= 64 for step in args.steps):
        parser.error("require repeats >= 1 and steps in 1..64")
    waveform_compare = observed_proportion = paired_sample_summary = None
    if args.sibling_metrics:
        from ssislib.waveform_compare import compare_waveforms as waveform_compare
        from sakalib.metrics import observed_proportion, paired_sample_summary
    graph_type = graph_class()
    providers = [sys.modules[graph_type.__module__], sys.modules[graph_xray_wave.__module__]]
    if args.sibling_metrics:
        providers.extend((sys.modules[waveform_compare.__module__],
                          sys.modules[observed_proportion.__module__]))
    hashes = {module.__name__: hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest()
              for module in providers}
    hashes["cccc_vendor"] = hashlib.sha256((ROOT / "vendor/cacherecycle.py").read_bytes()).hexdigest()
    print(json.dumps({"kind": "environment", "python": sys.version,
                      "platform": platform.platform(), "source_sha256": hashes,
                      "repeats": args.repeats, "scope": "synthetic simple graphs",
                      "cache_measurement": "single fresh CCZ write and verified read per representation",
                      "memory": "not measured", "sibling_metrics": args.sibling_metrics}))
    if args.reachability_cache:
        for case in (*cases(), *cache_scale_cases()):
            print(json.dumps({"kind": "reachability_cache",
                              **measure_reachability_cache(case, graph_type, args.repeats)},
                             sort_keys=True, allow_nan=False))
        for case in incremental_cases():
            print(json.dumps({"kind": "incremental_reachability",
                              **measure_incremental(case, graph_type, args.repeats)},
                             sort_keys=True, allow_nan=False))
    for steps in args.steps:
        rows = [evaluate(case, steps, graph_type, repeats=args.repeats, cache=True,
                         waveform_compare=waveform_compare) for case in cases()]
        for row in rows:
            print(json.dumps(row, sort_keys=True, allow_nan=False))
        print(json.dumps({"kind": "summary", "steps": steps, "cases": len(rows),
                          "methods": summarize(rows, observed_proportion, paired_sample_summary)},
                         sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
