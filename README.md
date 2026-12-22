# THE OTHER SIDE AI DEVELOPER — Desktop

Desktop development branch for the AI assistant.

## Current implementation
- React + TypeScript + Vite desktop interface wrapped in Tauri 2.
- Local FastAPI backend with Gemini function calling and SQLite chat history.
- Authenticated loopback bridge plugin for live Unreal Editor project, asset, and level inspection.
- Bundled plugin installation/configuration and Unreal Editor launch support.
- Guarded source editing for allowlisted UTF-8 code/config/documentation files. Approval mode previews changes without writing; autonomous mode writes atomically and backs up existing files. Binary Unreal assets, credentials, generated folders, and deletion are blocked.
- Windows installer workflow packages the Python backend and Unreal plugin resources and runs backend safety tests.

## Current engineering boundary
The custom bridge currently supports live project information, asset listing/inspection, and level actor inspection. It does not yet provide full Blueprint graph mutation, arbitrary asset creation/import, animation authoring, or automated Unreal build/test/fix orchestration. Those capabilities must be implemented and compiled against the target Unreal Engine version before describing the product as a complete autonomous Unreal developer.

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
