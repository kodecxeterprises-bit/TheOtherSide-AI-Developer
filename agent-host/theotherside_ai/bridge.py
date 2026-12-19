from __future__ import annotations
import json
import socket
from .config import Settings

class UnrealBridgeError(RuntimeError):
    pass

class UnrealBridge:
    def __init__(self, settings: Settings):
        self.settings = settings

    def request(self, command: str, timeout: float = 3.0) -> dict:
        if command not in {"ping", "get_capabilities", "get_project_info"}:
            raise ValueError("Command is not in the read-only bridge allowlist")
        if len(self.settings.bridge_token) < 32:
            raise UnrealBridgeError("TOSAI_BRIDGE_TOKEN must contain at least 32 characters")
        payload = json.dumps({"token": self.settings.bridge_token, "command": command}, separators=(",", ":")).encode() + b"\n"
        with socket.create_connection((self.settings.bridge_host, self.settings.bridge_port), timeout=timeout) as client:
            client.settimeout(timeout)
            client.sendall(payload)
            data = bytearray()
            while b"\n" not in data:
                chunk = client.recv(4096)
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > 16384:
                    raise UnrealBridgeError("Bridge response exceeded size limit")
        try:
            result = json.loads(bytes(data).split(b"\n", 1)[0].decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise UnrealBridgeError("Bridge returned invalid JSON") from exc
        if not result.get("ok"):
            raise UnrealBridgeError(result.get("error", "Bridge request failed"))
        return result