from __future__ import annotations

import os
import shutil
import subprocess
import time
import uuid

import psutil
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

    engine_root = editor_executable.parents[3]
    automation_tool = engine_root / "Build" / "BatchFiles" / "RunUAT.bat"
    plugin_file = project_root / "Plugins" / "TheOtherSideAI" / "TheOtherSideAI.uplugin"
    if not automation_tool.is_file():
        raise RuntimeError(f"Unreal AutomationTool was not found: {automation_tool}")
    if not plugin_file.is_file():
        raise RuntimeError("TheOtherSideAI plugin is not installed in the configured Unreal project. Install the bundled plugin first.")

    output_root = project_root / "Saved" / "TheOtherSideAIBuild"
    output_root.mkdir(parents=True, exist_ok=True)
    package_dir = output_root / f"PluginPackage_{uuid.uuid4().hex[:10]}"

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

    # Never replace a plugin while Unreal Editor is running: Windows may lock DLLs,
    # and a live editor must not load a half-updated module.
    editor_running = False
    for process in psutil.process_iter(["name", "exe"]):
        try:
            if (process.info.get("name") or "").lower() == "unrealeditor.exe":
                running_exe = process.info.get("exe")
                if running_exe and Path(running_exe).resolve().parent.parent.parent.parent == engine_root:
                    editor_running = True
                    break
        except (psutil.Error, OSError):
            continue

    install_status = "deferred_editor_running" if editor_running else "installed"
    backup_dir = None
    if not editor_running:
        plugin_dir = plugin_file.parent
        backup_root = output_root / "PluginBackups"
        backup_root.mkdir(parents=True, exist_ok=True)
        backup_dir = backup_root / f"TheOtherSideAI_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
        staging_dir = output_root / f"PluginInstall_{uuid.uuid4().hex[:10]}"
        try:
            shutil.copytree(package_dir, staging_dir)
            # Preserve the original plugin before swapping in the compiled package.
            plugin_dir.rename(backup_dir)
            try:
                staging_dir.rename(plugin_dir)
            except Exception:
                backup_dir.rename(plugin_dir)
                raise
        finally:
            if staging_dir.exists():
                shutil.rmtree(staging_dir, ignore_errors=True)

    return {
        "ok": True,
        "plugin": "TheOtherSideAI",
        "engine_root": str(engine_root),
        "package_path": str(package_dir),
        "install_status": install_status,
        "backup_path": str(backup_dir) if backup_dir else None,
        "duration_seconds": round(time.monotonic() - started, 2),
        "log_tail": log_tail,
        "message": (
            "Plugin compiled and installed. The previous plugin is backed up. Restart Unreal Editor to load the new build."
            if install_status == "installed"
            else "Plugin compiled successfully, but installation was deferred because the matching Unreal Editor is running. Close the editor and run the plugin build again to install safely."
        ),
    }
