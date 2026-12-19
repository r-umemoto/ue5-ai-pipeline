# 04. 数値制約・非機能要件・機械的検証計画 — Engine-Agnostic Game AI Pipeline

## 数値制約・バジェット一覧

| 項目 | 目標値 / 制約 | 根拠・適用範囲 |
| --- | --- | --- |
| CLI ディスパッチ & `-Engine auto` 検出レイテンシ | `<= 200 ms` | ファイルシステムメタデータ確認 (`Test-Path` / `Get-ChildItem`) のみで完結させ、エンジン検出のためにサブプロセスを起動しない |
| `assets_manifest.json` 読込回数 | 1 サブコマンド / 1 プロセスあたり `<= 1` 回 | アセット数 N に対する N+1 ファイル読込を禁止。`core/manifest.py` で一括パースしメモリ上で処理する（`all` 等で複数サブコマンドを連結する場合は各サブコマンドで最大 1 回） |
| `import_report.json` 書込 / 読込回数 | 事前削除 `1` 回 + 原子的書込 `1` 回 + 検証読込 `1` 回 | 実行前削除により古い成功レポートの誤読を防ぎ、`.tmp` 書込後の原子的置換で破損 JSON 残存を防ぐ |
| Core 層のエンジン依存数 | `0` 件 | `core/` 全ファイルおよび Core `scripts/` 内に `UE_ROOT`, `UNITY_EXE`, `adapters/`, `UnrealEditor`, `import unreal` への依存が 0 件であること。さらに `core/` 内には `/Game/Generated`, `Assets/Generated` 等のエンジン固有パス定数も 0 件であること |
| `ue_pipeline.ps1` 引数後方互換率 | `100%` | 既存全パラメータ (`Command`, `Project`, `Name`, `MapName`, `Filter`, `Provider`, `Configuration`, `Only`, `Id`, `Count`, `BaseSeed`, `Variant`, `File`, `Rigged`, `NoImport`, `Force`, `UeRoot`) を完全保持し `game_pipeline.ps1 -Engine ue5` へ透過委譲する |
| インポート整合性チェック | `total_count > 0 && failed_count == 0 && imported_count + failed_count == total_count` | 空マニフェスト・不一致 `-Only`・1 件以上の失敗をすべて非ゼロ終了コードで確実に検知する |
| Python 解決フォールバック段数 | Core 標準 2 段 + 任意 `-FallbackPaths` (`<= 100 ms`) | 1: `.venv-3d\Scripts\python.exe` -> 2: `python` / `py -3` (PATH) -> 3: 呼出元が任意注入する `-FallbackPaths`（UE 同梱 Python は `adapters/ue5/` 側からのみ注入） |
| UE 動的バージョン検出フォールバック | 正規表現 `UE_(\d+)\.(\d+)`、不一致時は `5.6` / `Unreal5_6` | 既存の UE 5.6 環境との互換性を維持しつつ UE 5.5 / 5.7+ へ自動追従する |
| Unity 実行ファイル解決順 | 4 段フォールバック | 1: `-UnityExe` -> 2: `$env:UNITY_EXE` -> 3: `.env` (`UNITY_EXE`) -> 4: `C:\Program Files\Unity\Hub\Editor\*\Editor\Unity.exe`（最新バージョン優先） |
| 外部プロセス終了コード & タイムアウト制御 | 全外部コマンド 100% チェック（既定タイムアウト: Core `refs`/`generate`/`paint`/`rig`/`candidates`/`adopt` `600s`、Engine `import`/`map`/`test` `600s`、Engine `build` `1800s`、`-TimeoutSeconds` で上書き可） | `$LASTEXITCODE -ne 0` またはタイムアウト超過時は子プロセスを終了し、即時例外送出・パイプライン停止 |

---

## 並行性・ロック・冪等性戦略

