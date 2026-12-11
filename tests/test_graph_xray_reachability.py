"""Reachability-oracle regression for the existing graph X-ray detector."""
from __future__ import annotations

import json
import random
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.graph_xray_experiment import (cache_scale_cases, cases, evaluate,
                                          incremental_cases, measure_incremental,
                                          measure_reachability_cache, summarize)
from topolib.graph_xray import (ReachabilityCache, exact_snapshot, graph_class,
                               graph_xray_wave, pair_changes)


class GraphXrayReachabilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph_type = graph_class()
        cls.cases = {case.name: case for case in cases()}

    def row(self, name, steps=6, **kwargs):
        return evaluate(self.cases[name], steps, self.graph_type, **kwargs)

    def test_total_wave_is_structure_independent(self):
        for case in self.cases.values():
            for steps in (6, 12, 64):
                with self.subTest(case=case.name, steps=steps):
                    waves = [graph_xray_wave(edges, case.sources, steps=steps,
                                             damping=case.damping, directed=case.directed)
                             for edges in (case.reference, case.observed)]
                    for wave in waves:
                        for series in wave["step_waves"].values():
                            for t, value in enumerate(series, 1):
                                self.assertAlmostEqual(value, case.damping ** t, places=8)
                    self.assertFalse(self.row(case.name, steps)["methods"]["total_wave"]["flagged"])

    def test_depth_limit_and_rounding_are_distinct(self):
        row = self.row("depth_7_cut")
        self.assertEqual(row["truth"]["lost"], [("S", "n7"), ("S", "n8")])
        self.assertEqual(row["methods"]["source_wave_support"]["pair_confusion"]["lost"]["fn"], 2)
        self.assertFalse(row["methods"]["bounded_exact"]["flagged"])
        self.assertTrue(self.row("depth_7_cut", 12)["methods"]["source_wave_support"]["flagged"])
        self.assertFalse(self.row("depth_65_cut", 64)["methods"]["source_wave_support"]["flagged"])
        faint = self.row("rounded_away")
        self.assertTrue(faint["methods"]["bounded_exact"]["flagged"])
        self.assertFalse(faint["methods"]["source_wave_support"]["flagged"])

    def test_late_arrival_is_not_lost_reachability(self):
        row = self.row("delayed_route")
        self.assertEqual(row["truth"], {"lost": [], "gained": []})
        self.assertEqual(row["methods"]["source_wave_support"]["pair_confusion"]["lost"]["fp"], 1)
        self.assertFalse(self.row("delayed_route", 12)["methods"]["source_wave_support"]["flagged"])

    def test_false_positive_from_redundant_routes(self):
        row = self.row("redundant_routes")
        self.assertEqual(row["truth"], {"lost": [], "gained": []})
        self.assertEqual(row["methods"]["aggregate_detector"]["graph_confusion"]["fp"], 1)
        self.assertFalse(row["methods"]["source_wave_support"]["flagged"])

    def test_gains_and_source_identity(self):
        row = self.row("gain_only")
        self.assertEqual(row["truth"]["gained"], [("S", "B")])
        self.assertFalse(row["methods"]["aggregate_detector"]["flagged"])
        self.assertEqual(row["methods"]["source_wave_support"]["pair_confusion"]["gained"]["tp"], 1)
        swap = self.row("source_swap")
        self.assertFalse(swap["methods"]["aggregate_detector"]["flagged"])
        self.assertEqual(swap["methods"]["source_wave_support"]["pair_confusion"]["lost"]["tp"], 2)
        self.assertEqual(swap["methods"]["source_wave_support"]["pair_confusion"]["gained"]["tp"], 2)

    def test_identical_disconnected_and_direction(self):
        for name in ("identical", "empty_edges", "unreachable_edit", "undirected_reverse"):
            row = self.row(name)
            self.assertEqual(row["truth"], {"lost": [], "gained": []})
            self.assertFalse(row["methods"]["source_wave_support"]["flagged"])
        self.assertEqual(self.row("directed_reverse")["truth"]["lost"], [("S", "A")])
        self.assertEqual(self.row("short_cut")["truth"]["lost"], [("S", "n2"), ("S", "n3")])

    def test_cccc_storage_and_counts(self):
        rows = [self.row(name, cache=True) for name in ("short_cut", "identical", "depth_7_cut")]
        for row in rows:
            self.assertGreater(row["input_storage"]["raw_bytes"], 0)
            for method in row["methods"].values():
                self.assertGreater(method["storage"]["ccz_bytes"], 0)
                self.assertEqual(len(method["storage"]["sha256"]), 64)
                self.assertEqual(sum(method["graph_confusion"].values()), 1)
                self.assertGreaterEqual(method["cold"]["median_ns"], 0)
        counts = summarize(rows)
        self.assertEqual(counts["exact"]["graph_confusion"], {"tp": 2, "fp": 0, "fn": 0, "tn": 1})
        self.assertEqual(counts["total_wave"]["graph_confusion"], {"tp": 0, "fp": 0, "fn": 2, "tn": 1})
        self.assertEqual(counts["source_wave_support"]["graph_confusion"], {"tp": 1, "fp": 0, "fn": 1, "tn": 1})


class ExactReachabilityCacheTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.cache = ReachabilityCache(self.directory)
        self.edges = [("S", "A"), ("A", "B"), ("B", "S"), ("U", "B")]
        self.sources = ["S", "U"]

    def test_cold_and_cross_instance_hit_without_traversal(self):
        first = self.cache.snapshot(self.edges, self.sources)
        self.assertFalse(first["cache_hit"])
        self.assertEqual(first["reached"], {"S": ["A", "B"], "U": ["A", "B", "S"]})
        other = ReachabilityCache(self.directory)
        with patch.object(graph_class(), "traverse", side_effect=AssertionError("unexpected traversal")):
            hit = other.snapshot(iter(reversed(self.edges + self.edges[:1])), iter(reversed(self.sources)))
        self.assertTrue(hit["cache_hit"])
        self.assertEqual(first["key"], hit["key"])
        self.assertEqual(first["reached"], hit["reached"])
        hit["reached"]["S"].clear()
        self.assertEqual(other.snapshot(self.edges, self.sources)["reached"], first["reached"])
        self.assertEqual(len(list(self.directory.glob("*.ccz"))), 1)

    def test_invalidation(self):
        baseline = self.cache.snapshot(self.edges, self.sources)
        for edges, sources, options in (
            (self.edges[:-1], self.sources, {}),
            (self.edges, ["S"], {}),
            (self.edges, self.sources, {"directed": False}),
            (self.edges, self.sources, {"max_depth": 0}),
            (self.edges, self.sources, {"max_depth": 1}),
        ):
            result = self.cache.snapshot(edges, sources, **options)
            self.assertFalse(result["cache_hit"])
            self.assertNotEqual(baseline["key"], result["key"])
        self.assertEqual(self.cache.snapshot(self.edges, self.sources, max_depth=0)["reached"],
                         {"S": [], "U": []})
        self.assertEqual(self.cache.snapshot(self.edges, self.sources, max_depth=1)["reached"],
                         {"S": ["A"], "U": ["B"]})
        with patch.object(self.cache, "_provider_sha", "0" * 64):
            result = self.cache.snapshot(self.edges, self.sources)
        self.assertFalse(result["cache_hit"])
        self.assertNotEqual(result["key"], baseline["key"])

    def test_comparison_matches_oracle_for_every_case(self):
        for case in cases():
            with self.subTest(case=case.name):
                before = self.cache.compare(case.reference, case.observed, iter(case.sources),
                                            directed=case.directed)
                expected = evaluate(case, 6, graph_class())["truth"]
                self.assertEqual({k: before[k] for k in expected}, expected)
                with patch.object(graph_class(), "traverse", side_effect=AssertionError("unexpected traversal")):
                    after = self.cache.compare(case.reference, case.observed, case.sources,
                                               directed=case.directed)
                self.assertEqual({k: after[k] for k in expected}, expected)
                self.assertEqual(after["anomaly_detected"], bool(expected["lost"] or expected["gained"]))
                self.assertTrue(after["reference"]["cache_hit"])
                self.assertTrue(after["observed"]["cache_hit"])

    def test_corruption_is_not_a_miss(self):
        first = self.cache.snapshot(self.edges, self.sources)
        path = self.directory / (first["key"] + ".ccz")
        path.write_bytes(b"truncated")
        with patch.object(graph_class(), "traverse", side_effect=AssertionError("unexpected traversal")):
            with self.assertRaisesRegex(self.cache._cccc.IntegrityError, "truncated"):
                self.cache.snapshot(self.edges, self.sources)

    def test_logical_payload_validation(self):
        first = self.cache.snapshot(self.edges, self.sources)
        key = first["key"]
        for payload, message in (
            ([], "request mismatch"), ({}, "request mismatch"),
            ({"key": "wrong", "reached": {}}, "request mismatch"),
            ({"key": key, "reached": []}, "source mismatch"),
            ({"key": key, "reached": {"S": []}}, "source mismatch"),
            *[({"key": key, "reached": {"S": values, "U": []}}, "invalid reachability")
              for values in (None, [7], ["unknown"], ["S"], ["B", "A"], ["A", "A"])],
        ):
            with self.subTest(payload=payload):
                self.cache._cache[key] = json.dumps(payload).encode()
                with self.assertRaisesRegex(self.cache._cccc.IntegrityError, message):
                    self.cache.snapshot(self.edges, self.sources)

    def test_invalid_queries_and_bounded_storage(self):
        for sources in ("S", b"S", [], [""], [1]):
            with self.assertRaises(ValueError):
                self.cache.snapshot(self.edges, sources)
        for depth in (-1, True, 1.5):
            with self.assertRaises(ValueError):
                self.cache.snapshot(self.edges, self.sources, max_depth=depth)
        with self.assertRaises(ValueError):
            self.cache.snapshot(self.edges, self.sources, directed=1)
        with self.assertRaises(ValueError):
            self.cache.snapshot([("S",)], self.sources)
        with self.assertRaises(ValueError):
            self.cache.compare(self.edges, self.edges, "S")
        with self.assertRaises(ValueError):
            pair_changes({"S": []}, {"U": []})
        tiny = ReachabilityCache(self.directory, max_bytes=1)
        with self.assertRaises(ValueError):
            tiny.snapshot([], ["other"])


