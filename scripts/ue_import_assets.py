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
