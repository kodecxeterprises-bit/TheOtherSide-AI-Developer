# TheOtherSideAI Unreal Editor plugin

This is the first bridge milestone. It provides an authenticated, loopback-only TCP endpoint for a desktop-app health check. It does **not** inspect or modify Blueprints yet.

## Install into THE OTHER SIDE

Copy the `TheOtherSideAI` folder (the folder containing `TheOtherSideAI.uplugin`) into:

```
<ProjectRoot>/Plugins/TheOtherSideAI/
```

The resulting descriptor path must be:

```
<ProjectRoot>/Plugins/TheOtherSideAI/TheOtherSideAI.uplugin
```

Enable **The Other Side AI** in Edit → Plugins, then restart Unreal Editor.

## Bridge protocol

- Binds only to `127.0.0.1:47831`.
- Reads a per-project secret from `<ProjectRoot>/Saved/Config/TheOtherSideAI/bridge.json`.
- Accepts one newline-terminated JSON request per connection:
  `{"token":"<secret>","command":"ping"}`
- Returns a small JSON health response.
- Unknown commands and invalid tokens are rejected.
- No shell, file-write, Blueprint-edit, or arbitrary Unreal command is exposed.

The desktop app will generate the secret locally. Do not commit the generated `bridge.json` file.
