"""
Engine-agnostic manifest loader, validator, and parameterized asset path resolver.

Zero engine-specific constants or SDK imports belong in this module.
Each engine adapter injects its own base_prefix, override_key, legacy_key, and allowed_root.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ASSET_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
DRIVE_LETTER_RE = re.compile(r"^[A-Za-z]:")
CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f]")
RESERVED_WIN_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)


def _validate_common_path_chars(raw: str, field_name: str) -> str:
    if not isinstance(raw, str):
        raise ValueError(f"{field_name} must be a string.")
    if raw == "" or raw.strip() == "":
        raise ValueError(f"{field_name} must not be empty or whitespace-only.")
    if raw != raw.strip():
        raise ValueError(f"{field_name} must not have leading or trailing whitespace: {raw!r}")
    if CONTROL_CHAR_RE.search(raw):
        raise ValueError(f"{field_name} contains illegal control characters: {raw!r}")
    if raw.startswith("\\\\") or raw.startswith("//"):
        raise ValueError(f"{field_name} must not be a UNC path: {raw!r}")
    if DRIVE_LETTER_RE.match(raw) or ":" in raw:
        raise ValueError(f"{field_name} must not contain drive letters or colons: {raw!r}")

    normalized = raw.replace("\\", "/")
    if "//" in normalized:
        raise ValueError(f"{field_name} must not contain consecutive slashes: {raw!r}")

    segments = [seg for seg in normalized.split("/") if seg != ""]
    if not segments:
        raise ValueError(f"{field_name} must contain at least one path segment: {raw!r}")

    for seg in segments:
        if seg in (".", ".."):
            raise ValueError(f"{field_name} contains illegal path traversal segment '{seg}': {raw!r}")
        if seg != seg.strip() or seg.strip() == "":
            raise ValueError(f"{field_name} contains whitespace-padded segment '{seg}': {raw!r}")
        stem = seg.split(".", 1)[0].upper()
        if stem in RESERVED_WIN_NAMES:
            raise ValueError(f"{field_name} contains Windows reserved device name '{seg}': {raw!r}")

    return normalized.rstrip("/")


def sanitize_relative(raw: str, field_name: str = "relative path") -> str:
    """Validate and normalize a relative path segment (no leading slash, no traversal)."""
    if not isinstance(raw, str):
        raise ValueError(f"{field_name} must be a string.")
    if raw.startswith("/") or raw.startswith("\\"):
        raise ValueError(f"{field_name} must be relative (must not start with '/' or '\\\\'): {raw!r}")
    normalized = _validate_common_path_chars(raw, field_name)
    if normalized.startswith("/"):
        raise ValueError(f"{field_name} must be relative: {raw!r}")
    return normalized


def _validate_resolved_path(path_value: str, allowed_root: str | None, field_name: str) -> str:
    normalized = _validate_common_path_chars(path_value, field_name)
    if allowed_root is not None:
        norm_root = _validate_common_path_chars(allowed_root, "allowed_root")
        prefix = norm_root + "/"
        if normalized != norm_root and not normalized.startswith(prefix):
            raise ValueError(
                f"Resolved path '{normalized}' escapes allowed root '{norm_root}'."
            )
    return normalized


def validate_asset_id(asset_id: Any) -> str:
    if not isinstance(asset_id, str) or not ASSET_ID_RE.fullmatch(asset_id):
        raise ValueError(
            f"Invalid asset id {asset_id!r}. Must match ^[A-Za-z0-9_-]+$."
        )
    if asset_id.upper() in RESERVED_WIN_NAMES:
        raise ValueError(f"Asset id {asset_id!r} is a Windows reserved device name.")
    return asset_id


def load_manifest(manifest_path: str | Path) -> dict[str, Any]:
    """Load and validate an assets_manifest.json (schema_version 1 or 2)."""
    path = Path(manifest_path)
    if not path.is_file():
        raise FileNotFoundError(f"Manifest not found: {path}")

    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Manifest root must be a JSON object.")

    schema_version = data.get("schema_version", 1)
    if isinstance(schema_version, bool) or not isinstance(schema_version, int) or schema_version not in (1, 2):
        raise ValueError(
            f"Unsupported schema_version {schema_version!r}. Expected integer 1 or 2."
        )
    data["schema_version"] = schema_version

    assets = data.get("assets")
    if not isinstance(assets, list) or len(assets) == 0:
        raise ValueError("Manifest 'assets' must be a non-empty list.")

    seen_ids: set[str] = set()
    for idx, item in enumerate(assets):
        if not isinstance(item, dict):
            raise ValueError(f"Manifest assets[{idx}] must be a JSON object.")
        asset_id = validate_asset_id(item.get("id"))
        if asset_id in seen_ids:
            raise ValueError(f"Duplicate asset id '{asset_id}' in manifest.")
        seen_ids.add(asset_id)

    return data


def filter_assets(assets: list[dict[str, Any]], only: str | None = None) -> list[dict[str, Any]]:
    """Filter manifest assets by exact id; reject empty matches."""
    if not assets:
        raise ValueError("No assets available to process.")
    if only is None or only == "":
        return list(assets)
    matched = [a for a in assets if a.get("id") == only]
    if not matched:
        raise ValueError(f"No asset in manifest matched --only '{only}'.")
    return matched


def resolve_asset_path(
    asset: dict[str, Any],
    engine: str,
    base_prefix: str,
    override_key: str,
    legacy_key: str | None = None,
    allowed_root: str | None = None,
) -> str:
    """
    Resolve an asset's engine-specific destination directory using deterministic priority:
      1. asset.engine_overrides[engine][override_key]
      2. asset[legacy_key]  (when legacy_key is provided)
      3. base_prefix.rstrip('/') + '/' + sanitize_relative(asset.target_path)
      4. base_prefix.rstrip('/') + '/' + sanitize_relative(asset.category) + 's'
      5. base_prefix.rstrip('/')
    """
    if not isinstance(asset, dict):
        raise ValueError("asset must be a dict.")
    validate_asset_id(asset.get("id"))

    norm_base = _validate_common_path_chars(base_prefix, "base_prefix")

    overrides = asset.get("engine_overrides")
    if overrides is not None:
        if not isinstance(overrides, dict):
            raise ValueError("asset.engine_overrides must be a JSON object.")
        eng_override = overrides.get(engine)
        if eng_override is not None:
            if not isinstance(eng_override, dict):
                raise ValueError(f"asset.engine_overrides.{engine} must be a JSON object.")
            if override_key in eng_override and eng_override[override_key] is not None:
                val = eng_override[override_key]
                if not isinstance(val, str):
                    raise ValueError(f"engine_overrides.{engine}.{override_key} must be a string.")
                if val != "":
                    return _validate_resolved_path(
                        val, allowed_root, f"engine_overrides.{engine}.{override_key}"
                    )

    if legacy_key and legacy_key in asset and asset[legacy_key] is not None:
        val = asset[legacy_key]
        if not isinstance(val, str):
            raise ValueError(f"asset.{legacy_key} must be a string.")
        if val != "":
            return _validate_resolved_path(val, allowed_root, f"asset.{legacy_key}")

    target_path = asset.get("target_path")
    if target_path is not None and target_path != "":
        rel = sanitize_relative(target_path, "asset.target_path")
        candidate = f"{norm_base}/{rel}"
        return _validate_resolved_path(candidate, allowed_root, "resolved target_path")

    category = asset.get("category")
    if category is not None and category != "":
        rel = sanitize_relative(category, "asset.category")
        candidate = f"{norm_base}/{rel}s"
        return _validate_resolved_path(candidate, allowed_root, "resolved category")

    return _validate_resolved_path(norm_base, allowed_root, "base_prefix")


def _cli_resolve(args: argparse.Namespace) -> int:
    project_dir = Path(args.project).resolve()
    manifest_path = project_dir / "Assets" / "assets_manifest.json"
    manifest = load_manifest(manifest_path)
    all_assets = manifest["assets"]
    all_ids = [a["id"] for a in all_assets]
    selected = filter_assets(all_assets, args.only)

    targets = []
    for asset in selected:
        dest_path = resolve_asset_path(
            asset=asset,
            engine=args.engine,
            base_prefix=args.base_prefix,
            override_key=args.override_key,
            legacy_key=args.legacy_key,
            allowed_root=args.allowed_root,
        )
        targets.append(
            {
                "id": asset["id"],
                "category": asset.get("category", ""),
                "dest_path": dest_path,
                "asset": asset,
            }
        )

    payload = {
        "schema_version": manifest["schema_version"],
        "project_dir": str(project_dir),
        "all_ids": all_ids,
        "targets": targets,
    }
    print(json.dumps(payload, ensure_ascii=False))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Engine-agnostic manifest utilities")
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_res = sub.add_parser("resolve", help="Validate manifest and resolve engine asset paths")
    p_res.add_argument("--project", required=True, help="Project root directory")
    p_res.add_argument("--engine", required=True, help="Adapter engine identifier")
    p_res.add_argument("--base-prefix", required=True, help="Engine base destination prefix")
    p_res.add_argument("--override-key", required=True, help="Key inside engine_overrides.<engine>")
    p_res.add_argument("--legacy-key", default=None, help="Optional legacy top-level key")
    p_res.add_argument("--allowed-root", default=None, help="Allowed root prefix for containment")
    p_res.add_argument("--only", default=None, help="Optional single asset id filter")
    p_res.set_defaults(func=_cli_resolve)

    parsed = parser.parse_args(argv)
    try:
        return parsed.func(parsed)
    except Exception as exc:
        print(f"[manifest] Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
