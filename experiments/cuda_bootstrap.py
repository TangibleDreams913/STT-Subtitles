"""Make CUDA runtime DLLs available to CTranslate2 inside the project .venv.

The .venv does not install PyTorch (too large). On this machine the CUDA 12
cuBLAS/cuDNN DLLs already exist inside the system Python's torch/lib folder.
We only add that folder to the process DLL search path; nothing is copied or
installed globally.

Override with STT_CUDA_LIB_DIR if the DLLs live elsewhere.
"""

from __future__ import annotations

import os
from pathlib import Path

_DLL_DIRECTORY_HANDLES = []


def enable_cuda_dlls() -> str | None:
    candidates: list[Path] = []
    override = os.environ.get("STT_CUDA_LIB_DIR")
    if override:
        candidates.append(Path(override))
    candidates.extend(
        [
            Path(
                r"C:\Users\TangibleDreams\AppData\Local\Programs\Python\Python312"
                r"\Lib\site-packages\torch\lib"
            ),
            Path(r"C:\Users\TangibleDreams\AppData\Local\Programs\Python\Python312"
                 r"\Lib\site-packages\torch\lib"),
        ]
    )
    for candidate in candidates:
        if not (candidate / "cublas64_12.dll").is_file():
            continue
        resolved = str(candidate.resolve())
        if hasattr(os, "add_dll_directory"):
            _DLL_DIRECTORY_HANDLES.append(os.add_dll_directory(resolved))
        os.environ["PATH"] = resolved + os.pathsep + os.environ.get("PATH", "")
        return resolved
    return None
