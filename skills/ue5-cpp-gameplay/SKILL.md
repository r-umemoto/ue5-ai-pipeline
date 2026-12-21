---
name: ue5-cpp-gameplay
description: >-
  Focused UE 5.x C++ gameplay, DefaultEngine.ini, headless level generation,
  and UnrealBuildTool build verification reference for ue-gameplay-engineer
  using game_pipeline.ps1.
---

# UE5 C++ Gameplay & Build Skill (`game_pipeline.ps1`)

CLI entrypoint: `../../game_pipeline.ps1` (`../../ue_pipeline.ps1` remains as a `-Engine ue5` compatibility wrapper)

## Core CLI Commands

```powershell
# 1. Scaffold a new UE 5.x C++ project from adapters/ue5/templates/cpp-base/ (auto-detects installed UE_* version)
pwsh -NoProfile -ExecutionPolicy Bypass -File "../../game_pipeline.ps1" init -Engine ue5 -Project "<project>" -Name "<GameName>" -MapName "<MapName>"

# 2. Build UE 5.x C++ target
pwsh -NoProfile -ExecutionPolicy Bypass -File "../../game_pipeline.ps1" build -Engine auto -Project "<project>"

# 3. Run headless Python map generation (uses -run=pythonscript -NullRHI safely)
pwsh -NoProfile -ExecutionPolicy Bypass -File "../../game_pipeline.ps1" map -Engine auto -Project "<project>" [-File "<project>\Scripts\create_map.py"]

# 4. Run UE Automation unit tests headlessly
pwsh -NoProfile -ExecutionPolicy Bypass -File "../../game_pipeline.ps1" test -Engine auto -Project "<project>" [-Filter "<GameName>.Core"]
```

## Proven UE 5.6+ Standards

- **Project Scaffolding:** Always scaffold new projects with `game_pipeline.ps1 init -Engine ue5` (backed by `adapters/ue5/templates/cpp-base/` with dynamic `{{UE_VERSION}}` / `{{UE_INCLUDE_ORDER}}` expansion). Do NOT scan unrelated game projects in the workspace for `.uproject`, `*.Target.cs`, or `*.Build.cs` boilerplate.
- **Headless Map Generation (`-run=pythonscript`):** Never invoke `UnrealEditor-Cmd.exe -ExecutePythonScript=... -NullRHI` for `LevelEditorSubsystem.new_level` (crashes with `EXCEPTION_INT_DIVIDE_BY_ZERO`). Always use `game_pipeline.ps1 map -Engine auto` (which runs `-run=pythonscript -unattended -nop4 -nosplash -NullRHI`) and delete any existing map asset (`EditorAssetLibrary.delete_asset`) before `new_level` for idempotency.
- **Interchange StaticMesh Path:** Generated `.glb` assets import to `/Game/Generated/<Category>/<id>/StaticMeshes/<id>.<id>` (or `<ue_path>/...` for v1 manifests). Confirm exact paths in `<project>/Assets/import_report.json`.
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
- **GC-Safe Asset Preloading (No Play-Start Pop-In):** Avoid calling `LoadObject<UStaticMesh>()` inside `BeginPlay()` or `Tick()`. Preload small/medium assets via `ConstructorHelpers::FObjectFinder<UStaticMesh>` in CDO constructors and store them in `UPROPERTY() TArray<TObjectPtr<UStaticMesh>>` (or `UPROPERTY() TObjectPtr<UStaticMesh>`) so Unreal's GC roots them safely.
- **UE Automation Test World Setup:** When testing `AGameModeBase` inside `UWorld::CreateWorld(...)`, assign **both** `TestWorld->SetGameState(GS)` and `GM->GameState = GS` so `GM->GetGameState<T>()` resolves cleanly.
- **glTF Character Facing Alignment:** Hunyuan3D / glTF front-facing meshes (`+Z`) import facing UE `+Y`. Apply a base `Yaw = -90.0f` offset on character `VisualMesh` components (just like UE's Mannequin) and compose procedural lean/tilt as `MotionQ * BaseYawQ`.
- **Blender Rigged FBX Socket Names & 100x Bone Scale:** UE 5.6+ FBX import converts dots in Blender bone names to underscores (`hand.R` -> `hand_R`) and imports the Blender meter-scale armature with bone scale `(100, 100, 100)`. When attaching weapons/props to a bone socket, resolve `hand_R` first, keep `RelativeLocation = FVector::ZeroVector`, and compensate scale with `InvScale = (SocketScale.X > 1.0f) ? (1.0f / SocketScale.X) : 1.0f`.
- **UE Python `unreal.Rotator` Keyword Arguments:** Always use explicit kwargs `unreal.Rotator(roll=0.0, pitch=..., yaw=...)` in UE Python scripts (positional order is `(roll, pitch, yaw)`, not `(pitch, yaw, roll)`).
- **Mandatory Live MCP Visual Verification:** Whenever modifying map layout, lighting, meshes, materials, or socket attachments while Unreal Editor is running, call `ue5_capture_viewport` (or `ue5_run_python` with `SceneCapture2D`) and visually inspect the captured PNG with `read_file` BEFORE handing off to the human.
- **Live Coding Lock:** If UnrealBuildTool reports `Unable to build while Live Coding is active`, ask the user to close Unreal Editor before rebuilding (or press `Ctrl+Alt+F11` inside Unreal Editor for live-coding hot-reload).
