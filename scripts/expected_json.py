"""Read TopOntoLogy golden JSON from a verified CCCC archive (test/CI only)."""

from __future__ import annotations

import json, stat
from pathlib import Path

from topolib import load_cli_args

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "tests/expected/archive"
EXPECTED_NAMES = frozenset((
    "anomalies.json", "boundary.json", "compare.json", "excluded.json",
    "impact.json", "series-locks.json", "series.json", "siblings-declared.json",
    "siblings-deps.json", "siblings-imports.json", "summary.json", "vendor-lock.json",
))
MAX_BYTES = 1 << 20


def read_expected_many(requested, *, directory: Path = ARCHIVE) -> dict[str, bytes]:
    """Restore once and validate the full manifest before returning selected bytes."""
    cccc = load_cli_args().load_vendored("topontology_cacherecycle", ROOT / "vendor/cacherecycle.py")
    if isinstance(requested, (str, bytes)):
        raise TypeError("requested must be an iterable of names")
    requested = tuple(requested)
    for name in requested:
        if name not in EXPECTED_NAMES:
            raise KeyError(name)
    if not requested or len(requested) != len(set(requested)):
        raise ValueError("expected a nonempty unique member selection")
    directory = Path(directory)
    manifest_path = directory / "manifest.json"
    if not stat.S_ISREG(manifest_path.lstat().st_mode):
        raise cccc.IntegrityError("golden manifest is not a regular file")
    manifest = json.loads(manifest_path.read_bytes())
    if (manifest["schema"], manifest["repository"], manifest["source_directory"], manifest["storage"]) != (
        "cccc-repository-json-candidate/1", "myon-bioinformatics/TopOntoLogy",
        "tests/expected", "single-tar-ccz",
    ):
        raise cccc.IntegrityError("unexpected golden archive manifest")
    members = manifest["members"]
    names = [record["name"] for record in members]
    if len(names) != len(EXPECTED_NAMES) or set(names) != EXPECTED_NAMES:
        raise cccc.IntegrityError("unexpected golden member names")
    # JSON numbers such as 15916.0 compare equal to ints in the inventory below.
    if any(type(record["bytes"]) is not int or record["bytes"] < 0 for record in members):
        raise cccc.IntegrityError("golden member sizes must be nonnegative integers")
    expected = {record["name"]: {key: record[key] for key in ("name", "bytes", "sha256")}
                for record in members}
    archive, file = manifest["archive"], manifest["file"]
    key = archive["sha256"]
    cache = cccc.BinaryCache(directory, max_bytes=MAX_BYTES)
    # The provider validates the key before opening the cache entry.
    if file["name"] != key + ".ccz":
        raise cccc.IntegrityError("unexpected golden CCZ filename")
    # Missing required entries retain the existing manifest/cache exceptions.
    if {path.name for path in directory.iterdir()} - {"manifest.json", file["name"]}:
        raise cccc.IntegrityError("unexpected golden storage files")
    if file["sha256"] is None or file["bytes"] is None:
        raise cccc.IntegrityError("missing golden CCZ integrity receipt")
    restored = cache.restore_verified(key, sha256=archive["sha256"], size=archive["bytes"],
                                      stored_sha256=file["sha256"], stored_size=file["bytes"],
                                      max_stored_bytes=MAX_BYTES)
    actual, data = cccc.archive_read_many(restored, requested, max_bytes=MAX_BYTES,
                                          max_total_bytes=MAX_BYTES)
    if len(actual) != len(expected) or {row["name"]: row for row in actual} != expected:
        raise cccc.IntegrityError("golden archive members differ from manifest")
    return data


def read_expected_bytes(name: str, *, directory: Path = ARCHIVE) -> bytes:
    """Read one member through the same verified batch path."""
    return read_expected_many((name,), directory=directory)[name]


def read_expected_json(name: str, *, directory: Path = ARCHIVE) -> str:
    """Return the original UTF-8 text, without JSON reserialization."""
    return read_expected_bytes(name, directory=directory).decode("utf-8")
