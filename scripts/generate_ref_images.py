#!/usr/bin/env python3
"""
Free local Text-to-Image reference generator for UE5 AI Game Pipeline.
Uses HuggingFace diffusers (stabilityai/sdxl-turbo, ungated, 4 steps on CUDA)
to generate clean studio single-object PNGs at <project>/Assets/References/<id>.png.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate studio reference PNGs from assets_manifest.json")
    parser.add_argument("--project", required=True, help="Path to UE5 project root")
    parser.add_argument("--only", help="Optional single asset id")
    parser.add_argument("--force", action="store_true", help="Overwrite existing reference images")
    parser.add_argument("--model", default="stabilityai/sdxl-turbo", help="Diffusers model id")
    parser.add_argument("--steps", type=int, default=4, help="Inference steps (4 for sdxl-turbo)")
    args = parser.parse_args()

    project_dir = Path(args.project).resolve()
    manifest_path = project_dir / "Assets" / "assets_manifest.json"
    if not manifest_path.is_file():
        print(f"ERROR: Manifest not found at {manifest_path}", file=sys.stderr)
        return 1

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets = manifest.get("assets", [])
    if args.only:
        assets = [a for a in assets if a.get("id") == args.only]
        if not assets:
            print(f"ERROR: Asset id '{args.only}' not found in {manifest_path}", file=sys.stderr)
            return 1

    ref_dir = project_dir / "Assets" / "References"
    ref_dir.mkdir(parents=True, exist_ok=True)

    todo = []
    for asset in assets:
        out_path = ref_dir / f"{asset['id']}.png"
        if out_path.is_file() and not args.force:
            print(f"[refs] Skipping existing {out_path.name} (pass --force to overwrite)")
            continue
        todo.append((asset, out_path))

    if not todo:
        print("[refs] All reference images already exist.")
        return 0

    import torch
    from diffusers import AutoPipelineForText2Image

    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = torch.float16 if device == "cuda" else torch.float32
    print(f"[refs] Loading {args.model} on {device} ({dtype}) ...")
    pipe = AutoPipelineForText2Image.from_pretrained(
        args.model,
        torch_dtype=dtype,
        variant="fp16" if device == "cuda" else None,
    )
    pipe = pipe.to(device)

    for idx, (asset, out_path) in enumerate(todo):
        base_prompt = str(asset.get("prompt", asset["id"])).strip()
        # Strip terms that cause diffusion models to output multi-view character sheets
        for bad in ("T-pose", "t-pose", "character sheet", "turnaround", "game ready 3D model", "3D model"):
            base_prompt = base_prompt.replace(bad, "")
        base_prompt = " ".join(base_prompt.split()).strip(" ,")
        category = str(asset.get("category", "")).lower()
        if category == "character":
            full_prompt = (
                f"a solo collectible toy figurine of {base_prompt}, "
                f"single isolated figure standing upright in the exact center, full body head to feet, "
                f"front view, pure flat white background, studio product photo"
            )
        else:
            full_prompt = (
                f"a solo miniature product photo of {base_prompt}, "
                f"single centered object, three-quarter front view, "
                f"pure flat white background, studio lighting, clean silhouette"
            )
        seed = int(asset.get("seed", 2026 + idx))
        gen = torch.Generator(device=device).manual_seed(seed)
        print(f"[refs] Generating {out_path.name} (seed={seed}) ...")
        image = pipe(
            prompt=full_prompt,
            num_inference_steps=args.steps,
            guidance_scale=0.0,
            width=768,
            height=768,
            generator=gen,
        ).images[0]
        image.save(str(out_path))
        print(f"[refs] Saved {out_path} ({out_path.stat().st_size} bytes)")

    if device == "cuda":
        torch.cuda.empty_cache()

    print(f"[refs] Completed {len(todo)} reference image(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
