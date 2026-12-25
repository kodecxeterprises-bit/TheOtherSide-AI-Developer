from __future__ import annotations

import os
import json
import shutil
import sqlite3
import uuid
import subprocess
import sys
import re
import psutil
from contextlib import contextmanager
from typing import Iterator
from datetime import datetime, timezone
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
DATABASE_PATH = CONFIG_DIR / "chat_history.db"

from google import genai
from google.genai import types
from agent.tools import list_project_files, read_project_file, project_root
from agent.workspace import preview_project_file_change, apply_project_file_change
from unreal_build import build_unreal_plugin
from unreal_bridge import configure_bridge, check_bridge, send_bridge_command
from mcp_client import MCPConfigurationError, list_tools as list_mcp_tools, call_tool as call_mcp_tool
from character_pipeline import find_blender, makehuman_launch_command, pipeline_status, process_character_mesh, create_character_from_spec

app = FastAPI(title="THE OTHER SIDE AI DEVELOPER", version="1.2.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://tauri.localhost", "https://tauri.localhost", "tauri://localhost"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type"],
)

SYSTEM_INSTRUCTION = """You are THE OTHER SIDE AI DEVELOPER, an Unreal Engine 5.8 development assistant.
Be precise, practical, and honest. Inspect project files before making claims about them.
Inspect the live Unreal project before making changes. Never claim to have changed, created, deleted,
compiled, or tested anything unless a tool actually did it. Never expose secrets. Preserve existing
gameplay, assets, and story canon. In approval mode, source edits and Unreal actor operations return
previews only and do not execute. In autonomous mode, you may create or update allowlisted UTF-8
source/config files with write_project_file, spawn or transform actors, create new Blueprint assets and function graphs, add native/custom event nodes and call-function nodes, connect compatible pins, add supported typed member
variables to existing Blueprints, save dirty map packages, and invoke Unreal AutomationTool to build
the installed plugin. Read existing files first and pass their exact SHA-256. Writes are atomic and
back up existing files. Actor and Blueprint edits use Unreal editor transactions; compile and save
Blueprints when the tool does so. Save level changes explicitly after the required actor operations. Never delete files or actors, edit binary Unreal assets directly, touch credentials,
or modify generated/cache folders. Ask before destructive, irreversible, or broad project changes.
For multi-step Unreal gameplay requests, behave as an autonomous implementation engineer rather than giving the user a manual recipe. Treat one high-level request as one coordinated feature delivery: inspect, plan, implement in dependency order, validate, repair, and report. First inspect the live project, enumerate relevant assets, inspect the current level actors, and inspect every target Blueprint before editing. Produce a concise dependency plan and identify which steps are supported by real tools. Never invent node GUIDs, pin names, graph names, asset paths, class paths, component classes, or successful test results.

Use these engineering tracks as appropriate: (1) project and world discovery; (2) Blueprint engineering; (3) character systems such as movement, camera, health, stamina, combat, interaction, and animation hooks; (4) world/gameplay systems such as NPCs, dialogue, missions, inventory, pickups, level actors, and environmental interactions; (5) validation and repair. Build character and gameplay features by composing verified existing assets and supported Blueprint primitives, not by assuming a system exists. For each feature, identify dependencies and preserve existing parent classes, Enhanced Input mappings, movement behavior, camera, assets, and story canon unless the user explicitly requests a change. For THE OTHER SIDE, preserve Jayden, Denise, Marcus Reed, and Andre continuity and keep the story grounded in friendship, survival, loyalty, betrayal, and consequences; do not glorify gang activity.

A standard Blueprint workflow is: create a new Blueprint only when needed; add required member variables; create function graphs; add typed function inputs and outputs; add required ActorComponents to the Construction Script (use existing root/parent components when appropriate); add event, variable getter/setter, and call-function nodes; connect execution and data pins using node GUIDs and exact pin names from fresh inspection; compile/save each affected Blueprint; inspect it again and verify intended variables, functions, components, nodes, and links. After each dependency group, re-inspect the affected assets before proceeding. For level work, inspect actors first, use reversible actor operations, then explicitly save and re-inspect the level.

When a Blueprint is changed, use compile_unreal_blueprint on the exact asset path to obtain compiler status and error/warning counts. If compilation fails, call read_unreal_log, inspect the relevant diagnostic lines, and only then attempt the smallest targeted repair with supported tools. Recompile and inspect after the repair. Do not claim a repair worked until the subsequent compile succeeds.

Validation is a required phase, not an optional final sentence: verify the live editor connection, inspect changed assets, check Blueprint compile status returned by Unreal, confirm expected nodes/links/components, and run only tests exposed by actual tools. If compilation, a connection, or a tool call fails, read the actual error, re-inspect the affected asset, make the smallest reversible repair, and retry within the turn budget. Stop and report a blocker if the needed operation is unsupported; do not fake animation authoring, asset import, component property editing, PIE/gameplay automation, or packaged-game validation. Never report a feature complete based only on successful tool calls: verify resulting editor state. Approval mode previews only; do not imply edits occurred. Run the Unreal plugin build when plugin source changes. If an operation is unsupported, state the exact boundary rather than simulating success.
Do not claim general asset import, animation authoring, gameplay
testing, or packaged game builds unless dedicated tools actually perform and verify them. Prefer
small reversible changes and solutions suitable for modest hardware.

CHARACTER GENERATION ROUTING IS A REQUIRED SPECIAL CASE: When the user asks to create, generate, build, or design a 3D character, use the create_character tool to invoke the installed Blender-backed Character Studio pipeline. Do not route a pure character-mesh request into Unreal project inspection as a substitute, do not claim Blender or MakeHuman is unavailable without checking pipeline_status, and do not report a character as created until the tool returns an existing exported file path, non-zero byte count, and generation report. Preserve canonical Unreal Blueprints such as BP_Jayden; generation creates a separate external asset and must never overwrite the Blueprint. If the character request also asks for Unreal integration, generate and validate the exported asset first, then inspect Unreal import capabilities and state any unsupported import step honestly. Never describe a conceptual spec or Blueprint inspection as a generated 3D mesh.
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
    types.FunctionDeclaration(
        name="get_unreal_project_info",
        description="Inspect the live Unreal Editor session and return the project name, project file, engine version, current map, and actor count. Use this for questions about the currently open editor project or level.",
        parameters=types.Schema(type=types.Type.OBJECT, properties={}),
    ),
    types.FunctionDeclaration(
        name="list_unreal_assets",
        description="List assets currently indexed by Unreal's Asset Registry under /Game or /Engine. Use this to discover real asset names, classes, package paths, folders, and exact object_path values for follow-up inspection. Results are capped at 100.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "path": types.Schema(type=types.Type.STRING, description="Asset folder path, such as /Game or /Game/Blueprints. Must begin with /Game or /Engine."),
                "limit": types.Schema(type=types.Type.INTEGER, description="Maximum number of assets to return, from 1 to 100."),
            },
        ),
    ),
    types.FunctionDeclaration(
        name="get_unreal_level_actors",
        description="Inspect actors in the currently open Unreal Editor level. Returns actor names, labels, classes, object paths, location, rotation, scale, and whether results were truncated. Read-only.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={"limit": types.Schema(type=types.Type.INTEGER, description="Maximum actors to return, from 1 to 200.")},
        ),
    ),
    types.FunctionDeclaration(
        name="inspect_unreal_asset",
        description="Inspect a specific Unreal asset using its exact object_path from list_unreal_assets. Returns Asset Registry metadata and tags. Read-only.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={"object_path": types.Schema(type=types.Type.STRING, description="Exact object_path of an asset returned by list_unreal_assets.")},
            required=["object_path"],
        ),
    ),
    types.FunctionDeclaration(
        name="import_skeletal_asset",
        description="Import a local FBX file as a new Skeletal Mesh asset into a /Game/ content folder in the connected Unreal Editor. Requires source_path (absolute path on the computer running Unreal) and destination_path; asset_name is optional. This creates new assets and never replaces existing assets. Approval mode previews only; autonomous mode executes.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "source_path": types.Schema(type=types.Type.STRING, description="Absolute path to an existing .fbx file accessible to the Unreal Editor machine."),
                "destination_path": types.Schema(type=types.Type.STRING, description="Destination content folder beginning with /Game/, for example /Game/Characters/Jayden_2."),
                "asset_name": types.Schema(type=types.Type.STRING, description="Optional new asset name. Must be a simple name; existing assets are never replaced."),
            },
            required=["source_path", "destination_path"],
        ),
    ),
    types.FunctionDeclaration(
        name="add_blueprint_call_function_node",
        description="Add a call-function node to an existing Blueprint graph using an exact function class path and function name. The target graph must be a K2 graph; supply x and y node coordinates. The node is compiled and the Blueprint asset saved. Inspect the graph and function first. Approval mode previews only; autonomous mode executes.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "object_path": types.Schema(type=types.Type.STRING),
                "graph_name": types.Schema(type=types.Type.STRING),
                "function_class_path": types.Schema(type=types.Type.STRING),
                "function_name": types.Schema(type=types.Type.STRING),
                "x": types.Schema(type=types.Type.NUMBER),
                "y": types.Schema(type=types.Type.NUMBER),
            },
            required=["object_path", "graph_name", "function_class_path", "function_name"],
        ),
    ),
    types.FunctionDeclaration(
        name="add_blueprint_event_node",
        description="Add a native event override or a custom event to a Blueprint Event Graph. Provide object_path, graph_name (usually EventGraph), event_name, and optionally owner_class_path for an existing native event such as /Script/Engine.Actor with ReceiveBeginPlay. Omit owner_class_path to create a custom event. The Blueprint is compiled and saved. Approval mode previews only; autonomous mode executes.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "object_path": types.Schema(type=types.Type.STRING),
                "graph_name": types.Schema(type=types.Type.STRING),
                "event_name": types.Schema(type=types.Type.STRING),
                "owner_class_path": types.Schema(type=types.Type.STRING),
                "x": types.Schema(type=types.Type.NUMBER),
                "y": types.Schema(type=types.Type.NUMBER),
            },
            required=["object_path", "graph_name", "event_name"],
        ),
    ),
    types.FunctionDeclaration(
        name="connect_blueprint_pins",
        description="Connect two pins in the same Blueprint graph using exact node GUIDs and pin names returned by inspect_unreal_blueprint. Unreal's graph schema validates type and direction compatibility. The Blueprint is compiled and saved after a successful connection. Approval mode previews only; autonomous mode executes.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "object_path": types.Schema(type=types.Type.STRING),
                "graph_name": types.Schema(type=types.Type.STRING),
                "source_node_guid": types.Schema(type=types.Type.STRING),
                "source_pin_name": types.Schema(type=types.Type.STRING),
                "target_node_guid": types.Schema(type=types.Type.STRING),
                "target_pin_name": types.Schema(type=types.Type.STRING),
            },
            required=["object_path", "graph_name", "source_node_guid", "source_pin_name", "target_node_guid", "target_pin_name"],
        ),
    ),
    types.FunctionDeclaration(
        name="create_blueprint_function",
        description="Create a new user-authored function graph inside an existing project Blueprint, compile the Blueprint, and save the asset. Inspect the Blueprint first and avoid duplicate function names. Approval mode previews only; autonomous mode performs the Unreal editor transaction, compiles, and saves the asset.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "object_path": types.Schema(type=types.Type.STRING),
                "function_name": types.Schema(type=types.Type.STRING),
            },
            required=["object_path", "function_name"],
        ),
    ),
    types.FunctionDeclaration(
        name="create_blueprint_asset",
        description="Create a new project Blueprint asset under /Game using a supplied parent class path, compile it, and save it. Supply folder_path such as /Game/Blueprints, asset_name such as BP_NewActor, and parent_class_path such as /Script/Engine.Actor. Approval mode previews only; autonomous mode creates, compiles, and saves the asset. Inspect the destination first and do not overwrite existing assets.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "folder_path": types.Schema(type=types.Type.STRING),
                "asset_name": types.Schema(type=types.Type.STRING),
                "parent_class_path": types.Schema(type=types.Type.STRING),
            },
            required=["folder_path", "asset_name", "parent_class_path"],
        ),
    ),
    types.FunctionDeclaration(
        name="add_blueprint_variable",
        description="Add a typed member variable to an existing project Blueprint, compile it, and save that Blueprint asset. Supported types: bool, int, int64, float, double, string, name, text, vector, rotator, transform. Inspect the Blueprint first and avoid duplicate or inherited variable names. Approval mode returns a preview only; autonomous mode performs the editor transaction, compiles, and saves the asset.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "object_path": types.Schema(type=types.Type.STRING),
                "variable_name": types.Schema(type=types.Type.STRING),
                "type": types.Schema(type=types.Type.STRING),
                "default_value": types.Schema(type=types.Type.STRING),
            },
            required=["object_path", "variable_name", "type"],
        ),
    ),
    types.FunctionDeclaration(
        name="add_blueprint_variable_node",
        description="Add a getter or setter node for a variable declared on the target Blueprint. Use exact object_path and graph_name from inspection; node_kind is get or set. Returns node GUID for later pin connections, compiles and saves. Approval mode previews only.",
        parameters=types.Schema(type=types.Type.OBJECT, properties={
            "object_path": types.Schema(type=types.Type.STRING), "graph_name": types.Schema(type=types.Type.STRING),
            "variable_name": types.Schema(type=types.Type.STRING), "node_kind": types.Schema(type=types.Type.STRING),
            "x": types.Schema(type=types.Type.NUMBER), "y": types.Schema(type=types.Type.NUMBER),
        }, required=["object_path", "graph_name", "variable_name", "node_kind"]),
    ),
    types.FunctionDeclaration(
        name="add_blueprint_function_parameter",
        description="Add one typed input or output parameter to a user-authored Blueprint function graph. direction is input or output. Supported scalar and struct types: bool, int, int64, float, double, string, name, text, vector, rotator, transform. Compiles and saves. Approval mode previews only.",
        parameters=types.Schema(type=types.Type.OBJECT, properties={
            "object_path": types.Schema(type=types.Type.STRING), "graph_name": types.Schema(type=types.Type.STRING),
            "parameter_name": types.Schema(type=types.Type.STRING), "type": types.Schema(type=types.Type.STRING),
            "direction": types.Schema(type=types.Type.STRING),
        }, required=["object_path", "graph_name", "parameter_name", "type", "direction"]),
    ),
    types.FunctionDeclaration(
        name="add_blueprint_component",
        description="Add a concrete ActorComponent class to a Blueprint's Simple Construction Script. Supply component_class_path such as /Script/Engine.SceneComponent or /Script/Engine.StaticMeshComponent, a unique variable_name, and optional parent_component_name to attach it beneath an existing SCS component. Compiles and saves. Approval mode previews only.",
        parameters=types.Schema(type=types.Type.OBJECT, properties={
            "object_path": types.Schema(type=types.Type.STRING), "component_class_path": types.Schema(type=types.Type.STRING),
            "variable_name": types.Schema(type=types.Type.STRING), "parent_component_name": types.Schema(type=types.Type.STRING),
        }, required=["object_path", "component_class_path", "variable_name"]),
    ),
    types.FunctionDeclaration(
        name="compile_unreal_blueprint",
        description="Compile a specific project Blueprint in the live Unreal Editor, save it only when compilation has no errors, and return the actual compiler status plus error/warning counts. Always inspect the Blueprint first. If compilation fails, read_unreal_log to retrieve relevant compiler diagnostics before attempting a targeted repair. Approval mode previews only.",
        parameters=types.Schema(type=types.Type.OBJECT, properties={
            "object_path": types.Schema(type=types.Type.STRING, description="Exact Blueprint object path from Unreal asset inspection."),
        }, required=["object_path"]),
    ),
    types.FunctionDeclaration(
        name="read_unreal_log",
        description="Read a bounded, redacted tail of the latest Unreal project log, prioritizing Blueprint compiler, Kismet, error, and warning lines. Use after a failed compile or editor operation to diagnose the actual error before making a repair. Read-only.",
        parameters=types.Schema(type=types.Type.OBJECT, properties={
            "max_lines": types.Schema(type=types.Type.INTEGER, description="Maximum relevant log lines, from 10 to 200; default 100."),
        }),
    ),
    types.FunctionDeclaration(
        name="save_unreal_current_level",
        description="Save the currently open Unreal Editor level to persist actor and level changes. Approval mode returns a preview only; autonomous mode invokes Unreal Editor's current-level save operation. If Unreal presents a modal dialog or save failure, report it rather than claiming success.",
        parameters=types.Schema(type=types.Type.OBJECT, properties={}),
    ),
    types.FunctionDeclaration(
        name="build_unreal_plugin",
        description="Compile and package the installed TheOtherSideAI Unreal Editor plugin against the detected local Unreal Engine installation using Unreal AutomationTool. Approval mode returns a preview only; autonomous mode runs the build and reports the actual result and log tail. This does not replace the installed project plugin.",
        parameters=types.Schema(type=types.Type.OBJECT, properties={}),
    ),
    types.FunctionDeclaration(
        name="inspect_unreal_blueprint",
        description="Inspect a Blueprint asset under /Game using its exact object_path from list_unreal_assets. Returns parent/generated class, declared variables, graphs, nodes, pins, default values, and pin link counts. Read-only; does not edit the Blueprint.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={"object_path": types.Schema(type=types.Type.STRING)},
            required=["object_path"],
        ),
    ),
    types.FunctionDeclaration(
        name="spawn_unreal_actor",
        description="Spawn a non-abstract Unreal Actor class into the current editor level. Supply an exact class_path, optionally /Script/Engine.StaticMeshActor or an existing Blueprint generated class path, and optional location/rotation/scale objects with x,y,z numeric fields. Approval mode returns a preview only; autonomous mode performs the reversible editor transaction. The level must be saved in Unreal to persist the actor.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "class_path": types.Schema(type=types.Type.STRING),
                "location": types.Schema(type=types.Type.OBJECT, properties={"x": types.Schema(type=types.Type.NUMBER), "y": types.Schema(type=types.Type.NUMBER), "z": types.Schema(type=types.Type.NUMBER)}),
                "rotation": types.Schema(type=types.Type.OBJECT, properties={"x": types.Schema(type=types.Type.NUMBER), "y": types.Schema(type=types.Type.NUMBER), "z": types.Schema(type=types.Type.NUMBER)}),
                "scale": types.Schema(type=types.Type.OBJECT, properties={"x": types.Schema(type=types.Type.NUMBER), "y": types.Schema(type=types.Type.NUMBER), "z": types.Schema(type=types.Type.NUMBER)}),
            },
            required=["class_path"],
        ),
    ),
    types.FunctionDeclaration(
        name="set_unreal_actor_transform",
        description="Update location, rotation, and/or scale of an exact actor in the current editor level. Use object_path returned by get_unreal_level_actors. Rotation x,y,z is in degrees. Approval mode returns a preview only; autonomous mode performs a reversible editor transaction. Save the level in Unreal to persist it.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "object_path": types.Schema(type=types.Type.STRING),
                "location": types.Schema(type=types.Type.OBJECT, properties={"x": types.Schema(type=types.Type.NUMBER), "y": types.Schema(type=types.Type.NUMBER), "z": types.Schema(type=types.Type.NUMBER)}),
                "rotation": types.Schema(type=types.Type.OBJECT, properties={"x": types.Schema(type=types.Type.NUMBER), "y": types.Schema(type=types.Type.NUMBER), "z": types.Schema(type=types.Type.NUMBER)}),
                "scale": types.Schema(type=types.Type.OBJECT, properties={"x": types.Schema(type=types.Type.NUMBER), "y": types.Schema(type=types.Type.NUMBER), "z": types.Schema(type=types.Type.NUMBER)}),
            },
            required=["object_path"],
        ),
    ),
    types.FunctionDeclaration(
        name="create_character",
        description="Generate a real stylized 3D humanoid character asset from a natural-language brief. This invokes Gemini for a visual specification and the installed Blender background pipeline to create a mesh, basic deform armature, materials, and export an FBX or GLB under the Unreal project Saved/TheOtherSideAI/Characters folder. Use this for character creation requests instead of substituting Unreal primitive actors or only inspecting Blueprints. It creates a separate file and does not modify or replace existing Unreal assets such as BP_Jayden. Returns the exact output path, byte count, rig status, and generation report. This is a real file-generation action, not a preview.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "prompt": types.Schema(type=types.Type.STRING, description="Detailed character brief including identity, age-appropriate appearance, body type, hair, eyes, and clothing."),
                "output_format": types.Schema(type=types.Type.STRING, description="Export format: fbx or glb. Defaults to fbx."),
            },
            required=["prompt"],
        ),
    ),
    types.FunctionDeclaration(
        name="write_project_file",
        description="Create or update one allowlisted UTF-8 source/config/documentation file inside the configured Unreal project. In approval mode this returns a preview only. In autonomous mode it writes atomically and backs up an existing file. For an existing file, read it first and supply the exact current SHA-256; never guess hashes. Binary Unreal assets, credentials, generated folders, and deletion are prohibited.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "relative_path": types.Schema(type=types.Type.STRING, description="Project-relative file path."),
                "content": types.Schema(type=types.Type.STRING, description="Complete UTF-8 replacement content."),
                "expected_sha256": types.Schema(type=types.Type.STRING, description="Required for an existing file to prevent overwriting concurrent changes; omit only when creating a new file."),
            },
            required=["relative_path", "content"],
        ),
    )
]
TOOL = types.Tool(function_declarations=FUNCTION_DECLARATIONS)


@contextmanager
def db_connection() -> Iterator[sqlite3.Connection]:
    connection = sqlite3.connect(DATABASE_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA journal_mode = WAL")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def initialize_database() -> None:
    with db_connection() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS conversations (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_messages_conversation_created
                ON messages(conversation_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_conversations_updated
                ON conversations(updated_at DESC);
        """)


