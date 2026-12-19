# 設計レビューレポート — エンジン非依存ゲームAIパイプライン（`engine-agnostic-pipeline`）

- **ステータス:** `APPROVED`（人間承認済み）
- **対象ディレクトリ:** `D:\workspace\ue5-ai-pipeline\docs\design\engine-agnostic-pipeline\`
- **レビューラウンド数:** 3回（上限3回）
- **Mermaid構文チェック:** `MERMAID_VALIDATION_PASSED`（4/4ファイル合格）

## 最終レビュアー判定（ラウンド3）

| レビュアー | ラウンド1 | ラウンド2 | ラウンド3（最終） | Critical指摘 | Minorメモ |
| :--- | :--- | :--- | :--- | :---: | :---: |
| `reviewer-architect` | `FAIL`（3件） | **`PASS`** | **`PASS`** | 0 | 2 |
| `reviewer-dba` | `FAIL`（1件） | **`PASS`** | **`PASS`** | 0 | 3 |
| `reviewer-state` | `FAIL`（4件） | `FAIL`（4件） | **`PASS`** | 0 | 2 |

## レビューで検出・修正済みの Critical 指摘（計12件）

### ラウンド1（8件）
1. **`ARCH-1`（Coreからのエンジン固有パス排除）:** `core/manifest.py` からUE5/Unity固有関数を排除し、汎用パラメータ化API `resolve_asset_path(asset, engine, base_prefix, override_key, legacy_key=None, allowed_root=None)` に統一。
2. **`ARCH-2`（Core Python解決のUE5非依存化）:** `core/python_resolver.ps1` から `UE_ROOT` 依存を完全削除し、汎用 `-FallbackPaths <string[]>` 注入方式へ変更。
3. **`ARCH-3`（PowerShellアダプターのスコープ衝突防止）:** ドットソースではなく子スコープ実行（`&`）で隔離された `[PSCustomObject]`（`Name` + 6 ScriptBlock）を返却する契約に変更し、`-Engine auto` 検出時の関数名上書きを解消。
4. **`DBA-1`（パストラバーサル＆ルート封じ込め）:** `engine_overrides.*` とレガシー `ue_path` を含む全パスに対し、`..`・ドライブレター・UNCパス（`\\`/`//`）・制御文字を拒否し、ルート封じ込め（Unity: `<project>/Assets/`、UE5: `/Game/`）を強制。
5. **`STATE-1`（`adopt -NoImport` 遷移整合）:** `adopt` を Core 先行実行とし、`-NoImport` 未指定時のみ `EngineResolution -> Adapter.Import` へ進むよう状態図とシーケンスを統一。
6. **`STATE-2`（`-Engine auto` 時のロードエラー遷移）:** `AutoDetectEngine --> AdapterLoadError` 遷移を追加。
7. **`STATE-3`（Unityインポートの部分失敗・孤立ファイル・自己削除対策）:** 個別 `try/catch` による `import_failed` 記録＋原子的レポート書込、ソース/宛先重複拒否、テクスチャコピー範囲限定を追加。
8. **`STATE-4`（空マニフェスト／不一致 `-Only` の0件通過防止）:** 空 `assets[]` と `-Only` 不一致を `ValidationError` で即失敗させ、`ReportCheck` に `total_count > 0` を必須化。

### ラウンド2（4件）
9. **`STATE-1`（Unityインポートのステージング＆ロールバック）:** 事前削除を廃止し、`<dest_dir>/.<id>.staging.<pid>/` へ全コピー検証後に既存ディレクトリを `.<id>.backup.<pid>/` へ退避してスワップ、失敗時は自動ロールバックする方式へ変更。
10. **`STATE-2`（テクスチャグロブの前方一致衝突防止）:** `Assets/Generated/` からの関連コピーをテクスチャ拡張子（`.png/.jpg/.jpeg/.tga/.webp`）のみに限定し、`<id>.<ext>` / `<id>_<suffix>.<ext>` かつ他アセットIDとステム衝突しないファイルのみ対象化。
11. **`STATE-3`（`adopt` 後の単体インポート限定）:** `adopt -Id <id>`（`-NoImport` 未指定時）から `Adapter.Import` を呼ぶ際に `$Context.Params.Only = $Id` を必ず設定。
12. **`STATE-4`（Unity `map` 非対応仕様の統一）:** `-File` の有無にかかわらず Unity `map` は無条件で `NotSupportedError` となるよう全4ドキュメントで統一。

## Phase 7 実装時の申し送り事項（Minorメモ）

- **契約ファイル配置の整合（`ARCH-1`）:** `adapters/adapter_contract.ps1` は `verify_pipeline.ps1` の静的ルールで例外許可するか `core/adapter_contract.ps1` に配置し、`game_pipeline.ps1` のレポート検証と整合させること。
- **将来の拡張性（`ARCH-2`）:** 互換エイリアス（`-UeRoot`, `-UnityExe`）に加え、汎用 `-EngineExe`（または `-AdapterParams`）を併設しておくと Godot 等追加時に CLI 変更が不要になる。
- **スキーマ厳格化＆性能（`DBA-1`, `DBA-2`, `DBA-3`）:** `schema_version` は整数 `1` または `2` 以外を拒否、`sanitize_relative` で先頭 `/` や空白のみを拒否、`missing_file` 時の `source`/`source_kind` は `null`、Unityインポート前に `Assets/Generated/` のファイル一覧を1回だけキャッシュ、`ReportCheck` に `results.Count == total_count` を含めること。
- **初回インポート＆タイムアウト診断（`STATE-1`, `STATE-2`）:** Unityインポートの `.backup.<pid>/` 退避は `<dest_dir>/<id>/` が既存の場合のみ実行（初回はスキップ）し、過去の残骸 `.staging.*`/`.backup.*` があれば安全に掃除すること。
