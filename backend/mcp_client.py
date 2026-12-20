from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import threading
from typing import Any


class MCPConfigurationError(RuntimeError):
    pass


def _command() -> list[str]:
    raw = os.getenv("THE_OTHER_SIDE_MCP_COMMAND", "").strip()
    if not raw:
        raise MCPConfigurationError(
            "Unreal MCP is not configured. Set THE_OTHER_SIDE_MCP_COMMAND and "
            "THE_OTHER_SIDE_MCP_ARGS in the private backend .env file."
        )
    try:
        args = json.loads(os.getenv("THE_OTHER_SIDE_MCP_ARGS", "[]"))
    except json.JSONDecodeError as exc:
        raise MCPConfigurationError("THE_OTHER_SIDE_MCP_ARGS must be a JSON array.") from exc
    if not isinstance(args, list) or not all(isinstance(item, str) for item in args):
        raise MCPConfigurationError("THE_OTHER_SIDE_MCP_ARGS must be a JSON array of strings.")
    return [shutil.which(raw) or raw, *args]


def _rpc(proc: subprocess.Popen[str], message: dict[str, Any], timeout: float = 12.0) -> dict[str, Any]:
    if proc.stdin is None or proc.stdout is None:
        raise RuntimeError("MCP process pipes are unavailable.")
    output: queue.Queue[str | None] = queue.Queue()

    def read_stdout() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            output.put(line)
        output.put(None)

    reader = threading.Thread(target=read_stdout, daemon=True)
    reader.start()
    proc.stdin.write(json.dumps(message, separators=(",", ":")) + "\n")
    proc.stdin.flush()
    while True:
        try:
            line = output.get(timeout=timeout)
        except queue.Empty as exc:
            raise TimeoutError("Timed out waiting for the Unreal MCP server response.") from exc
        if line is None:
            raise RuntimeError("Unreal MCP server closed its output before responding.")
        try:
            response = json.loads(line)
        except json.JSONDecodeError:
            continue
        if response.get("id") == message.get("id"):
            if "error" in response:
                raise RuntimeError(f"MCP error: {response['error']}")
            return response.get("result", {})


def _session() -> tuple[subprocess.Popen[str], queue.Queue[str | None], dict[str, Any]]:
    proc = subprocess.Popen(
        _command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True, encoding="utf-8", errors="replace", bufsize=1, shell=False,
    )
    output: queue.Queue[str | None] = queue.Queue()

    def read_stdout() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            output.put(line)
        output.put(None)

    threading.Thread(target=read_stdout, daemon=True).start()

    def request(message: dict[str, Any], timeout: float = 12.0) -> dict[str, Any]:
        if proc.stdin is None:
            raise RuntimeError("MCP process input is unavailable.")
        proc.stdin.write(json.dumps(message, separators=(",", ":")) + "\n")
        proc.stdin.flush()
        while True:
            try:
                line = output.get(timeout=timeout)
            except queue.Empty as exc:
                raise TimeoutError("Timed out waiting for the Unreal MCP server response.") from exc
            if line is None:
                raise RuntimeError("Unreal MCP server closed its output before responding.")
            try:
                response = json.loads(line)
            except json.JSONDecodeError:
                continue
            if response.get("id") == message.get("id"):
                if "error" in response:
                    raise RuntimeError(f"MCP error: {response['error']}")
                return response.get("result", {})

    try:
        initialized = request({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05", "capabilities": {},
                "clientInfo": {"name": "the-other-side-ai-developer", "version": "0.3.3"},
            },
        })
        if proc.stdin:
            proc.stdin.write(json.dumps({
                "jsonrpc": "2.0", "method": "notifications/initialized", "params": {}
            }) + "\n")
            proc.stdin.flush()
        return proc, output, initialized
    except Exception:
        _close(proc)
        raise


def _request(proc: subprocess.Popen[str], output: queue.Queue[str | None], message: dict[str, Any], timeout: float) -> dict[str, Any]:
    if proc.stdin is None:
        raise RuntimeError("MCP process input is unavailable.")
    proc.stdin.write(json.dumps(message, separators=(",", ":")) + "\n")
    proc.stdin.flush()
    while True:
        try:
            line = output.get(timeout=timeout)
        except queue.Empty as exc:
            raise TimeoutError("Timed out waiting for the Unreal MCP server response.") from exc
        if line is None:
            raise RuntimeError("Unreal MCP server closed its output before responding.")
        try:
            response = json.loads(line)
        except json.JSONDecodeError:
            continue
        if response.get("id") == message.get("id"):
            if "error" in response:
                raise RuntimeError(f"MCP error: {response['error']}")
            return response.get("result", {})


def _close(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=3)


def list_tools() -> dict[str, Any]:
    proc, output, initialized = _session()
    try:
        result = _request(proc, output, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}, 12.0)
        tools = result.get("tools", [])
        return {
            "connected": True, "server_info": initialized.get("serverInfo", {}),
            "protocol_version": initialized.get("protocolVersion"),
            "tools": tools, "tool_count": len(tools),
        }
    finally:
        _close(proc)


def call_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if not name or len(name) > 200:
        raise ValueError("Invalid MCP tool name.")
    if not isinstance(arguments, dict):
        raise ValueError("MCP tool arguments must be an object.")
    proc, output, _ = _session()
    try:
        return _request(proc, output, {
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }, 60.0)
    finally:
        _close(proc)