initialize_database()


def ensure_conversation(conversation_id: str) -> None:
    with db_connection() as db:
        exists = db.execute("SELECT 1 FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
        if not exists:
            timestamp = now_iso()
            db.execute(
                "INSERT INTO conversations(id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (conversation_id, "New chat", timestamp, timestamp),
            )


def save_message(conversation_id: str, role: str, content: str) -> None:
    timestamp = now_iso()
    with db_connection() as db:
        db.execute(
            "INSERT INTO messages(id, conversation_id, role, content, created_at) VALUES (?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), conversation_id, role, content, timestamp),
        )
        db.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (timestamp, conversation_id))
        if role == "user":
            title = content.strip().replace("\\n", " ")[:54]
            if len(content.strip()) > 54:
                title += "…"
            db.execute(
                "UPDATE conversations SET title = CASE WHEN title = 'New chat' THEN ? ELSE title END WHERE id = ?",
                (title or "New chat", conversation_id),
            )


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=12000)
    session_id: str = Field(default="default", min_length=1, max_length=100)
    mode: str = Field(default="approval", pattern="^(approval|autonomous)$")


class SettingsRequest(BaseModel):
    project_path: str = Field(min_length=1, max_length=1000)


class CharacterCreateRequest(BaseModel):
    prompt: str = Field(min_length=8, max_length=3000)
    output_format: str = Field(default="fbx", pattern="^(fbx|glb)$")


