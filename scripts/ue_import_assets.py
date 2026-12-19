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
    rigged_root = project_dir / "Assets" / "Rigged"

    asset_tools = unreal.AssetToolsHelpers.get_asset_tools()
    results = []
    imported_count = 0
    failed_count = 0

    for item in assets:
        asset_id = item["id"]
        ue_dest = item.get("ue_path", "/Game/Generated")

        # Prefer rigged+animated .fbx (UE 5.6 Interchange imports SkeletalMesh + all AnimSequences)
        # then .glb under Assets/Rigged/<id>/ when present.
        rigged_fbx = rigged_root / asset_id / f"{asset_id}.fbx"
        rigged_glb = rigged_root / asset_id / f"{asset_id}.glb"
        if rigged_fbx.is_file():
            src_path = rigged_fbx
            source_kind = "rigged_fbx"
        elif rigged_glb.is_file():
            src_path = rigged_glb
            source_kind = "rigged_glb"
        else:
            src_path = generated_dir / f"{asset_id}.glb"
            source_kind = "static_glb"

        if not src_path.is_file():
            unreal.log_error(f"[ue_import] Missing generated file: {src_path}")
            failed_count += 1
            results.append({"id": asset_id, "status": "missing_file", "source": str(src_path)})
            continue

        # Clean existing asset subfolder before re-importing static glTF assets so UE 5.6 Interchange
        # always re-binds Textures + Materials cleanly (avoids white-material bug on overwrite).
        # Skip delete_directory for rigged_fbx because C++ CDOs may hold references to SkeletalMesh/AnimSequence
        # (FBX overwrites cleanly in-place and we wire Material BaseColor explicitly below).
        asset_subdir = f"{ue_dest.rstrip('/')}/{asset_id}"
        if source_kind == "static_glb" and unreal.EditorAssetLibrary.does_directory_exist(asset_subdir):
            unreal.EditorAssetLibrary.delete_directory(asset_subdir)

        task = unreal.AssetImportTask()
        task.filename = str(src_path)
        # FBX Interchange imports directly into destination_path (unlike glTF which auto-creates <asset_id>/),
        # so give FBX its own <ue_dest>/<asset_id> folder to isolate textures, materials, skeletons, and anims.
        task.destination_path = asset_subdir if source_kind == "rigged_fbx" else ue_dest
        task.destination_name = asset_id
        task.automated = True
        task.replace_existing = True
        task.replace_existing_settings = True
        task.save = True

        asset_tools.import_asset_tasks([task])

        imported_paths = list(task.imported_object_paths) if task.imported_object_paths else []
        if imported_paths:
            # Post-process imported meshes & materials:
            # - StaticMesh: disable Nanite + configure headless-safe BodySetup collision
            # - SkeletalMesh: create/update a clean PBR Material (M_<id>) with used_with_skeletal_mesh=True
            #   wired directly to the imported 2K Texture2D, and assign it to all SkeletalMesh material slots.
            collision_mode = str(item.get("collision", "Complex" if str(item.get("category", "")).lower() == "prop" else "None")).lower()
            subdir_paths = list(unreal.EditorAssetLibrary.list_assets(asset_subdir, recursive=True)) if unreal.EditorAssetLibrary.does_directory_exist(asset_subdir) else []
            all_paths = list(dict.fromkeys(list(imported_paths) + subdir_paths))
            loaded_assets = [unreal.EditorAssetLibrary.load_asset(p) for p in all_paths]
            imported_textures = [a for a in loaded_assets if isinstance(a, unreal.Texture2D)]
            skeletal_meshes = [a for a in loaded_assets if isinstance(a, unreal.SkeletalMesh)]

            for obj_path, asset_obj in zip(all_paths, loaded_assets):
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
                            body_setup = asset_obj.get_editor_property("body_setup")
                            if body_setup:
                                body_setup.set_editor_property(
                                    "collision_trace_flag",
                                    unreal.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE,
                                )
                                flag_now = body_setup.get_editor_property("collision_trace_flag")
                                unreal.log(f"[ue_import] Verified collision_trace_flag={flag_now} -> {asset_id}")
                        except Exception as exc:
                            unreal.log_warning(f"[ue_import] Collision setup skipped for {asset_id}: {exc}")
                    unreal.EditorAssetLibrary.save_loaded_asset(asset_obj)
                elif isinstance(asset_obj, unreal.AnimSequence):
                    # When re-importing rigged_fbx in-place, AssetImportTask updates the SkeletalMesh
                    # but skips existing sibling AnimSequences unless explicitly reimported.
                    if source_kind == "rigged_fbx" and obj_path not in imported_paths:
                        try:
                            mgr = unreal.InterchangeManager.get_interchange_manager_scripted()
                            src_data = mgr.create_source_data(str(src_path))
                            reimp_params = unreal.ImportAssetParameters()
                            reimp_params.is_automated = True
                            reimp_params.replace_existing = True
                            reimp_params.reimport_asset = asset_obj
                            ok_reimp = mgr.import_asset(asset_subdir, src_data, reimp_params)
                            unreal.log(f"[ue_import] Reimported AnimSequence (ok={ok_reimp}) -> {obj_path}")
                        except Exception as exc:
                            unreal.log_warning(f"[ue_import] AnimSequence reimport skipped for {obj_path}: {exc}")
                    else:
                        unreal.log(f"[ue_import] Imported rigged asset (AnimSequence) -> {obj_path}")
                    unreal.EditorAssetLibrary.save_loaded_asset(asset_obj)
                elif isinstance(asset_obj, unreal.Skeleton):
                    unreal.log(f"[ue_import] Imported rigged asset (Skeleton) -> {obj_path}")
                    unreal.EditorAssetLibrary.save_loaded_asset(asset_obj)

            if skeletal_meshes and imported_textures:
                mat_name = f"M_{asset_id}"
                mat_path = f"{asset_subdir}/{mat_name}"
                pbr_mat = None
                if unreal.EditorAssetLibrary.does_asset_exist(mat_path):
                    pbr_mat = unreal.EditorAssetLibrary.load_asset(mat_path)
                else:
                    pbr_mat = asset_tools.create_asset(mat_name, asset_subdir, unreal.Material, unreal.MaterialFactoryNew())

                if isinstance(pbr_mat, unreal.Material):
                    base_in = unreal.MaterialEditingLibrary.get_material_property_input_node(
                        pbr_mat, unreal.MaterialProperty.MP_BASE_COLOR
                    )
                    if not isinstance(base_in, unreal.MaterialExpressionTextureSample):
                        tex_node = unreal.MaterialEditingLibrary.create_material_expression(
                            pbr_mat, unreal.MaterialExpressionTextureSample, -380, 0
                        )
                        tex_node.set_editor_property("texture", imported_textures[0])
                        unreal.MaterialEditingLibrary.connect_material_property(
                            tex_node, "", unreal.MaterialProperty.MP_BASE_COLOR
                        )
                        metal_node = unreal.MaterialEditingLibrary.create_material_expression(
                            pbr_mat, unreal.MaterialExpressionConstant, -220, 120
                        )
                        metal_node.set_editor_property("r", 0.0)
                        unreal.MaterialEditingLibrary.connect_material_property(
                            metal_node, "", unreal.MaterialProperty.MP_METALLIC
                        )
                        rough_node = unreal.MaterialEditingLibrary.create_material_expression(
                            pbr_mat, unreal.MaterialExpressionConstant, -220, 220
                        )
                        rough_node.set_editor_property("r", 0.75)
                        unreal.MaterialEditingLibrary.connect_material_property(
                            rough_node, "", unreal.MaterialProperty.MP_ROUGHNESS
                        )
                    else:
                        base_in.set_editor_property("texture", imported_textures[0])

                    pbr_mat.set_editor_property("used_with_skeletal_mesh", True)
                    unreal.MaterialEditingLibrary.recompile_material(pbr_mat)
                    unreal.EditorAssetLibrary.save_loaded_asset(pbr_mat)
                    used_skel = pbr_mat.get_editor_property("used_with_skeletal_mesh")

                    for sk in skeletal_meshes:
                        mats = list(sk.materials)
                        for slot in mats:
                            slot.material_interface = pbr_mat
                        sk.materials = mats
                        unreal.EditorAssetLibrary.save_loaded_asset(sk)
                        unreal.log(
                            f"[ue_import] Assigned clean PBR material {mat_path} "
                            f"(used_with_skeletal_mesh={used_skel}, tex={imported_textures[0].get_name()}) "
                            f"-> {sk.get_path_name()}"
                        )

            imported_count += 1
            unreal.log(f"[ue_import] Imported {asset_id} ({source_kind}) -> {imported_paths}")
            results.append({"id": asset_id, "status": "imported", "source_kind": source_kind, "ue_objects": imported_paths})
        else:
            failed_count += 1
            unreal.log_error(f"[ue_import] Failed to import {asset_id} from {src_path}")
            results.append({"id": asset_id, "status": "import_failed", "source": str(src_path)})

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
