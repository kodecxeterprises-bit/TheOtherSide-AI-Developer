from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

SUPPORTED_INPUTS = {".fbx", ".glb", ".gltf", ".obj", ".dae", ".stl", ".ply"}
SUPPORTED_OUTPUTS = {".fbx", ".glb"}
MAX_SOURCE_BYTES = 2 * 1024 * 1024 * 1024


def find_blender() -> Path | None:
    """Find Blender across PATH, configured paths, and versioned Windows installs."""
    configured = os.getenv("THE_OTHER_SIDE_BLENDER", "").strip()
    candidates: list[Path] = [Path(configured)] if configured else []
    found = shutil.which("blender")
    if found:
        candidates.append(Path(found))
    if os.name == "nt":
        local = Path(os.getenv("LOCALAPPDATA", Path.home() / "AppData/Local"))
        program_files = Path(os.getenv("PROGRAMFILES", "C:/Program Files"))
        program_files_x86 = Path(os.getenv("PROGRAMFILES(X86)", "C:/Program Files (x86)"))
        roots = [
            local / "Programs/Blender Foundation",
            program_files / "Blender Foundation",
            program_files_x86 / "Blender Foundation",
            Path("C:/Program Files/Blender Foundation"),
            Path("C:/Program Files (x86)/Blender Foundation"),
        ]
        # Explicitly include the reported Blender 5.3 install and search all
        # version folders so a bundled backend does not depend on PATH.
        candidates.append(Path("C:/Program Files/Blender Foundation/Blender 5.3/blender.exe"))
        for root in roots:
            if root.is_dir():
                candidates.extend(root.glob("Blender */blender.exe"))
                candidates.extend(root.glob("*/blender.exe"))
    for candidate in candidates:
        try:
            path = candidate.expanduser()
            if path.is_file() and path.name.casefold() == "blender.exe":
                return path.resolve()
        except OSError:
            continue
    return None


def makehuman_launch_command() -> tuple[Path, list[str]] | None:
    """Resolve MakeHuman's real Windows launcher, including its Python wrapper install."""
    configured = os.getenv("THE_OTHER_SIDE_MAKEHUMAN", "").strip()
    candidates: list[tuple[Path, list[str]]] = []
    if configured:
        candidates.append((Path(configured), []))
    for command in ("makehuman", "makehuman-community"):
        found = shutil.which(command)
        if found:
            candidates.append((Path(found), []))

    if os.name == "nt":
        home = Path.home()
        local = Path(os.getenv("LOCALAPPDATA", home / "AppData/Local"))
        # MakeHuman Community 1.3 installs as a bundled Python runtime plus
        # mhstartwrapper.py; it does not provide a makehuman.exe.
        install_roots = [
            local / "makehuman-community",
            home / "AppData/Local/makehuman-community",
        ]
        for root in install_roots:
            pythonw = root / "Python" / "pythonw.exe"
            wrapper = root / "mhstartwrapper.py"
            if pythonw.is_file() and wrapper.is_file():
                candidates.append((pythonw, [str(wrapper)]))

        program_files = Path(os.getenv("PROGRAMFILES", "C:/Program Files"))
        program_files_x86 = Path(os.getenv("PROGRAMFILES(X86)", "C:/Program Files (x86)"))
        roots = [
            program_files / "MakeHuman",
            program_files / "MakeHuman Community",
            program_files_x86 / "MakeHuman",
            program_files_x86 / "MakeHuman Community",
            local / "Programs/MakeHuman",
            local / "Programs/MakeHuman Community",
        ]
        for root in roots:
            if root.is_dir():
                for pattern in ("makehuman.exe", "makehuman-community.exe"):
                    candidates.extend((path, []) for path in root.glob(pattern))
                    candidates.extend((path, []) for path in root.glob(f"*/{pattern}"))

    for executable, arguments in candidates:
        try:
            path = executable.expanduser()
            if path.is_file() and (
                path.name.casefold() in {"makehuman.exe", "makehuman-community.exe", "pythonw.exe"}
            ):
                if path.name.casefold() == "pythonw.exe" and (
                    not arguments or not Path(arguments[0]).is_file()
                ):
                    continue
                return path.resolve(), arguments
        except OSError:
            continue
    return None


def find_makehuman() -> Path | None:
    """Return the executable that launches the installed MakeHuman application."""
    command = makehuman_launch_command()
    return command[0] if command else None

def pipeline_status() -> dict[str, Any]:
    blender = find_blender()
    makehuman_command = makehuman_launch_command()
    makehuman = makehuman_command[0] if makehuman_command else None
    return {
        "ok": True,
        "blender": {"available": blender is not None, "path": str(blender) if blender else None},
        "makehuman": {"available": makehuman is not None, "path": str(makehuman) if makehuman else None},
        "supported_inputs": sorted(SUPPORTED_INPUTS),
        "supported_outputs": sorted(SUPPORTED_OUTPUTS),
        "capabilities": [
            "Detect local Blender installation",
            "Validate and normalize externally generated or MakeHuman character meshes",
            "Preserve and detect existing skeletal armatures during mesh processing",
            "Export FBX or glTF files ready for the Unreal import workflow",
        ],
        "limitations": [
            "This free-first stage does not invent a realistic human mesh from text.",
            "Automatic skeletal rig creation, skin-weight generation, and animation authoring are not included; existing armatures are preserved.",
            "The current Unreal bridge does not expose a verified skeletal-mesh import operation; export must be imported through Unreal Editor.",
            "MakeHuman is an optional external free tool and must be installed separately.",
        ],
    }


