from __future__ import annotations
from pathlib import Path

class Workspace:
    """Filesystem access is constrained to one configured project root."""
    def __init__(self, root: Path):
        self.root = root.resolve()

    def resolve(self, relative: str) -> Path:
        candidate = (self.root / relative).resolve()
        if candidate != self.root and self.root not in candidate.parents:
            raise PermissionError("Path escapes the configured workspace")
        return candidate

    def read_text(self, relative: str, limit: int = 256_000) -> str:
        path = self.resolve(relative)
        if not path.is_file():
            raise FileNotFoundError(relative)
        if path.stat().st_size > limit:
            raise ValueError("File exceeds read limit")
        return path.read_text(encoding="utf-8")

    def list_files(self, relative: str = ".", limit: int = 500) -> list[str]:
        base = self.resolve(relative)
        if not base.is_dir():
            raise NotADirectoryError(relative)
        ignored = {".git", "Binaries", "Intermediate", "Saved", "DerivedDataCache", "node_modules"}
        result = []
        for path in base.rglob("*"):
            if any(part in ignored for part in path.parts):
                continue
            if path.is_file():
                result.append(path.relative_to(self.root).as_posix())
                if len(result) >= limit:
                    break
        return sorted(result)