# Python backend

FastAPI + Gemini backend packaged into the Windows desktop application by GitHub Actions.

The app stores its private `.env` file in `%APPDATA%\\THE_OTHER_SIDE_AI_DEVELOPER\\.env`. Never commit real API keys. Configure `GEMINI_API_KEY` there; the project folder can be selected from the desktop app.

Read-only Unreal project inspection tools are scoped to `THE_OTHER_SIDE_PROJECT`, exclude generated/cache folders, block sensitive files and limit individual file reads to 100 KB.
