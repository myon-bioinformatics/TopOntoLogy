"""taxontoy-relations/1, /2, and /3 profiles, including the properties-key regression."""
import json
import tempfile
import unittest
from pathlib import Path

import _clear_roots
import topontology
from test_series import load_mutant
from test_topontology import ROOT, run_cli

V1 = json.loads((ROOT / "tests/fixtures/relations-v1.json").read_text(encoding="utf-8"))
V1_PROPERTIES = json.loads((ROOT / "tests/fixtures/relations-v1-properties.json").read_text(encoding="utf-8"))
V2 = json.loads((ROOT / "tests/fixtures/relations-v2.json").read_text(encoding="utf-8"))
V3 = json.loads((ROOT / "tests/fixtures/relations-v3.json").read_text(encoding="utf-8"))
CONCEPTS = {"narrower": "hierarchy", "similarTo": "similarity"}
UNKNOWN_SCHEMA = "taxontoy-relations/9"


class RelationTableTests(unittest.TestCase):
    def test_version_2_metadata_is_not_a_profile(self):
        # Shape of TaxOntOy otl-relations.json at the pinned /2 table: profiles
        # sit beside direction, excluded, and properties.
        self.assertEqual(topontology._classes_for_profile(V2, "concepts"), CONCEPTS)
        self.assertEqual(topontology._classes_for_profile(V2, "audit"), {"dependsOn": "dependency"})
        self.assertEqual(topontology._classes_for_profile(V2, "cases"), {"candidate": "hypothesis"})
        for name in ("properties", "direction", "excluded", "schema"):
            with self.assertRaises(ValueError) as raised:
                topontology._classes_for_profile(V2, name)
            self.assertEqual(str(raised.exception), f"unknown profile: {name}")

    def test_version_3_profiles_load(self):
        self.assertEqual(topontology._classes_for_profile(V3, "concepts"), CONCEPTS)
        self.assertEqual(topontology._classes_for_profile(V3, "audit"), {"dependsOn": "dependency"})
        self.assertEqual(topontology._classes_for_profile(V3, "cases"), {"candidate": "hypothesis"})
        for name in ("properties", "direction", "excluded", "schema"):
            with self.assertRaises(ValueError) as raised:
                topontology._classes_for_profile(V3, name)
            self.assertEqual(str(raised.exception), f"unknown profile: {name}")

    def test_version_1_profiles_still_load(self):
        self.assertEqual(topontology._classes_for_profile(V1, "concepts"), CONCEPTS)
        self.assertEqual(topontology._classes_for_profile(V1, "audit"), {"dependsOn": "dependency"})
        for name in ("direction", "excluded", "schema", "properties"):
            with self.assertRaises(ValueError) as raised:
                topontology._classes_for_profile(V1, name)
            self.assertEqual(str(raised.exception), f"unknown profile: {name}")

    def test_version_1_properties_string_map_is_a_profile(self):
        # A flat relation-to-class map is user data. Reserving the key must
        # not hide it. Declaration objects stay metadata.
        self.assertEqual(set(V1_PROPERTIES["properties"]), set(CONCEPTS))
        self.assertEqual(topontology._classes_for_profile(V1_PROPERTIES, "concepts"), CONCEPTS)
        self.assertEqual(topontology._classes_for_profile(V1_PROPERTIES, "properties"), CONCEPTS)

    def test_unknown_relation_schema_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "unknown.json"
            path.write_text(json.dumps({
                "schema": UNKNOWN_SCHEMA,
                "concepts": CONCEPTS,
            }), encoding="utf-8")
            for name in ("concepts", "properties"):
                with self.assertRaises(ValueError) as raised:
                    topontology._classes_for_profile(json.loads(path.read_text(encoding="utf-8")), name)
                self.assertEqual(str(raised.exception), f"unknown relation schema: {UNKNOWN_SCHEMA}")
            other = Path(tmp) / "other.json"
            other.write_text(json.dumps({"schema": "other", "demo": CONCEPTS}), encoding="utf-8")
            self.assertEqual(topontology._classes_for_profile(json.loads(other.read_text(encoding="utf-8")), "demo"), CONCEPTS)

    def test_mixed_properties_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "table.json"
            path.write_text(json.dumps({
                "schema": "taxontoy-relations/2",
                "concepts": CONCEPTS,
                "properties": {
                    "narrower": "hierarchy",
                    "classes": {"hierarchy": {"acyclic": {}}},
                },
            }), encoding="utf-8")
            with self.assertRaises(ValueError) as raised:
                topontology._classes_for_profile(json.loads(path.read_text(encoding="utf-8")), "properties")
            self.assertEqual(
                str(raised.exception),
                "properties mixes reserved metadata with user-defined data",
            )
            code, out, err = run_cli("tests/fixtures/graph.json", "properties", "--classification", str(path))
            self.assertEqual(code, 1)
            self.assertEqual(err, "properties mixes reserved metadata with user-defined data\n")
            self.assertNotIn("Traceback", err)
            self.assertEqual(out, "")

    def test_non_object_acyclic_is_user_data(self):
        table = {"properties": {"classes": {"hierarchy": {"acyclic": "note"}}}}
        self.assertFalse(topontology._class_declares_acyclic(table, "hierarchy"))
        table["properties"]["classes"]["hierarchy"]["acyclic"] = {}
        self.assertTrue(topontology._class_declares_acyclic(table, "hierarchy"))
        self.assertFalse(topontology._class_declares_acyclic(
            {"properties": CONCEPTS}, "hierarchy"))

    def test_unversioned_table_can_name_a_profile_properties(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "table.json"
            path.write_text(json.dumps({"properties": CONCEPTS}), encoding="utf-8")
            self.assertEqual(topontology._classes_for_profile(json.loads(path.read_text(encoding="utf-8")), "properties"), CONCEPTS)

    def test_cli_rejects_properties_and_keeps_concepts(self):
        code, out, err = run_cli(
            "tests/fixtures/graph.json", "properties", "--classification", "tests/fixtures/relations-v2.json")
        self.assertEqual(code, 1)
        self.assertEqual(err, "unknown profile: properties\n")
        self.assertNotIn("Traceback", err)
        self.assertEqual(out, "")
        code, out, err = run_cli(
            "tests/fixtures/graph.json", "concepts", "--classification", "tests/fixtures/relations-v2.json",
            "--format", "json")
        self.assertEqual(code, 0, err)
        body = json.loads(out)
        self.assertEqual(body["classes"]["hierarchy"]["independent_cycles"], 1)
        self.assertEqual(body["classes"]["similarity"]["edges"], 1)
        self.assertEqual(len(body["collapsed_edges"]), 1)
        self.assertEqual(body["unclassified_edges"], 1)
        code, out, err = run_cli(
            "tests/fixtures/graph.json", "concepts", "--classification", "tests/fixtures/relations-v1.json")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["classes"]["hierarchy"]["depth"], 2)
        code, out, err = run_cli(
            "tests/fixtures/graph.json", "direction", "--classification", "tests/fixtures/relations-v1.json")
        self.assertEqual(code, 1)
        self.assertEqual(err, "unknown profile: direction\n")
        self.assertNotIn("Traceback", err)
        code, out, err = run_cli(
            "tests/fixtures/graph.json", "properties", "--classification", "tests/fixtures/relations-v1-properties.json")
        self.assertEqual(code, 0, err)
        body = json.loads(out)
        self.assertEqual(body["classes"]["hierarchy"]["depth"], 2)
        self.assertEqual(len(body["collapsed_edges"]), 1)
        self.assertEqual(body["classes"]["similarity"]["edges"], 1)
        code, out, err = run_cli(
            "tests/fixtures/graph.json", "concepts", "--classification", "tests/fixtures/relations-v1-properties.json")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["classes"]["hierarchy"]["depth"], 2)
        code, out, err = run_cli(
            "tests/fixtures/graph.json", "concepts", "--classification", "tests/fixtures/relations-v3.json")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["classes"]["hierarchy"]["independent_cycles"], 1)
        self.assertEqual(json.loads(out)["classes"]["similarity"]["edges"], 1)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "unknown.json"
            path.write_text(json.dumps({
                "schema": UNKNOWN_SCHEMA,
                "concepts": CONCEPTS,
            }), encoding="utf-8")
            code, out, err = run_cli("tests/fixtures/graph.json", "concepts", "--classification", str(path))
            self.assertEqual(code, 1)
            self.assertEqual(err, f"unknown relation schema: {UNKNOWN_SCHEMA}\n")
            self.assertNotIn("Traceback", err)
            self.assertEqual(out, "")


