"""Load routers on demand so the dedicated Studio service can omit Classic."""

from importlib import import_module

__all__ = [
    "conformance",
    "editor",
    "export",
    "mapper",
    "pcf",
    "semantic",
    "settings",
    "templates",
    "tools",
]


def __getattr__(name: str):
    if name not in __all__:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = import_module(f"{__name__}.{name}")
    globals()[name] = value
    return value
