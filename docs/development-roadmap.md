# Development Roadmap

This roadmap is capability-driven. A milestone is complete only after its acceptance tests pass.

## Phase 0 — Foundation
- [x] Establish Gemini-first architecture and safety boundaries.
- [x] Define bridge request/response contract.
- [x] Add repository validation workflow.
- [ ] Add and compile the Unreal plugin from this repository.
- [ ] Verify bridge ping, authentication failure and clean shutdown in UE 5.8.4.

## Phase 1 — Reliable read-only Unreal integration
- Project and engine metadata.
- Capability discovery.
- Asset registry queries and selected asset metadata.
- Current map, selected actors and editor state.
- Typed errors, deadlines, request limits and automated protocol tests.

## Phase 2 — Controlled authoring
- Create assets/actors in designated scratch locations.
- Place and configure actors using typed property schemas.
- Save operations with backup/undo strategy.
- Approval prompts for overwrites and destructive edits.

## Phase 3 — C++ and Blueprint workflows
- Generate and edit source files through patch-based changes.
- Build and parse compiler diagnostics.
- Blueprint graph inspection and constrained graph editing through supported Unreal APIs.
- Recompile and verify after every change.

## Phase 4 — Game-development tools
- Level/environment construction.
- Character and animation workflows.
- Gameplay systems, AI, UI, audio and narrative tools.
- Asset import and validation.

## Phase 5 — Agent host and desktop application
- Gemini adapter and local credential setup.
- Tool registry, task planner, event streaming and project memory.
- Approval centre, audit log, cancellation and rollback.
- Desktop project explorer and live task interface.

## Phase 6 — Autonomous workflows
- Bounded end-to-end tasks with explicit acceptance criteria.
- Regression tests and profiling.
- Build/package pipeline.
- Autonomous execution only for allowlisted, reversible operations.

## Acceptance rule

No feature is described as complete because code was generated or committed. It must compile (where applicable), pass automated tests, and be exercised against a real Unreal project before being marked complete.
