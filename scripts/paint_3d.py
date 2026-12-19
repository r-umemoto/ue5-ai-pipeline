#!/usr/bin/env python3
"""
Free local PBR texture painter for UE5 AI Game Pipeline using Hunyuan3D-2 Paint
(tencent/Hunyuan3D-2, hunyuan3d-paint-v2-0-turbo) with CPU offload for 16GB VRAM.

Reads existing normalized .glb meshes from <project>/Assets/Generated/<id>.glb
and reference PNGs from <project>/Assets/References/<id>.png, reduces mesh face
count to game-friendly budget, bakes full-color PBR textures onto the UV-unwrapped
mesh, and saves back to <project>/Assets/Generated/<id>.glb.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import generate_3d  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Bake full-color PBR textures onto generated .glb assets")
    parser.add_argument("--project", required=True, help="Path to UE5 project root")
    parser.add_argument("--only", help="Optional single asset id to paint")
    parser.add_argument("--max-faces", type=int, default=40000, help="Target max triangle count before UV unwrap")
    parser.add_argument("--model", default="tencent/Hunyuan3D-2", help="HuggingFace repo id")
    parser.add_argument("--subfolder", default="hunyuan3d-paint-v2-0-turbo", help="Paint model subfolder")
    args = parser.parse_args()

    project_dir = Path(args.project).resolve()
    manifest_path = project_dir / "Assets" / "assets_manifest.json"
    if not manifest_path.is_file():
        print(f"ERROR: Manifest not found: {manifest_path}", file=sys.stderr)
        return 1

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets = manifest.get("assets", [])
    if args.only:
        assets = [a for a in assets if a.get("id") == args.only]
        if not assets:
            print(f"ERROR: Asset id '{args.only}' not found in {manifest_path}", file=sys.stderr)
            return 1

    import huggingface_hub
    import torch
    import trimesh
    from PIL import Image
    from hy3dgen.rembg import BackgroundRemover
    from hy3dgen.shapegen import DegenerateFaceRemover, FaceReducer, FloaterRemover
    from hy3dgen.texgen import Hunyuan3DPaintPipeline

    # Download directly to local_dir (avoids Windows symlink WinError 1314 race condition)
    local_model_dir = Path(os.environ.get("HY3DGEN_MODELS", ".cache/hy3dgen")) / args.model.replace("/", "_")
    local_model_dir.mkdir(parents=True, exist_ok=True)
    for pattern in ("hunyuan3d-delight-v2-0/*", f"{args.subfolder}/*"):
        huggingface_hub.snapshot_download(
            repo_id=args.model,
            allow_patterns=[pattern],
            local_dir=str(local_model_dir),
            max_workers=4,
        )

    print(f"[paint_3d] Loading {local_model_dir} ({args.subfolder}) with CPU offload for 16GB VRAM ...")
    rembg = BackgroundRemover()
    paint_pipe = Hunyuan3DPaintPipeline.from_pretrained(str(local_model_dir), subfolder=args.subfolder)
    paint_pipe.enable_model_cpu_offload()

    floater_rm = FloaterRemover()
    degen_rm = DegenerateFaceRemover()
    face_reducer = FaceReducer()

    gen_dir = project_dir / "Assets" / "Generated"

    for asset in assets:
        asset_id = asset["id"]
        glb_path = gen_dir / f"{asset_id}.glb"
        if not glb_path.is_file():
            print(f"ERROR: Mesh not found at {glb_path}. Run generate first.", file=sys.stderr)
            return 1

        ref_img_path = generate_3d.find_reference_image(project_dir, asset)
        print(f"[paint_3d] Painting '{asset_id}' using {ref_img_path.name} ...")

        mesh = trimesh.load(str(glb_path), force="mesh")
        mesh = floater_rm(mesh)
        mesh = degen_rm(mesh)
        mesh = face_reducer(mesh, max_facenum=args.max_faces)

        ref_img = Image.open(ref_img_path).convert("RGBA")
        ref_img = rembg(ref_img)

        textured_mesh = paint_pipe(mesh, image=ref_img)
        textured_mesh.export(str(glb_path))

        # Re-normalize scale & bottom-center pivot (keep textures intact!)
        target_h = float(asset.get("target_height_cm", 100.0))
        scene = trimesh.load(str(glb_path))
        bounds = scene.bounds
        if bounds is not None:
            min_pt, max_pt = bounds[0], bounds[1]
            cur_h = float(max_pt[1] - min_pt[1])
            if cur_h > 1e-6:
                scene.apply_scale((target_h / 100.0) / cur_h)
                bounds = scene.bounds
                min_pt, max_pt = bounds[0], bounds[1]
            cx = 0.5 * float(min_pt[0] + max_pt[0])
            cz = 0.5 * float(min_pt[2] + max_pt[2])
            scene.apply_translation([-cx, -float(min_pt[1]), -cz])
            scene.export(str(glb_path))

        if torch.cuda.is_available():
            torch.cuda.empty_cache()

        print(f"[paint_3d] Painted '{asset_id}' -> {glb_path} ({glb_path.stat().st_size} bytes)")

    print(f"[paint_3d] Completed {len(assets)} textured asset(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
