"""Diffusion-wave X-ray tomography for knowledge graphs (stdlib only).

Propagates damped waves from multiple source nodes across a graph and compares
reference vs observed reachability waves to pinpoint shadowed (cut-off) nodes
and upstream bottleneck hotspots.
"""

from __future__ import annotations

import hashlib
import json
import math
import sys
from pathlib import Path
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Set, Tuple

from topolib import load_cli_args, onto_path


def _edge_pairs(edges):
    for idx, edge in enumerate(edges):
        if not isinstance(edge, (tuple, list)) or len(edge) != 2:
            raise ValueError(f"edges[{idx}] must be a (src, dst) pair")
        u, v = edge
        if not isinstance(u, str) or not u or not isinstance(v, str) or not v:
            raise ValueError(f"edges[{idx}] endpoints must be non-empty strings")
        yield u, v


def _build_adj(edges: Iterable[Tuple[str, str]], *, directed: bool) -> Tuple[Dict[str, List[str]], Set[str]]:
    adj: Dict[str, List[str]] = defaultdict(list)
    nodes: Set[str] = set()
    for u, v in _edge_pairs(edges):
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


def graph_class():
    root = onto_path.resolve_root("ONTO", anchor=Path(__file__).resolve().parents[1])
    onto_path.install_root(root)
    from onto import Graph
    onto_path.verify_origin(root, ("onto",), onto_path.ONTO_ENV)
    return Graph


def exact_snapshot(edges, sources, directed, graph_type, *, max_depth=None):
    graph = graph_type()
    for node in sorted(set(sources) | {n for edge in edges for n in edge}):
        graph.add(node, "node")
    for left, right in edges:
        graph.link(left, "edge", right)
    graph.validate()
    direction = "out" if directed else "both"
    return {source: sorted(graph.traverse(source, ("edge",),
                                        direction=direction, max_depth=max_depth))
            for source in sources}


def pair_changes(before, after):
    if before.keys() != after.keys():
        raise ValueError("reachability snapshots must have the same sources")
    changes = {"lost": set(), "gained": set()}
    for source in before:
        ref, obs = set(before[source]), set(after[source])
        changes["lost"].update((source, n) for n in ref - obs)
        changes["gained"].update((source, n) for n in obs - ref)
    return changes


_REACHABILITY_SCHEMA = "topontology-reachability/1"


def _canonical_bytes(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def _digest(value):
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


class ReachabilityCache:
    """Exact ONTO reachability in a caller-owned, trusted local CCZ cache.

    Only the simple edge-pair projection used by graph_xray is supported.
    Sources are included even if isolated. Instantiate again after updating
    ONTO. Local integrity is not independent checkpoint authentication.
    """

    def __init__(self, directory, *, max_bytes=16 * 1024 * 1024):
        self._graph_type = graph_class()
        provider = sys.modules[self._graph_type.__module__]
        self._provider_sha = hashlib.sha256(Path(provider.__file__).read_bytes()).hexdigest()
        root = Path(__file__).resolve().parents[1]
        self._cccc = load_cli_args().load_vendored("topontology_cacherecycle",
                                                    root / "vendor/cacherecycle.py")
        self._cache = self._cccc.BinaryCache(directory, max_bytes=max_bytes)

    def snapshot(self, edges, sources, *, directed=True, max_depth=None):
        """Return sorted per-source reachability and cache identity/status.

        Only a missing entry triggers traversal. Corruption is an error.
        Duplicate edges/sources and input ordering do not affect exact sets.
        No wave step limit or rounding applies.
        """
        if type(directed) is not bool:
            raise ValueError("directed must be a bool")
        if max_depth is not None and (type(max_depth) is not int or max_depth < 0):
            raise ValueError("max_depth must be None or a nonnegative integer")
        if isinstance(sources, (str, bytes)):
            raise ValueError("sources must be an iterable of node IDs")
        sources = tuple(sources)
        if not sources or any(not isinstance(n, str) or not n for n in sources):
            raise ValueError("sources must contain nonempty node IDs")
        sources = sorted(set(sources))
        pairs = sorted(set(_edge_pairs(edges)))
        graph_sha = _digest(pairs)
        key = _digest({"schema": _REACHABILITY_SCHEMA, "onto_sha256": self._provider_sha,
                       "graph_sha256": graph_sha, "sources": sources,
                       "directed": directed, "max_depth": max_depth, "predicate": "edge"})
        nodes = set(sources) | {n for pair in pairs for n in pair}
        try:
            raw = self._cache[key]
        except KeyError:
            reached = exact_snapshot(pairs, sources, directed, self._graph_type,
                                     max_depth=max_depth)
            raw = _canonical_bytes({"key": key, "reached": reached})
            self._cache[key] = raw
            self._cache.restore_verified(key, sha256=hashlib.sha256(raw).hexdigest(),
                                         size=len(raw))
            hit = False
        else:
            payload = json.loads(raw)
            if not isinstance(payload, dict) or payload.keys() != {"key", "reached"} or payload["key"] != key:
                raise self._cccc.IntegrityError("reachability request mismatch")
            reached = payload["reached"]
            if not isinstance(reached, dict) or reached.keys() != set(sources):
                raise self._cccc.IntegrityError("reachability source mismatch")
            for source, values in reached.items():
                if (not isinstance(values, list)
                        or any(not isinstance(n, str) or n not in nodes or n == source for n in values)
                        or values != sorted(set(values))):
                    raise self._cccc.IntegrityError("invalid reachability targets")
            hit = True
        return {"key": key, "graph_sha256": graph_sha, "onto_sha256": self._provider_sha,
                "cache_hit": hit, "reached": reached}

    def compare(self, ref_edges, obs_edges, sources, *, directed=True, max_depth=None):
        """Compare two exact snapshots independently of wave diagnosis."""
        if isinstance(sources, (str, bytes)):
            raise ValueError("sources must be an iterable of node IDs")
        sources = tuple(sources)
        ref = self.snapshot(ref_edges, sources, directed=directed, max_depth=max_depth)
        obs = self.snapshot(obs_edges, sources, directed=directed, max_depth=max_depth)
        changes = pair_changes(ref["reached"], obs["reached"])
        return {"reference": ref, "observed": obs,
                "lost": sorted(changes["lost"]), "gained": sorted(changes["gained"]),
                "anomaly_detected": any(changes.values())}
