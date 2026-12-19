---
name: ue5-game-pipeline
description: >-
  Orchestrator skill for creating, building, or iterating on Unreal Engine 5.6+
  games with ue5-ai-pipeline. Coordinates specialist subagents
  (ue-gameplay-engineer and ue-asset-artist) and human-in-the-loop 3D curation.
---

# UE5 AI Game Pipeline — Orchestrator Skill

Use this skill when the user asks to create or iterate on an Unreal Engine 5.6+ game. Act as the **Coordinator** and delegate specialized work to dedicated subagents so C++ logs and 3D art/QC contexts stay cleanly separated.

## Specialist Delegation Model

- **`ue-gameplay-engineer`** (uses `ue5-cpp-gameplay` skill):
  - Owns `Source/`, `Config/`, `<Project>.uproject`, level creation scripts, and `ue_pipeline.ps1 build`.
- **`ue-asset-artist`** (uses `ue5-3d-asset-art` skill):
  - Owns `Assets/assets_manifest.json`, `Assets/References/` (with mandatory visual QC), `candidates` + `preview.html`, `adopt`, `ue_pipeline.ps1 import`, and GPU VRAM cleanup.

## Recommended Multi-Agent Workflow

1. **Scaffold New Projects First:** For a new game, run `ue_pipeline.ps1 init -Project "<project>" -Name "<GameName>" -MapName "<MapName>"` to create the UE 5.6 C++ baseline from `templates/ue5-cpp-base/` (never scan unrelated workspace projects for boilerplate).
2. **Agree on Asset ID Contract First:** Define the `id` list and dimensions in `Assets/assets_manifest.json` so both agents work against the same contract:
   - Static props: `/Game/Generated/.../<id>/StaticMeshes/<id>.<id>`
   - Rigged characters (after `rig`): `/Game/Generated/.../<id>/<id>.<id>` (`USkeletalMesh`) + `<id>_Anim_CharacterRig_Idle` / `<id>_Anim_CharacterRig_Run` (`UAnimSequence`)
3. **Phase A — Parallel Whitebox + Gameplay:**
   - Run `ue-asset-artist` (`-Provider procedural`) and `ue-gameplay-engineer` (`Source/` + `build`) in parallel, then run `ue_pipeline.ps1 import`, `ue_pipeline.ps1 map`, and `ue_pipeline.ps1 test` so gameplay is immediately playable and verified.
   - *Subagent Tool Note:* If the host spawns static plugin agents (`ue-gameplay-engineer`, `ue-asset-artist`) in read-only mode, invoke `self` with the specialist Role/instructions (or `define_subagent` with `EnableWriteTools=true`) so file writes and shell commands succeed on the first try.
4. **Phase B — Real 3D Assets + PBR Paint + Auto-Rig + Human Curation:**
   - Delegate to `ue-asset-artist` to run `refs` -> **mandatory visual QC** -> `candidates` (`preview.html`) or `generate -Provider local_http` -> **stop 3D server to free VRAM** -> `paint` (2K PBR textures) -> `rig` (headless Blender 17-bone + `Idle`/`Run`) -> `import`.
   - Present `preview.html` to the human when curating hero assets, then run `adopt` on the chosen variant or external static `.glb` / rigged `.fbx` (`-Rigged`).
5. **Live MCP Visual Verification Gate (Before Human Handoff):**
   - When the `ue5-editor` MCP server (`ue5_ping`, `ue5_run_python`, `ue5_capture_viewport`, `ue5_pie_control`, `ue5_get_level_summary`) is connected to a running Unreal Editor, **always capture a viewport/attachment screenshot and inspect it with `read_file`** after level edits, lighting tweaks, asset re-imports, or socket/weapon attachment changes before asking the human to review.
6. **Optional Design Gate:** If the `design-driven-dev` plugin is enabled, run its independent `reviewer-*` subagents on `docs/design/<feature>/` before Phase A implementation.
