"""Finite computational topology over F2; bounded, dependency-free references.

A simplex is a nonempty collection of distinct string IDs. Faces are explicit
mathematical cells, not evidence inferred from a directed relation. Only
graph-based constructors and matchings need the canonical ONTO checkout.
"""
from __future__ import annotations

import math
from fractions import Fraction
from itertools import combinations

__all__ = [
    "bottleneck_distance", "clique_complex", "cohomology", "filtration",
    "homology", "mapper", "persistent_homology", "reeb_graph",
    "simplicial_complex", "vietoris_rips", "wasserstein_distance",
    "zigzag_persistence",
]


def _integer(value, minimum):
    if type(value) is not int or value < minimum:
        raise ValueError(f"expected integer >= {minimum}")
    return value


def _number(value):
    if type(value) not in (int, float):
        raise ValueError("expected finite number")
    try:
        result = float(value)
    except OverflowError as error:
        raise ValueError("expected finite number") from error
    if not math.isfinite(result):
        raise ValueError("expected finite number")
    return result


def _simplex(cell):
    if isinstance(cell, (str, bytes)):
        raise ValueError("simplex must be a collection of vertex IDs")
    ids = tuple(cell)
    if not ids or any(not isinstance(n, str) or not n for n in ids):
        raise ValueError("nonempty string vertex IDs required")
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate vertex in simplex")
    return tuple(sorted(ids))


def _sorted(cells):
    return sorted(cells, key=lambda s: (len(s), s))


def _faces(cell, max_size):
    for k in range(1, min(len(cell), max_size) + 1):
        yield from combinations(cell, k)


def _closure(generators, limit, max_size=None):
    _integer(limit, 1)
    result = set()
    for generator in generators:
        cell = _simplex(generator)
        for face in _faces(cell, len(cell) if max_size is None else max_size):
            result.add(face)
            if len(result) > limit:
                raise ValueError("simplex budget exceeded")
    return _sorted(result)


def simplicial_complex(generators, *, max_simplices=2048):
    """Downward closure of maximal or redundant simplices (empty input allowed)."""
    return _closure(generators, max_simplices)


def _onto():
    from onto import Graph
    from ontolib import graph_algorithms
    return Graph, graph_algorithms


def clique_complex(graph, *, max_dimension=2, predicates=None, max_simplices=2048):
    """Flag complex of the simple undirected projection; truncation is explicit.

    All clique faces up to the requested dimension, including isolated vertices.
    No implication that the original graph supplied genuine higher-order faces.
    """
    _integer(max_dimension, 0)
    _, ga = _onto()
    cliques = ga.maximal_cliques(graph, predicates=predicates)
    return _closure(cliques, max_simplices, max_dimension + 1)


def filtration(entries, *, max_simplices=2048):
    """Assign finite births to simplices, fill missing faces at earliest coface birth.

    Input (simplex, birth) pairs must be unique; explicitly later faces are
    rejected rather than silently repaired. Order by birth, dimension, IDs.
    """
    _integer(max_simplices, 1)
    explicit = {}
    for cell, birth in entries:
        cell, birth = _simplex(cell), _number(birth)
        if cell in explicit:
            raise ValueError("duplicate filtration simplex")
        explicit[cell] = birth
    births = {}
    for cell, birth in explicit.items():
        for face in _faces(cell, len(cell)):
            births[face] = min(birth, births.get(face, birth))
            if len(births) > max_simplices:
                raise ValueError("simplex budget exceeded")
    if any(births[cell] != birth for cell, birth in explicit.items()):
        raise ValueError("face born after coface")
    return sorted(births.items(), key=lambda row: (row[1], len(row[0]), row[0]))


