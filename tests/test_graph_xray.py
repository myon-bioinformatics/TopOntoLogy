"""Unit tests for topolib.graph_xray."""

from __future__ import annotations

import math
import unittest

from topolib.graph_xray import detect_graph_shadows, graph_xray_wave


class GraphXrayTests(unittest.TestCase):
    def test_detects_shadowed_downstream_nodes_and_upstream_hotspot(self) -> None:
        ref_edges = [
            ("A", "B"),
            ("B", "C"),
            ("C", "D"),
            ("A", "E"),
            ("E", "D"),
        ]
        # Cut B->C and E->D: D falls into deep shadow, B/E accumulate blocked energy
        obs_edges = [
            ("A", "B"),
            ("A", "E"),
        ]
        res = detect_graph_shadows(ref_edges, obs_edges, ["A"], steps=5, damping=0.85)
        self.assertTrue(res["anomaly_detected"])
        self.assertIn("C", res["shadow_nodes"])
        self.assertIn("D", res["shadow_nodes"])
        self.assertTrue(any(n in res["hotspot_nodes"] for n in ("B", "E")))

    def test_identical_graph_has_no_shadows(self) -> None:
        edges = [("S", "X"), ("X", "Y"), ("S", "Y")]
        res = detect_graph_shadows(edges, edges, ["S"], steps=4)
        self.assertFalse(res["anomaly_detected"])
        self.assertEqual(res["shadow_nodes"], [])
        self.assertEqual(res["hotspot_nodes"], [])

    def test_directed_and_undirected_reverse_reachability(self) -> None:
        edges = [("A", "B")]
        directed = graph_xray_wave(edges, ["B"], steps=1, damping=1)
        undirected = graph_xray_wave(edges, ["B"], steps=1, damping=1, directed=False)
        self.assertEqual(directed["node_energy"], {"A": 0.0, "B": 1.0})
        self.assertEqual(undirected["node_energy"], {"A": 1.0, "B": 0.0})
        self.assertEqual(undirected["step_waves"], {"B": [1.0]})

    def test_invalid_inputs_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "directed must be a bool"):
            graph_xray_wave([("A", "B")], ["A"], directed=1)
        with self.assertRaisesRegex(ValueError, "must be a .* pair"):
            graph_xray_wave([("A", "B", "C")], ["A"])
        with self.assertRaisesRegex(ValueError, "endpoints must be non-empty strings"):
            graph_xray_wave([("A", "")], ["A"])
        with self.assertRaises(ValueError):
            graph_xray_wave([("A", "B")], [])
        with self.assertRaises(ValueError):
            graph_xray_wave([("A", "B")], ["A"], steps=0)
        with self.assertRaises(ValueError):
            graph_xray_wave([("A", "B")], ["A"], damping=math.nan)
        with self.assertRaises(ValueError):
            detect_graph_shadows([("A", "B")], [("A", "B")], ["A"], shadow_ratio_threshold=1.5)


if __name__ == "__main__":
    unittest.main()
