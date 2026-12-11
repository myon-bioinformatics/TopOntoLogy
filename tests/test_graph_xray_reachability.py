"""Reachability-oracle regression for the existing graph X-ray detector."""
from __future__ import annotations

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


if __name__ == "__main__":
    unittest.main()