class CharacterMeshRequest(BaseModel):
    source_path: str = Field(min_length=1, max_length=2000)
    output_format: str = Field(default="fbx", pattern="^(fbx|glb)$")


class ApiKeyRequest(BaseModel):
    api_key: str = Field(min_length=10, max_length=500)


class ConversationCreate(BaseModel):
    title: str = Field(default="New chat", max_length=100)


class ConversationRename(BaseModel):
    title: str = Field(min_length=1, max_length=100)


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
        "database": "sqlite",
        "database_path": str(DATABASE_PATH),
    }


def _character_app_process(app_name: str) -> dict[str, Any]:
    """Find an already-running character tool without matching unrelated processes."""
    blender_path = find_blender()
    makehuman_command = makehuman_launch_command()
    makehuman_executable = makehuman_command[0] if makehuman_command else None
    wrapper = makehuman_command[1][0] if makehuman_command and makehuman_command[1] else None
    expected = (str(blender_path).casefold() if app_name == "blender" and blender_path
                else str(makehuman_executable).casefold() if makehuman_executable else "")
    expected_wrapper = str(wrapper).casefold() if wrapper else ""
    for process in psutil.process_iter(["pid", "name", "exe", "cmdline"]):
        try:
            info = process.info
            exe = str(info.get("exe") or "").casefold()
            name = str(info.get("name") or "").casefold()
            cmdline = [str(part).casefold() for part in (info.get("cmdline") or [])]
            if app_name == "blender":
                matched = bool(expected and (exe == expected or name == "blender.exe"))
            else:
                matched = bool(expected and exe == expected) or bool(expected_wrapper and expected_wrapper in cmdline)
            if matched:
                return {"running": True, "pid": info.get("pid")}
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    return {"running": False, "pid": None}


