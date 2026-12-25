from __future__ import annotations

import json
from pathlib import Path
from typing import Any


UNREAL_IMPORT_SCRIPT = r'''
import json
import os
import unreal

manifest_path = r"__MANIFEST_PATH__"
with open(manifest_path, "r", encoding="utf-8") as stream:
    manifest = json.load(stream)

asset_tools = unreal.AssetToolsHelpers.get_asset_tools()
destination = manifest.get("unreal_content_path", "/Game/Characters")
materials_path = destination.rstrip("/") + "/Materials"
os.makedirs(os.path.dirname(manifest["fbx_path"]), exist_ok=True)

def ensure_folder(path):
    unreal.EditorAssetLibrary.make_directory(path)

ensure_folder(destination)
ensure_folder(materials_path)

master_path = materials_path + "/M_MasterCharacter"
master = unreal.EditorAssetLibrary.load_asset(master_path)
if not master:
    master = asset_tools.create_asset(
        "M_MasterCharacter", materials_path, unreal.Material,
        unreal.MaterialFactoryNew()
    )
    if not master:
        raise RuntimeError("Could not create M_MasterCharacter.")
    base = unreal.MaterialEditingLibrary.create_material_expression(
        master, unreal.MaterialExpressionVectorParameter, -420, 0
    )
    base.set_editor_property("parameter_name", "BaseColor")
    base.set_editor_property("default_value", unreal.LinearColor(0.55, 0.42, 0.32, 1.0))
    rough = unreal.MaterialEditingLibrary.create_material_expression(
        master, unreal.MaterialExpressionScalarParameter, -420, 180
    )
    rough.set_editor_property("parameter_name", "Roughness")
    rough.set_editor_property("default_value", 0.72)
    unreal.MaterialEditingLibrary.connect_material_property(
        base, "", unreal.MaterialProperty.MP_BASE_COLOR
    )
    unreal.MaterialEditingLibrary.connect_material_property(
        rough, "", unreal.MaterialProperty.MP_ROUGHNESS
    )
    unreal.MaterialEditingLibrary.recompile称 if False else None
    unreal.MaterialEditingLibrary.recompile_material(master)
    unreal.EditorAssetLibrary.save_loaded_asset(master)

def color_from_hex(value):
    value = value.lstrip("#")
    return unreal.LinearColor(
        int(value[0:2], 16) / 255.0,
        int(value[2:4], 16) / 255.0,
        int(value[4:6], 16) / 255.0, 1.0
    )

def ensure_instance(slot_name, material_data):
    safe_name = "MI_Character_" + slot_name
    path = materials_path + "/" + safe_name
    instance = unreal.EditorAssetLibrary.load_asset(path)
    if not instance:
        instance = asset_tools.create_asset(
            safe_name, materials_path, unreal.MaterialInstanceConstant,
            unreal.MaterialInstanceConstantFactoryNew()
        )
    if not instance:
        raise RuntimeError("Could not create material instance: " + safe_name)
    instance.set_editor_property("parent", master)
    unreal.MaterialEditingLibrary.set_material_instance_vector_parameter_value(
        instance, "BaseColor", color_from_hex(material_data["color"])
    )
    unreal.MaterialEditingLibrary.set_material_instance_scalar_parameter_value(
        instance, "Roughness", float(material_data.get("roughness", 0.75))
    )
    unreal.EditorAssetLibrary.save_loaded_asset(instance)
    return instance

# Import as a new skeletal mesh. Never replace existing assets or skeletons.
task = unreal.AssetImportTask()
task.set_editor_property("filename", manifest["fbx_path"])
task.set_editor_property("destination_path", destination)
task.set_editor_property("destination_name", manifest["asset_name"])
task.set_editor_property("automated", True)
task.set_editor_property("replace_existing", False)
task.set_editor_property("save", True)
options = unreal.FbxImportUI()
options.set_editor_property("import_mesh", True)
options.set_editor_property("import_as_skeletal", True)
options.set_editor_property("import_materials", False)
options.set_editor_property("import_textures", False)
options.set_editor_property("create_physics_asset", True)
task.set_editor_property("options", options)
asset_tools.import_asset_tasks([task])
imported = task.get_editor_property("imported_object_paths")
if not imported:
    raise RuntimeError("FBX import returned no assets. Check the Output Log for FBX errors.")

mesh = None
for object_path in imported:
    candidate = unreal.EditorAssetLibrary.load_asset(object_path)
    if candidate and candidate.get_class().get_name() == "SkeletalMesh":
        mesh = candidate
        break
if not mesh:
    raise RuntimeError("The FBX import did not produce a SkeletalMesh.")

# Assign a project-owned master-material instance to every matching imported slot.
slot_materials = manifest["materials"]
skeletal_materials = list(mesh.get_editor_property("materials"))
assigned = []
for entry in skeletal_materials:
    slot = str(entry.get_editor_property("material_slot_name"))
    key = slot.lower()
    material_data = slot_materials.get(key)
    if not material_data:
        continue
    instance = ensure_instance(slot, material_data)
    entry.set_editor_property("material_interface", instance)
    assigned.append(slot)
mesh.set_editor_property("materials", skeletal_materials)
unreal.EditorAssetLibrary.save_loaded_asset(mesh)

if not assigned:
    raise RuntimeError(
        "Skeletal mesh imported, but no material slot names matched the manifest. "
        "Imported slots: " + ", ".join(
            str(x.get_editor_property("material_slot_name")) for x in skeletal_materials
        )
    )

unreal.log("TheOtherSide Character Studio: imported " + manifest["asset_name"])
unreal.log("TheOtherSide Character Studio: assigned master-material instances to " + ", ".join(assigned))
unreal.log("TheOtherSide Character Studio: BP_Jayden was not opened or modified.")
'''


def write_unreal_import_bundle(
    fbx_path: str | Path,
    spec: dict[str, Any],
    output_folder: str | Path,
) -> dict[str, str]:
    """Write a manifest and an Unreal Editor Python import script beside a character export."""
    fbx = Path(fbx_path).resolve()
    folder = Path(output_folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    asset_name = fbx.stem
    material_data = {
        "skin": {"color": spec.get("skin_color", "#9B6548"), "roughness": 0.62},
        "eyes": {"color": spec.get("eye_color", "#35231B"), "roughness": 0.28},
        "hair": {"color": spec.get("hair_color", "#211A18"), "roughness": 0.88},
        "mouth": {"color": "#3B2024", "roughness": 0.7},
        "top": {"color": spec.get("shirt_color", "#334B70"), "roughness": 0.9},
        "bottom": {"color": spec.get("pants_color", "#252936"), "roughness": 0.82},
        "shoes": {"color": spec.get("shoe_color", "#17191E"), "roughness": 0.58},
    }
    manifest = {
        "asset_name": asset_name,
        "fbx_path": str(fbx),
        "unreal_content_path": "/Game/Characters",
        "master_material": "/Game/Characters/Materials/M_MasterCharacter",
        "materials": material_data,
        "safety": {
            "replace_existing": False,
            "blueprint_modified": False,
            "existing_skeleton_reused": False,
        },
    }
    manifest_path = folder / f"{asset_name}_unreal_import.json"
    script_path = folder / f"{asset_name}_unreal_import.py"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    script = UNREAL_IMPORT_SCRIPT.replace("__MANIFEST_PATH__", str(manifest_path).replace("\\", "\\\\"))
    script_path.write_text(script, encoding="utf-8")
    return {"manifest": str(manifest_path), "unreal_import_script": str(script_path)}
