"""Diffusion-wave X-ray tomography for knowledge graphs (stdlib only).

Propagates damped waves from multiple source nodes across a graph and compares
reference vs observed reachability waves to pinpoint shadowed (cut-off) nodes
and upstream bottleneck hotspots.
"""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Set, Tuple


def _build_adj(edges: Iterable[Tuple[str, str]], *, directed: bool) -> Tuple[Dict[str, List[str]], Set[str]]:
    adj: Dict[str, List[str]] = defaultdict(list)
    nodes: Set[str] = set()
    for idx, edge in enumerate(edges):
        if not isinstance(edge, (tuple, list)) or len(edge) != 2:
            raise ValueError(f"edges[{idx}] must be a (src, dst) pair")
        u, v = edge
        if not isinstance(u, str) or not u or not isinstance(v, str) or not v:
            raise ValueError(f"edges[{idx}] endpoints must be non-empty strings")
        nodes.add(u)
        nodes.add(v)
        adj[u].append(v)
        if not directed:
            adj[v].append(u)
    return adj, nodes


def graph_xray_wave(
    edges: Iterable[Tuple[str, str]],
    sources: Iterable[str],
    *,
    steps: int = 6,
    damping: float = 0.85,
    directed: bool = True,
) -> Dict[str, Any]:
    """Propagate damped waves from each source and accumulate per-node reach energy."""
    if type(steps) is not int or not 1 <= steps <= 64:
        raise ValueError("steps must be an integer in 1..64")
    if type(damping) not in (int, float) or not math.isfinite(float(damping)) or not 0.0 < float(damping) <= 1.0:
        raise ValueError("damping must be a finite number in (0, 1]")
    if type(directed) is not bool:
        raise ValueError("directed must be a bool")

    src_list = list(sources)
    if not src_list or any(not isinstance(s, str) or not s for s in src_list):
        raise ValueError("sources must be a non-empty iterable of non-empty node names")

    adj, nodes = _build_adj(edges, directed=directed)
    nodes.update(src_list)
    damp = float(damping)

    total_energy: Dict[str, float] = {n: 0.0 for n in nodes}
    step_waves: Dict[str, List[float]] = {}

    for src in src_list:
        cur: Dict[str, float] = {n: 0.0 for n in nodes}
        cur[src] = 1.0
        wave: List[float] = []
        for _ in range(steps):
            nxt: Dict[str, float] = {n: 0.0 for n in nodes}
            for u, val in cur.items():
                if val <= 0.0:
                    continue
                nbrs = adj.get(u, ())
                if not nbrs:
                    # Sink/dead-end retains damped local energy (shows up as hotspot if blocked)
                    nxt[u] += val * damp
                else:
                    share = (val * damp) / len(nbrs)
                    for v in nbrs:
                        nxt[v] += share
            cur = nxt
            for n, val in cur.items():
                total_energy[n] += val
            wave.append(round(sum(cur.values()), 9))
        step_waves[src] = wave

    return {
        "node_energy": {n: round(v, 9) for n, v in sorted(total_energy.items())},
        "step_waves": step_waves,
    }


def detect_graph_shadows(
    ref_edges: Iterable[Tuple[str, str]],
    obs_edges: Iterable[Tuple[str, str]],
    sources: Iterable[str],
    *,
    steps: int = 6,
    damping: float = 0.85,
    directed: bool = True,
    shadow_ratio_threshold: float = 0.5,
) -> Dict[str, Any]:
    """Compare reference and observed graph X-rays to locate shadowed & hotspot nodes."""
    if type(shadow_ratio_threshold) not in (int, float) or not 0.0 < float(shadow_ratio_threshold) < 1.0:
        raise ValueError("shadow_ratio_threshold must be in (0, 1)")

    src_list = list(sources)
    ref = graph_xray_wave(ref_edges, src_list, steps=steps, damping=damping, directed=directed)
    obs = graph_xray_wave(obs_edges, src_list, steps=steps, damping=damping, directed=directed)

    ref_e = ref["node_energy"]
    obs_e = obs["node_energy"]
    all_nodes = sorted(set(ref_e) | set(obs_e))

    shadow_nodes: List[str] = []
    hotspot_nodes: List[str] = []
    ratios: Dict[str, float | None] = {}
    thresh = float(shadow_ratio_threshold)

    for n in all_nodes:
        rv = ref_e.get(n, 0.0)
        ov = obs_e.get(n, 0.0)
        if rv > 1e-9:
            ratio = ov / rv
            ratios[n] = round(ratio, 9)
            if ratio < thresh:
                shadow_nodes.append(n)
            elif ratio > (1.0 / thresh):
                hotspot_nodes.append(n)
        else:
            ratios[n] = None

    return {
        "anomaly_detected": bool(shadow_nodes or hotspot_nodes),
        "shadow_nodes": shadow_nodes,
        "hotspot_nodes": hotspot_nodes,
        "energy_ratios": ratios,
    }
