# 01. アーキテクチャ設計 — Engine-Agnostic Game AI Pipeline

## 目的とスコープ

### 目的
`D:\workspace\ue5-ai-pipeline` をインプレースでリファクタリングし、**3Dアセット生成・塗装・リギング・キュレーションを担うエンジン非依存の Core 層** と、**UE5 / Unity 固有のプロジェクト生成・ビルド・インポート・マップ生成・テストを担う Adapter 層** を厳密に分離する。  
新しい統一 CLI (`game_pipeline.ps1`) を導入しつつ、既存プロジェクト (`ue5-onigokko`, `ue5-monster-eater`) や既存ドキュメントとの後方互換性を 100% 維持するラッパー (`ue_pipeline.ps1`) を提供する。

### スコープ内
- エンジン非依存 CLI `game_pipeline.ps1` (`-Engine auto|<engine>`) および後方互換ラッパー `ue_pipeline.ps1` の構築
- Core 層 (`core/` + 既存エンジン非依存 `scripts/`) の完全なエンジン非依存化（`UE_ROOT` やエンジン固有パス定数の完全排除）
- スコープ衝突を起こさないオブジェクトベースの統一 Adapter 契約 (`adapters/adapter_contract.ps1`) の定義
- UE5 Adapter (`adapters/ue5/`) の移行・動的バージョン検出 (`{{UE_VERSION}}`, `{{UE_INCLUDE_ORDER}}`) 対応
- Unity Adapter (`adapters/unity/`) の新規実装（URP テンプレート、Editor 不要 `import`、バッチモード `build`/`test`）
- エンジン非依存パラメータ化パス解決 (`core/manifest.py`) および標準化 `Assets/import_report.json` の出力

### スコープ外
- 3D 生成 AI モデル・アルゴリズム自体の変更（SDXL-Turbo / Hunyuan3D-2mini / Blender Auto-Rig の内部ロジック変更）
- Godot など第 3 エンジンの Adapter 実装（`adapters/*/adapter.ps1` 動的ディスカバリによる拡張性のみ担保）
- RDBMS や外部クラウドサービスへの永続化移行（ローカルファイルベースを維持）

---

## レイヤー構成と依存方向

すべての依存関係は上位層から下位層（および Adapter から Contract / Core ユーティリティ）への**単方向**とし、Core 層から Adapter 層または特定エンジン SDK・ツールチェーンへの逆依存を厳禁とする。

```mermaid
flowchart TD
    subgraph CLI["Presentation / CLI Layer"]
        UEWrapper["ue_pipeline.ps1 (後方互換ラッパー)"]
        MainCLI["game_pipeline.ps1 (エンジン非依存 CLI)"]
    end

    subgraph CORE["Core Layer (完全エンジン非依存)"]
        EnvLoader["core/env.ps1 (.env 読込)"]
        PyResolver["core/python_resolver.ps1 (汎用 Python 解決)"]
        AdapterLoader["core/adapter_loader.ps1 (動的エンジン検出・ロード)"]
        ManifestLib["core/manifest.py (汎用マニフェスト・パス解決)"]
        CoreScripts["scripts/ (refs, generate, paint, rig, candidates, adopt)"]
    end

    subgraph CONTRACT["Adapter Contract Layer"]
        Contract["adapters/adapter_contract.ps1 (PSCustomObject 契約検証)"]
    end

    subgraph ADAPTERS["Engine Adapter Layer (プラグイン可能)"]
        UE5Adapter["adapters/ue5/ (adapter.ps1, ue_import_assets.py, templates/cpp-base/)"]
        UnityAdapter["adapters/unity/ (adapter.ps1, templates/urp-base/)"]
        LegacyShim["scripts/ue_import_assets.py (非推奨・互換シム)"]
    end

    subgraph INFRA["External Tools / OS Layer"]
        VenvPy[".venv-3d / System Python"]
        Blender["Blender CLI"]
        UE5Tool["Unreal Engine (UBT / UnrealEditor-Cmd)"]
        UnityTool["Unity Editor (Batchmode)"]
        FS["Local File System (JSON / GLB / FBX)"]
    end

    UEWrapper --> MainCLI
    MainCLI --> EnvLoader
    MainCLI --> PyResolver
    MainCLI --> AdapterLoader
    MainCLI --> CoreScripts
    AdapterLoader --> Contract
    AdapterLoader -.->|"子スコープ動的ロード"| UE5Adapter
    AdapterLoader -.->|"子スコープ動的ロード"| UnityAdapter

    UE5Adapter --> Contract
    UnityAdapter --> Contract
    UE5Adapter --> ManifestLib
    UE5Adapter --> PyResolver
    UnityAdapter --> ManifestLib
    LegacyShim --> UE5Adapter

    CoreScripts --> ManifestLib
    CoreScripts --> VenvPy
    CoreScripts --> Blender
    CoreScripts --> FS
    PyResolver --> VenvPy
    UE5Adapter --> UE5Tool
    UE5Adapter --> FS
    UnityAdapter --> UnityTool
    UnityAdapter --> FS
```

---

## ディレクトリ構成

