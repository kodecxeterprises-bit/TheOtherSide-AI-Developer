#!/usr/bin/env python3
"""Fast repository checks; these do not replace a real Unreal build."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]

def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"FAIL: {message}")

def main() -> int:
    required = [
        "README.md",
        "docs/architecture.md",
        "docs/bridge-protocol.md",
        "docs/development-roadmap.md",
    ]
    for relative in required:
        path = ROOT / relative
        require(path.is_file(), f"missing required file: {relative}")
        require(path.stat().st_size > 100, f"file appears unexpectedly small: {relative}")

    protocol = (ROOT / "docs/bridge-protocol.md").read_text(encoding="utf-8")
    for command in ("ping", "get_capabilities", "get_project_info"):
        require(command in protocol, f"bridge protocol does not document {command}")
    require("127.0.0.1:47831" in protocol, "bridge must be documented as loopback-only")

    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    require("Gemini" in readme, "Gemini-first provider direction is missing")
    require("not yet a complete autonomous game developer" in readme,
            "README must accurately state current implementation status")

    print("Repository structure and architecture contracts: PASS")
    print("Note: Unreal C++ compilation requires the dedicated UE 5.8.4 runner.")
    return 0

if __name__ == "__main__":
    sys.exit(main())
