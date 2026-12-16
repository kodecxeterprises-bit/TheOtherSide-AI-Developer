# THE OTHER SIDE AI DEVELOPER — Desktop

Desktop development branch for the AI assistant.

## Current scope
- React + TypeScript + Vite desktop interface.
- GitHub Actions builds the web UI and uploads `desktop-dist`.
- The Python API and Tauri Windows installer are planned follow-on stages; they are not included in this starter build yet.

## Requirements
- Node.js 22 or newer
- npm

## Run locally
```bash
cd desktop
npm install
npm run dev
```

## Production UI build
```bash
npm run build
```

The UI currently provides a chat workspace shell. It does not yet connect to Unreal Engine or execute project changes.
Never commit API keys or local `.env` files.
