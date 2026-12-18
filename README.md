# UE5 AI Game Pipeline (`ue5-ai-pipeline`)

Game-agnostic, reusable AI-driven development pipeline for Unreal Engine 5.6+.
Zero hardcoded project paths — pass any UE5 project directory via `-Project`.

## Commands

```powershell
# 1. Generate 3D meshes (.glb) from <project>/Assets/assets_manifest.json
.\ue_pipeline.ps1 generate -Project "D:\workspace\ue5-onigokko" -Provider procedural

# 2. Build UE5 C++ Editor target via UnrealBuildTool
.\ue_pipeline.ps1 build -Project "D:\workspace\ue5-onigokko"

# 3. Headless-import generated .glb files into UE5 (/Game/Generated/...)
.\ue_pipeline.ps1 import -Project "D:\workspace\ue5-onigokko"

# Run full pipeline (generate -> build -> import)
.\ue_pipeline.ps1 all -Project "D:\workspace\ue5-onigokko"
```

## Free Local 3D Generation AI (Hunyuan3D-2mini, CUDA)

Requires an NVIDIA GPU (tested on RTX 4070 Ti SUPER 16GB VRAM). All weights and venv files stay inside `.venv-3d/`, `.tools/`, and `.cache/` (gitignored).

```powershell
# One-time setup (isolated venv + PyTorch CUDA + Hunyuan3D-2)
.\scripts\setup_hunyuan3d.ps1

# Start local HTTP server (http://127.0.0.1:8080)
.\scripts\start_3d_server.ps1

# In another terminal, generate real 3D .glb from <project>/Assets/References/<id>.png
.\ue_pipeline.ps1 generate -Project "D:\workspace\ue5-onigokko" -Provider local_http -Only char_oni
.\ue_pipeline.ps1 import -Project "D:\workspace\ue5-onigokko"
```

## Architecture

- **`Assets/assets_manifest.json`** (in each game repo): Game-agnostic contract declaring required 3D assets (`id`, `category`, `prompt`, `shape`, `target_height_cm`, `color_hex`, `ue_path`).
- **`scripts/generate_3d.py`**: Pluggable 3D generation CLI:
  - `procedural`: Instant pure-Python `.glb` whitebox generator (exact dimensions, bottom-center pivot, PBR color) for rapid gameplay prototyping.
  - `local_http`: Calls a local 3D generation AI HTTP API (e.g., Hunyuan3D-2 / TRELLIS / ComfyUI) to replace whiteboxes with real 3D meshes without changing any game code.
- **`scripts/ue_import_assets.py`**: Runs inside `UnrealEditor-Cmd.exe -run=pythonscript` to automatically import `.glb` assets into UE5 and output `Assets/import_report.json`.
- **`ue_pipeline.ps1`**: Unified cross-project entrypoint that auto-detects `UE_ROOT` (via `$env:UE_ROOT`, `.env`, or standard install paths) and uses UE's bundled Python 3.11.
