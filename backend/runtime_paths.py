from __future__ import annotations

import os
import sys
from pathlib import Path


def get_backend_code_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def get_backend_data_root() -> Path:
    custom_root = os.environ.get("WORKSURFACE_DATA_DIR", "").strip()
    if custom_root:
        root = Path(custom_root).expanduser()
    elif getattr(sys, "frozen", False):
        root = get_backend_code_dir()
    else:
        # Keep development-time uploads, generated media, and workspaces out of
        # the tracked backend source tree so the repo stays clean.
        root = get_backend_code_dir().parent / ".worksurface-data" / "backend"
    root.mkdir(parents=True, exist_ok=True)
    return root


def get_backend_resource_root() -> Path:
    custom_root = os.environ.get("WORKSURFACE_RESOURCES_DIR", "").strip()
    candidates: list[Path] = []
    if custom_root:
        candidates.append(Path(custom_root).expanduser())

    code_dir = get_backend_code_dir()
    candidates.append(code_dir)

    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.extend(
            [
                exe_dir.parent / "backend-resources",
                exe_dir / "backend-resources",
                exe_dir.parent / "resources" / "backend-resources",
            ]
        )

    for candidate in candidates:
        try:
            if candidate.exists():
                return candidate
        except Exception:
            continue

    return candidates[0]


def ensure_data_dir(*parts: str) -> Path:
    path = get_backend_data_root().joinpath(*parts)
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_resource_path(*parts: str) -> Path:
    return get_backend_resource_root().joinpath(*parts)
