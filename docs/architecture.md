# The Other Side AI Developer 3.0 — Architecture

## Goals

Build a dependable AI game-development environment around Unreal Engine, not a prompt wrapper that merely emits code. Gemini is the primary provider. Provider integration is isolated so a future provider can be added without changing the tool layer.

## Runtime components

```text
Desktop UI
  | HTTPS/WebSocket (local)
  v
Local Agent Host
  |-- Task planner and state machine
  |-- Project context and memory
  |-- Permission / approval gate
  |-- Tool registry and execution broker
  |-- Event stream and audit log
  |
  +---- Gemini provider adapter
  |
  +---- Unreal bridge client ---- 127.0.0.1:47831 ---- Unreal Editor plugin
  |
  +---- Filesystem / build / test adapters
```

## Responsibility boundaries

### Gemini provider adapter
- Owns model configuration, request/response mapping, retries, cancellation and usage/error reporting.
- Reads API credentials from local environment or an OS credential store; secrets never enter source control.
- Does not receive unrestricted machine access. It proposes tool calls to the agent host.

### Local agent host
- Maintains task state: proposed, awaiting approval, running, verifying, succeeded, failed or cancelled.
- Validates every tool call against a typed schema and permission policy.
- Executes one bounded operation at a time unless a tool explicitly declares safe concurrency.
- Captures inputs, outputs, duration and verification evidence, redacting secrets.

### Unreal Editor plugin
- Binds only to loopback.
- Authenticates every request with a high-entropy token.
- Exposes explicit commands, not a generic "execute arbitrary code" endpoint.
- Performs editor/UObject work on the game thread; socket I/O stays off the game thread.
- Returns structured JSON errors and capability metadata.

### Desktop UI
- Shows current project, task plan, progress, tool calls, approvals and logs.
- Separates read-only actions from mutations.
- Allows cancellation and displays the actual verification result.

## Permission tiers

| Tier | Examples | Default |
|---|---|---|
| Read | project metadata, asset listing, logs | Allowed |
| Reversible write | create a new asset/file, add an actor to a scratch level | Approval initially; later allowlisted |
| High impact | overwrite/delete assets, broad refactor, change project settings | Explicit approval |
| External/irreversible | publish, upload, spend money, change credentials | Explicit approval every time |

## Reliability requirements

- Timeouts and cancellation at every network/tool boundary.
- Request-size and response-size limits.
- Idempotency keys for operations that may be retried.
- Structured error codes; no silent success.
- Backups or transactions for multi-file mutations.
- A verification step after every write/build/package operation.
- Tests for malformed input, unauthorized calls, oversized payloads, disconnects and shutdown.

## Non-goals for the first milestone

The first milestone does not promise full Blueprint authoring, procedural world creation, animation generation or autonomous game completion. Those require separate editor tools and end-to-end tests. The platform must expose only capabilities that are actually implemented and verified.