def vietoris_rips(points, radius, *, max_dimension=2, max_simplices=2048):
    """Euclidean Rips filtration on finite same-dimensional point vectors.

    Radius is the inclusive maximum edge length (not half the edge length).
    Include through dimension max_dimension; higher deaths are not inferred.
    """
    radius = _number(radius)
    if radius < 0:
        raise ValueError("radius must be nonnegative")
    if len(points) > 256:
        raise ValueError("point budget exceeded")
    graph_type, _ = _onto()
    graph = graph_type()
    vectors = {}
    for node, point in points.items():
        _simplex((node,))
        values = tuple(_number(v) for v in point)
        if not values or (vectors and len(values) != len(next(iter(vectors.values())))):
            raise ValueError("point dimensions must be equal and nonempty")
        vectors[node] = values
        graph.add(node, "Point")
    distances = {}
    for a, b in combinations(sorted(vectors), 2):
        distance = math.dist(vectors[a], vectors[b])
        if not math.isfinite(distance):
            raise ValueError("nonfinite distance")
        if distance <= radius:
            distances[a, b] = distance
            graph.link(a, "near", b)
    cells = clique_complex(graph, max_dimension=max_dimension, max_simplices=max_simplices)
    return sorted(((cell, max((distances[p] for p in combinations(cell, 2)), default=0.0))
                   for cell in cells), key=lambda row: (row[1], len(row[0]), row[0]))


def _bits(value):
    while value:
        bit = value & -value
        yield bit.bit_length() - 1
        value ^= bit


def _xor(values):
    result = 0
    for value in values:
        result ^= value
    return result


def _reduce(value, pivots):
    """Column reduction over F2, retaining original-column coefficients."""
    coefficients = 0
    while value:
        pivot = pivots.get(value.bit_length() - 1)
        if pivot is None:
            break
        value ^= pivot[0]
        coefficients ^= pivot[1]
    return value, coefficients


def _span(columns):
    pivots, kernel = {}, []
    for index, column in enumerate(columns):
        value, coefficients = _reduce(column, pivots)
        coefficients ^= 1 << index
        if value:
            pivots[value.bit_length() - 1] = value, coefficients
        else:
            kernel.append(coefficients)
    return pivots, kernel


def _quotient(cycles, boundaries):
    pivots, _ = _span(boundaries)
    basis = []
    for cycle in cycles:
        value, coefficients = _reduce(cycle, pivots)
        if value:
            index = len(boundaries) + len(basis)
            pivots[value.bit_length() - 1] = value, coefficients ^ (1 << index)
            basis.append(cycle)
    return basis, pivots


def _transpose(columns, rows):
    result = [0] * rows
    for index, column in enumerate(columns):
        for row in _bits(column):
            result[row] |= 1 << index
    return result


def _chain(cells):
    groups = [[] for _ in range(max(map(len, cells), default=0))]
    for cell in cells:
        groups[len(cell) - 1].append(cell)
    boundary = []
    for dimension, group in enumerate(groups):
        if dimension == 0:
            boundary.append([0] * len(group))
        else:
            ids = {cell: index for index, cell in enumerate(groups[dimension - 1])}
            boundary.append([_xor(1 << ids[face] for face in combinations(cell, dimension))
                             for cell in group])
    boundary.append([])
    return groups, boundary


def _homology_spaces(cells, *, dual=False):
    groups, boundary = _chain(cells)
    result = []
    for d, group in enumerate(groups):
        if dual:
            outgoing = _transpose(boundary[d + 1], len(group))
            incoming = _transpose(boundary[d], len(groups[d - 1]) if d else 0)
        else:
            outgoing, incoming = boundary[d], boundary[d + 1]
        _, cycles = _span(outgoing)
        basis, pivots = _quotient(cycles, incoming)
        result.append((group, basis, pivots, len(incoming)))
    return result


def _describe(cells, dual):
    spaces = _homology_spaces(cells, dual=dual)
    counts = [len(group) for group, *_ in spaces]
    return {"field": 2, "betti": [len(basis) for _, basis, _, _ in spaces],
            "simplex_counts": counts,
            "euler": sum((-1)**d * n for d, n in enumerate(counts)),
            "representatives": [[[group[i] for i in _bits(v)] for v in basis]
                                for group, basis, _, _ in spaces]}


def homology(generators, *, max_simplices=2048):
    """Betti numbers, Euler characteristic, and representative cycles over F2."""
    return _describe(simplicial_complex(generators, max_simplices=max_simplices), False)


def cohomology(generators, *, max_simplices=2048):
    """Cocycle representatives, using transposed boundary maps over F2."""
    return _describe(simplicial_complex(generators, max_simplices=max_simplices), True)


