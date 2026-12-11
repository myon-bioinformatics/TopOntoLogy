"""Independent finite-complex oracles and cross-repository topology checks."""
import math, random, unittest
from itertools import combinations, permutations

import _clear_roots
import topontology  # resolves the canonical ONTO checkout for isolated test execution
from onto import Graph
from ontolib import graph_algorithms as ga
from topolib import topology as t


def graph(nodes, edges):
    g = Graph()
    for n in nodes:
        g.add(n, "Point")
    for a, b in edges:
        g.link(a, "r", b)
    return g


def bars(rows, dimension):
    return sorted((r["birth"], r["death"] if r["death"] is not None else math.inf)
                  for r in rows if r["dimension"] == dimension)


class ComplexTests(unittest.TestCase):
    def test_triangle_and_tetrahedron(self):
        circle = list(combinations("abc", 2))
        sphere = list(combinations("abcd", 3))
        fixtures = [(circle, [1, 1], 0), ([tuple("abc")], [1, 0, 0], 1),
                    (sphere, [1, 0, 1], 2), ([tuple("abcd")], [1, 0, 0, 0], 1),
                    ([("a",), ("b",)], [2], 2), ([], [], 0)]
        for cells, expected, euler in fixtures:
            for compute in (t.homology, t.cohomology):
                r = compute(cells)
                self.assertEqual(r["betti"], expected)
                self.assertEqual(r["euler"], euler)
                self.assertEqual(sum((-1)**d * n for d, n in enumerate(expected)), euler)
                self.assertEqual([len(v) for v in r["representatives"]], expected)
        self.assertEqual(t.homology(circle)["representatives"][1],
                         [[("a", "b"), ("a", "c"), ("b", "c")]])
        self.assertEqual(t.simplicial_complex([["b", "a"], ["a"]]), [("a",), ("b",), ("a", "b")])

    def test_chain_boundary_and_cocycle_oracles(self):
        cells = t.simplicial_complex(list(combinations("abcde", 3)))
        groups, columns = t._chain(cells)
        for d in range(1, len(groups)):
            for col in columns[d]:
                self.assertEqual(t._xor(columns[d-1][i] for i in t._bits(col)), 0)
        for d, reps in enumerate(t.cohomology(cells)["representatives"]):
            for rep in reps:
                for larger in (groups[d+1] if d+1 < len(groups) else []):
                    self.assertEqual(sum(face in rep for face in combinations(larger, d+1)) % 2, 0)

    def test_cliques_and_rips(self):
        g = graph("abcd", [("a","b"), ("b","c"), ("c","a")])
        before = list(g.edges)
        self.assertEqual(t.homology(t.clique_complex(g, max_dimension=1))["betti"], [2,1])
        self.assertEqual(t.homology(t.clique_complex(g))["betti"], [2,0,0])
        self.assertEqual(t.homology(t.clique_complex(g, predicates=[]))["betti"], [4])
        self.assertEqual(g.edges, before)
        self.assertEqual(t.homology(t.clique_complex(g))["betti"][0], len(ga.weakly_connected_components(g)))
        square = {"a": (0,0), "b": (1,0), "c": (1,1), "d": (0,1)}
        rows = t.vietoris_rips(square, 2, max_dimension=3)
        self.assertEqual(bars(t.persistent_homology(rows), 1), [(1, math.sqrt(2))])
        # Inclusive radius: side edges survive, diagonals must be excluded.
        self.assertEqual(t.vietoris_rips(square, 1, max_dimension=3),
                         [((n,), 0) for n in "abcd"] +
                         [(e, 1) for e in (("a", "b"), ("a", "d"), ("b", "c"), ("c", "d"))])
        self.assertEqual(t.vietoris_rips({}, 0), [])
        self.assertEqual(t.vietoris_rips({"a": [0]}, 0), [(("a",), 0)])
        for points, radius in (({"a": []},1), ({"a":[0],"b":[0,1]},1),
                                ({"a":[0]},-1), ({str(i): [0] for i in range(257)},1),
                                ({"a":[-1e308],"b":[1e308]},1)):
            with self.assertRaises(ValueError):
                t.vietoris_rips(points, radius)

    def test_invalid_and_budget(self):
        for cells in ([()], [["a","a"]], [[0]], [[None]], [[""]], ["a"]):
            with self.assertRaises(ValueError):
                t.simplicial_complex(cells)
        for limit in (0, True, 1):
            with self.assertRaises(ValueError):
                t.simplicial_complex([("a","b")], max_simplices=limit)
        for value in (True, "1", math.nan, math.inf, 10**1000):
            with self.assertRaises(ValueError):
                t.filtration([(("a",), value)])
        with self.assertRaises(ValueError):
            t.clique_complex(graph("a", []), max_dimension=-1)
        with self.assertRaises(ValueError):
            t.filtration([(("a",),0), (("a",),1)])
        with self.assertRaises(ValueError):
            t.filtration([(("a",),2), (("a","b"),1)])
        with self.assertRaises(ValueError):
            t.filtration([(("a","b"),1)], max_simplices=1)


