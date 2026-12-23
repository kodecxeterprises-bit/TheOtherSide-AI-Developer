# THE OTHER SIDE AI DEVELOPER — Desktop

Desktop development branch for the AI assistant.

## Current implementation

- React + TypeScript + Vite desktop interface wrapped in Tauri 2.
- Local FastAPI backend with Gemini function calling and SQLite chat history.
- Authenticated localhost Unreal Editor bridge, with project info, Asset Registry listing, asset metadata inspection, and level actor inspection.
- Gemini can create/update allowlisted UTF-8 source/config files in autonomous mode. Existing files require a fresh SHA-256; writes are atomic and backed up. Approval mode previews edits without writing.
- Gemini can inspect Blueprint parent/generated classes, declared variables, graph/node/pin structure, defaults, and link counts. It can create new Blueprint assets from a selected parent class, add user-authored function graphs, add native override/custom event nodes, add call-function nodes, connect pins through Unreal's K2 graph schema, add supported typed member variables through Unreal's Blueprint editor APIs, compile the Blueprint, and save the asset. It can also spawn Actor classes and update transforms of actors in the current editor level. Blueprint graph authoring includes variable getter/setter nodes, typed function input/output parameters, and construction-script ActorComponent creation with optional parent attachment. Approval mode previews these operations; autonomous mode executes them as Unreal editor transactions. The level must be saved in Unreal to persist changes.
- Gemini can invoke Unreal AutomationTool to compile/package the installed plugin for Win64 in autonomous mode; approval mode previews the build. The resulting package is kept under the project Saved folder and does not silently replace the installed plugin.\n- Windows installer workflow packages the Python backend and bundled plugin resources and runs backend syntax, safety, and bridge-contract tests.

## Coordinated autonomous feature workflow

Gemini is instructed to treat a high-level feature request as one coordinated delivery across project/world discovery, Blueprint engineering, character systems, world/gameplay systems, and validation/repair. The agent plans dependencies, inspects before and after edits, uses existing project assets, preserves character/input/story continuity, and attempts targeted reversible repairs when actual Unreal errors are returned. The tool-call ceiling is 32 rounds per chat turn. This is an orchestration policy over the currently implemented bridge commands, not a separate deterministic build engine.

Character and gameplay domains (movement, camera, health, stamina, combat, interaction, NPCs, dialogue, missions, inventory, pickups, and environmental interactions) are supported as design targets only to the extent that the live project exposes compatible assets and the current Blueprint/actor commands can implement them. Animation authoring, general asset import, component property editing, PIE/gameplay automation, and full packaged-game validation remain unsupported.

## Build–Test–Repair foundation\n\nThe bridge now exposes an explicit compile operation for an exact project Blueprint path. It returns Unreal's Blueprint status, compiler error/warning counts, and whether the package was saved. The backend also exposes a bounded, filtered, secret-redacted read-only excerpt from the latest project log. Gemini is instructed to compile after edits, inspect real diagnostics on failure, make only targeted supported repairs, and recompile before reporting success. This provides a real compile/diagnose/retry loop over the current supported editor operations; it is not yet PIE/gameplay automation, automatic C++ source patching, or full packaged-game testing.\n\n## Current engineering boundary

This is not yet the full autonomous Unreal developer originally envisioned. The custom plugin supports Blueprint asset creation, typed member variables, variable getter/setter nodes, typed function input/output parameters, Construction Script ActorComponent creation, event and call-function nodes, pin connections, compile/save, and read-back inspection. It does not yet implement arbitrary node classes, component property editing/removal, general asset creation/import, animation or Sequencer authoring, actor/component deletion, PIE/gameplay automation, or end-to-end log-driven test/repair orchestration. The Windows CI job packages the plugin source but does not compile it against Unreal Engine 5.8.4. These capabilities must not be described as complete until implemented and validated in the target editor.

The optional Unreal MCP stdio client can discover and call tools exposed by a separately configured MCP server. It is not automatically connected to the custom bridge, and Gemini chat does not yet dynamically expose those MCP tools.

## Requirements
- Node.js 22 or newer
- npm

## Run locally
```bash
cd desktop
npm install
npm run dev
```

## Production UI build
```bash
npm run build
```

The UI currently provides a chat workspace shell. It does not yet connect to Unreal Engine or execute project changes.
Never commit API keys or local `.env` files.


## Unreal MCP tool discovery (desktop integration)

The desktop backend now includes a configurable MCP stdio client and exposes:
- `GET /api/unreal/mcp/tools` — starts the configured MCP server, performs MCP initialization, and lists the tools it actually exposes.
- `POST /api/unreal/mcp/call` — validates a requested tool name against the discovered tool list, then invokes that MCP tool.

Configure the MCP server in the private per-user backend `.env` file (never commit credentials):
- `THE_OTHER_SIDE_MCP_COMMAND` — executable or absolute path for the MCP server.
- `THE_OTHER_SIDE_MCP_ARGS` — JSON array of command-line arguments, for example `["--stdio"]`.

The UI's **Discover Unreal MCP tools** action reports the real discovered tool names or a clear configuration/connection error. It does not infer tools from project files. The MCP server must implement the standard newline-delimited MCP stdio transport and be launchable on the same Windows machine.

**Important current boundary:** MCP tool discovery and an explicit backend tool-call API are implemented, but Gemini chat has not yet been wired to dynamically invoke the discovered MCP tools. Blueprint editing is therefore not yet an end-to-end desktop capability. The custom loopback bridge and MCP stdio server are separate integration paths; a running UE-MCP server must be configured explicitly before discovery can succeed.
