# Unreal Bridge Protocol

## Transport
- TCP on IPv4 loopback only: `127.0.0.1:47831`.
- One UTF-8 JSON object per connection, terminated by newline.
- One JSON response followed by newline, then connection close.
- Request maximum: 16 KiB; client receive deadline: 2 seconds.
- Token is loaded from `Saved/Config/TheOtherSideAI/bridge.json` and must never be logged or committed.

## Request
```json
{"token":"<local-secret>","command":"ping"}
```

## Response
```json
{"ok":true,"version":"3.0.0","service":"TheOtherSideAI"}
```

## Implemented read-only commands
- `ping`: returns plugin identity and version.
- `get_capabilities`: lists the read-only commands currently exposed.
- `get_project_info`: returns project name, absolute project directory and engine version.

## Security
- Reject missing, invalid, oversized and stalled requests.
- Compare tokens without logging them or including them in errors.
- Validate JSON field presence and type before use.
- Decode UTF-8 from a bounded, received byte buffer.
- Bind only to IPv4 loopback; never expose this bridge on a LAN or public interface.
- No arbitrary command execution, file writes, Python execution or Blueprint mutation.
- Keep future UObject/editor operations on the Unreal game thread.
- Do not advertise a capability until it is implemented and verified.

The bridge is a deliberately read-only 3.0 foundation. Editor mutation tools require per-action
allowlists, user approval, transactions/undo, backups and automated verification.