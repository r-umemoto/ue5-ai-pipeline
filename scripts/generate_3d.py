#!/usr/bin/env python3
"""
Game-agnostic 3D asset generator CLI for UE5 AI Game Pipeline.

Reads <project>/Assets/assets_manifest.json and outputs .glb meshes to
<project>/Assets/Generated/<id>.glb.

Supported providers:
  - procedural : Zero-dependency glTF 2.0 (.glb) whitebox generator with exact
                 dimensions (bottom-center pivot at y=0) and PBR base color.
  - local_http : Calls a local 3D generation AI HTTP endpoint (e.g., Hunyuan3D-2
                 or TRELLIS wrapper) configured via LOCAL_3D_AI_URL.
"""

from __future__ import annotations

import argparse
import base64
import json
import math
import os
import struct
import sys
import urllib.request
from pathlib import Path
from typing import Any


def hex_to_rgba(hex_color: str) -> list[float]:
    c = hex_color.strip().lstrip("#")
    if len(c) != 6:
        return [0.7, 0.7, 0.7, 1.0]
    r = int(c[0:2], 16) / 255.0
    g = int(c[2:4], 16) / 255.0
    b = int(c[4:6], 16) / 255.0
    # Convert sRGB to approximate linear for glTF PBR baseColorFactor
    return [pow(r, 2.2), pow(g, 2.2), pow(b, 2.2), 1.0]


def build_box_mesh(width_m: float, height_m: float, depth_m: float) -> tuple[list[tuple[float, float, float]], list[tuple[float, float, float]], list[int]]:
    """Build a box with bottom-center pivot at (0, 0, 0) in glTF Y-up meters."""
    hx = width_m * 0.5
    hz = depth_m * 0.5
    y0, y1 = 0.0, height_m

    faces = [
        # +Z (front)
        ([(-hx, y0, hz), (hx, y0, hz), (hx, y1, hz), (-hx, y1, hz)], (0.0, 0.0, 1.0)),
        # -Z (back)
        ([(hx, y0, -hz), (-hx, y0, -hz), (-hx, y1, -hz), (hx, y1, -hz)], (0.0, 0.0, -1.0)),
        # +X (right)
        ([(hx, y0, hz), (hx, y0, -hz), (hx, y1, -hz), (hx, y1, hz)], (1.0, 0.0, 0.0)),
        # -X (left)
        ([(-hx, y0, -hz), (-hx, y0, hz), (-hx, y1, hz), (-hx, y1, -hz)], (-1.0, 0.0, 0.0)),
        # +Y (top)
        ([(-hx, y1, hz), (hx, y1, hz), (hx, y1, -hz), (-hx, y1, -hz)], (0.0, 1.0, 0.0)),
        # -Y (bottom)
        ([(-hx, y0, -hz), (hx, y0, -hz), (hx, y0, hz), (-hx, y0, hz)], (0.0, -1.0, 0.0)),
    ]

    positions: list[tuple[float, float, float]] = []
    normals: list[tuple[float, float, float]] = []
    indices: list[int] = []

    for verts, norm in faces:
        base = len(positions)
        positions.extend(verts)
        normals.extend([norm] * 4)
        indices.extend([base, base + 1, base + 2, base, base + 2, base + 3])

    return positions, normals, indices


def build_cylinder_mesh(radius_m: float, height_m: float, segments: int = 20) -> tuple[list[tuple[float, float, float]], list[tuple[float, float, float]], list[int]]:
    """Build a vertical cylinder with bottom-center pivot at (0, 0, 0) in glTF Y-up meters."""
    positions: list[tuple[float, float, float]] = []
    normals: list[tuple[float, float, float]] = []
    indices: list[int] = []

    # Side wall (counter-clockwise outward winding in right-handed glTF Y-up)
    for i in range(segments):
        a0 = 2.0 * math.pi * i / segments
        a1 = 2.0 * math.pi * ((i + 1) % segments) / segments
        c0, s0 = math.cos(a0), math.sin(a0)
        c1, s1 = math.cos(a1), math.sin(a1)
        base = len(positions)
        positions.extend([
            (radius_m * c0, 0.0, radius_m * s0),
            (radius_m * c1, 0.0, radius_m * s1),
            (radius_m * c1, height_m, radius_m * s1),
            (radius_m * c0, height_m, radius_m * s0),
        ])
        normals.extend([(c0, 0.0, s0), (c1, 0.0, s1), (c1, 0.0, s1), (c0, 0.0, s0)])
        indices.extend([base, base + 2, base + 1, base, base + 3, base + 2])

    # Top cap
    top_center = len(positions)
    positions.append((0.0, height_m, 0.0))
    normals.append((0.0, 1.0, 0.0))
    for i in range(segments):
        a = 2.0 * math.pi * i / segments
        positions.append((radius_m * math.cos(a), height_m, radius_m * math.sin(a)))
        normals.append((0.0, 1.0, 0.0))
    for i in range(segments):
        v1 = top_center + 1 + i
        v2 = top_center + 1 + ((i + 1) % segments)
        indices.extend([top_center, v2, v1])

    # Bottom cap
    bot_center = len(positions)
    positions.append((0.0, 0.0, 0.0))
    normals.append((0.0, -1.0, 0.0))
    for i in range(segments):
        a = 2.0 * math.pi * i / segments
        positions.append((radius_m * math.cos(a), 0.0, radius_m * math.sin(a)))
        normals.append((0.0, -1.0, 0.0))
    for i in range(segments):
        v1 = bot_center + 1 + i
        v2 = bot_center + 1 + ((i + 1) % segments)
        indices.extend([bot_center, v1, v2])

    return positions, normals, indices


