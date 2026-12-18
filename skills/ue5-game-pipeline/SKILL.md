---
name: ue5-game-pipeline
description: >-
  Use when creating, building, or iterating on Unreal Engine 5.6+ games using
  the game-agnostic ue5-ai-pipeline (whitebox .glb generation, free local
  Hunyuan3D-2mini 3D generation, 360-degree candidate preview/adoption, external
  .glb replacement, headless UE5 Python import, and C++ UnrealBuildTool builds).
---

# UE5 AI Game Pipeline Skill

Use this skill whenever the user asks to build an Unreal Engine 5.6+ game, generate/replace 3D assets, or run automated UE5 builds and imports.

## Pipeline Location

The CLI entrypoint is located two directories up from this `SKILL.md`:
- `../../ue_pipeline.ps1`
- Local 3D Gen AI setup: `../../scripts/setup_hunyuan3d.ps1`
- Local 3D Gen AI server: `../../scripts/start_3d_server.ps1`

## Recommended Two-Phase Workflow

1. **Phase A — Whitebox Gameplay First (`-Provider procedural`):**
   - Author C++ gameplay/HUD (`Source/<Game>/`) and declare all required 3D assets in `<project>/Assets/assets_manifest.json`.
   - Run `.\ue_pipeline.ps1 all -Project "<project>" -Provider procedural` to generate exact-scale `.glb` whiteboxes, compile C++ with UnrealBuildTool, and headless-import all `.glb` files into `/Game/Generated/...`.
2. **Phase B — Real 3D Assets & Human Curation (`refs`, `candidates` & `adopt`):**
   - Place custom reference images at `<project>/Assets/References/<id>.png`, or generate them locally for free from `assets_manifest.json` prompts via `.\ue_pipeline.ps1 refs -Project "<project>"` (SDXL-Turbo).
   - Start `.\scripts\start_3d_server.ps1` (local CUDA Hunyuan3D-2mini on `http://127.0.0.1:8080`).
   - Generate multiple candidates + standalone 360-degree browser comparison HTML (`preview.html`):
     ```powershell
     .\ue_pipeline.ps1 candidates -Project "<project>" -Id <id> -Count 3 -Provider local_http
     ```
   - Adopt the chosen candidate (or replace later with an externally polished `.glb` from Blender/designer):
     ```powershell
     .\ue_pipeline.ps1 adopt -Project "<project>" -Id <id> -Variant seed_1001
     .\ue_pipeline.ps1 adopt -Project "<project>" -Id <id> -File "D:\Models\final.glb"
     ```
   - Stop the local 3D server after generation to free GPU VRAM before launching Unreal Editor.

## UE 5.6 Pitfalls Already Solved (Always Apply)

- **Interchange Asset Path:** UE 5.6 Interchange imports `<id>.glb` to `<ue_path>/<id>/StaticMeshes/<id>.<id>`. Always verify exact paths in `<project>/Assets/import_report.json`.
- **DefaultEngine.ini:** Always include DX12 + SM6 (`DefaultGraphicsRHI=DefaultGraphicsRHI_DX12`, `+D3D12TargetedShaderFormats=PCD3D_SM6`) and `r.AllowStaticLighting=False` under `[/Script/Engine.RendererSettings]` so Nanite/SM6 and runtime-spawned arenas produce zero editor warnings.
- **Dynamic AI Pawns:** Always set `AutoPossessAI = EAutoPossessAI::PlacedInWorldOrSpawned;` on `ACharacter` classes spawned via `World->SpawnActor` so `AddMovementInput()` works.
- **Live Coding Lock:** UnrealBuildTool refuses to build while Unreal Editor is open with Live Coding active; ask the user to close Unreal Editor before running `ue_pipeline.ps1 build`.
