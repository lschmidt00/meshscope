"""FRITZ! Mesh Optimizer – lokales Analyse-Backend."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__: str = version("fritz-mesh-optimizer-backend")
except PackageNotFoundError:  # pragma: no cover - nur bei Ausführung ohne Installation
    __version__ = "0.0.0+unknown"

__all__ = ["__version__"]