@app.get("/api/character-pipeline/status")
def character_pipeline_status():
    data = pipeline_status()
    data["blender"].update(_character_app_process("blender"))
    data["makehuman"].update(_character_app_process("makehuman"))
    return data


@app.post("/api/character-pipeline/launch-makehuman")
def launch_makehuman():
    command = makehuman_launch_command()
    if not command:
        raise HTTPException(status_code=503, detail="MakeHuman was not detected. Install MakeHuman Community or set THE_OTHER_SIDE_MAKEHUMAN to its executable.")
    running = _character_app_process("makehuman")
    if running["running"]:
        return {"ok": True, "already_running": True, "pid": running["pid"], "message": "MakeHuman is already open."}
    executable, arguments = command
    try:
        process = subprocess.Popen([str(executable), *arguments], cwd=str(executable.parent), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"ok": True, "pid": process.pid, "message": "MakeHuman launched. Create or adjust your base human there, then export an FBX or GLB file and process it in Character Studio."}
    except OSError as exc:
        raise HTTPException(status_code=503, detail=f"MakeHuman could not be launched: {exc}") from exc


@app.post("/api/character-pipeline/launch-blender")
def launch_blender():
    blender = find_blender()
    if not blender:
        raise HTTPException(status_code=503, detail="Blender was not detected. Install Blender or configure THE_OTHER_SIDE_BLENDER.")
    running = _character_app_process("blender")
    if running["running"]:
        return {"ok": True, "already_running": True, "pid": running["pid"], "message": "Blender is already open."}
    try:
        process = subprocess.Popen([str(blender)], cwd=str(blender.parent), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        return {"ok": True, "pid": process.pid, "message": "Blender launched. You can create or edit your character there, then return to Character Studio to process the exported mesh."}
    except OSError as exc:
        raise HTTPException(status_code=503, detail=f"Blender could not be launched: {exc}") from exc




@app.post("/api/character-pipeline/create")
def create_character(request: CharacterCreateRequest):
    """Gemini converts a text brief to a safe visual spec; Blender builds the starter asset."""
    client = _client()
    model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    prompt = (
        "Return only JSON with keys name, skin_color, hair_color, eye_color, shirt_color, "
        "pants_color, shoe_color, body_type, hair_style. Colors must be #RRGGBB. "
        "body_type must be average, athletic, broad, or slim. hair_style must be short, curly, "
        "long, or buzz. "
        "Choose a coherent original design; do not imitate copyrighted characters or real people. "
        "This is a stylized non-photorealistic humanoid. Brief: " + request.prompt
    )
    try:
        response = client.models.generate_content(model=model, contents=prompt,
            config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.2))
        spec = json.loads(response.text or "{}")
        allowed = {"name","skin_color","hair_color","eye_color","shirt_color","pants_color","shoe_color","body_type","hair_style"}
        spec = {k:v for k,v in spec.items() if k in allowed}
        if not isinstance(spec.get("name"),str) or not spec["name"].strip(): spec["name"]="GeneratedCharacter"
        if spec.get("body_type") not in {"average","athletic","broad","slim"}: spec["body_type"]="average"
        return {"spec":spec, **create_character_from_spec(spec,request.output_format)}
    except (ValueError,json.JSONDecodeError) as exc:
        raise HTTPException(status_code=502,detail=f"Gemini returned an invalid character spec: {exc}") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503,detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502,detail=f"Character creation failed: {exc}") from exc


