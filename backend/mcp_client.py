from __future__ import annotations

import json
import os
import shutil
import subprocess
from typing import Any


class MCPConfigurationError(RuntimeError):
    pass


def _command() -> list[str]:
    raw = os.getenv("THE_OTHER_SIDE_MCP_COMMAND", "").strip()
    if not raw:
        raise MCPConfigurationError(
            "Unreal MCP is not configured. Set THE_OTHER_SIDE_MCP_COMMAND to the MCP server executable "
            "and THE_OTHER_SIDE_MCP_ARGS to a JSON array of arguments. No MCP tools are currently registered."
        )
    executable = shutil.which(raw) or raw
    args_raw = os.getenv("THE_OTHER_SIDE_MCP_ARGS", "[]")
    try:
        args = json.loads(args_raw)
    except json.JSONDecodeError as exc:
        raise MCPConfigurationError("THE_OTHER_SIDE_MCP_ARGS must be a JSON array.") from exc
    if not isinstance(args, list) or not all(isinstance(item, str) for item in args):
        raise MCPConfigurationError("THE_OTHER_SIDE_MCP_ARGS must be a JSON array of strings.")
    return [executable, *args]


def _rpc(proc: subprocess.Popen[str], message: dict[str, Any], timeout: float = 12.0) -> dict[str, Any]:
    if proc.stdin is None or proc.stdout is None:
        raise RuntimeError("MCP process pipes are unavailable.")
    proc.stdin.write(json.dumps(message, separators=(",", ":")) + "\\n")
    proc.stdin.flush()
    # MCP stdio uses one JSON-RPC message per line. Ignore notifications until a response arrives.
    import select
    import time
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        ready, _, _ = select.select([proc.stdout], [], [], max(0.0, deadline - time.monotonic()))
        if not ready:
            break
        line = proc.stdout.readline()
        if not line:
            break
        try:
            response = json.loads(line)
        except json.JSONDecodeError:
            continue
        if response.get("id") == message.get("id"):
            if "error" in response:
                raise RuntimeError(f"MCP error: {response['error']}")
            return response.get("result", {})
    raise TimeoutError("Timed out waiting for the Unreal MCP server response.")


def _session() -> tuple[subprocess.Popen[str], dict[str, Any]]:
    command = _command()
    proc = subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        shell=False,
    )
    try:
        initialized = _rpc(proc, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "the-other-side-ai-developer", "version": "0.3.0"},
            },
        })
        if proc.stdin:
            proc.stdin.write(json.dumps({
                "jsonrpc": "2.0", "method": "notifications/initialized", "params": {}
            }) + "\\n")
            proc.stdin.flush()
        return proc, initialized
    except Exception:
        proc.terminate()
        proc.wait(timeout=3)
        raise


def list_tools() -> dict[str, Any]:
    proc, initialized = _session()
    try:
        result = _rpc(proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        tools = result.get("tools", [])
        return {
            "connected": True,
            "server_info": initialized.get("serverInfo", {}),
            "protocol_version": initialized.get("protocolVersion"),
            "tools": tools,
            "tool_count": len(tools),
        }
    finally:
        proc.terminate()
        proc.wait(timeout=3)


def call_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if not name or len(name) > 200:
        raise ValueError("Invalid MCP tool name.")
    if not isinstance(arguments, dict):
        raise ValueError("MCP tool arguments must be an object.")
    proc, _ = _session()
    try:
        return _rpc(proc, {
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }, timeout=60.0)
    finally:
        proc.terminate()
        proc.wait(timeout=3)
