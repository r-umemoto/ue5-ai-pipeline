---
name: ue5-3d-asset-art
description: >-
  Engine-agnostic 3D asset generation, SDXL-Turbo reference QC, Hunyuan3D-2mini
  local inference, 2K PBR paint, headless Blender auto-rig, 360-degree candidate
  previews, asset adoption, and engine-adapter import (UE5 / Unity) reference
  for ue-asset-artist.
---

# 3D Asset & Curation Skill (`game_pipeline.ps1`)

CLI entrypoint: `../../game_pipeline.ps1` (`../../ue_pipeline.ps1` is a UE5-only compatibility wrapper)
Local 3D server: `../../scripts/start_3d_server.ps1`

## Core Commands (Engine-Agnostic Core + `-Engine auto` Import)

```powershell
# Phase A: Fast whitebox .glb generation (works without UE5 or Unity installed)
.\game_pipeline.ps1 generate -Project "<project>" -Provider procedural

# Phase B1: Free local studio reference PNGs (SDXL-Turbo, skips existing unless -Force)
.\game_pipeline.ps1 refs -Project "<project>"

# Phase B2: Start local Hunyuan3D-2mini server (127.0.0.1:8080) AFTER refs finishes
.\scripts\start_3d_server.ps1

# Phase B3: Generate real 3D meshes (auto floater removal + height/pivot normalization)
.\game_pipeline.ps1 generate -Project "<project>" -Provider local_http

# Phase B4: Stop start_3d_server.ps1 to free VRAM, then bake full-color PBR textures (16GB VRAM safe)
.\game_pipeline.ps1 paint -Project "<project>"

# Phase B5: 100% CLI headless Blender auto-rigging + Idle/Run animation baking (outputs canonical .glb + .fbx)
.\game_pipeline.ps1 rig -Project "<project>"

# Or generate N seed candidates + standalone 360-degree preview.html
.\game_pipeline.ps1 candidates -Project "<project>" -Id <id> -Count 3 -Provider local_http

# Adopt chosen candidate OR externally polished static .glb OR rigged+animated .fbx/.glb (auto-detects rig & engine)
.\game_pipeline.ps1 adopt -Project "<project>" -Engine auto -Id <id> -Variant seed_1001
.\game_pipeline.ps1 adopt -Project "<project>" -Engine auto -Id <id> -File "D:\Models\final.glb"
.\game_pipeline.ps1 adopt -Project "<project>" -Engine auto -Id <id> -File "D:\Models\pro_rigged.fbx" -Rigged

# Import into target engine (UE5 headless Interchange or Unity editor-free staging; verify Assets/import_report.json has failed_count == 0)
.\game_pipeline.ps1 import -Project "<project>" -Engine auto
```

## Quality & VRAM Guardrails

1. **Always visually inspect every PNG in `Assets/References/`** with `read_file` before running `local_http` 3D generation. Reject multi-view character sheets or cluttered images.
2. **Never run SDXL-Turbo (`refs`) while Hunyuan3D-2mini (`start_3d_server.ps1`) is loaded** on 16GB VRAM GPUs.
3. **Stop `start_3d_server.ps1` after generation** so GPU VRAM is free for Unreal Editor or Unity Editor.
