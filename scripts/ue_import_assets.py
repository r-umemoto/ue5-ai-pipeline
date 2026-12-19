"""
Headless Unreal Engine 5.6+ Python script to import generated .glb assets
declared in <project>/Assets/assets_manifest.json.

Executed via:
  UnrealEditor-Cmd.exe <Project>.uproject -run=pythonscript -script=ue_import_assets.py -unattended -nop4 -nosplash -NullRHI
"""

import json
import os
from pathlib import Path
import unreal


def main():
    project_dir = Path(os.environ.get("UE_PIPELINE_PROJECT_DIR") or unreal.Paths.project_dir()).resolve()
    manifest_path = project_dir / "Assets" / "assets_manifest.json"
    generated_dir = project_dir / "Assets" / "Generated"
    report_path = project_dir / "Assets" / "import_report.json"

    if not manifest_path.is_file():
        unreal.log_error(f"[ue_import] Manifest not found: {manifest_path}")
        raise SystemExit(1)

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets = manifest.get("assets", [])

    asset_tools = unreal.AssetToolsHelpers.get_asset_tools()
    results = []
    imported_count = 0
    failed_count = 0

    for item in assets:
        asset_id = item["id"]
        glb_path = generated_dir / f"{asset_id}.glb"
        ue_dest = item.get("ue_path", "/Game/Generated")

        if not glb_path.is_file():
            unreal.log_error(f"[ue_import] Missing generated file: {glb_path}")
            failed_count += 1
            results.append({"id": asset_id, "status": "missing_file", "source": str(glb_path)})
            continue

        task = unreal.AssetImportTask()
        task.filename = str(glb_path)
        task.destination_path = ue_dest
        task.destination_name = asset_id
        task.automated = True
        task.replace_existing = True
        task.replace_existing_settings = True
        task.save = True

        asset_tools.import_asset_tasks([task])

        imported_paths = list(task.imported_object_paths) if task.imported_object_paths else []
        if imported_paths:
            # Post-process imported StaticMeshes: disable Nanite (avoids M_Default bUsedWithNanite warning)
            # and ensure simple collision exists for gameplay props/obstacles.
            collision_mode = str(item.get("collision", "SimpleBox" if str(item.get("category", "")).lower() == "prop" else "None")).lower()
            for obj_path in imported_paths:
                asset_obj = unreal.EditorAssetLibrary.load_asset(obj_path)
                if isinstance(asset_obj, unreal.StaticMesh):
                    try:
                        nanite_settings = asset_obj.get_editor_property("nanite_settings")
                        if nanite_settings and nanite_settings.enabled:
                            nanite_settings.enabled = False
                            asset_obj.set_editor_property("nanite_settings", nanite_settings)
                    except Exception:
                        pass
                    if collision_mode in ("simplebox", "box", "convex", "complex"):
                        try:
                            if collision_mode == "complex":
                                body_setup = asset_obj.get_editor_property("body_setup")
                                if body_setup:
                                    body_setup.set_editor_property(
                                        "collision_trace_flag",
                                        unreal.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE,
                                    )
                                    unreal.log(f"[ue_import] Applied ComplexAsSimple collision -> {asset_id}")
                            else:
                                sm_lib = unreal.get_editor_subsystem(unreal.StaticMeshEditorSubsystem) or unreal.EditorStaticMeshLibrary
                                sm_lib.remove_collisions(asset_obj)
                                if collision_mode == "convex":
                                    sm_lib.set_convex_decomposition_collisions(asset_obj, 8, 16, 100000)
                                    unreal.log(f"[ue_import] Applied 8-hull Convex collision -> {asset_id}")
                                else:
                                    sm_lib.add_simple_collisions(asset_obj, unreal.ScriptingCollisionShapeType.BOX)
                                    unreal.log(f"[ue_import] Applied SimpleBox collision -> {asset_id}")
                        except Exception as exc:
                            unreal.log_warning(f"[ue_import] Collision setup skipped for {asset_id}: {exc}")
                    unreal.EditorAssetLibrary.save_loaded_asset(asset_obj)

            imported_count += 1
            unreal.log(f"[ue_import] Imported {asset_id} -> {imported_paths}")
            results.append({"id": asset_id, "status": "imported", "ue_objects": imported_paths})
        else:
            failed_count += 1
            unreal.log_error(f"[ue_import] Failed to import {asset_id} from {glb_path}")
            results.append({"id": asset_id, "status": "import_failed", "source": str(glb_path)})

    # Ensure all imported packages under /Game/Generated are saved to disk
    unreal.EditorAssetLibrary.save_directory("/Game/Generated", only_if_is_dirty=False, recursive=True)

    report = {
        "project_dir": str(project_dir),
        "total_count": len(assets),
        "imported_count": imported_count,
        "failed_count": failed_count,
        "results": results,
    }
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    unreal.log(f"[ue_import] Wrote report: {report_path} ({imported_count}/{len(assets)} imported)")


main()
