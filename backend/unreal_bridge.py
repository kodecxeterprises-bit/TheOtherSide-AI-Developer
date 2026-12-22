from __future__ import annotations

import json
import secrets
import socket
from pathlib import Path
from typing import Any

BRIDGE_HOST = "127.0.0.1"
BRIDGE_PORT = 47831
BRIDGE_CONFIG_RELATIVE = Path("Saved") / "Config" / "TheOtherSideAI" / "bridge.json"
MAX_RESPONSE_BYTES = 1_000_000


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


def send_bridge_command(
    project_root: Path,
    command: str,
    arguments: dict[str, Any] | None = None,
    timeout: float = 12.0,
) -> dict:
    """Send one authenticated, newline-delimited command to the local Unreal Editor plugin."""
    config_path = bridge_config_path(project_root)
    if not config_path.is_file():
        raise RuntimeError("The Unreal bridge is not configured. Configure it and restart Unreal Editor.")

    config = json.loads(config_path.read_text(encoding="utf-8"))
    token = config.get("token", "")
    if not isinstance(token, str) or len(token) < 32:
        raise RuntimeError("The local Unreal bridge secret is invalid.")

    request = {"token": token, "command": command}
    if arguments:
        for key, value in arguments.items():
            if key not in {"token", "command"}:
                request[key] = value

    with socket.create_connection((BRIDGE_HOST, BRIDGE_PORT), timeout=timeout) as connection:
        connection.settimeout(timeout)
        connection.sendall((json.dumps(request, separators=(",", ":")) + "\n").encode("utf-8"))
        # Unreal currently sends pretty-printed, multi-line JSON. Read the
        # complete response; stopping at the first newline returns only "{".
        response = bytearray()
        while len(response) < MAX_RESPONSE_BYTES:
            chunk = connection.recv(8192)
            if not chunk:
                break
            response.extend(chunk)

    if not response:
        raise RuntimeError("The Unreal bridge closed the connection without a response.")
    payload = json.loads(response.decode("utf-8").strip())
    if not isinstance(payload, dict):
        raise RuntimeError("The Unreal bridge returned an invalid response.")
    if payload.get("ok") is not True:
        raise RuntimeError(str(payload.get("error", "The Unreal bridge rejected the command.")))
    return payload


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
        payload = send_bridge_command(project_root, "ping", timeout=timeout)
        connected = payload.get("plugin") == "TheOtherSideAI"
        return {
            "connected": connected,
            "configured": True,
            "plugin": payload.get("plugin") if connected else None,
            "version": payload.get("version") if connected else None,
            "capabilities": payload.get("capabilities", []) if connected else [],
            "message": "The Other Side AI plugin is connected." if connected else "An endpoint responded, but it did not authenticate as TheOtherSideAI.",
        }
    except (OSError, ValueError, KeyError, json.JSONDecodeError, IndexError, RuntimeError):
        return {
            "connected": False,
            "configured": True,
            "plugin": None,
            "version": None,
            "capabilities": [],
            "message": "Plugin not connected. Confirm the plugin is enabled and restart Unreal Editor after configuring the bridge.",
        }