class ReachabilityModesTests(unittest.TestCase):
    def test_all_modes_same_identity_and_exact_results(self):
        direct = ReachabilityCache()
        memory = ReachabilityCache(memory_entries=2)
        with tempfile.TemporaryDirectory() as directory:
            disk = ReachabilityCache(directory)
            for case in cases():
                expected = direct.compare(case.reference, case.observed, case.sources,
                                          directed=case.directed)
                for cache in (memory, disk):
                    actual = cache.compare(case.reference, case.observed, case.sources,
                                           directed=case.directed)
                    for key in ("lost", "gained", "anomaly_detected"):
                        self.assertEqual(actual[key], expected[key])
                    for side in ("reference", "observed"):
                        for key in ("key", "graph_sha256", "onto_sha256", "reached"):
                            self.assertEqual(actual[side][key], expected[side][key])
                self.assertFalse(expected["reference"]["cache_hit"])
                self.assertFalse(expected["observed"]["cache_hit"])
                self.assertEqual(expected["reference"]["cache_mode"], "direct")
                self.assertEqual(memory.snapshot(case.reference, case.sources,
                                                 directed=case.directed)["cache_mode"], "memory")
                self.assertEqual(disk.snapshot(case.reference, case.sources,
                                               directed=case.directed)["cache_mode"], "persistent")

    def test_memory_hit_mutation_eviction_and_isolation(self):
        memory = ReachabilityCache(memory_entries=2)
        edges = [("S", "A"), ("A", "B")]
        first = memory.snapshot(edges, ["S"])
        self.assertFalse(first["cache_hit"])
        first["reached"]["S"].clear()
        with patch.object(graph_class(), "traverse", side_effect=AssertionError("unexpected traversal")):
            hit = memory.snapshot(reversed(edges + edges[:1]), ["S", "S"])
        self.assertTrue(hit["cache_hit"])
        self.assertEqual(hit["reached"], {"S": ["A", "B"]})
        self.assertFalse(ReachabilityCache(memory_entries=2).snapshot(edges, ["S"])["cache_hit"])
        memory.snapshot(edges, ["A"])
        memory.snapshot(edges, ["S"])  # make S the most recent entry
        memory.snapshot(edges, ["B"])  # evict A, not S
        self.assertTrue(memory.snapshot(edges, ["S"])["cache_hit"])
        self.assertFalse(memory.snapshot(edges, ["A"])["cache_hit"])
        self.assertLessEqual(memory._memory.cache_info().currsize, 2)
        edges.pop()
        changed = memory.snapshot(edges, ["S"])
        self.assertFalse(changed["cache_hit"])
        self.assertEqual(changed["reached"], {"S": ["A"]})

    def test_memory_conditions_and_direct_no_cache(self):
        memory = ReachabilityCache(memory_entries=8)
        edges = [("S", "A"), ("A", "B")]
        baseline = memory.snapshot(edges, ["S"])
        for options in ({"max_depth": 0}, {"max_depth": 1}, {"directed": False}):
            changed = memory.snapshot(edges, ["S"], **options)
            self.assertFalse(changed["cache_hit"])
            self.assertNotEqual(changed["key"], baseline["key"])
        with patch.object(memory, "_provider_sha", "0" * 64):
            self.assertFalse(memory.snapshot(edges, ["S"])["cache_hit"])
        direct = ReachabilityCache()
        direct.snapshot(edges, ["S"])
        with patch.object(graph_class(), "traverse", side_effect=RuntimeError("traverse called")):
            with self.assertRaisesRegex(RuntimeError, "traverse called"):
                direct.snapshot(edges, ["S"])

    def test_compact_comparison_reuses_exact_sets(self):
        with tempfile.TemporaryDirectory() as directory:
            for cache in (ReachabilityCache(), ReachabilityCache(memory_entries=2),
                          ReachabilityCache(directory)):
                for case in cases():
                    full = cache.compare(case.reference, case.observed, case.sources,
                                         directed=case.directed)
                    compact = cache.compare(case.reference, case.observed, iter(case.sources),
                                            directed=case.directed, include_snapshots=False)
                    for side in ("reference", "observed"):
                        full[side].pop("reached")
                        full[side]["cache_hit"] = compact[side]["cache_hit"]
                    self.assertEqual(compact, full)
        cache = ReachabilityCache(memory_entries=2)
        ref = [("S", "A"), ("A", "B")]
        obs = [("S", "A"), ("A", "C")]
        cache.compare(ref, obs, ["S"])
        with patch.object(graph_class(), "traverse", side_effect=AssertionError("unexpected traversal")):
            result = cache.compare(ref, obs, ["S"], include_snapshots=False)
        self.assertEqual(result["lost"], [("S", "B")])
        self.assertEqual(result["gained"], [("S", "C")])
        self.assertTrue(result["reference"]["cache_hit"])
        self.assertTrue(result["observed"]["cache_hit"])
        self.assertNotIn("reached", result["reference"])
        self.assertNotIn("reached", result["observed"])
        with self.assertRaisesRegex(ValueError, "include_snapshots"):
            cache.compare(ref, obs, ["S"], include_snapshots=1)

    def test_compact_persistent_corruption_is_not_a_miss(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = ReachabilityCache(directory)
            edges = [("S", "A")]
            report = cache.compare(edges, edges, ["S"], include_snapshots=False)
            (Path(directory) / (report["reference"]["key"] + ".ccz")).write_bytes(b"bad")
            with self.assertRaises(cache._cccc.IntegrityError):
                cache.compare(edges, edges, ["S"], include_snapshots=False)

    def test_mode_options(self):
        for count in (-1, True, 1.5):
            with self.assertRaises(ValueError):
                ReachabilityCache(memory_entries=count)
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "either"):
                ReachabilityCache(directory, memory_entries=1)


