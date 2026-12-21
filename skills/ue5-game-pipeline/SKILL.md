---
name: ue5-game-pipeline
description: >-
  Orchestrator skill for creating, building, or iterating on UE5 or Unity games
  with ue5-ai-pipeline (game_pipeline.ps1). Coordinates specialist subagents
  (ue-gameplay-engineer and ue-asset-artist) and human-in-the-loop 3D curation.
---

# Game AI Pipeline — Orchestrator Skill (`game_pipeline.ps1`)

Use this skill when the user asks to create or iterate on an **Unreal Engine 5.x** or **Unity** game with `ue5-ai-pipeline`. Act as the **Coordinator** and delegate specialized work to dedicated subagents so engine gameplay/build logs and 3D art/QC contexts stay cleanly separated.

> **CLI Entrypoint:** Prefer `game_pipeline.ps1` (`-Engine auto | ue5 | unity`). Legacy `ue_pipeline.ps1` remains as a thin `-Engine ue5` compatibility wrapper.

## Specialist Delegation Model

- **`ue-gameplay-engineer`** (uses `ue5-cpp-gameplay` skill for UE5):
  - Owns UE5 `Source/`, `Config/`, `<Project>.uproject`, level creation scripts, and `game_pipeline.ps1 build` / `map` / `test`.
- **`ue-asset-artist`** (uses `ue5-3d-asset-art` skill — engine-agnostic):
  - Owns `Assets/assets_manifest.json` (v2 schema), `Assets/References/` (with mandatory visual QC), `candidates` + `preview.html`, `adopt`, `game_pipeline.ps1 import -Engine auto`, and GPU VRAM cleanup.

## Recommended Multi-Agent Workflow

1. **Scaffold New Projects First:**
   - **UE5:** `game_pipeline.ps1 init -Engine ue5 -Project "<project>" -Name "<GameName>" -MapName "<MapName>"` (from `adapters/ue5/templates/cpp-base/`, dynamically detecting installed `UE_*` version).
   - **Unity:** `game_pipeline.ps1 init -Engine unity -Project "<project>" -Name "<GameName>"` (from `adapters/unity/templates/urp-base/`).
   - Never scan unrelated workspace projects for boilerplate.
2. **Agree on Asset ID Contract First (`Assets/assets_manifest.json` v2):**
   Define the `id` list, `category`, and dimensions in `Assets/assets_manifest.json` so gameplay and asset agents work against the same contract:
   - **UE5 static props:** `/Game/Generated/<Category>/<id>/StaticMeshes/<id>.<id>`
   - **UE5 rigged characters (after `rig`):** `/Game/Generated/<Category>/<id>/<id>.<id>` (`USkeletalMesh`) + `<id>_Anim_CharacterRig_Idle` / `<id>_Anim_CharacterRig_Run` (`UAnimSequence`)
   - **Unity assets:** `Assets/Generated/<Category>/<id>/<id>.glb` (or `.fbx` after `rig`) + companion textures
3. **Phase A — Parallel Whitebox + Gameplay:**
   - Run `ue-asset-artist` (`game_pipeline.ps1 generate -Provider procedural`) and gameplay engineering (`Source/` + `build`) in parallel, then run `game_pipeline.ps1 import -Engine auto`, and (for UE5) `map` and `test` so gameplay is immediately playable and verified.
   - *Subagent Tool Note:* If the host spawns static plugin agents (`ue-gameplay-engineer`, `ue-asset-artist`) in read-only mode, invoke `self` with the specialist Role/instructions (or `define_subagent` with `EnableWriteTools=true`) so file writes and shell commands succeed on the first try.
4. **Phase B — Real 3D Assets + PBR Paint + Auto-Rig + Human Curation:**
   - Delegate to `ue-asset-artist` to run `refs` -> **mandatory visual QC** -> `candidates` (`preview.html`) or `generate -Provider local_http` -> **stop 3D server to free VRAM** -> `paint` (2K PBR textures) -> `rig` (headless Blender 17-bone + `Idle`/`Run`) -> `import -Engine auto`.
   - Present `preview.html` to the human when curating hero assets, then run `adopt` on the chosen variant or external static `.glb` / rigged `.fbx` (`-Rigged`).
5. **Live MCP Visual Verification Gate (UE5, Before Human Handoff):**
   - When the `ue5-editor` MCP server (`ue5_ping`, `ue5_run_python`, `ue5_capture_viewport`, `ue5_pie_control`, `ue5_get_level_summary`) is connected to a running Unreal Editor, **always capture a viewport/attachment screenshot and inspect it with `read_file`** after level edits, lighting tweaks, asset re-imports, or socket/weapon attachment changes before asking the human to review.
6. **Optional Design Gate:** If the `design-driven-dev` plugin is enabled, run its independent `reviewer-*` subagents on `docs/design/<feature>/` before Phase A implementation.
