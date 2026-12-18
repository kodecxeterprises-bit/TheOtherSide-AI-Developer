from __future__ import annotations

import json
import secrets
import socket
from pathlib import Path

BRIDGE_HOST = "127.0.0.1"
BRIDGE_PORT = 47831
BRIDGE_CONFIG_RELATIVE = Path("Saved") / "Config" / "TheOtherSideAI" / "bridge.json"


def bridge_config_path(project_root: Path) -> Path:
    return project_root / BRIDGE_CONFIG_RELATIVE


def configure_bridge(project_root: Path) -> dict:
    """Create or rotate the local per-project secret used by the editor plugin."""
    config_path = bridge_config_path(project_root)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(48)
    temporary_path = config_path.with_suffix(".tmp")
    temporary_path.write_text(
        json.dumps({"token": token, "port": BRIDGE_PORT}, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary_path.replace(config_path)
    return {"configured": True, "restart_required": True}


def check_bridge(project_root: Path, timeout: float = 1.0) -> dict:
    config_path = bridge_config_path(project_root)
    if not config_path.is_file():
        return {
            "connected": False,
            "configured": False,
            "message": "Bridge secret not created yet. Configure the integration, install the plugin, then restart Unreal Editor.",
            "capabilities": [],
        }

    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
        token = config.get("token", "")
        if not isinstance(token, str) or len(token) < 32:
            raise ValueError("Invalid bridge token")
        with socket.create_connection((BRIDGE_HOST, BRIDGE_PORT), timeout=timeout) as connection:
            connection.settimeout(timeout)
            connection.sendall((json.dumps({"token": token, "command": "ping"}) + "\n").encode("utf-8"))
            response = bytearray()
            while len(response) < 4096:
                chunk = connection.recv(1024)
                if not chunk:
                    break
                response.extend(chunk)
                if b"\n" in chunk:
                    break
        payload = json.loads(response.decode("utf-8").splitlines()[0])
        connected = payload.get("ok") is True and payload.get("plugin") == "TheOtherSideAI"
        return {
            "connected": connected,
            "configured": True,
            "plugin": payload.get("plugin") if connected else None,
            "version": payload.get("version") if connected else None,
            "capabilities": payload.get("capabilities", []) if connected else [],
            "message": "The Other Side AI plugin is connected." if connected else "An endpoint responded, but it did not authenticate as TheOtherSideAI.",
        }
    except (OSError, ValueError, KeyError, json.JSONDecodeError, IndexError):
        return {
            "connected": False,
            "configured": True,
            "plugin": None,
            "version": None,
            "capabilities": [],
            "message": "Plugin not connected. Confirm the plugin is enabled and restart Unreal Editor after configuring the bridge.",
        }
