"""
Backend services for the IDTA Submodel Editor.

Three-pipeline architecture:
- Fetcher: Template discovery and GitHub caching
- Parser: AAS-to-UI schema transformation
- Hydrator: UI-to-AAS reconstitution

The three services are loaded when first asked for, not when this package is
imported. Every module under ``app.services`` imports this package first, so
loading them here made each of those modules load the GitHub client, the
parser and the hydrator, Supplier Studio's included.
"""

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.services.fetcher import TemplateFetcherService
    from app.services.hydrator import HydratorService
    from app.services.parser import ParserService

__all__ = ["TemplateFetcherService", "ParserService", "HydratorService"]

_HOME = {
    "TemplateFetcherService": "app.services.fetcher",
    "ParserService": "app.services.parser",
    "HydratorService": "app.services.hydrator",
}


def __getattr__(name: str) -> Any:
    home = _HOME.get(name)
    if home is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(home), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted({*globals(), *__all__})