def process_character_mesh(source_path: str, output_format: str = "fbx") -> dict[str, Any]:
    blender = find_blender()
    if not blender:
        raise RuntimeError("Blender was not detected. Install Blender or set THE_OTHER_SIDE_BLENDER to blender.exe.")
    source = Path(source_path).expanduser().resolve()
    if not source.is_file():
        raise ValueError("The selected character mesh file does not exist.")
    if source.suffix.casefold() not in SUPPORTED_INPUTS:
        raise ValueError(f"Unsupported source format. Supported: {', '.join(sorted(SUPPORTED_INPUTS))}.")
    if source.stat().st_size <= 0 or source.stat().st_size > MAX_SOURCE_BYTES:
        raise ValueError("The source mesh must be non-empty and no larger than 2 GB.")
    output_format = output_format.lower().lstrip(".")
    if output_format not in {"fbx", "glb"}:
        raise ValueError("Output format must be fbx or glb.")

    from agent.tools import project_root
    root = project_root()
    output_dir = root / "Saved" / "TheOtherSideAI" / "CharacterPipeline"
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / f"{source.stem}_unreal_ready.{output_format}"
    report_path = output_dir / f"{source.stem}_pipeline_report.json"
    script = r"""
import bpy, json, os, sys, traceback
source, output, report = sys.argv[-3:]
result = {"ok": False, "source": source, "output": output, "objects": [], "warnings": []}
try:
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete(use_global=False)
    ext = os.path.splitext(source)[1].lower()
    if ext == '.fbx': bpy.ops.import_scene.fbx(filepath=source)
    elif ext in ('.glb', '.gltf'): bpy.ops.import_scene.gltf(filepath=source)
    elif ext == '.obj':
        if hasattr(bpy.ops.wm, 'obj_import'): bpy.ops.wm.obj_import(filepath=source)
        else: bpy.ops.import_scene.obj(filepath=source)
    elif ext == '.dae': bpy.ops.wm.collada_import(filepath=source)
    elif ext == '.stl': bpy.ops.wm.stl_import(filepath=source)
    elif ext == '.ply': bpy.ops.wm.ply_import(filepath=source)
    meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    armatures = [o for o in bpy.context.scene.objects if o.type == 'ARMATURE']
    if not meshes: raise RuntimeError('No mesh objects were imported from the source file.')
    for obj in meshes:
        bpy.ops.object.select_all(action='DESELECT')
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
        result['objects'].append({"name": obj.name, "vertices": len(obj.data.vertices), "polygons": len(obj.data.polygons), "materials": len(obj.data.materials)})
    bpy.ops.object.select_all(action='DESELECT')
    for obj in meshes + armatures: obj.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    result['armatures'] = [obj.name for obj in armatures]
    result['rigged'] = bool(armatures)
    if not armatures: result['warnings'].append('No armature was found. The mesh is not confirmed rigged; add a humanoid rig and skin weights before animation.')
    if output.lower().endswith('.fbx'):
        bpy.ops.export_scene.fbx(filepath=output, use_selection=True, object_types={'MESH','ARMATURE'}, add_leaf_bones=False, bake_anim=False)
    else:
        bpy.ops.export_scene.gltf(filepath=output, export_format='GLB', use_selection=True)
    result['ok'] = os.path.isfile(output) and os.path.getsize(output) > 0
    result['output_bytes'] = os.path.getsize(output) if result['ok'] else 0
except Exception as exc:
    result['error'] = str(exc)
    result['traceback'] = traceback.format_exc(limit=8)
with open(report, 'w', encoding='utf-8') as handle: json.dump(result, handle, indent=2)
if not result.get('ok'): raise RuntimeError(result.get('error', 'Blender export failed'))
"""
    with tempfile.TemporaryDirectory(prefix="tos-character-") as temp:
        script_path = Path(temp) / "process_mesh.py"
        script_path.write_text(script, encoding="utf-8")
        completed = subprocess.run(
            [str(blender), "--background", "--factory-startup", "--python", str(script_path), "--",
             str(source), str(output), str(report_path)],
            capture_output=True, text=True, timeout=900, check=False,
            cwd=str(output_dir),
        )
    report: dict[str, Any] = {}
    if report_path.is_file():
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            report = {}
    if completed.returncode != 0 or not report.get("ok") or not output.is_file():
        tail = (completed.stderr or completed.stdout or "No Blender diagnostic output.")[-5000:]
        raise RuntimeError(f"Blender processing failed: {report.get('error', tail)}")
    return {
        "ok": True, "source": str(source), "output": str(output),
        "output_bytes": output.stat().st_size, "report": report,
        "rigged": bool(report.get("rigged")),
        "message": "Mesh normalized and exported. Existing armatures are preserved when present; no new rig is generated and Unreal import is not performed.",
    }
