#!/usr/bin/env python3
"""
Candidate generation, 360-degree comparison preview HTML builder, and asset
adoption (from candidate variant or external .glb file) for UE5 AI Game Pipeline.
"""

from __future__ import annotations

import argparse
import base64
import datetime
import html
import json
import shutil
import struct
import sys
from pathlib import Path
from typing import Any

# Reuse generator and normalization helpers from sibling generate_3d.py
sys.path.insert(0, str(Path(__file__).resolve().parent))
import generate_3d  # noqa: E402


def load_asset_spec(project_dir: Path, asset_id: str) -> dict[str, Any]:
    manifest_path = project_dir / "Assets" / "assets_manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Manifest not found: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for asset in manifest.get("assets", []):
        if asset.get("id") == asset_id:
            return asset
    raise KeyError(f"Asset id '{asset_id}' not found in {manifest_path}")


def build_preview_html(project_dir: Path, asset: dict[str, Any], candidate_files: list[Path]) -> Path:
    """Build a standalone 360-degree comparison HTML using Google <model-viewer>."""
    asset_id = asset["id"]
    cand_dir = project_dir / "Assets" / "Candidates" / asset_id
    preview_path = cand_dir / "preview.html"

    cards_html: list[str] = []
    for glb in candidate_files:
        variant = glb.stem
        size_kb = glb.stat().st_size / 1024.0
        # Embed as base64 data URI when <= 15 MB so file:// double-click works without CORS issues
        if glb.stat().st_size <= 15 * 1024 * 1024:
            b64 = base64.b64encode(glb.read_bytes()).decode("ascii")
            src_attr = f"data:model/gltf-binary;base64,{b64}"
        else:
            src_attr = html.escape(glb.name)

        adopt_cmd = f'.\\ue_pipeline.ps1 adopt -Project "{project_dir}" -Id {asset_id} -Variant {variant}'
        cards_html.append(f"""
        <div class="card">
          <div class="card-header">
            <span class="badge">{html.escape(variant)}</span>
            <span class="meta">{size_kb:.1f} KB</span>
          </div>
          <model-viewer
            src="{src_attr}"
            alt="{html.escape(asset_id)} - {html.escape(variant)}"
            camera-controls
            auto-rotate
            shadow-intensity="0.8"
            environment-image="neutral"
            exposure="1.0">
          </model-viewer>
          <div class="cmd-box">
            <label>Adopt command:</label>
            <input type="text" readonly value='{html.escape(adopt_cmd)}' onclick="this.select()" />
          </div>
        </div>""")

    page = f"""<!doctype html>
<html lang="ja">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>3D Candidates Preview — {html.escape(asset_id)}</title>
  <script type="module" src="https://ajax.googleapis.com/ajax/libs/model-viewer/4.0.0/model-viewer.min.js"></script>
  <style>
    :root {{ color-scheme: dark; }}
    body {{
      margin: 0; padding: 24px; font-family: system-ui, -apple-system, sans-serif;
      background: #111318; color: #e6e8ee;
    }}
    h1 {{ margin: 0 0 6px; font-size: 1.4rem; }}
    .sub {{ color: #9aa3b2; margin-bottom: 20px; font-size: 0.9rem; }}
    .grid {{
      display: grid; gap: 20px;
      grid-template-columns: repeat(auto-fit, minmax(340px, 1fr));
    }}
    .card {{
      background: #1a1e27; border: 1px solid #2b3140; border-radius: 12px;
      overflow: hidden; display: flex; flex-direction: column;
    }}
    .card-header {{
      display: flex; justify-content: space-between; align-items: center;
      padding: 12px 16px; border-bottom: 1px solid #2b3140;
    }}
    .badge {{
      font-weight: 700; font-size: 0.95rem; color: #7cc4ff;
    }}
    .meta {{ color: #9aa3b2; font-size: 0.8rem; }}
    model-viewer {{
      width: 100%; height: 340px; background: radial-gradient(#262c3a, #151821);
    }}
    .cmd-box {{
      padding: 12px 16px; border-top: 1px solid #2b3140;
      display: flex; flex-direction: column; gap: 6px;
    }}
    .cmd-box label {{ font-size: 0.75rem; color: #9aa3b2; }}
    .cmd-box input {{
      width: 100%; box-sizing: border-box; padding: 8px 10px;
      background: #0f1218; color: #d6e4ff; border: 1px solid #30384a;
      border-radius: 6px; font-family: ui-monospace, Consolas, monospace; font-size: 0.78rem;
    }}
  </style>
</head>
<body>
  <h1>3D Asset Candidates: {html.escape(asset_id)}</h1>
  <div class="sub">Target height: {asset.get("target_height_cm", 100)} cm | Prompt: {html.escape(str(asset.get("prompt", "")))}</div>
  <div class="grid">
    {''.join(cards_html)}
  </div>
</body>
</html>
"""
    preview_path.write_text(page, encoding="utf-8")
    return preview_path