def persistent_homology(entries, *, max_simplices=2048):
    """Exact standard column reduction; half-open intervals, None = essential.

    Zero-lifetime intervals are omitted. All dimensions present in the supplied
    complex are reported, including top-dimensional features that may die if
    additional higher-dimensional cells are subsequently supplied.
    """
    rows = filtration(entries, max_simplices=max_simplices)
    indices = {cell: index for index, (cell, _) in enumerate(rows)}
    pivots, births, pairs = {}, [], {}
    for index, (cell, _) in enumerate(rows):
        column = _xor(1 << indices[face] for face in combinations(cell, len(cell) - 1)) if len(cell) > 1 else 0
        value, _ = _reduce(column, pivots)
        if value:
            low = value.bit_length() - 1
            pivots[low] = value, 0
            pairs[low] = index
        else:
            births.append(index)
    result = []
    for index in births:
        cell, birth = rows[index]
        death = rows[pairs[index]][1] if index in pairs else None
        if death != birth:
            result.append({"dimension": len(cell) - 1, "birth": birth, "death": death})
    return result


def _inclusion(source, target):
    cells, basis, _, _ = source
    target_cells, _, target_pivots, boundary_count = target
    indices = {cell: i for i, cell in enumerate(target_cells)}
    result = []
    for vector in basis:
        image = _xor(1 << indices[cells[i]] for i in _bits(vector))
        remainder, coefficients = _reduce(image, target_pivots)
        assert not remainder, "inclusion must map cycles to cycles"
        result.append(coefficients >> boundary_count)
    return result


def _generalized_rank(dimensions, arrows, start, stop):
    """Rank of limit -> colimit on an inclusive interval of a type-A module."""
    offsets, width = {}, 0
    for t in range(start, stop + 1):
        offsets[t] = width
        width += dimensions[t]
    equations, relations = [], []
    for t in range(start, stop):
        source, target, columns = arrows[t]
        i, j = offsets[source], offsets[target]
        equations.extend((row << i) ^ (1 << (j + k))
                         for k, row in enumerate(_transpose(columns, dimensions[target])))
        relations.extend((1 << (i + k)) ^ (column << j) for k, column in enumerate(columns))
    _, limit = _span(_transpose(equations, width))
    first_mask = (1 << dimensions[start]) - 1
    base = len(_span(relations)[0])
    return len(_span(relations + [v & first_mask for v in limit])[0]) - base


def zigzag_persistence(snapshots, *, max_dimension=2, max_simplices=512, max_steps=12):
    """Exact small type-A zigzag barcode over F2, via generalized ranks.

    Each neighboring pair must be comparable by inclusion. For incomparable
    observations explicitly insert their intersection or union as a new
    snapshot; this choice is not inferred. Endpoints are inclusive indices,
    not continuous times. Rank inversion recovers interval multiplicities,
    including across backwards arrows; Betti counts alone do not suffice.
    """
    _integer(max_dimension, 0)
    _integer(max_steps, 1)
    complexes = []
    for snapshot in snapshots:
        complexes.append(simplicial_complex(snapshot, max_simplices=max_simplices))
        if len(complexes) > max_steps:
            raise ValueError("zigzag step budget exceeded")
    if not complexes:
        raise ValueError("zigzag requires at least one snapshot")
    directions = []
    for a, b in zip(complexes, complexes[1:]):
        left, right = set(a), set(b)
        if left <= right:
            directions.append(True)
        elif right <= left:
            directions.append(False)
        else:
            raise ValueError("neighboring complexes must be comparable by inclusion")
    all_spaces = [_homology_spaces(cells) for cells in complexes]
    empty = ([], [], {}, 0)
    size = len(complexes)
    result = []
    for d in range(min(max_dimension + 1, max(map(len, all_spaces)))):
        spaces = [row[d] if d < len(row) else empty for row in all_spaces]
        dimensions = [len(row[1]) for row in spaces]
        arrows = []
        for t, forward in enumerate(directions):
            a, b = (t, t + 1) if forward else (t + 1, t)
            arrows.append((a, b, _inclusion(spaces[a], spaces[b])))
        ranks = {(i, j): _generalized_rank(dimensions, arrows, i, j)
                 for i in range(size) for j in range(i, size)}
        for (i, j), rank in ranks.items():
            multiplicity = rank - ranks.get((i - 1, j), 0) - ranks.get((i, j + 1), 0) + ranks.get((i - 1, j + 1), 0)
            assert multiplicity >= 0, "invalid interval multiplicity"
            result.extend({"dimension": d, "start": i, "end": j} for _ in range(multiplicity))
    return result


