---
name: ue5-3d-asset-art
description: >-
  Focused 3D asset generation, SDXL-Turbo reference QC, Hunyuan3D-2mini local
  inference, 360-degree candidate previews, asset adoption, and headless UE 5.6
  import reference for ue-asset-artist.
---

# UE5 3D Asset & Curation Skill

CLI entrypoint: `../../ue_pipeline.ps1`
Local 3D server: `../../scripts/start_3d_server.ps1`

## Core Commands

```powershell
# Phase A: Fast whitebox .glb generation
.\ue_pipeline.ps1 generate -Project "<project>" -Provider procedural

# Phase B1: Free local studio reference PNGs (SDXL-Turbo, skips existing unless -Force)
.\ue_pipeline.ps1 refs -Project "<project>"

# Phase B2: Start local Hunyuan3D-2mini server (127.0.0.1:8080) AFTER refs finishes
.\scripts\start_3d_server.ps1

# Phase B3: Generate real 3D meshes (auto floater removal + height/pivot normalization)
.\ue_pipeline.ps1 generate -Project "<project>" -Provider local_http

# Phase B4: Stop start_3d_server.ps1 to free VRAM, then bake full-color PBR textures (16GB VRAM safe)
.\ue_pipeline.ps1 paint -Project "<project>"

# Phase B5: 100% CLI headless Blender auto-rigging + Idle/Run animation baking (outputs canonical .glb + UE5 .fbx)
.\ue_pipeline.ps1 rig -Project "<project>"

# Or generate N seed candidates + standalone 360-degree preview.html
.\ue_pipeline.ps1 candidates -Project "<project>" -Id <id> -Count 3 -Provider local_http

# Adopt chosen candidate OR externally polished static .glb OR rigged+animated .fbx/.glb (auto-detects rig & imports to UE5)
.\ue_pipeline.ps1 adopt -Project "<project>" -Id <id> -Variant seed_1001
.\ue_pipeline.ps1 adopt -Project "<project>" -Id <id> -File "D:\Models\final.glb"
.\ue_pipeline.ps1 adopt -Project "<project>" -Id <id> -File "D:\Models\pro_rigged.fbx" -Rigged

# Headless UE 5.6 import (verify Assets/import_report.json has failed_count == 0)
.\ue_pipeline.ps1 import -Project "<project>"
```

## Quality & VRAM Guardrails

1. **Always visually inspect every PNG in `Assets/References/`** with `read_file` before running `local_http` 3D generation. Reject multi-view character sheets or cluttered images.
2. **Never run SDXL-Turbo (`refs`) while Hunyuan3D-2mini (`start_3d_server.ps1`) is loaded** on 16GB VRAM GPUs.
3. **Stop `start_3d_server.ps1` after generation** so GPU VRAM is free for Unreal Editor.
