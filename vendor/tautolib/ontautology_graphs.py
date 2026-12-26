"""Graph evidence adapters for OnTautoLogy (Python 3.12+, standard library only).

Callers such as a topology summary or a relation table keep their own aggregation.
ONTO owns graph structure; PythDRagoras owns finite-set cover. xprobe owns
identifier collision candidates; gh_identity owns first-parent Git reads.
This file keeps occurrence metadata, graph extraction, logical witness
receipts, and CLI formatting. It does not fetch or merge names.

An edge is ``{"source", "target"}`` plus ``kind`` or ``relation``. Endpoints and
relation names are non-empty strings. CLI results carry the tool version and the
sha256 of every input path. ``--json`` is shorthand for ``--format json``.
"""
from __future__ import annotations

import json, os
from pathlib import Path

try:
    from ontautology_shared._onto import graph_algorithms as shared
    from ontautology_shared.gh_identity import first_parent_lag, GitInspectionError, load_first_parent
    from ontautology_shared.pyth_conditions import EXACT_COVER_LIMIT, set_cover_min
    from ontautology_shared.xprobe import identifier_collision_groups
except ModuleNotFoundError as missing:
    if missing.name != "ontautology_shared":
        raise
    # 📦 A consumer's pinned copy of this one file: the same four owners, under their own module names.
    from ontolib import graph_algorithms as shared
    from gh_identity import first_parent_lag, GitInspectionError, load_first_parent
    from pythlib.conditions import EXACT_COVER_LIMIT, set_cover_min
    from xprobe import identifier_collision_groups

__version__ = "0.1.0"
TOOL_NAME = "ontautology-graphs"
__all__ = [
    "collapse_reciprocal", "cycle_basis", "directed_cycle_witness", "transitivity_witness",
    "single_points_of_failure", "set_cover_min", "near_duplicates", "names_from_graph",
    "first_parent_lag", "load_first_parent", "register_commands", "execute",
]


def _relation(edge):
    kind = edge.get("kind")
    relation = edge.get("relation")
    if isinstance(kind, str) and kind:
        if relation not in (None, kind):
            raise ValueError("edge kind and relation disagree")
        return kind
    if isinstance(relation, str) and relation:
        return relation
    raise ValueError("edge needs a non-empty relation")


def _endpoints(edge):
    source = edge.get("source")
    target = edge.get("target")
    if not isinstance(source, str) or not source or not isinstance(target, str) or not target:
        raise ValueError("edge needs non-empty string endpoints")
    return source, target


def _copy_edge(edge):
    if not isinstance(edge, dict):
        raise ValueError("an edge must be an object")
    _endpoints(edge)
    _relation(edge)
    return dict(edge)


def _edge_key(edge):
    return (_relation(edge), edge["source"], edge["target"], json.dumps(edge, ensure_ascii=False, sort_keys=True))


def _graph_edges(graph):
    if not isinstance(graph, dict) or not isinstance(graph.get("edges"), list):
        raise ValueError("graph needs an edges list")
    return [_copy_edge(edge) for edge in graph["edges"]]


# ---------------------------------------------------------------- reciprocal pairs


def collapse_reciprocal(edges, directions):
    """Keep ONTO-selected occurrences with original relation evidence."""
    if not isinstance(edges, list):
        raise ValueError("edges must be a list")
    copied = [_copy_edge(edge) for edge in edges]
    indices = shared.edge_collapse_reciprocal(
        _edge_occurrences(copied), directions, keys=[_edge_key(edge) for edge in copied])
    return {"counts": {"collapsed_edges": len(indices), "edges": len(edges)},
            "edges": [copied[index] for index in indices]}


# ---------------------------------------------------------------- fundamental cycles


def _edge_occurrences(edges):
    """Preserve every input row in the ONTO projection."""
    return [(edge["source"], _relation(edge), edge["target"]) for edge in edges]


def cycle_basis(graph):
    """Attach original evidence rows and labels to ONTO's cycle basis."""
    edges = _graph_edges(graph)
    found = shared.edge_cycle_basis(_edge_occurrences(edges),
                                    keys=[_edge_key(edge) for edge in edges])
    return {**found, "cycles": [
        {"edges": [dict(edges[index]) for index in cycle],
         "indices": list(cycle),
         "labels": [_relation(edges[index]) for index in cycle]}
        for cycle in found["cycles"]]}


def directed_cycle_witness(graph):
    """Attach original directed evidence to ONTO's shortest cycle."""
    edges = _graph_edges(graph)
    indices = shared.edge_directed_cycle(_edge_occurrences(edges),
                                         keys=[_edge_key(edge) for edge in edges])
    if indices is None:
        return None
    copied = [dict(edges[index]) for index in indices]
    nodes = [copied[0]["source"], *(edge["target"] for edge in copied)]
    return {"edges": copied, "indices": indices,
            "labels": [_relation(edge) for edge in copied], "nodes": nodes}


