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
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from threading import RLock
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
        ref, obs = before[source], after[source]
        if not isinstance(ref, (set, frozenset)):
            ref = set(ref)
        if not isinstance(obs, (set, frozenset)):
            obs = set(obs)
        if ref == obs:
            continue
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
    """Exact ONTO reachability with explicit direct, memory or trusted CCZ mode.

    Simple unweighted edge pairs only. Sources may be isolated. Recreate the
    instance after changing ONTO (restart the interpreter after provider updates).
    Memory is bounded by entry count, not bytes. Disk integrity is not independent
    checkpoint authentication. Never substitute approximate waves for reachability.
    """

    def __init__(self, directory=None, *, memory_entries=0, max_bytes=16 * 1024 * 1024):
        if type(memory_entries) is not int or memory_entries < 0:
            raise ValueError("memory_entries must be a nonnegative integer")
        if directory is not None and memory_entries:
            raise ValueError("choose either memory or persistent cache")
        self._graph_type = graph_class()
        provider = sys.modules[self._graph_type.__module__]
        self._provider_sha = hashlib.sha256(Path(provider.__file__).read_bytes()).hexdigest()
        self._mode = "direct"
        self._cache = None
        if directory is not None:
            self._mode = "persistent"
            root = Path(__file__).resolve().parents[1]
            self._cccc = load_cli_args().load_vendored("topontology_cacherecycle",
                                                        root / "vendor/cacherecycle.py")
            self._cache = self._cccc.BinaryCache(directory, max_bytes=max_bytes)
        elif memory_entries:
            self._mode = "memory"
            # Standard bounded LRU, with immutable arguments and results. The
            # lock makes per-call hit attribution and eviction coherent for threads.
            self._memory = lru_cache(maxsize=memory_entries)(self._compute_memory)
            self._memory_lock = RLock()

    def _identity(self, pairs, sources, directed, max_depth, provider_sha):
        graph_sha = _digest(pairs)
        key = _digest({"schema": _REACHABILITY_SCHEMA, "onto_sha256": provider_sha,
                       "graph_sha256": graph_sha, "sources": sources,
                       "directed": directed, "max_depth": max_depth, "predicate": "edge"})
        return graph_sha, key

    def _compute_memory(self, pairs, sources, directed, max_depth, provider_sha):
        pairs, sources = sorted(pairs), sorted(sources)
        graph_sha, key = self._identity(pairs, sources, directed, max_depth, provider_sha)
        reached = exact_snapshot(pairs, sources, directed, self._graph_type,
                                 max_depth=max_depth)
        return graph_sha, key, tuple((source, tuple(values), frozenset(values))
                                     for source, values in reached.items())

    def snapshot(self, edges, sources, *, directed=True, max_depth=None):
        """Return sorted per-source sets, identity, mode and hit status.

        Direct never stores. Memory uses a bounded process-local LRU.
        Persistent mode only recomputes missing entries; corrupt entries fail.
        All modes normalize duplicate pairs/sources and ignore input order.
        """
        meta, ordered, _ = self._lookup(edges, sources, directed=directed,
                                        max_depth=max_depth)
        return {**meta, "reached": {source: list(values) for source, values in ordered.items()}}

    def _lookup(self, edges, sources, *, directed, max_depth):
        pairs, sources = self._normalize_request(edges, sources, directed, max_depth)
        return self._lookup_normalized(pairs, sources, directed=directed, max_depth=max_depth)

    @staticmethod
    def _normalize_request(edges, sources, directed, max_depth):
        if type(directed) is not bool:
            raise ValueError("directed must be a bool")
        if max_depth is not None and (type(max_depth) is not int or max_depth < 0):
            raise ValueError("max_depth must be None or a nonnegative integer")
        if isinstance(sources, (str, bytes)):
            raise ValueError("sources must be an iterable of node IDs")
        sources = tuple(sources)
        if not sources or any(not isinstance(n, str) or not n for n in sources):
            raise ValueError("sources must contain nonempty node IDs")
        return frozenset(_edge_pairs(edges)), frozenset(sources)

    def _lookup_normalized(self, pairs, sources, *, directed, max_depth):
        if self._mode == "memory":
            with self._memory_lock:
                hits = self._memory.cache_info().hits
                graph_sha, key, frozen = self._memory(
                    pairs, sources, directed, max_depth, self._provider_sha)
                hit = self._memory.cache_info().hits > hits
            reached = {source: values for source, values, _ in frozen}
            support = {source: targets for source, _, targets in frozen}
        else:
            pairs, sources = sorted(pairs), sorted(sources)
            graph_sha, key = self._identity(pairs, sources, directed, max_depth, self._provider_sha)
            if self._cache is None:
                reached = exact_snapshot(pairs, sources, directed, self._graph_type,
                                         max_depth=max_depth)
                hit = False
            else:
                reached, hit = self._persistent_snapshot(key, pairs, sources, directed, max_depth)
            support = reached
        return ({"key": key, "graph_sha256": graph_sha, "onto_sha256": self._provider_sha,
                 "cache_hit": hit, "cache_mode": self._mode}, reached, support)

    def _persistent_snapshot(self, key, pairs, sources, directed, max_depth):
        try:
            raw = self._cache[key]
        except KeyError:
            reached = exact_snapshot(pairs, sources, directed, self._graph_type,
                                     max_depth=max_depth)
            raw = _canonical_bytes({"key": key, "reached": reached})
            self._cache[key] = raw
            self._cache.restore_verified(key, sha256=hashlib.sha256(raw).hexdigest(),
                                         size=len(raw))
            return reached, False
        payload = json.loads(raw)
        if not isinstance(payload, dict) or payload.keys() != {"key", "reached"} or payload["key"] != key:
            raise self._cccc.IntegrityError("reachability request mismatch")
        reached = payload["reached"]
        if not isinstance(reached, dict) or reached.keys() != set(sources):
            raise self._cccc.IntegrityError("reachability source mismatch")
        nodes = set(sources) | {n for pair in pairs for n in pair}
        for source, values in reached.items():
            if (not isinstance(values, list)
                    or any(not isinstance(n, str) or n not in nodes or n == source for n in values)
                    or values != sorted(set(values))):
                raise self._cccc.IntegrityError("invalid reachability targets")
        return reached, True

    def _incremental_observed(self, ref_pairs, obs_pairs, sources, ref_ordered,
                              ref_support, *, directed, max_depth):
        """Reuse exact source sets whose reachable region cannot contain a changed edge.

        For a gained path, the prefix before its first added edge exists in the
        reference. For a lost path, the prefix before its first removed edge
        exists in the reference too. Thus a source that reaches none of the
        changed tails (including itself) has identical reachability. Both
        endpoints count as tails for undirected traversal. With a finite
        depth this is conservative; a reachable boundary tail may cause extra
        work but never missed changes. At depth zero every set is empty.
        """
        changed = ref_pairs ^ obs_pairs
        tails = {node for pair in changed for node in (pair[:1] if directed else pair)}
        affected = (sorted(source for source in sources
                           if source in tails or not tails.isdisjoint(ref_support[source]))
                    if tails and max_depth != 0 else [])
        if affected:
            updated = exact_snapshot(sorted(obs_pairs), affected, directed,
                                     self._graph_type, max_depth=max_depth)
        else:
            updated = {}
        changes = pair_changes({source: ref_support[source] for source in affected}, updated)
        graph_sha, key = self._identity(sorted(obs_pairs), sorted(sources), directed,
                                        max_depth, self._provider_sha)
        obs = {"key": key, "graph_sha256": graph_sha, "onto_sha256": self._provider_sha,
               "cache_hit": False, "cache_mode": "incremental"}
        audit = {"changed_edges": len(changed), "recomputed_sources": affected,
                 "reused_sources": sorted(sources - set(affected))}
        return obs, ref_ordered | updated, changes, audit

    def compare(self, ref_edges, obs_edges, sources, *, directed=True, max_depth=None,
                include_snapshots=True, incremental=False):
        """Compare exact reachability; optionally omit full lists or reuse unaffected sources.

        Incremental comparison loads the reference with the selected cache mode
        and traverses only potentially affected observed sources. It neither
        reads nor writes the observed snapshot cache, and reports its route and
        recomputed/reused source IDs. All results remain exact. Select ordinary
        comparison for repeated identical observed queries or to populate its cache.
        """
        if type(include_snapshots) is not bool:
            raise ValueError("include_snapshots must be a bool")
        if type(incremental) is not bool:
            raise ValueError("incremental must be a bool")
        if isinstance(sources, (str, bytes)):
            raise ValueError("sources must be an iterable of node IDs")
        sources = tuple(sources)
        if incremental:
            ref_pairs, normalized = self._normalize_request(ref_edges, sources, directed, max_depth)
            obs_pairs = frozenset(_edge_pairs(obs_edges))
            ref, ref_ordered, ref_support = self._lookup_normalized(
                ref_pairs, normalized, directed=directed, max_depth=max_depth)
            obs, obs_ordered, changes, audit = self._incremental_observed(
                ref_pairs, obs_pairs, normalized, ref_ordered, ref_support,
                directed=directed, max_depth=max_depth)
        else:
            ref, ref_ordered, ref_support = self._lookup(
                ref_edges, sources, directed=directed, max_depth=max_depth)
            obs, obs_ordered, obs_support = self._lookup(
                obs_edges, sources, directed=directed, max_depth=max_depth)
            changes = pair_changes(ref_support, obs_support)
        if include_snapshots:
            ref["reached"] = {source: list(values) for source, values in ref_ordered.items()}
            obs["reached"] = {source: list(values) for source, values in obs_ordered.items()}
        report = {"reference": ref, "observed": obs,
                  "lost": sorted(changes["lost"]), "gained": sorted(changes["gained"]),
                  "anomaly_detected": any(changes.values())}
        if incremental:
            report["incremental"] = audit
        return report