class PersistenceTests(unittest.TestCase):
    def test_filtration_triangle(self):
        rows = [((n,),0) for n in "abc"] + [(e,1) for e in combinations("abc",2)] + [("abc",2)]
        # Strings are deliberately not simplex shorthand.
        with self.assertRaises(ValueError):
            t.persistent_homology(rows)
        rows[-1] = (tuple("abc"),2)
        result = t.persistent_homology(reversed(rows))
        self.assertEqual(bars(result,0), [(0,1),(0,1),(0,math.inf)])
        self.assertEqual(bars(result,1), [(1,2)])
        self.assertEqual(t.persistent_homology([]), [])
        self.assertEqual(bars(t.persistent_homology([(("a","b"),1)]),0), [(1,math.inf)])
        for time in (0,1,2):
            closed = [cell for cell, birth in rows if birth <= time]
            expected = t.homology(closed)["betti"]
            for d, count in enumerate(expected):
                self.assertEqual(sum(b<=time<e for b,e in bars(result,d)), count)

    def test_zigzag_exact_intervals(self):
        circle = list(combinations("abc",2))
        rows = t.zigzag_persistence([circle, [tuple("abc")], circle])
        self.assertEqual([(r["start"],r["end"]) for r in rows if r["dimension"]==1], [(0,0),(2,2)])
        singleton = [[("a",)], [("a",),("b",)], [("b",)], [("a",),("b",)], [("a",)]]
        rows = t.zigzag_persistence(singleton)
        self.assertEqual([(r["start"],r["end"]) for r in rows if r["dimension"]==0],
                         [(0,1),(1,3),(3,4)])
        for step, cells in enumerate(singleton):
            self.assertEqual(sum(r["start"]<=step<=r["end"] for r in rows),t.homology(cells)["betti"][0])
        self.assertEqual(t.zigzag_persistence([[], [("a",)], []]),
                         [{"dimension":0,"start":1,"end":1}])
        self.assertEqual(t.zigzag_persistence([[]]), [])
        for rows, kwargs in (([],{}), ([[("a",)],[("b",)]],{}),
                             ([[],[]],{"max_steps":1}), ([[]],{"max_dimension":-1})):
            with self.assertRaises(ValueError):
                t.zigzag_persistence(rows, **kwargs)

    def test_generalized_rank_direct_sum_of_intervals(self):
        # A type-A representation assembled independently as a direct sum
        # of interval modules. Random basis permutations at each index and
        # arrow orientation must not change the number of bars containing I.
        rng = random.Random(2026)
        for _ in range(12):
            n = 5
            intervals = []
            for _ in range(8):
                a = rng.randrange(n)
                intervals.append((a, rng.randrange(a, n)))
            basis = [[k for k, (a,b) in enumerate(intervals) if a<=i<=b]
                     for i in range(n)]
            for row in basis:
                rng.shuffle(row)
            arrows = []
            for i in range(n-1):
                a,b = (i,i+1) if rng.randrange(2) else (i+1,i)
                columns = [1 << basis[b].index(k) if k in basis[b] else 0 for k in basis[a]]
                arrows.append((a,b,columns))
            for i in range(n):
                for j in range(i,n):
                    expected = sum(a<=i<=j<=b for a,b in intervals)
                    self.assertEqual(t._generalized_rank([len(v) for v in basis],arrows,i,j),expected)

    def test_monotone_zigzag_matches_ordinary_barcode(self):
        rows = [((n,),0) for n in "abc"] + [(e,1) for e in combinations("abc",2)] + [(tuple("abc"),2)]
        expected = sorted((r["dimension"],r["birth"],2 if r["death"] is None else r["death"]-1)
                          for r in t.persistent_homology(rows))
        snapshots = [[s for s,b in rows if b<=i] for i in range(3)]
        got = sorted((r["dimension"],r["start"],r["end"]) for r in t.zigzag_persistence(snapshots))
        self.assertEqual(got,expected)


