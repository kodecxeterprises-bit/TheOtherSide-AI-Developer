from __future__ import annotations
import os
from dataclasses import dataclass
from pathlib import Path

@dataclass(frozen=True)
class Settings:
    gemini_api_key: str
    gemini_model: str
    workspace: Path
    bridge_host: str
    bridge_port: int
    bridge_token: str

    @classmethod
    def load(cls) -> "Settings":
        workspace = Path(os.getenv("TOSAI_WORKSPACE", Path.cwd())).expanduser().resolve()
        return cls(
            gemini_api_key=os.getenv("GEMINI_API_KEY", ""),
            gemini_model=os.getenv("GEMINI_MODEL", "gemini-2.5-pro"),
            workspace=workspace,
            bridge_host="127.0.0.1",
            bridge_port=int(os.getenv("TOSAI_BRIDGE_PORT", "47831")),
            bridge_token=os.getenv("TOSAI_BRIDGE_TOKEN", ""),
        )