def transitivity_witness(edges):
    """Return original evidence for ONTO's missing distinct-endpoint chord."""
    if not isinstance(edges, list):
        raise ValueError("edges must be a list")
    copied = [_copy_edge(edge) for edge in edges]
    indices = shared.edge_transitivity_witness(
        _edge_occurrences(copied), keys=[_edge_key(edge) for edge in copied])
    if indices is None:
        return None
    index, follow = indices
    first, second = copied[index], copied[follow]
    return {"edges": [first, second], "indices": indices,
            "missing": {"source": first["source"], "target": second["target"]},
            "nodes": [first["source"], first["target"], second["target"]]}


# ---------------------------------------------------------------- points of failure


def _node_id(node):
    if isinstance(node, str):
        ident = node
    elif isinstance(node, dict) and isinstance(node.get("id"), str):
        ident = node["id"]
    else:
        raise ValueError("a node is a string id or an object with a string id")
    if not ident:
        raise ValueError("node ids must be non-empty strings")
    return ident


def _listed_nodes(graph, edges, roots):
    raw = graph.get("nodes", [])
    if not isinstance(raw, list):
        raise ValueError("nodes must be a list")
    found, seen = [], set()

    def add(ident):
        if ident not in seen:
            seen.add(ident)
            found.append(ident)

    for node in raw:
        add(_node_id(node))
    for edge in edges:
        add(edge["source"])
        add(edge["target"])
    for root in roots:
        add(root)
    return found


def _clean_roots(roots):
    if isinstance(roots, str) or not isinstance(roots, (list, tuple)):
        raise ValueError("roots must be a list")
    cleaned, seen = [], set()
    for root in roots:
        if not isinstance(root, str) or not root:
            raise ValueError("roots must be non-empty strings")
        if root not in seen:
            seen.add(root)
            cleaned.append(root)
    if not cleaned:
        raise ValueError("at least one root is required")
    cleaned.sort()
    return cleaned


def single_points_of_failure(graph, roots):
    """Immediate dominators from ``roots``, undirected articulation points, and failure rank.

    Rank is how many nodes that are reachable from the roots, including the node
    itself, lose every path from the roots when the node is removed. A node that
    was already unreachable ranks 0. Dominators are the Cooper–Harvey–Kennedy tree.
    """
    cleaned = _clean_roots(roots)
    edges = _graph_edges(graph)
    nodes = _listed_nodes(graph, edges, cleaned)
    occurrences = _edge_occurrences(edges)
    structure = shared.edge_dominators(occurrences, cleaned, nodes=nodes)
    idom, lost = structure["immediate_dominators"], structure["dominated"]
    ranked = []
    for node in nodes:
        group = lost.get(node, [])
        ranked.append({"lost": group, "node": node, "unreachable": len(group)})
    ranked.sort(key=lambda row: (-row["unreachable"], row["node"]))
    return {
        "articulation_points": shared.edge_articulation_points(occurrences, nodes=nodes),
        "dominators": [{"idom": idom[node], "node": node} for node in sorted(idom)],
        "ranked": ranked,
        "roots": cleaned,
    }


# ---------------------------------------------------------------- near-duplicate names


def near_duplicates(node_ids, relation_names):
    """Group ids that differ only by case, NFC, a trailing ``.git``, slashes, or camel/snake.

    The result names the normalizations that were required. ``folded`` is always
    false: this reports candidates and does not choose a survivor.
    """
    return {
        "folded": False,
        "nodes": identifier_collision_groups(node_ids),
        "relations": identifier_collision_groups(relation_names),
    }


def names_from_graph(graph):
    """Node ids and relation names appearing in a graph, in first-seen order."""
    edges = _graph_edges(graph)
    return _listed_nodes(graph, edges, []), [_relation(edge) for edge in edges]


# ---------------------------------------------------------------- command line


def _document(command, result, inputs, parameters=None):
    provenance = {"inputs": inputs}
    if parameters:
        provenance["parameters"] = parameters
    return {
        "command": command,
        "provenance": provenance,
        "result": result,
        "tool": {"name": TOOL_NAME, "version": __version__},
    }


def _selected_format(args):
    if args.json and args.format not in (None, "json"):
        raise ValueError("--json cannot be combined with a different --format")
    if args.json or args.format == "json":
        return "json"
    return "text"


