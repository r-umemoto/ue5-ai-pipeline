"""Unit tests for core/manifest.py (v1/v2 compatibility, path resolution, security)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.manifest import (  # noqa: E402
    filter_assets,
    load_manifest,
    resolve_asset_path,
    sanitize_relative,
)

UE5_KW = dict(
    engine="ue5",
    base_prefix="/Game/Generated",
    override_key="ue_path",
    legacy_key="ue_path",
    allowed_root="/Game/",
)
UNITY_KW = dict(
    engine="unity",
    base_prefix="Assets/Generated",
    override_key="asset_dir",
    legacy_key=None,
    allowed_root="Assets/",
)


class TestManifestLoading(unittest.TestCase):
    def _write_manifest(self, tmpdir: str, data: object) -> Path:
        p = Path(tmpdir) / "assets_manifest.json"
        p.write_text(json.dumps(data), encoding="utf-8")
        return p

    def test_schema_version_default_and_valid(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p_omitted = self._write_manifest(td, {"assets": [{"id": "char_a"}]})
            m = load_manifest(p_omitted)
            self.assertEqual(m["schema_version"], 1)

            p_v1 = self._write_manifest(td, {"schema_version": 1, "assets": [{"id": "char_a"}]})
            self.assertEqual(load_manifest(p_v1)["schema_version"], 1)

            p_v2 = self._write_manifest(td, {"schema_version": 2, "assets": [{"id": "char_a"}]})
            self.assertEqual(load_manifest(p_v2)["schema_version"], 2)

    def test_invalid_schema_version_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            for bad_ver in (0, 3, -1, "1", "2", True, False, None, 1.5):
                p = self._write_manifest(td, {"schema_version": bad_ver, "assets": [{"id": "char_a"}]})
                with self.assertRaises(ValueError, msg=f"Should reject schema_version={bad_ver!r}"):
                    load_manifest(p)

    def test_empty_assets_and_duplicate_or_bad_ids_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p_empty = self._write_manifest(td, {"schema_version": 2, "assets": []})
            with self.assertRaises(ValueError):
                load_manifest(p_empty)

            p_dup = self._write_manifest(td, {"assets": [{"id": "a"}, {"id": "a"}]})
            with self.assertRaises(ValueError):
                load_manifest(p_dup)

            for bad_id in ("", "../evil", "bad id", "a/b", "CON", "nul"):
                p_bad = self._write_manifest(td, {"assets": [{"id": bad_id}]})
                with self.assertRaises(ValueError, msg=f"Should reject id={bad_id!r}"):
                    load_manifest(p_bad)

    def test_filter_assets_only_mismatch_rejected(self) -> None:
        assets = [{"id": "char_player"}, {"id": "prop_box"}]
        self.assertEqual(len(filter_assets(assets, "char_player")), 1)
        self.assertEqual(len(filter_assets(assets, None)), 2)
        with self.assertRaises(ValueError):
            filter_assets(assets, "nonexistent_id")


class TestPathResolutionPriority(unittest.TestCase):
    def test_ue5_priority_chain(self) -> None:
        # 1. engine_overrides.ue5.ue_path wins over everything
        a1 = {
            "id": "char_p",
            "category": "Character",
            "target_path": "Heroes",
            "ue_path": "/Game/Generated/Legacy",
            "engine_overrides": {"ue5": {"ue_path": "/Game/Generated/CustomUE"}},
        }
        self.assertEqual(resolve_asset_path(a1, **UE5_KW), "/Game/Generated/CustomUE")

        # 2. legacy ue_path wins over target_path & category
        a2 = {
            "id": "char_p",
            "category": "Character",
            "target_path": "Heroes",
            "ue_path": "/Game/Generated/Legacy",
        }
        self.assertEqual(resolve_asset_path(a2, **UE5_KW), "/Game/Generated/Legacy")

        # 3. target_path wins over category
        a3 = {"id": "char_p", "category": "Character", "target_path": "Heroes/Main"}
        self.assertEqual(resolve_asset_path(a3, **UE5_KW), "/Game/Generated/Heroes/Main")

        # 4. category + 's'
        a4 = {"id": "char_p", "category": "Character"}
        self.assertEqual(resolve_asset_path(a4, **UE5_KW), "/Game/Generated/Characters")

        # 5. fallback base_prefix
        a5 = {"id": "char_p"}
        self.assertEqual(resolve_asset_path(a5, **UE5_KW), "/Game/Generated")

    def test_unity_priority_chain(self) -> None:
        # 1. engine_overrides.unity.asset_dir
        a1 = {
            "id": "char_p",
            "category": "Character",
            "target_path": "Heroes",
            "ue_path": "/Game/Generated/IgnoredForUnity",
            "engine_overrides": {"unity": {"asset_dir": "Assets/Art/Characters"}},
        }
        self.assertEqual(resolve_asset_path(a1, **UNITY_KW), "Assets/Art/Characters")

        # 2. target_path (ignores legacy ue_path since legacy_key=None)
        a2 = {
            "id": "char_p",
            "category": "Character",
            "target_path": "Heroes",
            "ue_path": "/Game/Generated/IgnoredForUnity",
        }
        self.assertEqual(resolve_asset_path(a2, **UNITY_KW), "Assets/Generated/Heroes")

        # 3. category + 's'
        a3 = {"id": "prop_x", "category": "Prop"}
        self.assertEqual(resolve_asset_path(a3, **UNITY_KW), "Assets/Generated/Props")

        # 4. fallback base_prefix
        a4 = {"id": "prop_x"}
        self.assertEqual(resolve_asset_path(a4, **UNITY_KW), "Assets/Generated")


class TestPathSecurity(unittest.TestCase):
    BAD_PATHS = [
        "../escape",
        "Characters/../../escape",
        "./dot",
        "\\\\server\\share\\evil",
        "//server/share/evil",
        "C:\\Windows\\System32",
        "D:/evil",
        "Assets/Generated/foo:bar",
        "Characters\x00evil",
        "Characters\x07bell",
        "   ",
        " Characters",
        "Characters ",
        "CON",
        "Characters/NUL",
        "Props/COM1.txt",
        "Props/LPT9",
        "Characters//DoubleSlash",
    ]

    def test_sanitize_relative_rejects_leading_slash_and_whitespace(self) -> None:
        for bad in ("/Characters", "\\Characters", "", "   ", " A", "A "):
            with self.assertRaises(ValueError, msg=f"sanitize_relative should reject {bad!r}"):
                sanitize_relative(bad)

    def test_target_path_rejects_all_bad_paths(self) -> None:
        for bad in self.BAD_PATHS + ["/Absolute"]:
            asset = {"id": "char_p", "target_path": bad}
            with self.assertRaises(ValueError, msg=f"target_path should reject {bad!r}"):
                resolve_asset_path(asset, **UNITY_KW)
            with self.assertRaises(ValueError, msg=f"target_path should reject {bad!r}"):
                resolve_asset_path(asset, **UE5_KW)

    def test_ue5_override_and_legacy_reject_bad_paths_and_root_escape(self) -> None:
        for bad in self.BAD_PATHS + ["/Engine/Bad", "Game/NoLeadingSlash", "/Temp/Out"]:
            a_legacy = {"id": "char_p", "ue_path": bad}
            with self.assertRaises(ValueError, msg=f"ue_path should reject {bad!r}"):
                resolve_asset_path(a_legacy, **UE5_KW)

            a_override = {"id": "char_p", "engine_overrides": {"ue5": {"ue_path": bad}}}
            with self.assertRaises(ValueError, msg=f"ue5 override should reject {bad!r}"):
                resolve_asset_path(a_override, **UE5_KW)

    def test_unity_override_rejects_bad_paths_and_root_escape(self) -> None:
        for bad in self.BAD_PATHS + ["ProjectSettings/Bad", "/Assets/LeadingSlash", "AssetsEvil/Foo"]:
            a_override = {"id": "char_p", "engine_overrides": {"unity": {"asset_dir": bad}}}
            with self.assertRaises(ValueError, msg=f"unity override should reject {bad!r}"):
                resolve_asset_path(a_override, **UNITY_KW)


class TestManifestCLI(unittest.TestCase):
    def test_cli_resolve_success_and_only_mismatch_failure(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            assets_dir = Path(td) / "Assets"
            assets_dir.mkdir(parents=True)
            manifest = {
                "schema_version": 2,
                "game": "CLITest",
                "assets": [
                    {"id": "char_hero", "category": "Character", "target_path": "Characters"},
                    {"id": "prop_crate", "category": "Prop", "target_path": "Props"},
                ],
            }
            (assets_dir / "assets_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

            cmd = [
                sys.executable,
                str(REPO_ROOT / "core" / "manifest.py"),
                "resolve",
                "--project",
                td,
                "--engine",
                "unity",
                "--base-prefix",
                "Assets/Generated",
                "--override-key",
                "asset_dir",
                "--allowed-root",
                "Assets/",
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            out = json.loads(proc.stdout)
            self.assertEqual(out["schema_version"], 2)
            self.assertEqual(out["all_ids"], ["char_hero", "prop_crate"])
            self.assertEqual(out["targets"][0]["dest_path"], "Assets/Generated/Characters")

            proc_bad = subprocess.run(cmd + ["--only", "missing_id"], capture_output=True, text=True)
            self.assertNotEqual(proc_bad.returncode, 0)


if __name__ == "__main__":
    unittest.main()