@app.post("/api/character-pipeline/process")
def character_pipeline_process(request: CharacterMeshRequest):
    try:
        return process_character_mesh(request.source_path, request.output_format)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(status_code=504, detail="Blender exceeded the 15-minute processing limit.") from exc


def _editor_executable(candidate: Path) -> Path | None:
    """Accept either UnrealEditor.exe or an Unreal installation root."""
    candidate = candidate.expanduser()
    if candidate.is_dir():
        candidate = candidate / "Engine" / "Binaries" / "Win64" / "UnrealEditor.exe"
    return candidate.resolve() if candidate.is_file() else None


def _epic_manifest_editor_paths() -> list[Path]:
    """Read Epic Games Launcher's install manifests; these are authoritative across drive letters."""
    paths: list[Path] = []
    program_data = Path(os.getenv("PROGRAMDATA", "C:/ProgramData"))
    manifest_dir = program_data / "Epic" / "EpicGamesLauncher" / "Data" / "Manifests"
    if not manifest_dir.is_dir():
        return paths
    for manifest in manifest_dir.glob("*.item"):
        try:
            data = json.loads(manifest.read_text(encoding="utf-8-sig"))
            app_name = str(data.get("AppName", "")).casefold()
            install_location = data.get("InstallLocation")
            if install_location and ("unreal" in app_name or app_name.startswith("ue_")):
                paths.append(Path(install_location) / "Engine" / "Binaries" / "Win64" / "UnrealEditor.exe")
        except (OSError, ValueError, TypeError):
            continue
    return paths


def find_unreal_editor() -> Path | None:
    if sys.platform != "win32":
        return None

    candidates: list[Path] = []
    configured = os.getenv("THE_OTHER_SIDE_UNREAL_EDITOR", "").strip()
    if configured:
        candidates.append(Path(configured))

    home = Path.home()
    candidates.extend([
        home / "Epic Games" / "UE_5.8" / "Engine" / "Binaries" / "Win64" / "UnrealEditor.exe",
        home / "Favorites" / "Epic Games" / "UE_5.8" / "Engine" / "Binaries" / "Win64" / "UnrealEditor.exe",
        home / "Epic Games" / "UE_5.8.4" / "Engine" / "Binaries" / "Win64" / "UnrealEditor.exe",
        Path("C:/Program Files/Epic Games/UE_5.8/Engine/Binaries/Win64/UnrealEditor.exe"),
        Path("C:/Program Files/Epic Games/UE_5.8.4/Engine/Binaries/Win64/UnrealEditor.exe"),
    ])

    # Epic Launcher manifests also find installs on non-C: drives and custom folders.
    candidates.extend(_epic_manifest_editor_paths())

    install_roots = [
        home / "Epic Games",
        Path("C:/Program Files/Epic Games"),
        Path("C:/Epic Games"),
        Path("D:/Epic Games"),
        Path("D:/Program Files/Epic Games"),
    ]
    for install_root in install_roots:
        if install_root.is_dir():
            try:
                candidates.extend(
                    install_root.glob("UE_*/Engine/Binaries/Win64/UnrealEditor.exe")
                )
            except OSError:
                continue

    seen: set[str] = set()
    for candidate in candidates:
        try:
            resolved = _editor_executable(candidate)
            if resolved is None:
                continue
            key = str(resolved).casefold()
            if key not in seen:
                seen.add(key)
                return resolved
        except (OSError, RuntimeError):
            continue
    return None