def write_glb(
    out_path: Path,
    name: str,
    positions: list[tuple[float, float, float]],
    normals: list[tuple[float, float, float]],
    indices: list[int],
    rgba: list[float],
) -> None:
    """Serialize geometry and PBR material to a valid glTF 2.0 binary (.glb)."""
    pos_bytes = b"".join(struct.pack("<3f", *p) for p in positions)
    norm_bytes = b"".join(struct.pack("<3f", *n) for n in normals)
    idx_bytes = b"".join(struct.pack("<I", i) for i in indices)

    def pad4(data: bytes, pad_byte: bytes = b"\x00") -> bytes:
        rem = len(data) % 4
        return data if rem == 0 else data + pad_byte * (4 - rem)

    pos_offset = 0
    pos_padded = pad4(pos_bytes)
    norm_offset = len(pos_padded)
    norm_padded = pad4(norm_bytes)
    idx_offset = norm_offset + len(norm_padded)
    idx_padded = pad4(idx_bytes)

    bin_chunk = pos_padded + norm_padded + idx_padded

    min_pos = [min(p[k] for p in positions) for k in range(3)]
    max_pos = [max(p[k] for p in positions) for k in range(3)]

    gltf = {
        "asset": {"version": "2.0", "generator": "ue5-ai-pipeline procedural"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": name}],
        "materials": [
            {
                "name": f"M_{name}",
                "pbrMetallicRoughness": {
                    "baseColorFactor": rgba,
                    "metallicFactor": 0.05,
                    "roughnessFactor": 0.75,
                },
            }
        ],
        "meshes": [
            {
                "name": name,
                "primitives": [
                    {
                        "attributes": {"POSITION": 0, "NORMAL": 1},
                        "indices": 2,
                        "material": 0,
                    }
                ],
            }
        ],
        "buffers": [{"byteLength": len(bin_chunk)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": pos_offset, "byteLength": len(pos_bytes), "target": 34962},
            {"buffer": 0, "byteOffset": norm_offset, "byteLength": len(norm_bytes), "target": 34962},
            {"buffer": 0, "byteOffset": idx_offset, "byteLength": len(idx_bytes), "target": 34963},
        ],
        "accessors": [
            {
                "bufferView": 0,
                "componentType": 5126,
                "count": len(positions),
                "type": "VEC3",
                "min": min_pos,
                "max": max_pos,
            },
            {
                "bufferView": 1,
                "componentType": 5126,
                "count": len(normals),
                "type": "VEC3",
            },
            {
                "bufferView": 2,
                "componentType": 5125,
                "count": len(indices),
                "type": "SCALAR",
            },
        ],
    }

    json_bytes = pad4(json.dumps(gltf, separators=(",", ":")).encode("utf-8"), b" ")
    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_chunk)

    header = struct.pack("<3I", 0x46546C67, 2, total_len)  # 'glTF', version 2
    chunk0 = struct.pack("<2I", len(json_bytes), 0x4E4F534A) + json_bytes  # 'JSON'
    chunk1 = struct.pack("<2I", len(bin_chunk), 0x004E4942) + bin_chunk    # 'BIN\0'

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(header + chunk0 + chunk1)


def generate_procedural(asset: dict[str, Any], out_path: Path) -> None:
    height_m = float(asset.get("target_height_cm", 100.0)) / 100.0
    width_m = float(asset.get("target_width_cm", height_m * 100.0)) / 100.0
    depth_m = float(asset.get("target_depth_cm", width_m * 100.0)) / 100.0
    shape = str(asset.get("shape", "box")).lower()
    rgba = hex_to_rgba(str(asset.get("color_hex", "#888888")))

    if shape == "cylinder":
        positions, normals, indices = build_cylinder_mesh(radius_m=width_m * 0.5, height_m=height_m)
    else:
        positions, normals, indices = build_box_mesh(width_m=width_m, height_m=height_m, depth_m=depth_m)

    write_glb(out_path, asset["id"], positions, normals, indices, rgba)


def find_reference_image(project_dir: Path, asset: dict[str, Any]) -> Path:
    explicit = asset.get("reference_image")
    if explicit:
        p = Path(explicit)
        if not p.is_absolute():
            p = project_dir / p
        if p.is_file():
            return p
    ref_dir = project_dir / "Assets" / "References"
    for ext in (".png", ".jpg", ".jpeg", ".webp"):
        cand = ref_dir / f"{asset['id']}{ext}"
        if cand.is_file():
            return cand
    raise FileNotFoundError(
        f"Reference image not found for '{asset['id']}'. "
        f"Place an image at {ref_dir / (asset['id'] + '.png')} (or set 'reference_image' in assets_manifest.json)."
    )


def normalize_glb_with_trimesh(glb_path: Path, target_height_cm: float) -> None:
    """Remove detached floating debris, scale to target_height_cm (meters), and place bottom-center pivot at (0, 0, 0)."""
    try:
        import trimesh  # type: ignore
    except ImportError:
        print("[generate_3d] Note: trimesh not installed in this Python; skipping scale/pivot normalization.")
        return

    scene_or_mesh = trimesh.load(str(glb_path), force="mesh")

    # Strip disconnected floating debris by keeping the single largest connected mesh component
    if hasattr(scene_or_mesh, "split"):
        parts = scene_or_mesh.split(only_watertight=False)
        if len(parts) > 1:
            parts.sort(key=lambda m: len(m.faces), reverse=True)
            removed = len(parts) - 1
            scene_or_mesh = parts[0]
            print(f"[generate_3d] Removed {removed} detached floater component(s); kept main mesh ({len(scene_or_mesh.faces)} faces)")

    bounds = scene_or_mesh.bounds
    if bounds is None:
        return
    min_pt, max_pt = bounds[0], bounds[1]
    current_h = float(max_pt[1] - min_pt[1])
    if current_h > 1e-6:
        scale = (target_height_cm / 100.0) / current_h
        scene_or_mesh.apply_scale(scale)
        bounds = scene_or_mesh.bounds
        min_pt, max_pt = bounds[0], bounds[1]

    cx = 0.5 * float(min_pt[0] + max_pt[0])
    cz = 0.5 * float(min_pt[2] + max_pt[2])
    min_y = float(min_pt[1])
    scene_or_mesh.apply_translation([-cx, -min_y, -cz])
    scene_or_mesh.export(str(glb_path))
    print(f"[generate_3d] Normalized scale/pivot -> height={target_height_cm}cm, bottom-center=(0,0,0)")


def generate_local_http(project_dir: Path, asset: dict[str, Any], out_path: Path) -> None:
    url = os.environ.get("LOCAL_3D_AI_URL", "http://127.0.0.1:8080/generate")
    ref_img = find_reference_image(project_dir, asset)
    img_b64 = base64.b64encode(ref_img.read_bytes()).decode("ascii")

    payload = json.dumps(
        {
            "image": img_b64,
            "type": "glb",
            "octree_resolution": int(asset.get("octree_resolution", 192)),
            "num_inference_steps": int(asset.get("num_inference_steps", 5)),
            "guidance_scale": float(asset.get("guidance_scale", 5.0)),
            "seed": int(asset.get("seed", 1234)),
        }
    ).encode("utf-8")

    print(f"[generate_3d] Sending {ref_img.name} -> {url} ...")
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=600) as resp:
        glb_bytes = resp.read()

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(glb_bytes)
    normalize_glb_with_trimesh(out_path, float(asset.get("target_height_cm", 100.0)))


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate 3D .glb assets from assets_manifest.json")
    parser.add_argument("--project", required=True, help="Path to UE5 project root directory")
    parser.add_argument("--provider", choices=["procedural", "local_http"], default="procedural")
    parser.add_argument("--only", help="Optional single asset id to generate")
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

    out_dir = project_dir / "Assets" / "Generated"
    out_dir.mkdir(parents=True, exist_ok=True)

    for asset in assets:
        asset_id = asset["id"]
        out_path = out_dir / f"{asset_id}.glb"
        if args.provider == "procedural":
            generate_procedural(asset, out_path)
        elif args.provider == "local_http":
            generate_local_http(project_dir, asset, out_path)
        print(f"[generate_3d] Generated ({args.provider}): {out_path} ({out_path.stat().st_size} bytes)")

    print(f"[generate_3d] Completed {len(assets)} assets.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
