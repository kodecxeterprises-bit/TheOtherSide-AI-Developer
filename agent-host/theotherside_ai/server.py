from __future__ import annotations
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from .bridge import UnrealBridge, UnrealBridgeError
from .config import Settings
from .gemini import GeminiProvider, GeminiError
from .workspace import Workspace

class Handler(BaseHTTPRequestHandler):
    settings = Settings.load()
    bridge = UnrealBridge(settings)
    gemini = GeminiProvider(settings)
    workspace = Workspace(settings.workspace)

    def _send(self, status: int, payload: dict):
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/health":
            return self._send(200, {"ok": True, "version": "3.0.0", "provider": "gemini"})
        if self.path == "/unreal/ping":
            try:
                return self._send(200, self.bridge.request("ping"))
            except (UnrealBridgeError, OSError) as exc:
                return self._send(503, {"ok": False, "error": str(exc)})
        if self.path == "/unreal/project":
            try:
                return self._send(200, self.bridge.request("get_project_info"))
            except (UnrealBridgeError, OSError) as exc:
                return self._send(503, {"ok": False, "error": str(exc)})
        if self.path == "/workspace/files":
            return self._send(200, {"ok": True, "files": self.workspace.list_files()})
        return self._send(404, {"ok": False, "error": "not_found"})

    def do_POST(self):
        if self.path != "/ai/plan":
            return self._send(404, {"ok": False, "error": "not_found"})
        if self.headers.get("Origin") not in (None, "http://127.0.0.1:8765", "http://localhost:8765"):
            return self._send(403, {"ok": False, "error": "origin_not_allowed"})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if size < 1 or size > 32_000:
                return self._send(413, {"ok": False, "error": "invalid_body_size"})
            body = json.loads(self.rfile.read(size))
            prompt = body.get("prompt", "")
            if not isinstance(prompt, str) or len(prompt) > 20_000:
                return self._send(400, {"ok": False, "error": "invalid_prompt"})
            result = self.gemini.generate(prompt, "You are The Other Side AI Developer, a careful Unreal Engine 5.8 game development assistant. Produce actionable plans, identify assumptions, and never claim an editor action ran unless a tool verified it. Do not invent project state.")
            return self._send(200, {"ok": True, "plan": result})
        except (ValueError, json.JSONDecodeError) as exc:
            return self._send(400, {"ok": False, "error": str(exc)})
        except GeminiError as exc:
            return self._send(502, {"ok": False, "error": str(exc)})

    def log_message(self, fmt, *args):
        print("[TOSAI]", fmt % args)

def main():
    settings = Settings.load()
    server = ThreadingHTTPServer(("127.0.0.1", 8765), Handler)
    print(f"The Other Side AI 3.0 host ready on http://127.0.0.1:8765 | workspace={settings.workspace}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()

if __name__ == "__main__":
    main()