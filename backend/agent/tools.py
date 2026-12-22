from __future__ import annotations

import os
import hashlib
from pathlib import Path

EXCLUDED_DIRS = {
    ".git", ".vs", "Binaries", "DerivedDataCache", "Intermediate",
    "Saved", ".venv", "__pycache__", "node_modules"
}
BLOCKED_FILES = {".env", ".env.local", "secrets.json", "credentials.json"}
MAX_FILE_BYTES = 100_000
MAX_RESULTS = 100


def project_root() -> Path:
    raw = os.getenv("THE_OTHER_SIDE_PROJECT", "").strip()
    if not raw:
        raise RuntimeError("Unreal project folder is not configured.")
    root = Path(raw).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        raise RuntimeError("Configured Unreal project folder does not exist.")
    return root


def _safe_path(relative_path: str) -> Path:
    root = project_root()
    candidate = (root / relative_path).resolve()
    if candidate != root and root not in candidate.parents:
        raise ValueError("Path is outside the configured Unreal project.")
    if any(part in EXCLUDED_DIRS for part in candidate.relative_to(root).parts):
        raise ValueError("That generated or cache directory is excluded.")
    if candidate.name.lower() in BLOCKED_FILES:
        raise ValueError("Sensitive configuration files cannot be read.")
    return candidate


def list_project_files(subdirectory: str = "") -> dict:
    root = project_root()
    folder = _safe_path(subdirectory or ".")
    if not folder.exists() or not folder.is_dir():
        raise ValueError("The requested project directory was not found.")
    items = []
    for path in folder.rglob("*"):
        if any(part in EXCLUDED_DIRS for part in path.relative_to(root).parts):
            continue
        if path.is_file() and path.name.lower() not in BLOCKED_FILES:
            items.append({
                "path": path.relative_to(root).as_posix(),
                "size": path.stat().st_size
            })
            if len(items) >= MAX_RESULTS:
                break
    return {"root": str(root), "files": items, "truncated": len(items) >= MAX_RESULTS}


def read_project_file(relative_path: str) -> dict:
    path = _safe_path(relative_path)
    if not path.exists() or not path.is_file():
        raise ValueError("The requested project file was not found.")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError("File is larger than the 100 KB inspection limit.")
    try:
        content = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("Only UTF-8 text files can be inspected.") from exc
    return {"path": relative_path, "content": content, "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest()}
