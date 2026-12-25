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
            "Generate stylized humanoid starter meshes from Gemini-authored visual specifications",
            "Create a basic humanoid deform skeleton with rigid per-part vertex weights",
            "Validate and normalize externally generated or MakeHuman character meshes",
            "Preserve and detect existing skeletal armatures during mesh processing",
            "Export FBX or glTF with explicit Principled BSDF PBR material definitions",
            "Generate a companion Unreal Editor Python import script and material manifest for FBX exports",
            "Validate generated material nodes, base colors, roughness values, mesh counts, and material slots",
        ],
        "limitations": [
            "Text prompts generate a stylized procedural starter humanoid with simple facial details and selectable hair styles, not a photorealistic or anatomically detailed character.",
            "Generated body parts remain separate mesh islands under one armature; the current generator does not create a watertight continuous human surface.",
            "FBX exports include a companion Unreal Editor Python script that creates a project-owned Base Color/Roughness master material and matching material instances; the script must be run inside Unreal Editor and is not executed by the desktop backend.",
            "The generated starter skeleton uses rigid per-part weights; production skinning, facial rigging, retargeting, and animation authoring are not included. Existing armatures are preserved during mesh processing.",
            "The current Unreal bridge does not expose a verified skeletal-mesh import operation; export must be imported through Unreal Editor.",
            "MakeHuman is an optional external free tool and must be installed separately.",
        ],
    }



