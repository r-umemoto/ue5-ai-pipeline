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

1. **Agree on Asset ID Contract First:** Define the `id` list and dimensions in `Assets/assets_manifest.json` so both agents work against the same contract:
   - Static props: `/Game/Generated/.../<id>/StaticMeshes/<id>.<id>`
   - Rigged characters (after `rig`): `/Game/Generated/.../<id>/<id>.<id>` (`USkeletalMesh`) + `<id>_Anim_CharacterRig_Idle` / `<id>_Anim_CharacterRig_Run` (`UAnimSequence`)
2. **Phase A — Parallel Whitebox + Gameplay:**
   - Run `ue-asset-artist` (`-Provider procedural`) and `ue-gameplay-engineer` (`Source/` + `build`) in parallel, then headless-import whiteboxes so gameplay is immediately playable.
3. **Phase B — Real 3D Assets + PBR Paint + Auto-Rig + Human Curation:**
   - Delegate to `ue-asset-artist` to run `refs` -> **mandatory visual QC** -> `candidates` (`preview.html`) or `generate -Provider local_http` -> **stop 3D server to free VRAM** -> `paint` (2K PBR textures) -> `rig` (headless Blender 17-bone + `Idle`/`Run`) -> `import`.
   - Present `preview.html` to the human when curating hero assets, then run `adopt` on the chosen variant or external static `.glb` / rigged `.fbx` (`-Rigged`).
4. **Optional Design Gate:** If the `design-driven-dev` plugin is enabled, run its independent `reviewer-*` subagents on `docs/design/<feature>/` before Phase A implementation.