def _diagram(entries):
    finite, essential = [], []
    for birth, death in entries:
        birth = Fraction(_number(birth))
        if death is None:
            essential.append(birth)
        else:
            death = Fraction(_number(death))
            if death < birth:
                raise ValueError("death precedes birth")
            finite.append((birth, death))
    return finite, sorted(essential)


def _distances(left, right, max_points):
    _integer(max_points, 1)
    a, ae = _diagram(left)
    b, be = _diagram(right)
    n, m = len(a), len(b)
    if n + m + len(ae) + len(be) > max_points:
        raise ValueError("diagram point budget exceeded")
    if len(ae) != len(be):
        return None, []
    essential = [abs(x - y) for x, y in zip(ae, be)]
    matrix = []
    for i in range(n + m):
        row = []
        for j in range(n + m):
            if i < n and j < m:
                value = max(abs(a[i][0] - b[j][0]), abs(a[i][1] - b[j][1]))
            elif i < n:
                value = (a[i][1] - a[i][0]) / 2
            elif j < m:
                value = (b[j][1] - b[j][0]) / 2
            else:
                value = Fraction(0)
            row.append(value)
        matrix.append(row)
    return matrix, essential


def _matching_graph(matrix, threshold=None):
    graph_type, ga = _onto()
    graph = graph_type()
    size = len(matrix)
    left, right = [f"L{i}" for i in range(size)], [f"R{i}" for i in range(size)]
    for node in left + right:
        graph.add(node, "Match")
    values = {}
    for i, row in enumerate(matrix):
        for j, value in enumerate(row):
            if threshold is None or value <= threshold:
                edge = left[i], "match", right[j]
                graph.link(*edge)
                values[edge] = value
    return graph, ga, left, values


def bottleneck_distance(left, right, *, max_points=64):
    """One-dimensional diagram matching with L-infinity ground cost.

    Match essential bars by sorted birth; incompatible essential counts = inf.
    Diagonal copies permit unmatched finite bars. ONTO supplies exact matching.
    """
    matrix, essential = _distances(left, right, max_points)
    if matrix is None:
        return math.inf
    answer = max(essential, default=Fraction(0))
    if matrix:
        costs = sorted({v for row in matrix for v in row})
        lo, hi = 0, len(costs) - 1
        while lo < hi:
            mid = (lo + hi) // 2
            graph, ga, a, _ = _matching_graph(matrix, costs[mid])
            if ga.hopcroft_karp(graph, left=a)["cardinality"] == len(matrix):
                hi = mid
            else:
                lo = mid + 1
        answer = max(answer, costs[lo])
    return float(answer)


def wasserstein_distance(left, right, *, order=2, max_points=64):
    """p-Wasserstein (integer 1 <= p <= 16), L-infinity ground cost.

    Rational costs from finite float inputs are lifted to exact integer weights
    for ONTO's min-cost maximum matching. Only the final root is rounded.
    """
    _integer(order, 1)
    if order > 16:
        raise ValueError("Wasserstein order budget exceeded")
    matrix, essential = _distances(left, right, max_points)
    if matrix is None:
        return math.inf
    selected = list(essential)
    if matrix:
        graph, ga, a, values = _matching_graph(matrix)
        powers = {edge: value**order for edge, value in values.items()}
        denominator = max(v.denominator for v in powers.values())
        # All denominators are powers of two.
        costs = {edge: int(value * denominator) for edge, value in powers.items()}
        match = ga.weighted_bipartite_matching(graph, costs=costs, left=a)
        assert match["cardinality"] == len(matrix), "padded diagrams must admit a full matching"
        selected.extend(values[edge] for edge in match["edges"])
    scale = max(selected, default=Fraction(0))
    if not scale:
        return 0.0
    return float(scale) * math.fsum(float((v / scale)**order) for v in selected)**(1 / order)


