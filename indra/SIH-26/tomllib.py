"""Expose the standard TOML parser, with a fallback for older Python."""
import sys as _sys

if _sys.version_info >= (3, 11):
    import sysconfig as _sysconfig
    from importlib.machinery import PathFinder as _PathFinder
    from pathlib import Path as _Path

    _stdlib = _Path(_sysconfig.get_path("stdlib"))
    _archive = _stdlib.parent / f"python{_sys.version_info.major}{_sys.version_info.minor}.zip"
    _spec = _PathFinder.find_spec(__name__, [str(_stdlib), str(_archive)])
    if _spec is None or _spec.loader is None:
        raise ImportError("Could not locate the standard-library tomllib package")

    # The standard parser imports sibling modules, including from the Windows zip.
    __path__ = _spec.submodule_search_locations
    __spec__ = _spec
    __loader__ = _spec.loader
    __package__ = _spec.parent
    __file__ = _spec.origin
    _spec.loader.exec_module(_sys.modules[__name__])
else:
    from tomli import load, loads, TOMLDecodeError

__all__ = ["load", "loads", "TOMLDecodeError"]