class IncrementalReachabilityTests(unittest.TestCase):
    def assert_exact(self, cache, ref, obs, sources, directed=True, max_depth=None,
                     include_snapshots=True):
        expected = [exact_snapshot(edges, sources, directed, graph_class(), max_depth=max_depth)
                    for edges in (ref, obs)]
        changes = pair_changes(*expected)
        report = cache.compare(ref, obs, sources, directed=directed, max_depth=max_depth,
                               include_snapshots=include_snapshots, incremental=True)
        self.assertEqual(report["lost"], sorted(changes["lost"]))
        self.assertEqual(report["gained"], sorted(changes["gained"]))
        self.assertEqual(report["anomaly_detected"], any(changes.values()))
        audit = report["incremental"]
        recomputed = set(audit["recomputed_sources"])
        reused = set(audit["reused_sources"])
        self.assertEqual(recomputed | reused, set(sources))
        self.assertFalse(recomputed & reused)
        self.assertTrue(all(expected[0][source] == expected[1][source] for source in reused))
        if include_snapshots:
            self.assertEqual(report["reference"]["reached"], expected[0])
            self.assertEqual(report["observed"]["reached"], expected[1])
        else:
            self.assertNotIn("reached", report["reference"])
            self.assertNotIn("reached", report["observed"])
        return report

    def test_reference_cache_modes_and_exact_observed_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            for cache in (ReachabilityCache(), ReachabilityCache(memory_entries=2),
                          ReachabilityCache(directory)):
                for case in cases():
                    report = self.assert_exact(cache, case.reference, case.observed,
                                               case.sources, case.directed)
                    full = cache.compare(case.reference, case.observed, case.sources,
                                         directed=case.directed)
                    for key in ("key", "graph_sha256", "onto_sha256", "reached"):
                        self.assertEqual(report["observed"][key], full["observed"][key])
                    self.assertEqual(report["observed"]["cache_mode"], "incremental")
                    self.assertFalse(report["observed"]["cache_hit"])

    def test_only_affected_sources_traverse_and_observed_is_not_inserted(self):
        ref = [("A", "B"), ("C", "D"), ("E", "F")]
        obs = [("C", "D"), ("E", "F"), ("B", "G")]
        sources = ("A", "C", "E")
        cache = ReachabilityCache(memory_entries=2)
        cache.snapshot(ref, sources)
        provider = graph_class()
        original = provider.traverse
        with patch.object(provider, "traverse", autospec=True, side_effect=original) as traverse:
            report = cache.compare(ref, obs, iter(sources), incremental=True, include_snapshots=False)
        self.assertEqual([call.args[1] for call in traverse.call_args_list], ["A"])
        self.assertEqual(report["incremental"]["recomputed_sources"], ["A"])
        self.assertEqual(report["incremental"]["reused_sources"], ["C", "E"])
        self.assertEqual(report["lost"], [("A", "B")])
        self.assertFalse(cache.snapshot(obs, sources)["cache_hit"])

    def test_noop_disconnected_and_zero_depth_skip_traversal(self):
        ref = [("S", "A"), ("X", "Y")]
        cache = ReachabilityCache(memory_entries=4)
        for depth in (None, 0):
            cache.snapshot(ref, ["S"], max_depth=depth)
            with patch.object(graph_class(), "traverse", side_effect=AssertionError("unnecessary traversal")):
                for obs in (list(reversed(ref)) + ref[:1],
                            [("S", "A"), ("X", "Z")]):
                    report = cache.compare(ref, obs, ["S"], incremental=True, max_depth=depth)
                    self.assertFalse(report["anomaly_detected"])
                    self.assertEqual(report["incremental"]["recomputed_sources"], [])
                if depth == 0:
                    report = cache.compare(ref, [], ["S"], incremental=True, max_depth=0)
                    self.assertEqual(report["incremental"]["reused_sources"], ["S"])

    def test_mixed_edits_and_isolated_source(self):
        # First new edge reaches a formerly disconnected region, where a second
        # added edge extends the path. Looking only at changed destinations fails.
        ref = [("X", "Y"), ("Q", "R")]
        obs = [("S", "X"), ("X", "Y"), ("Y", "Z"), ("Q", "R")]
        cache = ReachabilityCache(memory_entries=2)
        for directed in (True, False):
            for depth in (None, 1, 2):
                report = self.assert_exact(cache, ref, obs, ("S", "Q", "Z"),
                                           directed, depth)
                self.assertIn("S", report["incremental"]["recomputed_sources"])
                self.assertIn("Q", report["incremental"]["reused_sources"])

    def test_exhaustive_single_edits_and_seeded_multi_edits(self):
        nodes = ("a", "b", "c")
        pairs = tuple((u, v) for u in nodes for v in nodes if u != v)
        graphs = [tuple(edge for i, edge in enumerate(pairs) if mask & (1 << i))
                  for mask in range(1 << len(pairs))]
        rng = random.Random(20261211)
        edits = [(mask, mask ^ (1 << i)) for mask in range(len(graphs))
                 for i in range(len(pairs))]
        edits += [(rng.randrange(len(graphs)), rng.randrange(len(graphs))) for _ in range(128)]
        cache = ReachabilityCache(memory_entries=8)
        for directed in (True, False):
            for depth in (None, 0, 1, 2):
                for before, after in edits:
                    with self.subTest(directed=directed, depth=depth, before=before, after=after):
                        self.assert_exact(cache, graphs[before], graphs[after], nodes,
                                          directed, depth, include_snapshots=False)

    def test_invalid_input_and_corrupt_reference(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = ReachabilityCache(directory)
            ref = [("S", "A")]
            with self.assertRaisesRegex(ValueError, "incremental"):
                cache.compare(ref, ref, ["S"], incremental=1)
            with self.assertRaises(ValueError):
                cache.compare(ref, [("bad",)], ["S"], incremental=True)
            first = cache.snapshot(ref, ["S"])
            (Path(directory) / (first["key"] + ".ccz")).write_bytes(b"bad")
            with self.assertRaises(cache._cccc.IntegrityError):
                cache.compare(ref, [], ["S"], incremental=True)


def test_incremental_reachability_evidence(capsys):
    for case in incremental_cases():
        report = measure_incremental(case, graph_class(), repeats=3)
        assert report["recomputed_sources"] + report["reused_sources"] == report["sources"]
        with capsys.disabled():
            print("REACHABILITY_INCREMENTAL_EVIDENCE " + json.dumps(report, sort_keys=True), flush=True)


def test_reachability_strategy_evidence(capsys):
    graph_type = graph_class()
    rows = [measure_reachability_cache(case, graph_type, repeats=3) for case in cases()]
    assert len(rows) == 15
    with capsys.disabled():
        print("REACHABILITY_STRATEGY_EVIDENCE " + json.dumps({
            "cases": len(rows), "repeats": 3,
            "timing": "instrumented existing CI; sum of per-case medians",
            "uncached_ns": sum(r["uncached"]["median_ns"] for r in rows),
            "methods": {name: {
                "first_ns": sum(r["methods"][name]["first_ns"] for r in rows),
                "repeat_ns": sum(r["methods"][name]["repeat"]["median_ns"] for r in rows),
                "compact_repeat_ns": sum(r["methods"][name]["compact_repeat"]["median_ns"] for r in rows),
                "full_bytes": sum(r["methods"][name]["full_bytes"] for r in rows),
                "compact_bytes": sum(r["methods"][name]["compact_bytes"] for r in rows),
            } for name in ("direct", "memory", "persistent")},
            "ccz_files": sum(r["ccz_files"] for r in rows),
            "ccz_bytes": sum(r["ccz_bytes"] for r in rows),
        }, sort_keys=True), flush=True)
    for case in cache_scale_cases():
        result = measure_reachability_cache(case, graph_type, repeats=3)
        with capsys.disabled():
            print("REACHABILITY_SCALE_EVIDENCE " + json.dumps(result, sort_keys=True), flush=True)


def test_measured_corpus_evidence(capsys):
    """Publish a small comparison from the existing pytest/coverage job.

    No timing threshold; these are runner/coverage-specific observations.
    The standalone experiment is the route for non-instrumented measurements.
    """
    graph_type = graph_class()
    for steps in (6, 12, 64):
        rows = [evaluate(case, steps, graph_type, repeats=3, cache=True) for case in cases()]
        summary = summarize(rows)
        for name, item in summary.items():
            methods = [row["methods"][name] for row in rows]
            item.update({
                "raw_bytes": sum(m["storage"]["raw_bytes"] for m in methods),
                "ccz_bytes": sum(m["storage"]["ccz_bytes"] for m in methods),
                "cold_sum_of_medians_ns": sum(m["cold"]["median_ns"] for m in methods),
                "cached_compare_sum_of_medians_ns": (
                    None if methods[0]["cached_compare"] is None else
                    sum(m["cached_compare"]["median_ns"] for m in methods)),
                "cache_write_ns": sum(m["storage"]["cache_write_ns"] for m in methods),
                "cache_restore_ns": sum(m["storage"]["cache_restore_ns"] for m in methods),
            })
        assert summary["exact"]["graph_confusion"]["fn"] == 0
        assert summary["total_wave"]["graph_confusion"]["tp"] == 0
        assert summary["total_wave"]["graph_confusion"]["fp"] == 0
        assert all(sum(item["graph_confusion"].values()) == len(rows) for item in summary.values())
        with capsys.disabled():
            print("GRAPH_XRAY_EVIDENCE " + json.dumps({
                "steps": steps, "cases": len(rows), "repeats": 3,
                "timing": "instrumented existing CI; sum of per-case medians",
                "input_raw_bytes": sum(row["input_storage"]["raw_bytes"] for row in rows),
                "input_ccz_bytes": sum(row["input_storage"]["ccz_bytes"] for row in rows),
                "methods": summary,
            }, sort_keys=True), flush=True)


if __name__ == "__main__":
    unittest.main()
