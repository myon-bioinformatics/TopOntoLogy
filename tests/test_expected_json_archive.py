"""Regression contract for the CCCC-backed expected JSON pilot."""

import hashlib, io, json, shutil, sys, tempfile, unittest, zlib
from contextlib import redirect_stdout
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

from topolib import load_cli_args

ROOT = Path(__file__).resolve().parents[1]
cli_args = load_cli_args()
expected_json = cli_args.load_vendored("topontology_expected_json", ROOT / "scripts/expected_json.py")
ARCHIVE, EXPECTED_NAMES = expected_json.ARCHIVE, expected_json.EXPECTED_NAMES
read_expected_bytes, read_expected_json = expected_json.read_expected_bytes, expected_json.read_expected_json


class ExpectedJsonArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name) / "archive"
        shutil.copytree(ARCHIVE, self.directory)
        self.path = self.directory / "manifest.json"
        self.manifest = json.loads(self.path.read_bytes())
        self.ccz = self.directory / self.manifest["file"]["name"]

    def write_manifest(self):
        self.path.write_text(json.dumps(self.manifest), encoding="utf-8")

    def test_every_archived_original_matches_receipt_and_git_blob(self):
        self.assertFalse(list(ARCHIVE.parent.glob("*.json")), "loose duplicate golden files")
        self.assertEqual({row["name"] for row in self.manifest["members"]}, EXPECTED_NAMES)
        cccc = cli_args.load_vendored("topontology_cacherecycle", ROOT / "vendor/cacherecycle.py")
        original_restore = cccc.BinaryCache.restore_verified
        with patch.object(cccc.BinaryCache, "restore_verified", autospec=True, side_effect=original_restore) as restore, \
                patch.object(cccc, "archive_read_many", wraps=cccc.archive_read_many) as scan:
            golden = expected_json.read_expected_many(EXPECTED_NAMES, directory=self.directory)
        self.assertEqual(restore.call_count, 1)
        self.assertEqual(scan.call_count, 1)
        self.assertEqual(set(golden), EXPECTED_NAMES)
        for row in self.manifest["members"]:
            with self.subTest(name=row["name"]):
                data = golden[row["name"]]
                self.assertEqual(len(data), row["bytes"])
                self.assertEqual(hashlib.sha256(data).hexdigest(), row["sha256"])
                self.assertEqual(hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest(), row["git_blob_sha"])
                self.assertIsNotNone(json.loads(data))
        self.assertEqual(read_expected_bytes("summary.json", directory=self.directory), golden["summary.json"])
        self.assertEqual(read_expected_json("summary.json", directory=self.directory), golden["summary.json"].decode("utf-8"))
        self.assertEqual(sum(row["bytes"] for row in self.manifest["members"]),
                         sum(len(golden[name]) for name in EXPECTED_NAMES))

    def test_batch_selection_and_no_stale_result(self):
        for names, error in (((), ValueError), (("summary.json", "summary.json"), ValueError),
                             (("unknown.json",), KeyError), ("summary.json", TypeError)):
            with self.subTest(names=names), self.assertRaises(error):
                expected_json.read_expected_many(names, directory=self.directory)
        before = expected_json.read_expected_many(EXPECTED_NAMES, directory=self.directory)
        self.assertEqual(set(before), EXPECTED_NAMES)
        self.ccz.write_bytes(self.ccz.read_bytes()[:-1])
        with self.assertRaises(ValueError):
            expected_json.read_expected_many(EXPECTED_NAMES, directory=self.directory)

    def test_exactly_one_ccz_open_without_temporary_tar(self):
        cccc = cli_args.load_vendored("topontology_cacherecycle", ROOT / "vendor/cacherecycle.py")
        opens = []
        original_open = Path.open
        def observe(path, mode="r", *args, **kwargs):
            if path == self.ccz and mode == "rb":
                opens.append(path)
            return original_open(path, mode, *args, **kwargs)
        originals = expected_json.read_expected_many(EXPECTED_NAMES)
        with patch.object(Path, "open", observe), \
                patch.object(tempfile, "TemporaryDirectory", side_effect=AssertionError("temporary TAR")), \
                patch.object(cccc, "archive_read_many", wraps=cccc.archive_read_many) as scan:
            self.assertEqual(expected_json.read_expected_many(EXPECTED_NAMES, directory=self.directory),
                             originals)
        self.assertEqual(opens, [self.ccz])
        self.assertEqual(scan.call_count, 1)
        self.assertIsInstance(scan.call_args.args[0], bytes)
        self.assertEqual(scan.call_args.kwargs["max_total_bytes"], expected_json.MAX_BYTES)

    def test_verified_frame_snapshot_survives_replacement(self):
        cccc = cli_args.load_vendored("topontology_cacherecycle", ROOT / "vendor/cacherecycle.py")
        archive = self.manifest["archive"]
        frame = self.ccz.read_bytes()
        payload = cccc.BinaryCache(self.directory).restore_verified(
            archive["sha256"], sha256=archive["sha256"], size=archive["bytes"])
        # Test-only second valid CCZ1 encoding of the exact same TAR.
        alternate = frame[:76] + zlib.compress(payload, level=1)
        self.assertNotEqual(frame, alternate)
        verify, inflate = cccc.verify_stream, cccc.inflate_verified
        observed = []
        def swap(source, **kwargs):
            receipt = verify(source, **kwargs)
            self.ccz.write_bytes(alternate)
            return receipt
        def observe(source, destination, **kwargs):
            position = source.tell()
            observed.append(hashlib.sha256(source.read()).hexdigest())
            source.seek(position)
            return inflate(source, destination, **kwargs)
        originals = expected_json.read_expected_many(EXPECTED_NAMES)
        with patch.object(cccc, "verify_stream", side_effect=swap), \
                patch.object(cccc, "inflate_verified", side_effect=observe):
            self.assertEqual(expected_json.read_expected_many(EXPECTED_NAMES, directory=self.directory),
                             originals)
        self.assertEqual(observed, [hashlib.sha256(frame[76:]).hexdigest()])
        self.assertEqual(self.ccz.read_bytes(), alternate)
        with self.assertRaises(cccc.IntegrityError):
            expected_json.read_expected_many(EXPECTED_NAMES, directory=self.directory)
        self.assertEqual(self.ccz.read_bytes(), alternate)

    def test_outer_receipt_rejected_before_inflation(self):
        cccc = cli_args.load_vendored("topontology_cacherecycle", ROOT / "vendor/cacherecycle.py")
        self.manifest["file"]["sha256"] = "0" * 64
        self.write_manifest()
        with patch.object(cccc, "inflate_verified", side_effect=AssertionError("unverified input")):
            with self.assertRaisesRegex(cccc.IntegrityError, "sha256 mismatch"):
                expected_json.read_expected_many(EXPECTED_NAMES, directory=self.directory)

    def test_two_storage_files_including_manifest(self):
        self.assertEqual({p.name for p in self.directory.iterdir()}, {"manifest.json", self.ccz.name})
        self.assertEqual(self.ccz.stat().st_size, self.manifest["file"]["bytes"])
        total = self.ccz.stat().st_size + self.path.stat().st_size
        self.assertLess(total, sum(row["bytes"] for row in self.manifest["members"]))

    def test_extra_storage_entries_are_rejected(self):
        for name, is_directory in (("leftover.ccz", False), ("summary.json", False), ("nested", True)):
            with self.subTest(name=name):
                directory = self.directory.parent / ("extra-" + name)
                shutil.copytree(ARCHIVE, directory)
                entry = directory / name
                if is_directory:
                    entry.mkdir()
                else:
                    entry.write_bytes(b"{}\n")
                with self.assertRaisesRegex(ValueError, "storage files"):
                    read_expected_bytes("summary.json", directory=directory)

    def test_unknown_name_does_not_fall_back(self):
        (self.directory.parent / "unknown.json").write_text("{}", encoding="utf-8")
        for name in ("unknown.json", "../summary.json", "hierarchy.mmd"):
            with self.subTest(name=name), self.assertRaises(KeyError):
                read_expected_bytes(name, directory=self.directory)

    def test_missing_archive_does_not_fall_back_to_loose_json(self):
        (self.directory.parent / "summary.json").write_text("{}", encoding="utf-8")
        self.ccz.unlink()  # private copy only
        with self.assertRaises(KeyError):
            read_expected_bytes("summary.json", directory=self.directory)

    def test_missing_manifest(self):
        self.path.unlink()  # private copy only
        with self.assertRaises(FileNotFoundError):
            read_expected_bytes("summary.json", directory=self.directory)

    def test_manifest_must_be_a_regular_file(self):
        for kind in ("symlink", "directory"):
            with self.subTest(kind=kind):
                directory = self.directory.parent / ("manifest-" + kind)
                shutil.copytree(ARCHIVE, directory)
                manifest = directory / "manifest.json"
                manifest.unlink()  # private copy only
                if kind == "symlink":
                    manifest.symlink_to(ARCHIVE / "manifest.json")
                else:
                    manifest.mkdir()
                with self.assertRaisesRegex(ValueError, "manifest is not a regular file"):
                    read_expected_bytes("summary.json", directory=directory)

    def test_corrupt_ccz(self):
        data = bytearray(self.ccz.read_bytes())
        data[-1] ^= 1
        self.ccz.write_bytes(data)
        with self.assertRaisesRegex(ValueError, "sha256 mismatch"):
            read_expected_bytes("summary.json", directory=self.directory)

    def test_truncated_ccz_even_with_updated_outer_receipt(self):
        data = self.ccz.read_bytes()[:-1]
        self.ccz.write_bytes(data)
        self.manifest["file"].update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
        self.write_manifest()
        with self.assertRaises(ValueError):
            read_expected_bytes("summary.json", directory=self.directory)

    def test_bad_archive_size(self):
        self.manifest["archive"]["bytes"] -= 1
        self.write_manifest()
        with self.assertRaisesRegex(ValueError, "checkpoint size"):
            read_expected_bytes("summary.json", directory=self.directory)

    def test_bad_filename(self):
        self.manifest["file"]["name"] = "../summary.json"
        self.write_manifest()
        with self.assertRaisesRegex(ValueError, "filename"):
            read_expected_bytes("summary.json", directory=self.directory)

    def test_wrong_schema(self):
        self.manifest["schema"] = "unsupported"
        self.write_manifest()
        with self.assertRaisesRegex(ValueError, "manifest"):
            read_expected_bytes("summary.json", directory=self.directory)

    def test_missing_duplicate_and_unexpected_members(self):
        original = self.manifest["members"][:]
        variants = [original[:-1], original[:-1] + [original[0]],
                    original[:-1] + [dict(original[-1], name="extra.json")]]
        for rows in variants:
            with self.subTest(rows=len(rows)):
                self.manifest["members"] = rows
                self.write_manifest()
                with self.assertRaisesRegex(ValueError, "member names"):
                    read_expected_bytes("summary.json", directory=self.directory)

    def test_wrong_digest_of_nonselected_member(self):
        self.manifest["members"][0]["sha256"] = "0" * 64
        self.write_manifest()
        with self.assertRaisesRegex(ValueError, "members differ"):
            read_expected_bytes("summary.json", directory=self.directory)

    def test_wrong_member_size(self):
        self.manifest["members"][0]["bytes"] += 1
        self.write_manifest()
        with self.assertRaisesRegex(ValueError, "members differ"):
            read_expected_bytes("summary.json", directory=self.directory)

    def test_member_size_types_are_checked_before_selection(self):
        for name in ("anomalies.json", "summary.json"):
            row = next(row for row in self.manifest["members"] if row["name"] == name)
            original_size = row["bytes"]
            for size in (float(original_size), True, False, -1, str(original_size), None):
                with self.subTest(name=name, size=size):
                    row["bytes"] = size
                    self.write_manifest()
                    with self.assertRaisesRegex(ValueError, "member sizes"):
                        read_expected_bytes("summary.json", directory=self.directory)
            row["bytes"] = original_size

    def test_extra_archive_member_with_valid_receipts(self):
        cccc = cli_args.load_vendored("topontology_cacherecycle", ROOT / "vendor/cacherecycle.py")
        source = self.directory.parent / "source"
        source.mkdir()
        for name, raw in expected_json.read_expected_many(EXPECTED_NAMES).items():
            (source / name).write_bytes(raw)
        (source / "extra.json").write_bytes(b"{}\n")
        tar = self.directory.parent / "extra.tar"
        receipt = cccc.archive_pack(source, tar)
        data, key = tar.read_bytes(), receipt["sha256"]
        cccc.BinaryCache(self.directory)[key] = data
        entry = self.directory / (key + ".ccz")
        self.manifest["archive"] = {"bytes": len(data), "sha256": key}
        self.manifest["file"] = {"name": entry.name, "bytes": entry.stat().st_size,
                                 "sha256": hashlib.sha256(entry.read_bytes()).hexdigest()}
        self.ccz.unlink()  # private old entry; exercise the TAR inventory, not an extra storage file
        self.write_manifest()
        with self.assertRaisesRegex(ValueError, "members differ"):
            read_expected_bytes("summary.json", directory=self.directory)

    def test_missing_outer_receipt(self):
        for key in ("sha256", "bytes"):
            with self.subTest(key=key):
                original = self.manifest["file"][key]
                self.manifest["file"][key] = None
                self.write_manifest()
                with self.assertRaisesRegex(ValueError, "receipt"):
                    read_expected_bytes("summary.json", directory=self.directory)
                self.manifest["file"][key] = original

    def test_same_named_modules_do_not_redirect_consumers(self):
        code = '''
import importlib, sys
from pathlib import Path
from types import ModuleType
from topolib import load_cli_args

root = Path.cwd()
package = ModuleType("scripts")
package.__path__ = []
sys.modules["scripts"] = package
decoys = {}
for name in ("scripts.expected_json", "scripts.ci_checks"):
    decoy = ModuleType(name)
    decoy.__file__ = str(root / "elsewhere" / (name.rsplit(".", 1)[1] + ".py"))
    decoys[name] = sys.modules[name] = decoy
    setattr(package, name.rsplit(".", 1)[1], decoy)

loader = load_cli_args()
ci_checks = loader.load_vendored("topontology_ci_checks", root / "scripts/ci_checks.py")
reader = sys.modules["topontology_expected_json"]
assert Path(reader.__file__).resolve() == root / "scripts/expected_json.py"
assert ci_checks.expected_json is reader
original = root / "tests/expected/summary.json"
actual = loader.run_command_bytes(loader.Command([
    sys.executable, "-S", str(root / "topontology.py"), "tests/fixtures/graph.json", "demo",
    "--classification", "tests/fixtures/classes.json", "--format", "canonical",
]), cwd=root).stdout
ci_checks._compare_output(original, actual, golden=reader.read_expected_many((original.name,)))
sys.path.insert(0, str(root / "tests"))
for name in ("test_topontology", "test_anomalies", "test_deps", "test_excluded", "test_impact", "test_series"):
    consumer = importlib.import_module(name)
    assert consumer.read_expected_json is reader.read_expected_json
    assert consumer.read_expected_json("summary.json").encode("utf-8") == actual
assert all(sys.modules[name] is decoy for name, decoy in decoys.items())
'''
        result = cli_args.run_command_bytes(cli_args.Command([sys.executable, "-S", "-c", code]), cwd=ROOT)
        self.assertEqual(result.returncode, 0)

    def test_canonical_name_from_another_source_is_rejected(self):
        for name in ("topontology_expected_json", "topontology_cacherecycle"):
            with self.subTest(name=name), patch.dict(sys.modules):
                decoy = ModuleType(name)
                decoy.__file__ = str(self.directory / "other.py")
                sys.modules[name] = decoy
                sys.modules.pop("topontology_ci_checks", None)
                with self.assertRaisesRegex(ImportError, "another source"):
                    if name == "topontology_expected_json":
                        cli_args.load_vendored("topontology_ci_checks", ROOT / "scripts/ci_checks.py")
                    else:
                        read_expected_bytes("summary.json", directory=self.directory)
                self.assertIs(sys.modules[name], decoy)
                self.assertNotIn("topontology_ci_checks", sys.modules)

    def test_regenerate_comparison_preserves_bytes_and_mermaid(self):
        ci_checks = cli_args.load_vendored("topontology_ci_checks", ROOT / "scripts/ci_checks.py")
        from unittest.mock import patch

        compare_output = ci_checks._compare_output
        committed = ARCHIVE.parent / "summary.json"
        output = self.directory.parent / "generated.json"
        data = read_expected_bytes(committed.name)
        golden = expected_json.read_expected_many(EXPECTED_NAMES)
        compare_output(committed, data, golden=golden)
        with self.assertRaises(KeyError):
            compare_output(committed, data, golden={})
        for actual in (data + b" ", data.replace(b"\n", b"\r\n"), b""):
            self.assertNotEqual(actual, data)
            with self.subTest(actual=actual[:40]), redirect_stdout(io.StringIO()) as diff:
                with self.assertRaises(SystemExit):
                    compare_output(committed, actual, golden=golden)
                self.assertIn("generated/summary.json", diff.getvalue())
        mermaid = self.directory.parent / "hierarchy.mmd"
        mermaid.write_bytes(b"graph TD\n")
        compare_output(mermaid, b"graph TD\n", golden=golden)
        compare_output(mermaid, b"graph TD\r\n", golden=golden)
        with redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
            compare_output(mermaid, b"graph LR\n", golden=golden)
        self.assertFalse(output.exists())