class PropertiesMutationTests(unittest.TestCase):
    def test_treating_properties_as_a_profile_is_killed(self):
        mutant = load_mutant(
            "if profile in reserved or not isinstance(found, dict):",
            "if not isinstance(found, dict):",
        )
        with self.assertRaises(ValueError):
            topontology._classes_for_profile(V2, "properties")
        leaked = mutant._classes_for_profile(V2, "properties")
        self.assertEqual(set(leaked), {"classes", "relations"})
        self.assertIn("hierarchy", leaked["classes"])
        self.assertNotIn("narrower", leaked)
        self.assertEqual(mutant._classes_for_profile(V2, "direction")["narrower"], "forward")
        self.assertEqual(mutant._classes_for_profile(V1, "concepts"), CONCEPTS)

    def test_unreserved_version_1_properties_is_killed(self):
        mutant = load_mutant(
            '"taxontoy-relations/1": frozenset({"schema", "direction", "excluded", "properties"}),',
            '"taxontoy-relations/1": frozenset({"schema", "direction", "excluded"}),',
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "table.json"
            path.write_text(json.dumps({
                "schema": "taxontoy-relations/1",
                "concepts": CONCEPTS,
                "properties": {"classes": {"hierarchy": {"acyclic": {}}}},
            }), encoding="utf-8")
            with self.assertRaises(ValueError):
                topontology._classes_for_profile(json.loads(path.read_text(encoding="utf-8")), "properties")
            leaked = mutant._classes_for_profile(json.loads(path.read_text(encoding="utf-8")), "properties")
        self.assertIn("classes", leaked)
        self.assertEqual(topontology._classes_for_profile(V1_PROPERTIES, "properties"), CONCEPTS)

    def test_accepting_an_unknown_relation_schema_is_killed(self):
        mutant = load_mutant(
            'raise ValueError(f"unknown relation schema: {schema}")',
            "reserved = ()",
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "unknown.json"
            path.write_text(json.dumps({
                "schema": UNKNOWN_SCHEMA,
                "concepts": CONCEPTS,
            }), encoding="utf-8")
            with self.assertRaises(ValueError) as raised:
                topontology._classes_for_profile(json.loads(path.read_text(encoding="utf-8")), "concepts")
            self.assertIn(UNKNOWN_SCHEMA, str(raised.exception))
            self.assertEqual(mutant._classes_for_profile(json.loads(path.read_text(encoding="utf-8")), "concepts"), CONCEPTS)

    def test_treating_a_string_acyclic_as_a_declaration_is_killed(self):
        mutant = load_mutant(
            'return isinstance(body.get("acyclic"), dict)',
            'return "acyclic" in body',
        )
        table = {"properties": {"classes": {"hierarchy": {"acyclic": "note"}}}}
        self.assertFalse(topontology._class_declares_acyclic(table, "hierarchy"))
        self.assertTrue(mutant._class_declares_acyclic(table, "hierarchy"))

    def test_swallowing_a_properties_profile_is_killed(self):
        mutant = load_mutant(
            '        if role == "profile":\n            return found\n',
            '        if role == "metadata":\n            return found\n',
        )
        self.assertEqual(topontology._classes_for_profile(V1_PROPERTIES, "properties"), CONCEPTS)
        with self.assertRaises(ValueError):
            mutant._classes_for_profile(V1_PROPERTIES, "properties")
        self.assertIn("classes", mutant._classes_for_profile(V2, "properties"))


if __name__ == "__main__":
    unittest.main()