class DescriptorTests(unittest.TestCase):
    def test_distances_exhaustive_matching_oracle(self):
        fixtures = [([],[]), ([(0,4)],[]), ([(0,4)],[(1,5)]),
                    ([(0,4),(2,3)],[(1,5)]), ([(0,1)],[(10,11)]),
                    ([(0,0)],[(0,0)])]
        for a,b in fixtures:
            n,m=len(a),len(b)
            def cost(i,j):
                if i<n and j<m:
                    return max(abs(a[i][0]-b[j][0]),abs(a[i][1]-b[j][1]))
                if i<n:
                    return (a[i][1]-a[i][0])/2
                if j<m:
                    return (b[j][1]-b[j][0])/2
                return 0
            candidates = [[cost(i,j) for i,j in enumerate(p)] for p in permutations(range(n+m))]
            self.assertEqual(t.bottleneck_distance(a,b),min(max(row,default=0) for row in candidates))
            for order in (1,2,3):
                expected = min(sum(v**order for v in row) for row in candidates)**(1/order)
                self.assertAlmostEqual(t.wasserstein_distance(a,b,order=order), expected)
        self.assertEqual(t.bottleneck_distance([(0,None),(5,None)],[(4,None),(1,None)]),1)
        self.assertAlmostEqual(t.wasserstein_distance([(0,None),(5,None)],[(4,None),(1,None)]),math.sqrt(2))
        self.assertEqual(t.bottleneck_distance([(0,None)],[]),math.inf)
        self.assertEqual(t.wasserstein_distance([],[(0,None)]),math.inf)
        for kwargs in ({"order":0},{"order":17},{"max_points":0},{"max_points":1}):
            with self.assertRaises(ValueError):
                t.wasserstein_distance([(0,1)],[(0,1)],**kwargs)
        with self.assertRaises(ValueError):
            t.bottleneck_distance([(1,0)],[])

    def test_mapper_and_reeb(self):
        g = graph("abc", [("a","b"),("b","c")])
        r = t.mapper(g, {"a":0,"b":1,"c":2}, [(0,1),(1,2)])
        self.assertEqual([n["members"] for n in r["nodes"]], [["a","b"],["b","c"]])
        self.assertEqual(r["edges"],[{"source":"0","target":"1"}])
        self.assertEqual(t.mapper(g, {"a":0,"b":1,"c":2},[(0,2)],predicates=[])["simplices"],
                         [("0",),("1",),("2",)])
        r = t.mapper(graph("a",[]),{"a":0},[(0,0),(0,1),(-1,0)])
        self.assertIn(("0","1","2"),r["simplices"])
        self.assertEqual(t.mapper(graph("",[]),{},[])["nodes"],[])
        for values,cover,kwargs in (({"a":0},[(0,2)],{}),
                                    ({"a":0,"b":1,"c":2},[(0,1)],{}),
                                    ({"a":0,"b":1,"c":2},[(2,1)],{}),
                                    ({"a":0,"b":1,"c":2},[(0,2)],{"predicates":"r"})):
            with self.assertRaises(ValueError):
                t.mapper(g,values,cover,**kwargs)
        r = t.reeb_graph(list(combinations("abc",2)),{"a":0,"b":1,"c":2})
        self.assertEqual((len(r["nodes"]),len(r["edges"])),(4,4))
        # At intermediate level b, the ac edge crosses independently.
        filled = t.reeb_graph([tuple("abc")],{"a":0,"b":1,"c":2})
        self.assertEqual((len(filled["nodes"]),len(filled["edges"])),(3,2))
        self.assertEqual(len(t.reeb_graph([("a","b")],{"a":1,"b":1})["nodes"]),1)
        self.assertEqual(t.reeb_graph([],{}),{"nodes":[],"edges":[]})
        with self.assertRaises(ValueError):
            t.reeb_graph([("a",)],{})
        self.assertEqual(g.edges,[("a","r","b"),("b","r","c")])