| 対象操作 | 並行性 / ロック方針 | 冪等性・安全性ルール |
| --- | --- | --- |
| `init` | 同一プロジェクトディレクトリへの同時実行は非推奨（単一実行前提） | 既存ファイルは `-Force` 未指定時にスキップし上書きしない。再実行しても安全 |
| `generate` / `paint` / `rig` | 対象アセット単位のファイル出力。単一プロジェクト内での直列実行を前提とする | 同一入力・シードで再実行すると既存出力を決定論的に上書き |
| UE5 `build` | UBT の `-WaitMutex` オプションを維持し、同一マシン上の並行 UBT 起動を安全に直列化 | 増分ビルドにより再実行可能 |
| Unity `build` / `test` | Unity Editor の `Temp/UnityLockfile` 排他ロックに従う。既に Editor が開いている場合は明確なエラーを出力して終了 | `-batchmode -quit` によりヘッドレスで決定論的終了 |
| Unity `import` | プロジェクト単位で直列実行。コピー前に `<dest_dir>/<id>/` とソースパスの重複・包含を検証し自己削除を防止 | `<dest_dir>/.<id>.staging.<pid>/` へ全ファイル（ソースメッシュ＋許可テクスチャ）をステージングし、コピー完了検証後に既存 `<dest_dir>/<id>/` を `<dest_dir>/.<id>.backup.<pid>/` へ退避して原子的スワップする。途中失敗時はバックアップを復元しステージングを削除するため既存アセットを破壊しない。関連テクスチャは `Assets/Rigged/<id>/` 内テクスチャ、または `Assets/Generated/` 配下のテクスチャ拡張子 (`.png`, `.jpg`, `.jpeg`, `.tga`, `.webp`) のみかつ `<id>.<ext>` / `<id>_<suffix>.<ext>`（メッシュ除外・他マニフェストアセット `id` とステム一致するファイル除外）に厳密限定する |
| `import_report.json` | 実行開始前に既存ファイルを削除（失効処理）。完了時に `.tmp` 経由で原子的置換 | 個別アセットコピー失敗 (`import_failed`) 時も例外を捕捉してレポートを必ず出力し、診断可能性を保証 |

---

## 機械的検証計画 (Phase 7 実装必須チェック)

実装完了後、以下のすべての自動検証をコマンドラインから無人で実行し、全件 PASS することを完了条件とする。

### 1. マニフェスト後方互換・パス解決・セキュリティユニットテスト (`tests/test_manifest.py`)
`python -m unittest tests/test_manifest.py` により以下を機械検証する：
- `schema_version` 省略時のデフォルト `1` 解釈、`schema_version: 1` (`ue_path`) および `schema_version: 2` (`target_path` / `engine_overrides`) のパラメータ化解決 (`resolve_asset_path`)
- UE5 パラメータ (`base_prefix="/Game/Generated"`, `override_key="ue_path"`, `legacy_key="ue_path"`, `allowed_root="/Game/"`) での優先順位: `engine_overrides.ue5.ue_path` -> `ue_path` -> `target_path` -> `category + "s"` -> `/Game/Generated`
- Unity パラメータ (`base_prefix="Assets/Generated"`, `override_key="asset_dir"`, `legacy_key=None`, `allowed_root="Assets/"`) での優先順位: `engine_overrides.unity.asset_dir` -> `target_path` -> `category + "s"` -> `Assets/Generated`
- 空の `assets: []`、重複 `id`、不正文字を含む `id`、一致 0 件の `--only` がすべて `ValueError` で拒否されること
- **負例セキュリティテスト（全パスフィールド対象）**:
  - `target_path`、`ue_path` (legacy)、`engine_overrides.ue5.ue_path`、`engine_overrides.unity.asset_dir` のそれぞれに対して、`../escape`、UNC パス (`\\server\share`, `//server/share`)、ドライブレター (`C:\evil`)、NUL/制御文字、ルート逸脱 (`/Engine/Bad`, `ProjectSettings/Bad`) がすべて `ValueError` で拒否されること