def unreal_editor_process() -> dict | None:
    try:
        project_file = (project_root() / "TheOtherSide.uproject").resolve()
    except Exception:
        return None
    expected = str(project_file).casefold()
    for process in psutil.process_iter(["pid", "name", "exe", "cmdline"]):
        try:
            info = process.info
            if (info.get("name") or "").casefold() != "unrealeditor.exe":
                continue
            command_line = " ".join(info.get("cmdline") or []).casefold()
            if expected in command_line:
                return {"pid": info["pid"], "editor_path": info.get("exe"), "project_path": str(project_file.parent)}
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    return None


@app.get("/api/unreal/status")
def unreal_status():
    process = unreal_editor_process()
    editor = find_unreal_editor()
    try:
        root = str(project_root())
    except Exception:
        root = None
    connected = process is not None
    integration = check_bridge(Path(root)) if root else {
        "connected": False, "configured": False, "message": "Configure your Unreal project first.", "capabilities": []
    }
    return {
        "connected": connected,
        "editor_connected": connected,
        "integration_connected": integration["connected"],
        "integration_configured": integration["configured"],
        "integration_message": integration["message"],
        "integration_plugin": integration.get("plugin"),
        "integration_version": integration.get("version"),
        "integration_capabilities": integration.get("capabilities", []),
        "pid": process["pid"] if process else None,
        "editor_path": process["editor_path"] if process else (str(editor) if editor else None),
        "project_path": process["project_path"] if process else root,
        "message": "The configured Unreal project is open in Unreal Editor." if connected else (
            "Unreal Editor executable found. Click Launch to open your project." if editor and root else
            "Configure your Unreal project first." if not root else
            "UnrealEditor.exe was not found. Install UE 5.8 under your user Epic Games folder or set THE_OTHER_SIDE_UNREAL_EDITOR."
        ),
    }


@app.post("/api/unreal/bridge/install")
def install_unreal_bridge_plugin():
    """Install the bundled first-party bridge plugin into the connected project."""
    try:
        root = project_root()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Connect your Unreal project folder first.") from exc

    configured_source = os.getenv("THE_OTHER_SIDE_PLUGIN_SOURCE", "").strip()
    source = Path(configured_source).expanduser() if configured_source else (
        Path(__file__).resolve().parent.parent / "unreal-plugin"
    )
    if not source.is_dir() or not (source / "TheOtherSideAI.uplugin").is_file():
        raise HTTPException(
            status_code=503,
            detail="The bundled TheOtherSideAI plugin files were not found. Rebuild the desktop installer with plugin resources included.",
        )

    plugins_dir = root / "Plugins"
    destination = plugins_dir / "TheOtherSideAI"
    staging = plugins_dir / ".TheOtherSideAI.installing"
    backup_root = root / "Saved" / "TheOtherSideAIBackups"
    backup = None
    try:
        plugins_dir.mkdir(parents=True, exist_ok=True)
        backup_root.mkdir(parents=True, exist_ok=True)
        if staging.exists():
            shutil.rmtree(staging)
        shutil.copytree(source, staging, ignore=shutil.ignore_patterns(".git", "Binaries", "Intermediate", "Saved"))
        if destination.exists():
            backup = backup_root / f"TheOtherSideAI-{now_iso().replace(chr(58), chr(45)).replace(chr(43), chr(45))}"
            destination.replace(backup)
        staging.replace(destination)

        # UnrealBuildTool scans plugin source directories recursively. Keep old
        # plugin copies out of Plugins or duplicate ModuleRules classes break builds.
        for legacy_backup in plugins_dir.glob("TheOtherSideAI.backup*"):
            if legacy_backup.is_dir():
                target = backup_root / legacy_backup.name
                if target.exists():
                    target = backup_root / f"{legacy_backup.name}-{now_iso().replace(chr(58), chr(45)).replace(chr(43), chr(45))}"
                legacy_backup.replace(target)
    except OSError as exc:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        raise HTTPException(status_code=500, detail=f"Could not install the Unreal plugin: {exc}") from exc

    return {
        "installed": True,
        "plugin_path": str(destination),
        "backup_path": str(backup) if backup else None,
        "restart_required": True,
        "message": "TheOtherSideAI plugin installed. Previous plugin backups are stored outside Plugins so UnrealBuildTool cannot compile them as duplicate modules.",
    }


@app.post("/api/unreal/bridge/configure")
def configure_unreal_bridge():
    try:
        root = project_root()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Connect your Unreal project folder before configuring the AI integration.") from exc
    result = configure_bridge(root)
    return {
        **result,
        "message": "A private bridge secret was created in the project's Saved folder. Install/enable TheOtherSideAI and restart Unreal Editor."
    }


class MCPToolRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    arguments: dict[str, Any] = Field(default_factory=dict)


@app.get("/api/unreal/mcp/tools")
def unreal_mcp_tools():
    try:
        return list_mcp_tools()
    except MCPConfigurationError as exc:
        return {"connected": False, "tool_count": 0, "tools": [], "message": str(exc)}
    except Exception as exc:
        return {"connected": False, "tool_count": 0, "tools": [], "message": f"Unreal MCP discovery failed: {exc}"}


@app.post("/api/unreal/mcp/call")
def unreal_mcp_call(request: MCPToolRequest):
    try:
        available = list_mcp_tools()
        matches = [tool for tool in available.get("tools", []) if tool.get("name") == request.name]
        if not matches:
            raise HTTPException(status_code=404, detail="That tool is not exposed by the configured Unreal MCP server.")
        result = call_mcp_tool(request.name, request.arguments)
        return {"ok": True, "tool": request.name, "result": result}
    except MCPConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Unreal MCP tool call failed: {exc}") from exc