def create_character_from_spec(spec: dict[str, Any], output_format: str = "fbx") -> dict[str, Any]:
    """Create a stylized, rigged humanoid starter asset with Blender."""
    blender = find_blender()
    if not blender:
        raise RuntimeError("Blender was not detected.")
    if output_format not in {"fbx", "glb"}:
        raise ValueError("Output format must be fbx or glb.")
    from agent.tools import project_root
    folder = project_root() / "Saved" / "TheOtherSideAI" / "Characters"
    folder.mkdir(parents=True, exist_ok=True)
    name = "".join(c for c in str(spec.get("name", "Character")) if c.isalnum() or c in "-_ ")[:48].strip().replace(" ", "_") or "Character"
    output = folder / f"{name}.{output_format}"
    # Never overwrite a previous character export; preserve earlier iterations for comparison.
    version = 2
    while output.exists():
        output = folder / f"{name}_{version}.{output_format}"
        version += 1
    report = output.with_name(output.stem + "_report.json")
    data = {k: str(spec.get(k, default))[:40] for k, default in {
        "name": name, "skin_color": "#9B6548", "hair_color": "#211A18",
        "eye_color": "#35231B", "shirt_color": "#334B70", "pants_color": "#252936",
        "shoe_color": "#17191E", "body_type": "average", "hair_style": "short"
    }.items()}
    import re
    for key in ("skin_color", "hair_color", "eye_color", "shirt_color", "pants_color", "shoe_color"):
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", data[key]):
            data[key] = "#9B6548" if key == "skin_color" else "#211A18" if key in {"hair_color", "eye_color"} else "#334B70" if key == "shirt_color" else "#252936" if key == "pants_color" else "#17191E"
    if data["hair_style"] not in {"short", "curly", "long", "buzz"}: data["hair_style"] = "short"
    script = r'''
import bpy,json,sys,os,traceback
spec=json.load(open(sys.argv[-3],encoding="utf-8")); out=sys.argv[-2]; report=sys.argv[-1]
result={"ok":False,"rigged":False,"objects":[]}
def mat(n,h,roughness=0.78):
 m=bpy.data.materials.new(n); h=h.lstrip("#")
 try: color=tuple(int(h[i:i+2],16)/255 for i in (0,2,4))+(1,)
 except: color=(.4,.4,.4,1)
 m.diffuse_color=color
 m.use_nodes=True
 nodes=m.node_tree.nodes
 bsdf=nodes.get("Principled BSDF")
 if bsdf is None: bsdf=nodes.new("ShaderNodeBsdfPrincipled")
 output=nodes.get("Material Output")
 if output is None: output=nodes.new("ShaderNodeOutputMaterial")
 m.node_tree.links.new(bsdf.outputs["BSDF"],output.inputs["Surface"])
 bsdf.inputs["Base Color"].default_value=color
 bsdf.inputs["Roughness"].default_value=roughness
 if "Metallic" in bsdf.inputs: bsdf.inputs["Metallic"].default_value=0.0
 return m
def bone(n,h,t,p=None):
 b=rig.data.edit_bones.new(n); b.head=h; b.tail=t
 if p: b.parent=rig.data.edit_bones[p]
def part(n,loc,scale,m,bn):
 bpy.ops.mesh.primitive_uv_sphere_add(segments=20,ring_count=12,location=loc)
 o=bpy.context.object; o.name=n; o.scale=scale
 bpy.ops.object.transform_apply(location=False,rotation=False,scale=True); o.data.materials.append(m)
 g=o.vertex_groups.new(name=bn); g.add(list(range(len(o.data.vertices))),1,'REPLACE')
 mod=o.modifiers.new("CharacterRig","ARMATURE"); mod.object=rig; o.parent=rig
 result["objects"].append(n)
try:
 bpy.ops.object.select_all(action="SELECT"); bpy.ops.object.delete(use_global=False)
 skin=mat("Skin",spec["skin_color"],0.62); hair=mat("Hair",spec["hair_color"],0.88)
 eyes=mat("Eyes",spec["eye_color"],0.28); mouth=mat("Mouth","#3B2024",0.7)
 top=mat("Top",spec["shirt_color"],0.9); bottom=mat("Bottom",spec["pants_color"],0.82); shoe=mat("Shoes",spec["shoe_color"],0.58)
 materials=[skin,hair,eyes,mouth,top,bottom,shoe]
 bpy.ops.object.armature_add(enter_editmode=True); rig=bpy.context.object; rig.name="Rig_"+spec["name"]
 for b in list(rig.data.edit_bones): rig.data.edit_bones.remove(b)
 bone("root",(0,0,.9),(0,0,1)); bone("pelvis",(0,0,.95),(0,0,1.18),"root")
 bone("spine",(0,0,1.18),(0,0,1.48),"pelvis"); bone("chest",(0,0,1.48),(0,0,1.72),"spine")
 bone("neck",(0,0,1.72),(0,0,1.88),"chest"); bone("head",(0,0,1.88),(0,0,2.15),"neck")
 for s,x in (("L",1),("R",-1)):
  bone("upper_arm."+s,(x*.18,0,1.65),(x*.43,0,1.42),"chest")
  bone("lower_arm."+s,(x*.43,0,1.42),(x*.57,0,1.17),"upper_arm."+s)
  bone("hand."+s,(x*.57,0,1.17),(x*.6,0,1.08),"lower_arm."+s)
  bone("thigh."+s,(x*.1,0,1.02),(x*.12,0,.58),"pelvis")
  bone("calf."+s,(x*.12,0,.58),(x*.12,0,.15),"thigh."+s)
  bone("foot."+s,(x*.12,0,.15),(x*.12,-.16,.08),"calf."+s)
 bpy.ops.object.mode_set(mode="OBJECT"); rig.show_in_front=True
 w=.29 if spec["body_type"] in ("athletic","broad") else .21 if spec["body_type"]=="slim" else .25
 part("Torso",(0,0,1.52),(w,.15,.34),top,"chest")
 part("Pelvis",(0,0,1.08),(.22,.14,.17),bottom,"pelvis")
 part("Neck",(0,0,1.83),(.075,.075,.12),skin,"neck")
 part("Head",(0,0,2.02),(.15,.14,.20),skin,"head")
 # Facial details face toward -Y and follow the head bone.
 part("Eye_L",(-.055,-.128,2.055),(.022,.014,.025),eyes,"head")
 part("Eye_R",(.055,-.128,2.055),(.022,.014,.025),eyes,"head")
 part("Nose",(0,-.145,2.005),(.025,.028,.045),skin,"head")
 part("Mouth",(0,-.132,1.955),(.035,.012,.012),mouth,"head")
 hair_style=spec.get("hair_style","short")
 if hair_style=="long":
  part("Hair_Back",(0,.105,2.00),(.145,.075,.22),hair,"head")
  part("Hair_Front",(0,-.075,2.145),(.15,.085,.06),hair,"head")
 elif hair_style=="curly":
  part("HairCap",(0,0,2.16),(.16,.15,.09),hair,"head")
  for i in range(7):
   x=((i%3)-1)*.09; y=((i//3)-1)*.055
   part("Curl_"+str(i),(x,y-.015,2.205+(.01 if i%2 else 0)),(.045,.045,.045),hair,"head")
 elif hair_style=="buzz":
  part("HairCap",(0,0,2.145),(.151,.143,.035),hair,"head")
 else:
  part("HairCap",(0,0,2.16),(.155,.145,.075),hair,"head")
 for s,x in (("L",1),("R",-1)):
  part("Sleeve_"+s,(x*.30,0,1.53),(.105,.105,.22),top,"upper_arm."+s)
  part("Forearm_"+s,(x*.50,0,1.29),(.075,.075,.18),skin,"lower_arm."+s)
  part("Hand_"+s,(x*.60,0,1.12),(.065,.055,.09),skin,"hand."+s)
  part("Thigh_"+s,(x*.12,0,.79),(.12,.13,.27),bottom,"thigh."+s)
  part("Shin_"+s,(x*.12,0,.36),(.085,.09,.25),bottom,"calf."+s)
  part("Shoe_"+s,(x*.12,-.07,.10),(.095,.17,.07),shoe,"foot."+s)
 bpy.ops.object.select_all(action="DESELECT"); rig.select_set(True)
 for o in bpy.context.scene.objects:
  if o.type=="MESH": o.select_set(True)
 bpy.context.view_layer.objects.active=rig
 if out.lower().endswith(".fbx"):
  bpy.ops.export_scene.fbx(filepath=out,use_selection=True,object_types={"ARMATURE","MESH"},add_leaf_bones=False,bake_anim=False,path_mode="COPY",embed_textures=True)
 else:
  bpy.ops.export_scene.gltf(filepath=out,export_format="GLB",use_selection=True,export_materials="EXPORT")
 result.update(ok=os.path.isfile(out) and os.path.getsize(out)>0,rigged=True,armature=rig.name,output_bytes=os.path.getsize(out),
  material_validation=[{"name":m.name,"uses_nodes":m.use_nodes,"base_color":list(m.node_tree.nodes.get("Principled BSDF").inputs["Base Color"].default_value) if m.use_nodes and m.node_tree.nodes.get("Principled BSDF") else None} for m in materials],
  mesh_count=len([o for o in bpy.context.scene.objects if o.type=="MESH"]),
  material_slot_names=sorted({m.name for o in bpy.context.scene.objects if o.type=="MESH" for m in o.data.materials if m}),
  export_notes=["Principled BSDF Base Color and Roughness are explicitly authored.","FBX material data is exported with embedded texture option enabled; Unreal may still require a project master material for consistent PBR shading.","Procedural starter parts remain separate mesh islands under one armature; this is not a watertight continuous human surface."])
except Exception as e: result["error"]=str(e); result["traceback"]=traceback.format_exc(limit=6)
json.dump(result,open(report,"w",encoding="utf-8"),indent=2)
if not result["ok"]: raise RuntimeError(result.get("error","Blender export failed"))
'''
    with tempfile.TemporaryDirectory(prefix="tos-character-") as temp:
        py, js = Path(temp)/"create.py", Path(temp)/"spec.json"
        py.write_text(script, encoding="utf-8"); js.write_text(json.dumps(data), encoding="utf-8")
        run = subprocess.run([str(blender),"--background","--factory-startup","--python",str(py),"--",str(js),str(output),str(report)],capture_output=True,text=True,timeout=900,check=False,cwd=str(folder))
    result = {}
    if report.is_file():
        try: result = json.loads(report.read_text(encoding="utf-8"))
        except (OSError,ValueError): pass
    if run.returncode or not result.get("ok") or not output.is_file():
        raise RuntimeError("Blender character generation failed: "+str(result.get("error") or (run.stderr or run.stdout)[-3000:]))
    unreal_bundle = None
    if output_format == "fbx":
        from unreal_character_import import write_unreal_import_bundle
        unreal_bundle = write_unreal_import_bundle(output, data, folder)
    return {"ok":True,"name":name,"output":str(output),"output_bytes":output.stat().st_size,"rigged":True,"report":result,
            "unreal_import_bundle":unreal_bundle,
            "materials_validated":bool(result.get("material_validation")) and all(item.get("uses_nodes") and item.get("base_color") for item in result["material_validation"]),
            "mesh_count":result.get("mesh_count",0),"material_slots":result.get("material_slot_names",[]),
            "message":"Stylized humanoid starter mesh exported with explicit Principled BSDF materials and a basic deform skeleton. Mesh parts remain separate islands; production skinning, continuous topology, facial rigging and animation authoring are not included."}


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