def _dump(document):
    return json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def _header(document):
    lines = [
        f"tool: {document['tool']['name']} {document['tool']['version']}",
        f"command: {document['command']}",
    ]
    for item in document["provenance"]["inputs"]:
        lines.append(f"input: {item['role']} {item['path']} sha256:{item['sha256']}")
    parameters = document["provenance"].get("parameters") or {}
    for key in sorted(parameters):
        lines.append(f"parameter: {key} {parameters[key]}")
    return lines


def _render_collapse(result):
    counts = result["counts"]
    lines = [f"edges: {counts['edges']}", f"collapsed_edges: {counts['collapsed_edges']}"]
    for edge in result["edges"]:
        lines.append(f"edge: {_relation(edge)} {edge['source']} {edge['target']}")
    return lines


def _render_cycle(result):
    if result is None:
        return ["cycle: none"]
    lines = ["cycle: " + " ".join(result["nodes"])]
    position = 0
    while True:
        if position >= len(result["indices"]):
            break
        index = result["indices"][position]
        edge = result["edges"][position]
        lines.append(f"edge: {index} {_relation(edge)} {edge['source']} {edge['target']}")
        position += 1
    return lines


def _render_transitive(result):
    if result is None:
        return ["witness: none"]
    missing = result["missing"]
    lines = [
        "witness: " + " ".join(result["nodes"]),
        f"missing: {missing['source']} {missing['target']}",
    ]
    position = 0
    while True:
        if position >= len(result["indices"]):
            break
        index = result["indices"][position]
        edge = result["edges"][position]
        lines.append(f"edge: {index} {_relation(edge)} {edge['source']} {edge['target']}")
        position += 1
    return lines


def _render_basis(result):
    counts = result["counts"]
    lines = [
        f"independent_cycles: {result['independent_cycles']}",
        f"edges: {counts['edges']}",
        f"nodes: {counts['nodes']}",
        f"components: {counts['components']}",
    ]
    for number, cycle in enumerate(result["cycles"], start=1):
        joined = " ".join(cycle["labels"])
        lines.append(f"cycle: {number} {joined}")
    return lines


def _render_spof(result):
    lines = [f"roots: {' '.join(result['roots'])}"]
    for row in result["dominators"]:
        immediate = row["idom"] if row["idom"] is not None else "-"
        lines.append(f"dominator: {row['node']} {immediate}")
    lines.append("articulation: " + " ".join(result["articulation_points"]))
    for row in result["ranked"]:
        lines.append(f"rank: {row['node']} {row['unreachable']}")
    return lines


def _render_cover(result):
    lines = [
        f"method: {result['method']}",
        f"complete: {'yes' if result['complete'] else 'no'}",
        f"size: {result['size']}",
        "cover: " + " ".join(result["cover"]),
        "uncovered: " + " ".join(result["uncovered"]),
    ]
    for name in sorted(result["unique"]):
        lines.append(f"unique: {name} {' '.join(result['unique'][name])}")
    return lines


def _render_near(result):
    lines = ["folded: no"]
    for kind in ("nodes", "relations"):
        for group in result[kind]:
            rules = ",".join(group["normalizations"])
            lines.append(f"{kind}: {rules} {' '.join(group['ids'])}")
    return lines


def _render_lag(result):
    return [
        f"commits: {result['commits']}",
        f"merges: {result['merges']}",
        f"tip: {result['tip']}",
        f"pinned: {result['pinned']}",
    ]


_RENDER = {
    "basis": _render_basis,
    "collapse": _render_collapse,
    "cover": _render_cover,
    "cycle": _render_cycle,
    "lag": _render_lag,
    "near": _render_near,
    "spof": _render_spof,
    "transitive": _render_transitive,
}


def _render(document):
    return "\n".join(_header(document) + _RENDER[document["command"]](document["result"])) + "\n"


def _cmd_collapse(args, read_input):
    graph, graph_record = read_input(args.graph, "graph")
    directions, direction_record = read_input(args.directions, "directions")
    result = collapse_reciprocal(_graph_edges(graph), directions)
    return _document("collapse", result, [graph_record, direction_record])


def _cmd_basis(args, read_input):
    graph, record = read_input(args.graph, "graph")
    return _document("basis", cycle_basis(graph), [record])


def _cmd_cycle(args, read_input):
    graph, record = read_input(args.graph, "graph")
    return _document("cycle", directed_cycle_witness(graph), [record])


def _cmd_transitive(args, read_input):
    graph, record = read_input(args.graph, "graph")
    return _document("transitive", transitivity_witness(_graph_edges(graph)), [record])


def _roots_from(args):
    roots = [item for item in args.roots if item]
    if not roots:
        roots = [item for item in os.environ.get("OTL_ROOTS", "").split(",") if item]
    if not roots:
        raise ValueError("roots are required (arguments or OTL_ROOTS)")
    return roots


