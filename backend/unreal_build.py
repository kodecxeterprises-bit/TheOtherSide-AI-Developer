from __future__ import annotations

import os
import subprocess
import time
import uuid
from pathlib import Path


def build_unreal_plugin(project_root: Path, editor_executable: Path, timeout_seconds: int = 1800) -> dict:
    """Compile the installed editor plugin against the selected Unreal Engine installation."""
    if os.name != "nt":
        raise RuntimeError("Unreal plugin packaging currently requires Windows.")
    project_root = project_root.resolve()
    editor_executable = editor_executable.resolve()
    if not (project_root / "TheOtherSide.uproject").is_file():
        raise RuntimeError("The configured folder does not contain TheOtherSide.uproject.")
    if not editor_executable.is_file() or editor_executable.name.lower() != "unrealeditor.exe":
        raise RuntimeError("A valid UnrealEditor.exe path is required.")

    engine_root = editor_executable.parents[2]
    automation_tool = engine_root / "Build" / "BatchFiles" / "RunUAT.bat"
    plugin_file = project_root / "Plugins" / "TheOtherSideAI" / "TheOtherSideAI.uplugin"
    if not automation_tool.is_file():
        raise RuntimeError(f"Unreal AutomationTool was not found: {automation_tool}")
    if not plugin_file.is_file():
        raise RuntimeError("TheOtherSideAI plugin is not installed in the configured Unreal project. Install the bundled plugin first.")

    output_root = project_root / "Saved" / "TheOtherSideAIBuild"
    output_root.mkdir(parents=True, exist_ok=True)
    package_dir = output_root / f"PluginPackage_{uuid.uuid4().hex[:10]}"
    package_dir.mkdir(parents=True, exist_ok=False)

    paths = [automation_tool, plugin_file, package_dir]
    if any('"' in str(path) for path in paths):
        raise RuntimeError("Unreal installation or project paths containing quotes are not supported.")

    command = (
        f'call "{automation_tool}" BuildPlugin '
        f'"-Plugin={plugin_file}" '
        f'"-Package={package_dir}" '
        '"-TargetPlatforms=Win64" "-Rocket"'
    )
    started = time.monotonic()
    try:
        completed = subprocess.run(
            [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/s", "/c", command],
            cwd=str(engine_root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
            check=False,
            shell=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"Unreal plugin build timed out after {timeout_seconds} seconds. Build output: {package_dir}") from exc

    combined_log = (completed.stdout or "") + "\n" + (completed.stderr or "")
    log_tail = combined_log[-16000:]
    packaged_descriptor = package_dir / "TheOtherSideAI.uplugin"
    if completed.returncode != 0 or not packaged_descriptor.is_file():
        raise RuntimeError(
            f"Unreal plugin build failed (exit code {completed.returncode}). "
            f"Output directory: {package_dir}\n{log_tail}"
        )

    return {
        "ok": True,
        "plugin": "TheOtherSideAI",
        "engine_root": str(engine_root),
        "package_path": str(package_dir),
        "duration_seconds": round(time.monotonic() - started, 2),
        "log_tail": log_tail,
        "message": "Unreal AutomationTool successfully compiled and packaged TheOtherSideAI for Win64. The project plugin was not replaced; the package is available for inspection.",
    }