def _components(items, edges):
    graph_type, ga = _onto()
    graph = graph_type()
    ids = {item: str(index) for index, item in enumerate(items)}
    for node in ids.values():
        graph.add(node, "Cell")
    for a, b in edges:
        graph.link(ids[a], "incident", ids[b])
    reverse = {v: k for k, v in ids.items()}
    return [[reverse[n] for n in group] for group in ga.weakly_connected_components(graph)]


def _values(vertices, values):
    if set(vertices) != set(values):
        raise ValueError("scalar values must cover exactly the vertices")
    return {node: _number(value) for node, value in values.items()}


def mapper(graph, values, cover, *, predicates=None, max_simplices=2048):
    """Graph Mapper: connected components of each interval pullback, then nerve.

    Intervals are closed and must cover all vertices. Clusters come from ONTO
    weak connectivity on the selected induced subgraphs. The nerve includes
    higher simplices only when there is an actual common member, not merely
    pairwise overlap. Return full membership as evidence.
    """
    graph.validate()
    values = _values(graph.nodes, values)
    if isinstance(predicates, (str, bytes)):
        raise ValueError("predicates must be a collection")
    allowed = None if predicates is None else set(predicates)
    edges = [(s, t) for s, p, t in graph.edges if allowed is None or p in allowed]
    memberships = {n: [] for n in graph.nodes}
    nodes = []
    for i, (lo, hi) in enumerate(cover):
        lo, hi = _number(lo), _number(hi)
        if lo > hi:
            raise ValueError("invalid cover interval")
        items = [n for n, value in values.items() if lo <= value <= hi]
        inside = set(items)
        groups = _components(items, [(s, t) for s, t in edges if s in inside and t in inside])
        for group in groups:
            token = str(len(nodes))
            nodes.append({"id": token, "cover": i, "interval": [lo, hi], "members": group})
            for n in group:
                memberships[n].append(token)
    if any(not groups for groups in memberships.values()):
        raise ValueError("cover misses vertices")
    nerve = simplicial_complex(memberships.values(), max_simplices=max_simplices)
    return {"nodes": nodes, "simplices": nerve,
            "edges": [{"source": cell[0], "target": cell[1]} for cell in nerve if len(cell) == 2]}


def reeb_graph(generators, values, *, max_simplices=2048):
    """Exact Reeb multigraph of a finite simplicial complex with a PL scalar.

    Critical levels are vertex values. Slice pieces of simplices are convex;
    components are obtained by incidence across active faces. An open slab
    between adjacent levels has constant active faces and joins its endpoint
    components. Preserve parallel slab edges and plateau components.
    """
    cells = simplicial_complex(generators, max_simplices=max_simplices)
    scalar = _values([s[0] for s in cells if len(s) == 1], values)
    levels = sorted(set(scalar.values()))
    ranges = {cell: (min(scalar[n] for n in cell), max(scalar[n] for n in cell))
              for cell in cells}

    def slice_components(lo, hi):
        active = [cell for cell in cells if ranges[cell][0] <= lo <= hi <= ranges[cell][1]]
        selected = set(active)
        incidence = [(cell, face) for cell in active if len(cell) > 1
                     for face in combinations(cell, len(cell) - 1) if face in selected]
        return _components(active, incidence)

    nodes, owners, edges = [], [], []
    for level in levels:
        membership = {}
        for group in slice_components(level, level):
            token = str(len(nodes))
            nodes.append({"id": token, "level": level, "simplices": group})
            membership.update({cell: token for cell in group})
        owners.append(membership)
    for i, (lo, hi) in enumerate(zip(levels, levels[1:])):
        for group in slice_components(lo, hi):
            a = {owners[i][cell] for cell in group}
            b = {owners[i + 1][cell] for cell in group}
            assert len(a) == len(b) == 1, "slab has unique endpoint components"
            edges.append({"source": next(iter(a)), "target": next(iter(b)),
                          "interval": [lo, hi], "simplices": group})
    return {"nodes": nodes, "edges": edges}