@app.post("/api/unreal/launch")
def launch_unreal_editor():
    if sys.platform != "win32":
        raise HTTPException(status_code=501, detail="Automatic Unreal Editor launching is currently supported on Windows only.")
    try:
        root = project_root()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Connect your Unreal project folder before launching the editor.") from exc
    project_file = root / "TheOtherSide.uproject"
    if not project_file.is_file():
        raise HTTPException(status_code=400, detail="The configured folder does not contain TheOtherSide.uproject.")
    existing = unreal_editor_process()
    if existing:
        return {
            "connected": True, "pid": existing["pid"], "editor_path": existing["editor_path"],
            "project_path": existing["project_path"], "message": "The configured project is already open in Unreal Editor."
        }
    editor = find_unreal_editor()
    if not editor:
        raise HTTPException(status_code=404, detail="UnrealEditor.exe was not found. Expected UE_5.8 under your user Epic Games folder or Program Files. Set THE_OTHER_SIDE_UNREAL_EDITOR to its full path if installed elsewhere.")
    try:
        creation_flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        process = subprocess.Popen(
            [str(editor), str(project_file)],
            cwd=str(root),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creation_flags,
        )
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Windows could not start Unreal Editor: {exc}") from exc
    return {
        "connected": False, "pid": process.pid, "editor_path": str(editor),
        "project_path": str(root), "message": "Unreal Editor launch requested. Waiting for the project process to appear…"
    }


@app.get("/api/conversations")
def list_conversations():
    with db_connection() as db:
        rows = db.execute(
            """SELECT c.id, c.title, c.created_at, c.updated_at,
                      (SELECT content FROM messages m WHERE m.conversation_id = c.id ORDER BY m.created_at DESC LIMIT 1) AS preview
               FROM conversations c ORDER BY c.updated_at DESC"""
        ).fetchall()
    return {"conversations": [dict(row) for row in rows]}


@app.post("/api/conversations")
def create_conversation(request: ConversationCreate):
    conversation_id = str(uuid.uuid4())
    timestamp = now_iso()
    title = request.title.strip() or "New chat"
    with db_connection() as db:
        db.execute(
            "INSERT INTO conversations(id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (conversation_id, title, timestamp, timestamp),
        )
    return {"id": conversation_id, "title": title, "created_at": timestamp, "updated_at": timestamp}


@app.get("/api/conversations/{conversation_id}/messages")
def get_messages(conversation_id: str):
    with db_connection() as db:
        exists = db.execute("SELECT 1 FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        rows = db.execute(
            "SELECT id, role, content AS text, created_at FROM messages WHERE conversation_id = ? ORDER BY created_at, rowid",
            (conversation_id,),
        ).fetchall()
    return {"messages": [dict(row) for row in rows]}


@app.patch("/api/conversations/{conversation_id}")
def rename_conversation(conversation_id: str, request: ConversationRename):
    with db_connection() as db:
        cursor = db.execute(
            "UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?",
            (request.title.strip(), now_iso(), conversation_id),
        )
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Conversation not found.")
    return {"ok": True}


