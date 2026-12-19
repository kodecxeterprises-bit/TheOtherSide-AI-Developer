# Unreal Bridge Protocol

## Transport

- TCP on IPv4 loopback only: `127.0.0.1:47831`.
- One UTF-8 JSON object per connection, terminated by a newline.
- One JSON response followed by a newline, then the server closes the connection.
- Requests and responses must be bounded. Initial request limit: 8 KiB; response limit should also be bounded.
- The bridge token is read from the local project config at runtime and must never be logged or committed.

## Request envelope

```json
{
  "token": "<local-secret>",
  "request_id": "optional-client-generated-id",
  "command": "ping",
  "args": {}
}
```

## Response envelope

Success:

```json
{
  "ok": true,
  "request_id": "optional-client-generated-id",
  "data": {}
}
```

Failure:

```json
{
  "ok": false,
  "request_id": "optional-client-generated-id",
  "error": {
    "code": "invalid_request",
    "message": "A concise safe explanation"
  }
}
```

## Initial read-only commands

### ping
Returns plugin identity, protocol version and supported capability names.

### get_capabilities
Returns a machine-readable list of commands and whether they are read-only or mutating.

### get_project_info
Returns project name, project directory, project file path when available, engine version and whether the editor is running as a commandlet. It must not return secrets or environment variables.

## Security and parsing rules

- Reject missing, invalid or oversized requests.
- Compare the supplied token without including either token in logs or error responses.
- Do not use unchecked JSON field getters on untrusted input; check field existence and type.
- Decode UTF-8 using the actual received byte count, not a null-terminated assumption.
- Enforce a per-client receive deadline and close stalled clients.
- Do not accept arbitrary filesystem paths or arbitrary code in this protocol.
- Keep editor object access on the Unreal game thread.
- Do not add a command to the advertised capabilities until it is implemented and tested.

## Compatibility

The protocol is versioned independently from the Unreal plugin version. Clients should inspect `ping` or `get_capabilities` before using optional commands.