```text
D:\workspace\ue5-ai-pipeline\
├── game_pipeline.ps1                   # 新・エンジン非依存 CLI エントリポイント
├── ue_pipeline.ps1                     # 後方互換ラッパー (game_pipeline.ps1 -Engine ue5 へ委譲)
├── core/
│   ├── env.ps1                         # .env 読込ユーティリティ
│   ├── python_resolver.ps1             # エンジン非依存 Python 解決 (.venv-3d -> PATH -> -FallbackPaths)
│   ├── adapter_loader.ps1              # adapters/*/adapter.ps1 動的検出 & オブジェクト契約検証
│   └── manifest.py                     # エンジン非依存 v1/v2 マニフェスト読込・汎用パス解決
├── adapters/
│   ├── adapter_contract.ps1            # Adapter オブジェクト契約検証 (Assert-AdapterContract)
│   ├── ue5/
│   │   ├── adapter.ps1                 # UE5 Adapter (隔離 PSCustomObject 返却・動的バージョン検出)
│   │   ├── ue_import_assets.py         # UE5 Headless Python インポーター (UE定数注入)
│   │   └── templates/
│   │       └── cpp-base/               # 旧 templates/ue5-cpp-base/ ({{UE_VERSION}}, {{UE_INCLUDE_ORDER}})
│   └── unity/
│       ├── adapter.ps1                 # Unity Adapter (隔離 PSCustomObject 返却)
│       └── templates/
│           └── urp-base/               # Unity URP テンプレート (ProjectVersion, manifest.json, Bootstrap.cs)
├── scripts/                            # 既存エンジン非依存 Core スクリプト群
│   ├── generate_ref_images.py
│   ├── generate_3d.py
│   ├── paint_3d.py
│   ├── blender_autorig.py
│   ├── manage_candidates.py
│   └── ue_import_assets.py             # [非推奨] 旧パス互換シム (adapters/ue5/ue_import_assets.py へ委譲)
└── tests/
    ├── test_manifest.py                # マニフェスト後方互換・パス検証・トラバーサル拒否テスト
    └── verify_pipeline.ps1             # 静的依存チェック + E2E 機械検証スクリプト
```

---

## コンポーネント責務マトリクス

| コンポーネント | レイヤー | 単一責務 | 依存禁止対象 |
| --- | --- | --- | --- |
| `ue_pipeline.ps1` | CLI | 既存 UE5 向け引数を受理し `game_pipeline.ps1 -Engine ue5` へ全引数を委譲する | `adapters/*`, `scripts/*`, エンジン固有ツールへの直接呼出 |
| `game_pipeline.ps1` | CLI | コマンド解釈、Core コマンド実行、エンジンコマンドの Adapter 委譲、レポート検証・終了制御（`-UeRoot`/`-UnityExe` は互換エイリアスとして `$Context.Params` へ透過転送） | 特定エンジン（UE5/Unity）固有のロジック・パス定数・テンプレート知識 |
| `core/env.ps1` | Core | `.env` ファイルのパースとハッシュテーブル返却 | `adapters/*`, 外部プロセス起動 |
| `core/python_resolver.ps1` | Core | Python 実行ファイルを `.venv-3d` -> `python`/`py -3` -> 任意の `-FallbackPaths <string[]>` の順で解決する | `adapters/*`, `UE_ROOT`, `UNITY_EXE`, 特定エンジンのインストールパス |
| `core/adapter_loader.ps1` | Core | `adapters/*/adapter.ps1` の動的ディスカバリ、`-Engine auto` 時のスコープ非衝突プローブ、契約検証 | 特定エンジンのビルド・インポート内部実装・固定エンジン名リスト |
| `core/manifest.py` | Core | `assets_manifest.json` (v1/v2) の読込・検証、パラメータ化されたエンジン非依存パス解決 (`resolve_asset_path`) およびパストラバーサル拒否 | `unreal`, `UnityEngine`, エンジン名や `/Game/Generated`・`Assets/Generated` 等の固有定数 |
| `scripts/*.py` (Core 群) | Core | `refs`, `generate`, `paint`, `rig`, `candidates`, `adopt` の 3D アセット処理 | `adapters/*`, `unreal`, `UnityEngine`, `UE_ROOT`, `UNITY_EXE` |
| `adapters/adapter_contract.ps1` | Contract | Adapter が返却する `[PSCustomObject]` の必須メンバおよび `import_report.json` スキーマ契約の検証 | 具体的なエンジン実装 (`adapters/ue5`, `adapters/unity`) |
| `adapters/ue5/adapter.ps1` | Adapter | UE5 プロジェクト検出、`UE_ROOT` 解決（必要時のみ UE 同梱 Python を `-FallbackPaths` で注入）、動的バージョン抽出、`init`/`build`/`import`/`map`/`test` 実行 | `adapters/unity/*` |
| `adapters/ue5/ue_import_assets.py` | Adapter | `UnrealEditor-Cmd` 内で UE 定数 (`/Game/Generated`, `ue_path`) を `core/manifest.py` へ渡してインポートし標準 `import_report.json` を出力 | `adapters/unity/*`, Core 生成スクリプト |
| `adapters/unity/adapter.ps1` | Adapter | Unity プロジェクト検出、`UNITY_EXE` 解決、`init`、Unity 定数 (`Assets/Generated`, `asset_dir`) を用いた Editor 不要 `import`、バッチモード `build`/`test`、`map` の `NotSupported` 応答 | `adapters/ue5/*`, `UE_ROOT` |
| `scripts/ue_import_assets.py` | Adapter (非推奨シム) | 旧パス参照に対する後方互換シムとして `adapters/ue5/ue_import_assets.py` を委譲実行する（Core 層対象外・新規利用非推奨） | Core 層からの参照（Core は一切参照禁止） |

