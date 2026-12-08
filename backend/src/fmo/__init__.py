"""MeshScope – lokales Analyse-Backend."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__: str = version("meshscope-backend")
except PackageNotFoundError:  # pragma: no cover - nur bei Ausführung ohne Installation
    __version__ = "0.0.0+unknown"

__all__ = ["__version__"]
