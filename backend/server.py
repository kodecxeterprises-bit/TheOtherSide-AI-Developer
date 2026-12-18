from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

CONFIG_DIR = Path(os.getenv("THE_OTHER_SIDE_CONFIG_DIR", Path.home() / "AppData" / "Roaming" / "THE_OTHER_SIDE_AI_DEVELOPER"))
CONFIG_DIR.mkdir(parents=True, exist_ok=True)
load_dotenv(CONFIG_DIR / ".env", override=False)
load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=False)

from google import genai
from google.genai import types
from agent.tools import list_project_files, read_project_file, project_root

app = FastAPI(title="THE OTHER SIDE AI DEVELOPER", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://tauri.localhost", "https://tauri.localhost", "tauri://localhost"],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

SYSTEM_INSTRUCTION = """You are THE OTHER SIDE AI DEVELOPER, an Unreal Engine 5.8 development assistant.
Be precise, practical, and honest. Inspect project files before making claims about them.
The project inspection tools are read-only. Never claim to have changed, created, deleted, compiled,
or tested anything unless a tool actually did it. Never expose secrets. Preserve existing gameplay,
assets, and story canon. Explain proposed edits and obtain explicit approval before any future write
operation. Prefer small reversible changes and solutions suitable for modest hardware.
The game THE OTHER SIDE is a grounded story about friendship, survival, loyalty, betrayal, and
consequences. Do not glorify gang activity.
"""

FUNCTION_DECLARATIONS = [
    types.FunctionDeclaration(
        name="list_project_files",
        description="List text and asset file paths in the configured Unreal project. Generated/cache folders and sensitive files are excluded.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={"subdirectory": types.Schema(type=types.Type.STRING, description="Optional project-relative directory, such as Content or Config.")},
        ),
    ),
    types.FunctionDeclaration(
        name="read_project_file",
        description="Read a UTF-8 text file inside the configured Unreal project. Files over 100 KB and sensitive files are blocked.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={"relative_path": types.Schema(type=types.Type.STRING, description="Project-relative file path.")},
            required=["relative_path"],
        ),
    ),
]
TOOL = types.Tool(function_declarations=FUNCTION_DECLARATIONS)
SESSIONS: dict[str, list[Any]] = {}


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=12000)
    session_id: str = Field(default="default", min_length=1, max_length=100)


class SettingsRequest(BaseModel):
    project_path: str = Field(min_length=1, max_length=1000)


class ApiKeyRequest(BaseModel):
    api_key: str = Field(min_length=10, max_length=500)


def _client():
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        raise HTTPException(status_code=400, detail="Gemini API key is not configured. Add GEMINI_API_KEY to the app .env settings file.")
    return genai.Client(api_key=key)


@app.get("/api/status")
def status():
    key_configured = bool(os.getenv("GEMINI_API_KEY", "").strip())
    try:
        root = str(project_root())
        project_configured = True
    except Exception:
        root = None
        project_configured = False
    return {
        "ok": True,
        "service": "THE OTHER SIDE AI DEVELOPER backend",
        "gemini_configured": key_configured,
        "project_configured": project_configured,
        "project_path": root,
    }


@app.get("/api/project")
def project():
    try:
        return {"configured": True, "root": str(project_root())}
    except Exception as exc:
        return {"configured": False, "root": None, "message": str(exc)}


@app.post("/api/settings")
def save_settings(request: ApiKeyRequest):
    env_path = CONFIG_DIR / ".env"
    existing = {}
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                existing[k.strip()] = v.strip()
    existing["GEMINI_API_KEY"] = request.api_key.strip()
    existing.setdefault("GEMINI_MODEL", "gemini-3.5-flash-lite")
    env_path.write_text("\\n".join(f"{k}={v}" for k, v in existing.items()) + "\\n", encoding="utf-8")
    os.environ["GEMINI_API_KEY"] = request.api_key.strip()
    return {"saved": True, "gemini_configured": True}


@app.post("/api/project")
def set_project(request: SettingsRequest):
    path = Path(request.project_path).expanduser().resolve()
    if not path.exists() or not path.is_dir() or not (path / "TheOtherSide.uproject").exists():
        raise HTTPException(status_code=400, detail="Choose the folder containing TheOtherSide.uproject.")
    env_path = CONFIG_DIR / ".env"
    existing = {}
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                existing[k.strip()] = v.strip()
    existing["THE_OTHER_SIDE_PROJECT"] = str(path)
    env_path.write_text("\n".join(f"{k}={v}" for k, v in existing.items()) + "\n", encoding="utf-8")
    os.environ["THE_OTHER_SIDE_PROJECT"] = str(path)
    return {"configured": True, "root": str(path)}


@app.post("/api/chat")
def chat(request: ChatRequest):
    client = _client()
    history = SESSIONS.setdefault(request.session_id, [])
    history.append(types.Content(role="user", parts=[types.Part(text=request.message)]))
    model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    try:
        for _ in range(5):
            response = client.models.generate_content(
                model=model,
                contents=history,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_INSTRUCTION,
                    temperature=0.3,
                    tools=[TOOL],
                ),
            )
            if not response.candidates:
                raise RuntimeError("Gemini returned an empty response.")
            model_content = response.candidates[0].content
            history.append(model_content)
            function_calls = [part.function_call for part in (model_content.parts or []) if part.function_call]
            if not function_calls:
                answer = response.text or "I couldn't generate a text response. Please try again."
                return {"reply": answer, "session_id": request.session_id}
            function_responses = []
            for call in function_calls:
                args = dict(call.args or {})
                try:
                    if call.name == "list_project_files":
                        result = list_project_files(**args)
                    elif call.name == "read_project_file":
                        result = read_project_file(**args)
                    else:
                        result = {"error": "Unknown tool"}
                except Exception as exc:
                    result = {"error": str(exc)}
                function_responses.append(types.Part.from_function_response(name=call.name, response=result))
            history.append(types.Content(role="user", parts=function_responses))
        return {"reply": "I reached the tool-call limit for this turn. Please narrow the request and try again.", "session_id": request.session_id}
    except HTTPException:
        raise
    except Exception as exc:
        if history and history[-1].role == "user":
            history.pop()
        raise HTTPException(status_code=502, detail=f"Gemini request failed: {exc}") from exc


@app.post("/api/reset")
def reset_session(session_id: str = "default"):
    SESSIONS.pop(session_id, None)
    return {"ok": True}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8765, log_level="warning")
