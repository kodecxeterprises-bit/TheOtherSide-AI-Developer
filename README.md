# The Other Side AI Developer — 3.0

The Other Side AI Developer is an AI-assisted game-development platform for Unreal Engine. Version 3.0 is being built as a modular system with **Gemini as the primary AI provider**, a local agent host, and a controlled Unreal Editor integration.

> Status: foundation branch. This repository is not yet a complete autonomous game developer. Capabilities are added and verified in stages; a feature is not considered implemented until its tests pass in a real Unreal 5.8.4 environment.

## Product direction

- **Gemini-first provider layer:** model calls stay behind an adapter so providers can be changed without rewriting tools.
- **Local agent host:** task planning, tool routing, project context, event streaming, permissions and audit history.
- **Unreal companion plugin:** authenticated loopback bridge, editor inspection and narrowly scoped editor operations.
- **Desktop interface:** project-aware chat, task queue, approvals, logs and build status.
- **Verification-first automation:** every tool reports structured results; the agent must not claim an operation succeeded without checking the result.

## Safety model

1. Bind the editor bridge to `127.0.0.1` only.
2. Authenticate every request; never log or commit bridge tokens, API keys or credentials.
3. Validate command names, arguments, payload sizes and timeouts.
4. Keep read-only inspection separate from write operations.
5. Require explicit approval for destructive changes, publishing, credential changes, project-wide refactors and other high-impact actions.
6. Record tool calls and results. Provide backups/undo where practical.
7. Never execute arbitrary model-generated shell commands inside Unreal without an explicit policy gate.

## Repository layout

```text
.github/workflows/       CI validation and optional self-hosted UE build
docs/                    Architecture, protocol and development notes
unreal-plugin/            Unreal Engine editor plugin
  Source/TheOtherSideAI/  C++ module
```

## Development status

| Area | Status |
|---|---|
| Architecture and safety contract | Foundation in progress |
| Authenticated Unreal loopback bridge | Existing local v0.1; upgrade in progress |
| Gemini provider adapter | Planned |
| Agent orchestration and tool registry | Planned |
| Project/asset inspection | Planned |
| Blueprint and editor authoring tools | Planned |
| Automated Unreal 5.8.4 build | Requires a configured self-hosted Windows runner |
| Desktop application | Planned |

## Build and verification

The default GitHub Actions workflow performs repository-level validation. It does **not** prove that Unreal C++ compiles. A real engine build requires a Windows self-hosted runner with Unreal Engine 5.8.4 installed and the `ue-5.8` runner label.

See [docs/architecture.md](docs/architecture.md), [docs/bridge-protocol.md](docs/bridge-protocol.md), and [docs/development-roadmap.md](docs/development-roadmap.md).
