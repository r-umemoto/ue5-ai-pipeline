---
name: ue5-cpp-gameplay
description: >-
  Focused UE 5.6+ C++ gameplay, DefaultEngine.ini, headless level generation,
  and UnrealBuildTool build verification reference for ue-gameplay-engineer.
---

# UE5 C++ Gameplay & Build Skill

CLI entrypoint: `../../ue_pipeline.ps1`

## Build Verification Command

```powershell
pwsh -NoProfile -ExecutionPolicy Bypass -File "../../ue_pipeline.ps1" build -Project "<project>"
```

## Proven UE 5.6.1 Standards

- **Interchange StaticMesh Path:** Generated `.glb` assets import to `<ue_path>/<id>/StaticMeshes/<id>.<id>`. Confirm exact paths in `<project>/Assets/import_report.json`.
- **DefaultEngine.ini Baseline:**
  ```ini
  [/Script/EngineSettings.GameMapsSettings]
  GlobalDefaultGameMode=/Script/<Module>.<GameMode>
  EditorStartupMap=/Game/Maps/<MapName>.<MapName>
  GameDefaultMap=/Game/Maps/<MapName>.<MapName>

  [/Script/WindowsTargetPlatform.WindowsTargetSettings]
  DefaultGraphicsRHI=DefaultGraphicsRHI_DX12
  +D3D12TargetedShaderFormats=PCD3D_SM6

  [/Script/Engine.RendererSettings]
  r.AllowStaticLighting=False
  ```
- **Runtime-Spawned AI:** Always set `AutoPossessAI = EAutoPossessAI::PlacedInWorldOrSpawned;` in `ACharacter` constructors so `AddMovementInput()` moves dynamically spawned AI pawns.
- **Asset Preloading (No Play-Start Pop-In):** Avoid calling `LoadObject<UStaticMesh>()` inside `BeginPlay()` for core gameplay assets. Preload small/medium assets via `ConstructorHelpers::FObjectFinder<UStaticMesh>` (or `UPROPERTY` references / `FStreamableManager` with a loading screen for large levels) so meshes and PBR textures appear immediately on frame 1.
- **glTF Character Facing Alignment:** Hunyuan3D / glTF front-facing meshes (`+Z`) import facing UE `+Y`. Apply a base `Yaw = -90.0f` offset on character `VisualMesh` components (just like UE's Mannequin) and compose procedural lean/tilt as `MotionQ * BaseYawQ`.
- **Live Coding Lock:** If UnrealBuildTool reports `Unable to build while Live Coding is active`, ask the user to close Unreal Editor before rebuilding.
