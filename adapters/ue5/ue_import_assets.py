"""
Headless Unreal Engine 5.6+ Python script to import generated .glb/.fbx assets
declared in <project>/Assets/assets_manifest.json.

Executed via:
  UnrealEditor-Cmd.exe <Project>.uproject -run=pythonscript -script=adapters/ue5/ue_import_assets.py -unattended -nop4 -nosplash -NullRHI
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import unreal

_THIS_FILE = Path(__file__).resolve()
_PIPELINE_ROOT = Path(os.environ.get("UE_PIPELINE_ROOT") or _THIS_FILE.parents[2]).resolve()
if str(_PIPELINE_ROOT) not in sys.path:
    sys.path.insert(0, str(_PIPELINE_ROOT))

from core.manifest import filter_assets, load_manifest, resolve_asset_path  # noqa: E402

UE5_ENGINE = "ue5"
UE5_BASE_PREFIX = "/Game/Generated"
UE5_OVERRIDE_KEY = "ue_path"
UE5_LEGACY_KEY = "ue_path"
UE5_ALLOWED_ROOT = "/Game/"


def _write_report_atomic(report_path: Path, report: dict) -> None:
    tmp_path = report_path.with_name(report_path.name + ".tmp")
    tmp_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp_path, report_path)


def main() -> None:
    project_dir = Path(os.environ.get("UE_PIPELINE_PROJECT_DIR") or unreal.Paths.project_dir()).resolve()
    only_id = os.environ.get("UE_PIPELINE_ONLY") or None
    manifest_path = project_dir / "Assets" / "assets_manifest.json"
    generated_dir = project_dir / "Assets" / "Generated"
    rigged_root = project_dir / "Assets" / "Rigged"
    report_path = project_dir / "Assets" / "import_report.json"

    try:
        manifest = load_manifest(manifest_path)
        assets = filter_assets(manifest["assets"], only=only_id)
        resolved_pairs = []
        for item in assets:
            ue_dest = resolve_asset_path(
                asset=item,
                engine=UE5_ENGINE,
                base_prefix=UE5_BASE_PREFIX,
                override_key=UE5_OVERRIDE_KEY,
                legacy_key=UE5_LEGACY_KEY,
                allowed_root=UE5_ALLOWED_ROOT,
            )
            resolved_pairs.append((item, ue_dest))
    except Exception as exc:
        unreal.log_error(f"[ue_import] Manifest validation failed: {exc}")
        raise SystemExit(1)

    asset_tools = unreal.AssetToolsHelpers.get_asset_tools()
    results = []
    imported_count = 0
    failed_count = 0

    for item, ue_dest in resolved_pairs:
        asset_id = item["id"]

        # Prefer rigged+animated .fbx (UE 5.6 Interchange imports SkeletalMesh + all AnimSequences)
        # then .glb under Assets/Rigged/<id>/ when present.
        rigged_fbx = rigged_root / asset_id / f"{asset_id}.fbx"
        rigged_glb = rigged_root / asset_id / f"{asset_id}.glb"
        static_glb = generated_dir / f"{asset_id}.glb"
        if rigged_fbx.is_file():
            src_path = rigged_fbx
            source_kind = "rigged_fbx"
        elif rigged_glb.is_file():
            src_path = rigged_glb
            source_kind = "rigged_glb"
        elif static_glb.is_file():
            src_path = static_glb
            source_kind = "static_glb"
        else:
            unreal.log_error(f"[ue_import] Missing generated file for '{asset_id}' (expected {static_glb})")
            failed_count += 1
            results.append(
                {
                    "id": asset_id,
                    "status": "missing_file",
                    "source_kind": None,
                    "source": None,
                    "imported_paths": [],
                    "ue_objects": [],
                }
            )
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
            collision_mode = str(
                item.get("collision", "Complex" if str(item.get("category", "")).lower() == "prop" else "None")
            ).lower()
            subdir_paths = (
                list(unreal.EditorAssetLibrary.list_assets(asset_subdir, recursive=True))
                if unreal.EditorAssetLibrary.does_directory_exist(asset_subdir)
                else []
            )
            all_paths = list(dict.fromkeys(list(imported_paths) + subdir_paths))
            loaded_assets = [unreal.EditorAssetLibrary.load_asset(p) for p in all_paths]
            imported_textures = [a for a in loaded_assets if isinstance(a, unreal.Texture2D)]
            skeletal_meshes = [a for a in loaded_assets if isinstance(a, unreal.SkeletalMesh)]

            # Explicitly re-import fresh sidecar PNG textures (<id>_tex_*.png) for rigged FBX
            # because UE5 Interchange skips overwriting existing Texture2D sub-assets on FBX re-import.
            if source_kind == "rigged_fbx":
                sidecar_pngs = sorted(src_path.parent.glob(f"{asset_id}_tex_*.png"))
                fresh_textures = []
                for png_path in sidecar_pngs:
                    tex_task = unreal.AssetImportTask()
                    tex_task.filename = str(png_path)
                    tex_task.destination_path = asset_subdir
                    tex_task.destination_name = png_path.stem
                    tex_task.automated = True
                    tex_task.replace_existing = True
                    tex_task.replace_existing_settings = True
                    tex_task.save = True
                    asset_tools.import_asset_tasks([tex_task])
                    for tp in (tex_task.imported_object_paths or []):
                        t_obj = unreal.EditorAssetLibrary.load_asset(tp)
                        if isinstance(t_obj, unreal.Texture2D):
                            unreal.EditorAssetLibrary.save_loaded_asset(t_obj)
                            fresh_textures.append(t_obj)
                            unreal.log(f"[ue_import] Reimported fresh sidecar Texture2D -> {tp}")
                if fresh_textures:
                    imported_textures = fresh_textures + [t for t in imported_textures if t not in fresh_textures]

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
                    pbr_mat = asset_tools.create_asset(
                        mat_name, asset_subdir, unreal.Material, unreal.MaterialFactoryNew()
                    )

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
            results.append(
                {
                    "id": asset_id,
                    "status": "imported",
                    "source_kind": source_kind,
                    "source": str(src_path),
                    "imported_paths": imported_paths,
                    "ue_objects": imported_paths,
                }
            )
        else:
            failed_count += 1
            unreal.log_error(f"[ue_import] Failed to import {asset_id} from {src_path}")
            results.append(
                {
                    "id": asset_id,
                    "status": "import_failed",
                    "source_kind": source_kind,
                    "source": str(src_path),
                    "imported_paths": [],
                    "ue_objects": [],
                }
            )

    # Ensure all imported packages under /Game/Generated are saved to disk
    unreal.EditorAssetLibrary.save_directory(UE5_BASE_PREFIX, only_if_is_dirty=False, recursive=True)

    report = {
        "engine": UE5_ENGINE,
        "project_dir": str(project_dir),
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total_count": len(resolved_pairs),
        "imported_count": imported_count,
        "failed_count": failed_count,
        "results": results,
    }
    _write_report_atomic(report_path, report)
    unreal.log(f"[ue_import] Wrote report: {report_path} ({imported_count}/{len(resolved_pairs)} imported)")


if __name__ == "__main__":
    main()