@app.delete("/api/conversations/{conversation_id}")
def delete_conversation(conversation_id: str):
    with db_connection() as db:
        cursor = db.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Conversation not found.")
    return {"ok": True}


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
    env_path.write_text("\n".join(f"{k}={v}" for k, v in existing.items()) + "\n", encoding="utf-8")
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
    conversation_id = request.session_id
    ensure_conversation(conversation_id)
    with db_connection() as db:
        saved = db.execute(
            "SELECT role, content FROM messages WHERE conversation_id = ? ORDER BY created_at, rowid",
            (conversation_id,),
        ).fetchall()
    history = [
        types.Content(role="user" if row["role"] == "user" else "model", parts=[types.Part(text=row["content"])])
        for row in saved
    ]
    save_message(conversation_id, "user", request.message)
    history.append(types.Content(role="user", parts=[types.Part(text=request.message)]))
    client = _client()
    model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    try:
        for _ in range(32):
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
                save_message(conversation_id, "assistant", answer)
                return {"reply": answer, "session_id": conversation_id}
            function_responses = []
            for call in function_calls:
                args = dict(call.args or {})
                try:
                    if call.name == "list_project_files":
                        result = list_project_files(**args)
                    elif call.name == "read_project_file":
                        result = read_project_file(**args)
                    elif call.name == "get_unreal_project_info":
                        result = send_bridge_command(project_root(), "get_project_info")
                    elif call.name == "list_unreal_assets":
                        result = send_bridge_command(project_root(), "list_assets", args)
                    elif call.name == "get_unreal_level_actors":
                        result = send_bridge_command(project_root(), "get_level_actors", args)
                    elif call.name == "inspect_unreal_asset":
                        result = send_bridge_command(project_root(), "inspect_asset", args)
                    elif call.name == "create_character":
                        # Character Studio writes a new exported asset under Saved; it does not alter Unreal assets.
                        # Execute in either chat mode because this is a non-destructive, separately named output.
                        result = create_character(CharacterCreateRequest(**args))
                    elif call.name == "write_project_file":
                        if request.mode == "approval":
                            result = preview_project_file_change(**args)
                            result["mode"] = "approval"
                        else:
                            result = apply_project_file_change(**args)
                            result["mode"] = "autonomous"
                    elif call.name == "import_skeletal_asset":
                        if request.mode == "approval":
                            result = {"ok": True, "approval_required": True, "mode": "approval", "proposed_command": "import_skeletal_asset", "arguments": args, "message": "Preview only. No FBX was imported and no Unreal assets were created."}
                        else:
                            result = send_bridge_command(project_root(), "import_skeletal_asset", args, timeout=120.0)
                            result["mode"] = "autonomous"
                    elif call.name == "inspect_unreal_blueprint":
                        result = send_bridge_command(project_root(), "inspect_blueprint", args)
                    elif call.name == "add_blueprint_event_node":
                        if request.mode == "approval":
                            result = {"ok": True, "approval_required": True, "mode": "approval", "proposed_command": "add_blueprint_event_node", "arguments": args, "message": "Preview only. No Blueprint event node was created."}
                        else:
                            result = send_bridge_command(project_root(), "add_blueprint_event_node", args)
                            result["mode"] = "autonomous"
                    elif call.name in {"add_blueprint_call_function_node", "connect_blueprint_pins"}:
                        command = call.name
                        if request.mode == "approval":
                            result = {"ok": True, "approval_required": True, "mode": "approval", "proposed_command": command, "arguments": args, "message": "Preview only. No Blueprint nodes or pin connections were changed."}
                        else:
                            result = send_bridge_command(project_root(), command, args)
                            result["mode"] = "autonomous"
                    elif call.name == "create_blueprint_function":
                        if request.mode == "approval":
                            result = {"ok": True, "approval_required": True, "mode": "approval", "proposed_command": "create_blueprint_function", "arguments": args, "message": "Preview only. No Blueprint function graph was created, compiled, or saved."}
                        else:
                            result = send_bridge_command(project_root(), "create_blueprint_function", args)
                            result["mode"] = "autonomous"
                    elif call.name == "create_blueprint_asset":
                        if request.mode == "approval":
                            result = {"ok": True, "approval_required": True, "mode": "approval", "proposed_command": "create_blueprint_asset", "arguments": args, "message": "Preview only. No Blueprint asset was created, compiled, or saved."}
                        else:
                            result = send_bridge_command(project_root(), "create_blueprint_asset", args)
                            result["mode"] = "autonomous"
                    elif call.name == "add_blueprint_variable":
                        if request.mode == "approval":
                            result = {"ok": True, "approval_required": True, "mode": "approval", "proposed_command": "add_blueprint_variable", "arguments": args, "message": "Preview only. No Blueprint was modified, compiled, or saved."}
                        else:
                            result = send_bridge_command(project_root(), "add_blueprint_variable", args)
                            result["mode"] = "autonomous"
                    elif call.name in {"add_blueprint_variable_node", "add_blueprint_function_parameter", "add_blueprint_component"}:
                        command = call.name
                        if request.mode == "approval":
                            result = {"ok": True, "approval_required": True, "mode": "approval", "proposed_command": command, "arguments": args, "message": "Preview only. No Blueprint graph or component changes were made."}
                        else:
                            result = send_bridge_command(project_root(), command, args)
                            result["mode"] = "autonomous"
                    elif call.name == "compile_unreal_blueprint":
                        if request.mode == "approval":
                            result = {"ok": True, "approval_required": True, "mode": "approval", "proposed_command": "compile_blueprint", "arguments": args, "message": "Preview only. No Blueprint compilation or save has occurred."}
                        else:
                            result = send_bridge_command(project_root(), "compile_blueprint", args)
                            result["mode"] = "autonomous"
                    elif call.name == "read_unreal_log":
                        root = project_root()
                        log_dir = root / "Saved" / "Logs"
                        logs = sorted(log_dir.glob("*.log"), key=lambda item: item.stat().st_mtime, reverse=True) if log_dir.is_dir() else []
                        if not logs:
                            result = {"ok": False, "error": "No Unreal project log was found under Saved/Logs."}
                        else:
                            max_lines = max(10, min(int(args.get("max_lines", 100)), 200))
                            raw = logs[0].read_bytes()[-65536:].decode("utf-8", errors="replace")
                            candidates = [line for line in raw.splitlines() if re.search(r"(?i)(error|warning|compile|kismet|blueprint|exception|fatal)", line)]
                            selected = candidates[-max_lines:]
                            safe_lines = [re.sub(r"(?i)(api[_-]?key|token|secret|password)(\s*[:=]\s*)[^\s,;]+", r"\1\2[REDACTED]", line)[:1000] for line in selected]
                            result = {"ok": True, "log_file": logs[0].name, "lines_returned": len(safe_lines), "diagnostics": safe_lines, "message": "Read-only filtered log excerpt. No project files were changed."}
                    elif call.name == "save_unreal_current_level":
                        if request.mode == "approval":
                            result = {"ok": True, "approval_required": True, "mode": "approval", "message": "Preview only. No level has been saved."}
                        else:
                            result = send_bridge_command(project_root(), "save_current_level")
                            result["mode"] = "autonomous"
                    elif call.name == "build_unreal_plugin":
                        editor = find_unreal_editor()
                        if request.mode == "approval":
                            result = {"ok": True, "approval_required": True, "mode": "approval", "message": "Preview only. This will invoke Unreal AutomationTool to compile and package the installed TheOtherSideAI plugin for Win64. No build has started."}
                        elif not editor:
                            result = {"ok": False, "error": "UnrealEditor.exe was not found. Configure THE_OTHER_SIDE_UNREAL_EDITOR or install Unreal Engine 5.8."}
                        else:
                            result = build_unreal_plugin(project_root(), editor)
                            result["mode"] = "autonomous"
                    elif call.name in {"spawn_unreal_actor", "set_unreal_actor_transform"}:
                        command = "spawn_actor" if call.name == "spawn_unreal_actor" else "set_actor_transform"
                        if request.mode == "approval":
                            result = {"ok": True, "approval_required": True, "mode": "approval", "proposed_command": command, "arguments": args, "message": "Preview only. No Unreal Editor changes were made. Switch to Autonomous mode to execute this reversible editor operation."}
                        else:
                            result = send_bridge_command(project_root(), command, args)
                            result["mode"] = "autonomous"
                    else:
                        result = {"error": "Unknown tool"}
                except Exception as exc:
                    result = {"error": str(exc)}
                function_responses.append(types.Part.from_function_response(name=call.name, response=result))
            history.append(types.Content(role="user", parts=function_responses))
        answer = "I reached the 32-round tool-call safety limit for this turn. The operations completed so far are reported above; continue with a narrower follow-up to resume safely."
        save_message(conversation_id, "assistant", answer)
        return {"reply": answer, "session_id": conversation_id}
    except HTTPException:
        raise
    except Exception as exc:
        save_message(conversation_id, "assistant", f"Request failed: {exc}")
        raise HTTPException(status_code=502, detail=f"Gemini request failed: {exc}") from exc


@app.post("/api/reset")
def reset_session(session_id: str = "default"):
    with db_connection() as db:
        db.execute("DELETE FROM messages WHERE conversation_id = ?", (session_id,))
        db.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now_iso(), session_id))
    return {"ok": True}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8765, log_level="warning")