def cmd_candidates(args: argparse.Namespace) -> int:
    project_dir = Path(args.project).resolve()
    asset = load_asset_spec(project_dir, args.id)
    cand_dir = project_dir / "Assets" / "Candidates" / args.id
    cand_dir.mkdir(parents=True, exist_ok=True)

    generated_files: list[Path] = []
    for i in range(args.count):
        seed = args.base_seed + i
        variant_name = f"seed_{seed}"
        out_path = cand_dir / f"{variant_name}.glb"
        variant_asset = dict(asset)
        variant_asset["seed"] = seed

        if args.provider == "procedural":
            # Slightly vary shape/shade per candidate in procedural mode so variants are distinguishable
            if i % 2 == 1 and variant_asset.get("shape", "box") == "box":
                variant_asset["shape"] = "cylinder"
            generate_3d.generate_procedural(variant_asset, out_path)
        elif args.provider == "local_http":
            generate_3d.generate_local_http(project_dir, variant_asset, out_path)

        generated_files.append(out_path)
        print(f"[candidates] Generated {variant_name} -> {out_path} ({out_path.stat().st_size} bytes)")

    all_glbs = sorted(cand_dir.glob("*.glb"))
    preview = build_preview_html(project_dir, asset, all_glbs)
    print(f"[candidates] Built 360-degree comparison preview: {preview}")
    return 0


def glb_has_skin(glb_path: Path) -> bool:
    try:
        data = glb_path.read_bytes()
        if len(data) < 20 or data[:4] != b"glTF":
            return False
        chunk_len, chunk_type = struct.unpack_from("<II", data, 12)
        if chunk_type != 0x4E4F534A:  # 'JSON'
            return False
        gltf = json.loads(data[20 : 20 + chunk_len].decode("utf-8"))
        return len(gltf.get("skins", [])) > 0
    except Exception:
        return False


def cmd_adopt(args: argparse.Namespace) -> int:
    project_dir = Path(args.project).resolve()
    asset = load_asset_spec(project_dir, args.id)

    if args.variant and args.file:
        print("ERROR: Specify either --variant OR --file, not both.", file=sys.stderr)
        return 1
    if not args.variant and not args.file:
        print("ERROR: Must specify either --variant <name> or --file <path.glb|path.fbx>.", file=sys.stderr)
        return 1

    if args.variant:
        src_path = project_dir / "Assets" / "Candidates" / args.id / f"{args.variant}.glb"
        source_kind = "candidate"
        source_ref = args.variant
    else:
        src_path = Path(args.file).resolve()
        source_kind = "external_file"
        source_ref = str(src_path)

    if not src_path.is_file():
        print(f"ERROR: Source asset not found: {src_path}", file=sys.stderr)
        return 1

    ext = src_path.suffix.lower()
    is_rigged = bool(args.rigged) or (ext == ".fbx") or (ext == ".glb" and glb_has_skin(src_path))
    target_h = float(asset.get("target_height_cm", 100.0))

    if is_rigged:
        if ext not in (".fbx", ".glb"):
            print(f"ERROR: Rigged adopt supports .fbx or .glb (got: {ext})", file=sys.stderr)
            return 1
        rigged_dir = project_dir / "Assets" / "Rigged" / args.id
        rigged_dir.mkdir(parents=True, exist_ok=True)
        # Remove conflicting rigged extension so UE importer picks the newly adopted file unambiguously
        for other_ext in (".fbx", ".glb"):
            if other_ext != ext:
                stale = rigged_dir / f"{args.id}{other_ext}"
                if stale.is_file():
                    stale.unlink()
        dest_path = rigged_dir / f"{args.id}{ext}"
        if src_path != dest_path:
            shutil.copy2(src_path, dest_path)
        adopt_mode = "rigged"
        source_kind = "external_rigged" if not args.variant else "candidate_rigged"
    else:
        dest_path = project_dir / "Assets" / "Generated" / f"{args.id}.glb"
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        if src_path != dest_path:
            shutil.copy2(src_path, dest_path)
        generate_3d.normalize_glb_with_trimesh(dest_path, target_h)
        adopt_mode = "static"

    # Record provenance in Assets/adopted_assets.json
    ledger_path = project_dir / "Assets" / "adopted_assets.json"
    if ledger_path.is_file():
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    else:
        ledger = {"adopted": {}}

    ledger.setdefault("adopted", {})[args.id] = {
        "mode": adopt_mode,
        "source_kind": source_kind,
        "source_ref": source_ref,
        "dest_path": str(dest_path),
        "target_height_cm": target_h,
        "size_bytes": dest_path.stat().st_size,
        "adopted_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
    ledger_path.write_text(json.dumps(ledger, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"[adopt] Adopted '{args.id}' ({adopt_mode}) from {source_kind} ({source_ref}) -> {dest_path}")
    print(f"[adopt] Updated ledger: {ledger_path}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage 3D asset candidates and adoption")
    sub = parser.add_subparsers(dest="action", required=True)

    p_cand = sub.add_parser("candidates", help="Generate multiple variants + comparison preview HTML")
    p_cand.add_argument("--project", required=True)
    p_cand.add_argument("--id", required=True)
    p_cand.add_argument("--count", type=int, default=3)
    p_cand.add_argument("--base-seed", type=int, default=1000)
    p_cand.add_argument("--provider", choices=["procedural", "local_http"], default="procedural")

    p_adopt = sub.add_parser("adopt", help="Adopt a candidate variant or external .glb/.fbx file (auto-detects rigged assets)")
    p_adopt.add_argument("--project", required=True)
    p_adopt.add_argument("--id", required=True)
    p_adopt.add_argument("--variant", help="Candidate variant name (e.g. seed_1001)")
    p_adopt.add_argument("--file", help="Path to an external polished .glb or rigged .fbx/.glb file")
    p_adopt.add_argument("--rigged", action="store_true", help="Preserve skeleton & animations and install into Assets/Rigged/<id>/ (auto-enabled for .fbx or skinned .glb)")

    args = parser.parse_args()
    if args.action == "candidates":
        return cmd_candidates(args)
    return cmd_adopt(args)


if __name__ == "__main__":
    raise SystemExit(main())
