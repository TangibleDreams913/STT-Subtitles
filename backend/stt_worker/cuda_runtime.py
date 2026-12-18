"""Locate CUDA runtime DLLs for CTranslate2 inside the development setup.

The project .venv intentionally does not install PyTorch. For development on
this machine the cuBLAS/cuDNN DLLs already exist in the system Python's
torch/lib directory; we add that directory to this process's DLL search path
only. A packaged application will need to ship its own CUDA runtime (stage F).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

_DLL_DIRECTORY_HANDLES: list[object] = []


def _candidate_dirs() -> list[Path]:
    candidates: list[Path] = []
    override = os.environ.get("STT_CUDA_LIB_DIR")
    if override:
        candidates.append(Path(override))
    base_prefix = Path(sys.base_prefix)
    candidates.append(base_prefix / "Lib" / "site-packages" / "torch" / "lib")
    candidates.append(
        Path.home()
        / "AppData"
        / "Local"
        / "Programs"
        / "Python"
        / "Python312"
        / "Lib"
        / "site-packages"
        / "torch"
        / "lib"
    )
    return candidates


def enable_cuda_dlls() -> str | None:
    """Add the first directory containing cublas64_12.dll to the DLL search path.

    Returns the directory used, or None when no CUDA runtime directory was found.
    """

    for candidate in _candidate_dirs():
        try:
            if not (candidate / "cublas64_12.dll").is_file():
                continue
            resolved = str(candidate.resolve())
            if hasattr(os, "add_dll_directory"):
                _DLL_DIRECTORY_HANDLES.append(os.add_dll_directory(resolved))
            os.environ["PATH"] = resolved + os.pathsep + os.environ.get("PATH", "")
            return resolved
        except OSError:
            continue
    return None
