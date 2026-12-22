from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from agent.tools import EXCLUDED_DIRS, BLOCKED_FILES, project_root

MAX_WRITE_BYTES = 200_000
ALLOWED_SUFFIXES = {
    ".h", ".hpp", ".cpp", ".cs", ".py", ".ini", ".json", ".toml", ".md",
    ".txt", ".ts", ".tsx", ".js", ".jsx", ".yaml", ".yml", ".xml",
    ".uplugin", ".uproject", ".bat", ".ps1", ".html", ".css"
}
BLOCKED_NAMES = {
    ".env", ".env.local", ".env.production", "secrets.json", "credentials.json",
    "bridge.json", "id_rsa", "id_ed25519"
}
PROTECTED_DIRS = {"Content", "Saved", "Binaries", "Intermediate", "DerivedDataCache"}
PROTECTED_SUFFIXES = {".uasset", ".umap", ".pak", ".exe", ".dll", ".pdb"}


def _target(relative_path: str) -> tuple[Path, Path]:
    if not relative_path or "\x00" in relative_path:
        raise ValueError("A valid project-relative path is required.")
    root = project_root()
    raw = Path(relative_path)
    if raw.is_absolute() or re.match(r"^[A-Za-z]:", relative_path):
        raise ValueError("Absolute paths are not allowed; use a project-relative path.")
    target = (root / raw).resolve()
    if target == root or root not in target.parents:
        raise ValueError("Path is outside the configured Unreal project.")
    parts = target.relative_to(root).parts
    if any(part in EXCLUDED_DIRS for part in parts):
        raise ValueError("Generated, cache, and runtime directories cannot be edited.")
    if target.name.lower() in BLOCKED_NAMES or target.name.lower() in BLOCKED_FILES:
        raise ValueError("Credential and private bridge files cannot be edited.")
    if target.suffix.lower() in PROTECTED_SUFFIXES:
        raise ValueError("Binary Unreal assets and compiled binaries cannot be edited as text.")
    if target.suffix.lower() not in ALLOWED_SUFFIXES:
        raise ValueError("This file type is not on the safe text-edit allowlist.")
    return root, target


def preview_project_file_change(relative_path: str, content: str) -> dict:
    root, target = _target(relative_path)
    encoded = content.encode("utf-8")
    if len(encoded) > MAX_WRITE_BYTES:
        raise ValueError("Proposed file content exceeds the 200 KB safety limit.")
    if target.exists() and not target.is_file():
        raise ValueError("The target exists but is not a regular file.")
    if target.exists() and target.stat().st_size > MAX_WRITE_BYTES:
        raise ValueError("Existing file exceeds the 200 KB edit safety limit.")
    before = target.read_text(encoding="utf-8") if target.exists() else ""
    return {
        "path": target.relative_to(root).as_posix(),
        "exists": target.exists(),
        "before_sha256": hashlib.sha256(before.encode("utf-8")).hexdigest() if target.exists() else None,
        "after_sha256": hashlib.sha256(encoded).hexdigest(),
        "before_preview": before[:6000],
        "after_preview": content[:6000],
        "approval_required": True,
        "message": "Change preview prepared. No project file has been modified."
    }


def apply_project_file_change(relative_path: str, content: str, expected_sha256: str | None = None) -> dict:
    root, target = _target(relative_path)
    encoded = content.encode("utf-8")
    if len(encoded) > MAX_WRITE_BYTES:
        raise ValueError("Proposed file content exceeds the 200 KB safety limit.")
    exists = target.exists()
    if exists:
        if not target.is_file():
            raise ValueError("The target exists but is not a regular file.")
        if target.stat().st_size > MAX_WRITE_BYTES:
            raise ValueError("Existing file exceeds the 200 KB edit safety limit.")
        current = target.read_bytes()
        current_hash = hashlib.sha256(current).hexdigest()
        if not expected_sha256 or current_hash != expected_sha256:
            raise ValueError("The file changed since it was inspected. Read it again and regenerate the change.")
    elif expected_sha256:
        raise ValueError("The target file does not exist, but an existing-file hash was supplied.")

    backup_path = None
    if exists:
        backup_root = root / "Saved" / "TheOtherSideAIBackups" / "workspace"
        backup_root.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
        backup_path = backup_root / f"{target.name}.{stamp}.bak"
        shutil.copy2(target, backup_path)

    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, target)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)

    return {
        "written": True,
        "path": target.relative_to(root).as_posix(),
        "bytes": len(encoded),
        "sha256": hashlib.sha256(encoded).hexdigest(),
        "backup_path": backup_path.relative_to(root).as_posix() if backup_path else None,
        "message": "Project text file written atomically."
    }
