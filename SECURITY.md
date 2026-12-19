# Security Policy

## Reporting

Do not publish credentials, bridge tokens, private project data or exploitable vulnerabilities in issues. Report security concerns privately to the repository owner through GitHub's private vulnerability reporting where available.

## Secret handling

- Never commit Gemini API keys, bridge tokens, OAuth tokens, signing keys or local environment files.
- The Unreal bridge token belongs in the local ignored `Saved/Config/TheOtherSideAI/bridge.json` file.
- Rotate any credential that has accidentally been committed or pasted into a public issue.
- Logs and diagnostic output must redact authentication material.

## Local bridge

The editor bridge must bind to loopback only, authenticate each request, enforce bounded requests and deadlines, and expose explicit typed commands rather than arbitrary command execution.
