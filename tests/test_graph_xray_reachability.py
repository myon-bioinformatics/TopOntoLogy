"""Reachability-oracle regression for the existing graph X-ray detector."""
from __future__ import annotations

import json
import unittest

from scripts.graph_xray_experiment import cases, evaluate, graph_class, summarize
from topolib.graph_xray import graph_xray_wave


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