def _cmd_spof(args, read_input):
    roots = _roots_from(args)
    graph, record = read_input(args.graph, "graph")
    result = single_points_of_failure(graph, roots)
    return _document("spof", result, [record], {"roots": " ".join(result["roots"])})


def _cmd_cover(args, read_input):
    payload, record = read_input(args.cover, "cover")
    if not isinstance(payload, dict) or "universe" not in payload or "sets" not in payload:
        raise ValueError("cover input needs universe and sets")
    result = set_cover_min(payload["universe"], payload["sets"], limit=args.limit)
    return _document("cover", result, [record], {"limit": str(args.limit)})


def _cmd_near(args, read_input):
    graph, record = read_input(args.graph, "graph")
    nodes, relations = names_from_graph(graph)
    return _document("near", near_duplicates(nodes, relations), [record])


def _from_env(value, env_name):
    if value:
        return value
    found = os.environ.get(env_name, "")
    if found:
        return found
    raise ValueError(f"required input is missing ({env_name})")


def _cmd_lag(args, read_input):
    repo = _from_env(args.repo, "OTL_GIT_REPO")
    ref = _from_env(args.ref, "OTL_GIT_REF")
    pinned = _from_env(args.sha, "OTL_GIT_SHA")
    result, digest = load_first_parent(repo, ref, pinned)
    record = {"path": repo, "role": "git", "sha256": digest}
    return _document("lag", result, [record], {"pinned": result["pinned"], "ref": ref})


_COMMANDS = {
    "basis": _cmd_basis,
    "collapse": _cmd_collapse,
    "cover": _cmd_cover,
    "cycle": _cmd_cycle,
    "lag": _cmd_lag,
    "near": _cmd_near,
    "spof": _cmd_spof,
    "transitive": _cmd_transitive,
}


def _add_format(parser):
    parser.add_argument("--format", choices=("text", "json"),help="text or json")
    parser.add_argument("--json", action="store_true", help="shorthand for --format json")


def register_commands(parser):
    """Declare graph-specific arguments on the single product CLI."""
    commands = parser.add_subparsers(dest="graph_command", required=True)
    collapse = commands.add_parser("collapse", help="fold mutual or undirected reciprocal edges")
    collapse.add_argument("graph", type=Path,help="graph JSON, or - for stdin")
    collapse.add_argument("directions", type=Path,help="JSON object of relation directions, or - for stdin")
    _add_format(collapse)
    basis = commands.add_parser("basis", help="fundamental cycle basis of the undirected view")
    basis.add_argument("graph", type=Path,help="graph JSON, or - for stdin")
    _add_format(basis)
    cycle = commands.add_parser("cycle", help="shortest simple directed cycle")
    cycle.add_argument("graph", type=Path,help="graph JSON, or - for stdin")
    _add_format(cycle)
    transitive = commands.add_parser("transitive", help="one missing transitive chord")
    transitive.add_argument("graph", type=Path,help="graph JSON, or - for stdin")
    _add_format(transitive)
    spof = commands.add_parser("spof", help="dominators, articulation points, and failure rank")
    spof.add_argument("graph", type=Path,help="graph JSON, or - for stdin")
    spof.add_argument("roots", nargs="*",help="root node ids (default: $OTL_ROOTS, comma-separated)")
    _add_format(spof)
    cover = commands.add_parser("cover", help="minimum set cover, greedy when the instance is large")
    cover.add_argument("cover", type=Path,help="JSON with universe and sets, or - for stdin")
    cover.add_argument("--limit", type=int, default=EXACT_COVER_LIMIT,help="most candidate sets solved exactly; larger instances are greedy (default: %(default)s)")
    _add_format(cover)
    near = commands.add_parser("near", help="report near-duplicate ids without merging them")
    near.add_argument("graph", type=Path,help="graph JSON, or - for stdin")
    _add_format(near)
    lag = commands.add_parser("lag", help="first-parent commits after a pinned sha")
    lag.add_argument("--repo", default="",help="git repository to read (default: $OTL_GIT_REPO)")
    lag.add_argument("--ref", default="",help="branch to walk (default: $OTL_GIT_REF)")
    lag.add_argument("--sha", default="",help="pinned commit SHA (default: $OTL_GIT_SHA)")
    _add_format(lag)
    return commands.choices.values()


def execute(args, read_input):
    """Produce a graph evidence document; root CLI owns dispatch and output."""
    try:
        document = _COMMANDS[args.graph_command](args, read_input)
    except GitInspectionError as error:
        raise ValueError(str(error)) from error
    return _render(document) if _selected_format(args) == "text" else _dump(document)
