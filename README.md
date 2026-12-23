# THE OTHER SIDE AI DEVELOPER — Desktop

Gemini-first Unreal Engine 5.8 development assistant. The desktop application uses React, TypeScript, Vite and Tauri 2, with a local FastAPI backend and SQLite conversation history.

## Implemented capabilities

- Gemini chat with approval and autonomous execution modes.
- Authenticated localhost bridge to the running Unreal Editor.
- Live project information, Asset Registry discovery, asset inspection, level actor inspection, actor spawning and transform editing.
- Blueprint inspection, creation, member variables, function graphs and typed parameters, event nodes, function-call nodes, variable getter/setter nodes, ActorComponent creation, pin connections, compilation, saving and read-back inspection.
- Per-Blueprint compiler status, error and warning counts, and a bounded, filtered, secret-redacted excerpt from the latest project log.
- Unreal AutomationTool workflow to compile/package the installed bridge plugin for Win64. The package is staged under the project Saved folder and is not silently installed over the active plugin.
- Safe allowlisted UTF-8 project-file editing with previews, SHA-256 concurrency checks, atomic writes and backups.
- Configurable Unreal MCP stdio discovery and an explicit backend MCP tool-call endpoint. MCP tools are not yet dynamically injected into Gemini chat.

## Autonomous workflow

Gemini is instructed to treat a high-level request as one coordinated delivery: inspect the project and target assets, plan dependencies, implement using supported editor operations, compile affected Blueprints, inspect diagnostics on failure, attempt targeted supported repairs, and verify the final editor state. It must preserve existing project assets, Enhanced Input setup, character behavior and story continuity. Approval mode previews supported edits; autonomous mode executes them.

The current bridge is strongest at Blueprint and level-editor operations. Character/gameplay concepts such as movement, health, stamina, combat, NPCs, dialogue, missions and inventory can be implemented only where compatible project assets and supported node operations exist. They are not turnkey subsystems.

## Remaining engineering boundaries

The following are not yet implemented as complete autonomous capabilities:

- Arbitrary Blueprint node-class authoring and broad component property editing/removal.
- General asset import, animation authoring, Sequencer and cinematic workflows.
- PIE start/stop and automated in-game assertions.
- Automated packaged-game builds and runtime smoke tests.
- Fully automatic C++ source diagnosis/patching and rollback of every partially applied Blueprint operation.
- Dynamic invocation of discovered MCP tools directly by Gemini.
- A verified native C++ plugin build against the user's installed Unreal Engine 5.8.4. GitHub CI packages the desktop app and runs Python/contract tests; GitHub runners do not have the user's licensed/local Unreal installation.

Do not describe these remaining items as complete until implemented and tested in Unreal Engine 5.8.4.

## Requirements

- Windows 10/11
- Node.js 22+
- npm
- Python 3.12 for backend development
- Unreal Engine 5.8 for live editor integration

## Run locally

```bash
cd desktop
npm install
npm run dev
```

## Build the Windows desktop installer

The `Windows desktop installer` GitHub Actions workflow runs backend syntax checks and tests, packages the Python backend, builds the Tauri application and uploads the NSIS installer artifact.

## Build the Unreal plugin locally

Use the desktop app's **Build Unreal Plugin** action while the correct project and Unreal Engine installation are configured. This invokes Unreal AutomationTool against the local engine. Review the build log and resulting package before installing it; do not replace a plugin that is currently loaded by Unreal Editor.

Never commit API keys, bridge credentials or local `.env` files.