---

## Adapter Contract 仕様 (`adapters/adapter_contract.ps1`)

### スコープ衝突防止設計（隔離オブジェクト返却方式）
PowerShell で複数エンジンの `adapter.ps1` をドットソース (`.`) すると同名関数が相互上書きされ、`-Engine auto` プローブ時に衝突が発生する。これを構造的に防止するため、各 `adapters/<engine>/adapter.ps1` は **`& $adapterScriptPath`（子スコープ実行）で単一の `[PSCustomObject]` を返却する**契約とする（内部ヘルパー関数はスクリプトスコープ内に閉包する）。

`core/adapter_loader.ps1` は各 Adapter オブジェクトを受領直後に `Assert-AdapterContract -Adapter $obj` を実行し、以下の必須プロパティ・ScriptBlock を検証する。

| メンバ名 | 型 | 引数 / シグネチャ | 責務・戻り値 |
| --- | --- | --- | --- |
| `Name` | `[string]` | — | エンジン識別子（例: `"ue5"`, `"unity"`。ディレクトリ名と一致） |
| `TestProject` | `[scriptblock]` | `param([string]$ProjectDir)` | `[bool]` — 指定ディレクトリが自エンジンのプロジェクトであれば `$true` |
| `Init` | `[scriptblock]` | `param([hashtable]$Context)` | `adapters/<engine>/templates/` からプロジェクトをスキャフォールドする |
| `Build` | `[scriptblock]` | `param([hashtable]$Context)` | エンジン固有ビルドを実行する（非ゼロ終了時は例外送出） |
| `Import` | `[scriptblock]` | `param([hashtable]$Context)` | 生成・リグ済みアセットをインポートし、標準スキーマの `Assets/import_report.json` を原子的書込する |
| `Map` | `[scriptblock]` | `param([hashtable]$Context)` | ヘッドレスマップ生成を実行する。非対応エンジンは明確な `NotSupported` 例外を送出する |
| `Test` | `[scriptblock]` | `param([hashtable]$Context)` | エンジン固有の自動テストを実行する |

### 共有 `$Context` ハッシュテーブル構造
- `PipelineRoot`: リポジトリルート絶対パス
- `ProjectDir`: 対象プロジェクト絶対パス
- `DotEnv`: `.env` パース結果ハッシュテーブル
- `PythonExe`: `core/python_resolver.ps1` が解決した汎用 Python 実行パス（未解決時は `$null`。UE5 Adapter のみ必要時に自前の `UE_ROOT` 同梱 Python を `-FallbackPaths` として追加解決可能）
- `Params`: CLI パラメータ群 (`Name`, `MapName`, `Configuration`, `Filter`, `File`, `Force`, `Only`, `UeRoot`, `UnityExe`, `TimeoutSeconds`)。なお `adopt -Id <id>`（`-NoImport` 未指定時）から `Adapter.Import` を呼び出す際は、未生成の他アセットによる誤失敗を防ぐため、CLI 側で必ず `$Context.Params.Only = $Id` を設定して対象を採用アセット単体に限定する。

---

## 動的ディスカバリ・動的 UE バージョン検出・拡張性

### 1. 動的エンジンディスカバリ (`core/adapter_loader.ps1`)
- `adapters/*/adapter.ps1` を走査して利用可能エンジンを自動列挙する。
- `-Engine` パラメータは `"auto"` またはディスカバリされた任意の `<engine>` 名を受理する。新規エンジン（例: `adapters/godot/adapter.ps1`）追加時に Core 層・CLI のコード修正は一切不要である。

### 2. 動的 UE バージョン検出 (`adapters/ue5/adapter.ps1`)
- `UE_ROOT` パスから正規表現 `UE_(\d+)\.(\d+)` を抽出する。
  - 例: `C:\Program Files\Epic Games\UE_5.6` -> `{{UE_VERSION}} = "5.6"`, `{{UE_INCLUDE_ORDER}} = "Unreal5_6"`
  - 例: `D:\Epic Games\UE_5.7` -> `{{UE_VERSION}} = "5.7"`, `{{UE_INCLUDE_ORDER}} = "Unreal5_7"`
  - パターン不一致時のフォールバック: `{{UE_VERSION}} = "5.6"`, `{{UE_INCLUDE_ORDER}} = "Unreal5_6"`
- `adapters/ue5/templates/cpp-base/` 内の `__PROJECT_NAME__.uproject` (`EngineAssociation`) および `*.Target.cs` (`IncludeOrderVersion`) のハードコード `5.6` をプレースホルダへ置換する。
