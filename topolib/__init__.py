"""Sub-feature modules for TopOntoLogy."""

import importlib
import os
import runpy
import sys
from pathlib import Path
from threading import RLock

_ROOT = Path(__file__).resolve().parents[1]
_CLI_LOCK = RLock()


def shipped(relative):
    """📦 A file this repository ships: beside the program in a checkout, under share/topontology/ of an installed distribution."""
    beside = _ROOT / relative
    return beside if beside.exists() else Path(sys.prefix) / "share/topontology" / relative


def pinned(module, *names):
    """📦 Names of a provider module, read from the pinned copies under vendor/ (vendor.lock.json) and from nowhere else.

    ONTO (onto, ontolib), OnTautoLogy (tautolib) and the owners that file names (pythlib, gh_identity, xprobe) keep their
    own module names, so vendor/ goes first on sys.path. A module of that name loaded from another place is refused.
    """
    vendor = shipped("vendor").resolve()
    if sys.path[:1] != [str(vendor)]:
        sys.path.insert(0, str(vendor))
    loaded = importlib.import_module(module)
    origin = getattr(loaded, "__file__", None)
    if not isinstance(origin, (str, os.PathLike)):
        raise ImportError(f"{module} は {vendor} の写しではない: {origin!r}")
    origin = Path(origin).resolve()
    if origin != vendor.joinpath(*module.split(".")).with_suffix(".py"):
        raise ImportError(f"{module} は {vendor} の写しではない: {origin}")
    return tuple(getattr(loaded, name) for name in names)


def load_cli_args():
    """vendor/cli_args.py as "topontology_cli_args", loaded and source-checked by its own load_vendored."""
    source = shipped("vendor/cli_args.py")
    with _CLI_LOCK:  # threads making the first call together wait for one complete load
        load = getattr(sys.modules.get("topontology_cli_args"), "load_vendored", None) or runpy.run_path(str(source))["load_vendored"]
        return load("topontology_cli_args", source)
