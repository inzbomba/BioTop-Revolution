"""BioTopo Studio - AI & Biomimetic Topology Optimization Environment."""

from biotopo.client import (
    BiotopoAPIError,
    BiotopoClient,
    BiotopoConnectionError,
    BiotopoError,
    BiotopoTimeoutError,
)

from biotopo.release_info import read_pyproject_version

__version__ = read_pyproject_version()

__all__ = [
    "__version__",
    "BiotopoClient",
    "BiotopoError",
    "BiotopoAPIError",
    "BiotopoConnectionError",
    "BiotopoTimeoutError",
]
