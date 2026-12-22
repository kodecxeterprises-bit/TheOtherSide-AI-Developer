# TheOtherSideAI Unreal Editor plugin

TheOtherSideAI is an editor plugin that exposes a small, authenticated, loopback-only bridge to THE OTHER SIDE AI DEVELOPER desktop app.

## Install into THE OTHER SIDE

Copy the `TheOtherSideAI` folder (the folder containing `TheOtherSideAI.uplugin`) into:

```
<ProjectRoot>/Plugins/TheOtherSideAI/
```

The resulting descriptor path must be:

```
<ProjectRoot>/Plugins/TheOtherSideAI/TheOtherSideAI.uplugin
```

Enable **The Other Side AI** in Edit → Plugins, then restart Unreal Editor. The project descriptor can also explicitly enable it in the `Plugins` array.

## Bridge protocol

- Binds only to `127.0.0.1:47831`.
- Reads a per-project secret from `<ProjectRoot>/Saved/Config/TheOtherSideAI/bridge.json`.
- Accepts one newline-terminated JSON request per connection.
- Every request must include the local secret and a command.
- Editor-facing operations are dispatched to Unreal's game/editor thread.
- The bridge does not expose a shell, arbitrary console commands, or file-write operations.

### Supported commands

- `ping`: returns plugin version and supported capabilities.
- `get_project_info`: returns project name, project file path, engine version, current editor map, and current-level actor count.
- `list_assets`: accepts an optional `path` (must begin with `/Game` or `/Engine`) and optional `limit` (1–100); returns asset names, classes, package names, and paths from the Asset Registry.

Example requests:

```json
{"token":"<secret>","command":"ping"}
{"token":"<secret>","command":"get_project_info"}
{"token":"<secret>","command":"list_assets","path":"/Game","limit":50}
```

The desktop app keeps the secret in the project's Saved folder. Do not commit the generated `bridge.json` file.

## Current safety boundary

This milestone is read-only. It lets Gemini inspect live project and asset metadata, but it does not yet create or modify assets, Blueprints, actors, levels, or project files. Write operations will require a separate implementation and explicit approval controls.
