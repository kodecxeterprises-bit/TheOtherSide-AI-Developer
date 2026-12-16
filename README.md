# THE OTHER SIDE AI DEVELOPER — Android

Native Android starter branch built with Kotlin and Jetpack Compose.

## Current scope
- Native Compose chat-workspace shell.
- GitHub Actions builds a debug APK and uploads it as `android-debug-apk`.
- This starter APK is an interface prototype. It does not yet connect to the Python AI service, Unreal Engine, or perform project edits.

## Build locally
Open the `android` folder in Android Studio, or use Gradle 8.9 with JDK 17:

```bash
gradle assembleDebug
```

APK output: `app/build/outputs/apk/debug/app-debug.apk`

## Local API connection — future stage
The app is intentionally not configured with a Gemini key. The eventual mobile client will connect to the desktop/server API over a configurable HTTPS endpoint. Do not put API keys in Android source code or APKs.