### 2. 静的アーキテクチャ・依存分離・契約チェック (`tests/verify_pipeline.ps1`)
PowerShell スクリプトによりリポジトリ全体を静的・動的検査する：
- Core 層全ファイル（`core/env.ps1`, `core/python_resolver.ps1`, `core/adapter_loader.ps1`, `core/manifest.py`, `scripts/generate_3d.py`, `scripts/generate_ref_images.py`, `scripts/paint_3d.py`, `scripts/blender_autorig.py`, `scripts/manage_candidates.py`）に `UE_ROOT`, `UNITY_EXE`, `UnrealEditor`, `import unreal` のハードコード参照が **0 件** であること。加えて `core/` 配下（`core/manifest.py`, `core/*.ps1`）には `/Game/Generated`, `Assets/Generated` のハードコード参照も **0 件** であること（`scripts/*.py` は共有ステージングディレクトリとして `Assets/Generated` を参照するため対象外とし、`core/adapter_loader.ps1` の動的探索用 `adapters` パス文字列も除外）
- `adapters/*/adapter.ps1` を子スコープで同時ロードしてもスコープ衝突せず、全 Adapter が `Assert-AdapterContract`（`Name`, `TestProject`, `Init`, `Build`, `Import`, `Map`, `Test`）に合格すること
- `adapters/ue5/templates/cpp-base/` 内の `.uproject` および `*.Target.cs` にハードコードされた `5.6` / `Unreal5_6` が残存せず、`{{UE_VERSION}}` / `{{UE_INCLUDE_ORDER}}` トークンが使用されていること

### 3. E2E 検証 1: UE5 `init` 動的バージョン検出テスト
- 一時ディレクトリに対してダミーの `-UeRoot`（例: `...\UE_5.7`）およびパターン不一致の `-UeRoot` で `game_pipeline.ps1 init -Engine ue5` を実行する
- 生成された `.uproject` の `EngineAssociation` と `*.Target.cs` の `IncludeOrderVersion` が、前者では `5.7` / `Unreal5_7`、後者ではフォールバック値 `5.6` / `Unreal5_6` に正しく展開されていることを機械検証する
- `game_pipeline.ps1 init -Project <tmp> -Engine auto` が `ValidationError`（非ゼロ終了）で拒否されることを検証する

### 4. E2E 検証 2: Unity `init` + Core `generate` + `-Engine auto` `import` (UE 未導入シミュレーション)
- 環境変数 `$env:UE_ROOT = ""` かつ UE 未導入シミュレーション状態で以下を連続実行する：
  1. `game_pipeline.ps1 init -Project <tmp_unity> -Engine unity -Name UnitySmokeTest`
  2. `game_pipeline.ps1 generate -Project <tmp_unity> -Provider procedural`
  3. `game_pipeline.ps1 import -Project <tmp_unity> -Engine auto`
- `-Engine auto` が `unity` を正しく検出し、`Assets/Generated/<target_path>/<id>/<id>.glb` が配置されていることを検証する
- `Assets/import_report.json` をパースし、`engine == "unity"`, `total_count > 0`, `failed_count == 0`, `imported_count == total_count` であることを検証する
- 負例テスト: `game_pipeline.ps1 map -Project <tmp_unity> -Engine auto` が明確な `NotSupported` エラー（非ゼロ終了）を返すこと、および `static_glb` -> `rigged_fbx` 切替再インポート時に旧 `.glb` が孤立残存しないことを検証する

### 5. E2E 検証 3: 後方互換ラッパー `ue_pipeline.ps1` 検証 (`D:\workspace\ue5-monster-eater`)
- `D:\workspace\ue5-monster-eater` に対して、既存ラッパー `ue_pipeline.ps1` が `game_pipeline.ps1 -Engine ue5` へ透過委譲し、v1 マニフェスト解決および `build`（または `-Only` 指定の解決検証）が破壊的変更ゼロで動作することを検証する（テスト完了後、一時ディレクトリはすべてクリーンアップする）
