# The Other Side AI local host

Python 3.11+; Gemini is the primary provider.

## Run
```powershell
$env:TOSAI_WORKSPACE = "C:\path\to\TheOtherSide"
$env:GEMINI_API_KEY = "your-key"
$env:TOSAI_BRIDGE_TOKEN = "a-random-secret-at-least-32-characters-long"
python -m theotherside_ai.server
```

The host binds only to 127.0.0.1:8765. The Unreal plugin reads its bridge token from
`<Project>/Saved/Config/TheOtherSideAI/bridge.json`:

```json
{ "token": "same-random-secret-at-least-32-characters-long" }
```

## Current endpoints
- `GET /health`
- `GET /unreal/ping`
- `GET /unreal/project`
- `GET /workspace/files`
- `POST /ai/plan` with `{"prompt":"..."}`

This is the first executable 3.0 foundation, not a finished autonomous editor. The bridge
is intentionally read-only: it cannot execute arbitrary C++, Python, shell commands, or
Blueprint graphs. Editor mutations must be implemented as individually validated,
permission-gated tools with undo/rollback and automated tests. Never expose the local host
to a public network.