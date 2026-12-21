# アーキテクチャ設計書

本ドキュメントでは、`ue5-ai-pipeline`（`game_pipeline.ps1`）が「ゲーム内容およびゲームエンジンに依存しない汎用パイプライン」として成立している設計上のポイントとデータフローを解説します。

---

## 1. 設計方針：エンジン非依存 Core ＋ アダプター契約の 4 層構造

```mermaid
flowchart TD
    L1["Layer 1: ID契約層<br/>Assets/assets_manifest.json (v1/v2 互換)"]
    L2["Layer 2: エンジン非依存 Core & 3D生成層<br/>core/* (env / python_resolver / process_runner / adapter_loader / manifest.py)<br/>scripts/* (refs / generate / paint / rig / candidates / adopt)"]
    L3["Layer 3: プラグイン式エンジンアダプター層<br/>adapters/ue5/adapter.ps1 (UE 5.x 動的検出・UBT・Interchange・MCP)<br/>adapters/unity/adapter.ps1 (URP雛形・エディタ不要ステージング・batchmode)"]
    L4["Layer 4: エージェント連携層<br/>plugin.json / agents/* / skills/* (オンデマンド起動・常駐ルールなし)"]

    L1 --> L2
    L2 --> L3
    L4 -. "オンデマンド参照" .-> L1
    L4 -. "CLI実行 (game_pipeline.ps1)" .-> L2
    L4 -. "ビルド/検証/MCP" .-> L3
```

### Layer 1: ID 契約（Single Source of Truth）
- ゲームプロジェクト側のコード（UE5 C++ / Unity C#）やレベルは、アセットが「白箱か・ローカル AI 生成か・Blender で手直しした外部モデルか」を一切意識しません。
- すべての参照は **`assets_manifest.json`（v2 スキーマ・v1 後方互換）の `id`（例：`char_oni`）** を起点とし、各エンジンアダプターの出力規約（UE5: `/Game/Generated/<Category>/<id>/...`、Unity: `Assets/Generated/<Category>/<id>/...`）で一意に解決されます。
- これにより、モデル差し替えのための手書き対応表やゲーム側コードの書き換えが不要になります。

### Layer 2: エンジン非依存 Core & プラガブル 3D 生成・テクスチャ合成・自動リギング
- **`core/` 隔離ルール**：`core/env.ps1`, `core/python_resolver.ps1`, `core/process_runner.ps1`, `core/adapter_loader.ps1`, `core/manifest.py` は 100% エンジン非依存に保たれ、`tests/verify_pipeline.ps1` で `UE_ROOT` / `UNITY_EXE` / `UnrealEditor` / `import unreal` の参照ゼロを機械検証しています。
- **`core/process_runner.ps1`（DRY 共通実行基盤）**：タイムアウト制御・プロセスツリー終了（`taskkill /T /F`）・終了コード検証を共通化し、`game_pipeline.ps1` および各エンジンアダプターから共有します。
- **`procedural` プロバイダ**：Python 標準ライブラリのみでバイナリ glTF 2.0（`.glb`）を生成。外部ライブラリ不要でミリ秒単位の白箱出力が可能。
- **`local_http` プロバイダ**：`Assets/References/<id>.png` を Base64 送信し、ローカル CUDA サーバー（`Hunyuan3D-2mini`）から `.glb` を取得。
- **`trimesh` 自動正規化パイプライン**：
  1. 連結成分分解（`split`）により最大メッシュ本体以外（浮遊ゴミ／フローター）を自動除去
  2. `target_height_cm`（メートル換算）へ厳密スケーリング
  3. X/Z 中央・Y 最小（足元）を原点 `(0, 0, 0)` に平行移動し、ゲームエンジンへ無補正で接地
- **`paint_3d.py`（2K PBR テクスチャ合成）**：`Hunyuan3D-2 Paint`（`enable_model_cpu_offload()` で 16GB VRAM 収容）により4万ポリゴン最適化＋UV展開＋フルカラーテクスチャを焼き付け。
- **`blender_autorig.py`（Headless 自動リギング＆アニメーション）**：Blender 5.x を `--background` 起動し、メッシュ断面計測から17ボーン人型リグを構築（`ARMATURE_AUTO` → `ARMATURE_ENVELOPE` フォールバック）＋`Idle`/`Run` をベイク。エンジン非依存の標準 `.glb`（GLB ヘッダー検証付き）と `.fbx`（PNG テクスチャ付き）を同時出力。

### Layer 3: プラグイン式エンジンアダプター（`adapters/<engine>/adapter.ps1`）
- **UE5 アダプター（`adapters/ue5/`）**：
  - `Epic Games\UE_*` をメジャー・マイナーバージョン降順で動的探索し、`adapters/ue5/templates/cpp-base/` から `{{UE_VERSION}}` / `{{UE_INCLUDE_ORDER}}` を自動展開してプロジェクトを雛形生成。
  - `UnrealEditor-Cmd.exe -run=pythonscript -NullRHI` により GUI を開かずに `.glb` / `.fbx` を一括 `.uasset` 化（リグ済み優先取り込み、`M_<id>` PBR マテリアル自動生成、Nanite 無効化、`CTF_USE_COMPLEX_AS_SIMPLE` 自動設定）。
  - `ue5_mcp_server.py` により起動中の Unreal Editor へ Python Remote Execution で接続し、ビューポート撮影・PIE制御・レベル要約を MCP ツールとして提供（引数は `json.dumps` で安全にエスケープ）。
- **Unity アダプター（`adapters/unity/`）**：
  - `adapters/unity/templates/urp-base/` から URP プロジェクトを雛形生成。
  - Unity エディタ未起動・未インストール環境でも安全にステージング→原子的スワップで `Assets/Generated/<Category>/<id>/` へインポートし、共通の `Assets/import_report.json` を出力。
  - `Unity Hub\Editor` からの動的降順探索による `build` / `test` 実行に対応。

### Layer 4: 環境非依存＆オンデマンド AI エージェント連携
- ローカル絶対パスをリポジトリに持たず、`scripts/register_agy_skill.ps1` が実行環境に合わせて `~/.gemini/config/plugins.json` 登録と `mcp_config.json` の動的生成を行います（`mcp_config.json` は `.gitignore` 対象、`mcp_config.example.json` を雛形として同梱）。
- PyTorch 等の大容量ランタイム・モデルキャッシュは `.venv-3d/`・`.tools/`・`.cache/` に隔離し、すべて `.gitignore` 対象とすることで GitHub リポジトリを軽量に保ちます。

---

## 2. Human-in-the-Loop 選定＆外部モデル差し替えフロー

AI の自動生成スピードと、人間によるアートディレクション（目視選定・終盤のブラッシュアップ）を両立するシーケンスです。

```mermaid
sequenceDiagram
    actor Human as 開発者 / デザイナー
    participant CLI as game_pipeline.ps1
    participant AI as Local AI (SDXL / Hunyuan3D)
    participant Adapter as Engine Adapter (UE5 / Unity)

    Note over Human,Adapter: パターンA: パイプライン内で複数候補から選定
    Human->>CLI: candidates -Id char_oni -Count 3 -Provider local_http
    CLI->>AI: シード違いで3案の .glb を生成＋正規化
    AI-->>CLI: seed_1000.glb / seed_1001.glb / seed_1002.glb
    CLI-->>Human: Assets/Candidates/char_oni/preview.html を出力
    Human->>Human: ブラウザで360度回転比較して採用案を決定
    Human->>CLI: adopt -Engine auto -Id char_oni -Variant seed_1001
    CLI->>Adapter: 正規化＆自動インポート＋adopted_assets.json記録
    Adapter-->>Human: ゲーム内キャラがコード変更ゼロで差し替わり

    Note over Human,Adapter: パターンB: 外部ツール(Blender等)の静的モデル / リグ済みモデルへ差し替え
    Human->>CLI: adopt -Engine auto -Id char_oni -File "<path>.glb" (または .fbx -Rigged)
    CLI->>Adapter: 静的は正規化・リグ済みはボーン/アニメ無傷のまま Assets/Rigged/ へ配置＆自動インポート
    Adapter-->>Human: 本番モデルへ無痛差し替え完了
```

---

## 3. 設計上の意思決定（ADR / トレードオフの整理）

| 論点 | 避けたアンチパターン | 採用した設計と判断理由 |
| :--- | :--- | :--- |
| **マルチエンジン拡張性** | UE5 固有パスやコマンドを Core スクリプトへ直書きする | エンジン非依存 `core/` と `adapters/adapter_contract.ps1` に分離し、`-Engine auto` でプロジェクト種別を自動判定。旧 `ue_pipeline.ps1` は薄い互換ラッパーとして維持 |
| **3D モデルの選定と外部差し替え** | モデル生成を完全別リポジトリ化し、人間が手書きドキュメントで「キャラ⇔モデル」を管理する | `assets_manifest.json` の ID を唯一の契約とし、序盤は `candidates`→`preview.html`→`adopt -Variant` で高速選定、終盤は `adopt -File` で外部 `.glb`/`.fbx` へ無痛差し替えできる二段構えを採用 |
| **リポジトリ構成と環境依存** | ローカル絶対パス（`mcp_config.json` やローカルゲームディレクトリ）を Git 管理下に残す | `UE_*` / Unity Hub の動的探索、`register_agy_skill.ps1` による `mcp_config.json` 動的生成、リポジトリ同梱フィクスチャ（`tests/fixtures/`）＋ GitHub Actions CI により、どの環境でも `git clone` だけで再現・検証可能 |
| **AI エージェント連携のスコープ** | 常駐ルール（`AGENTS.md`）としてグローバル登録し、すべてのチャットでゲーム開発ルールを読み込む | リポジトリ同梱のオンデマンドプラグイン（`plugin.json`＋`plugins.json` 参照登録）とし、普段の他業務チャットを汚さず、ゲーム開発時のみ専門サブエージェントを起動する構成を採用 |
| **VRAM 16GB 環境での推論安定性** | Text-to-Image と Image-to-3D を同一プロセスで常駐させて OOM を起こす | `refs`（SDXL-Turbo）と `start_3d_server.ps1`（Hunyuan3D-2mini）をプロセス分離し、フェーズごとに GPU メモリを完全解放する運用を採用 |

---

## 4. リポジトリ構成

```text
ue5-ai-pipeline/
├── LICENSE                           # MIT License
├── .github/workflows/ci.yml          # GitHub Actions (windows-latest) 自動検証CI
├── plugin.json                       # Antigravity オンデマンドプラグイン定義（常駐ルールなし）
├── game_pipeline.ps1                 # エンジン非依存 統一CLIエントリポイント
├── ue_pipeline.ps1                   # UE5 後方互換ラッパー (-Engine ue5)
├── mcp_config.example.json           # MCP設定テンプレート（実体 mcp_config.json は自動生成・Git管理外）
├── .env.example                      # UE_ROOT / UNITY_EXE / LOCAL_3D_AI_URL 設定見本
├── core/                             # 100% エンジン非依存 Core 層
│   ├── env.ps1                       # .env ローダー
│   ├── python_resolver.ps1           # Python 実行環境解決
│   ├── process_runner.ps1            # 共通タイムアウト付き外部プロセス実行ヘルパー
│   ├── adapter_loader.ps1            # エンジンアダプター自動検出・契約検証
│   └── manifest.py                   # assets_manifest.json (v1/v2) 解決モジュール
├── adapters/                         # プラグイン式エンジンアダプター層
│   ├── adapter_contract.ps1          # アダプター契約検証・import_report.json 検証
│   ├── ue5/                          # UE 5.x アダプター・テンプレート・インポータ・MCPサーバー
│   └── unity/                        # Unity アダプター・URP テンプレート
├── agents/                           # 責務分離された専門サブエージェント群
│   ├── ue-gameplay-engineer.md       # UE5 C++・AI・HUD・レベル・ビルド専任
│   └── ue-asset-artist.md            # エンジン非依存 3Dアセット・目視検品・リグ・採用専任
├── skills/                           # 役割別のオンデマンド手順書
│   ├── ue5-game-pipeline/SKILL.md    # 統括コーディネータ用（UE5 / Unity）
│   ├── ue5-cpp-gameplay/SKILL.md     # UE5 C++実装・ビルド標準知識
│   └── ue5-3d-asset-art/SKILL.md     # エンジン非依存 3D生成・テクスチャ・リグ・VRAM管理
├── scripts/                          # Core 3D生成・セットアップ・登録スクリプト
│   ├── generate_ref_images.py        # ローカル無料 Text-to-Image (SDXL-Turbo)
│   ├── generate_3d.py                # 3D生成CLI (procedural / local_http + trimesh正規化)
│   ├── paint_3d.py                   # 2K PBRテクスチャ合成 (Hunyuan3D-2 Paint, CPUオフロード)
│   ├── blender_autorig.py            # Headless Blender 自動リギング＆Idle/Runベイク (.glb + .fbx)
│   ├── manage_candidates.py          # 複数候補生成・360度プレビューHTML・採用台帳
│   ├── setup_hunyuan3d.ps1           # 独立仮想環境＆PyTorch CUDA＆Hunyuan3D-2構築
│   ├── setup_texgen.ps1              # テクスチャ合成用 CUDA 12.4 隔離ビルド環境構築
│   ├── start_3d_server.ps1           # ローカル 3D API サーバー起動
│   └── register_agy_skill.ps1        # Antigravity plugins.json 登録＆mcp_config.json 自動生成
├── tests/                            # UE5/Unity 未インストール環境で完走する機械検証スイート
│   ├── verify_pipeline.ps1           # 統合検証（unittest・静的隔離チェック・UE5/Unity E2E）
│   ├── test_manifest.py              # manifest v1/v2 単体テスト
│   ├── test_ue5_mcp_server.py        # MCP エスケープ安全性・動的UE探索 単体テスト
│   └── fixtures/ue5-v1-sample/       # 公開テスト用 v1 マニフェストフィクスチャ
└── docs/
    ├── architecture.md               # 本ドキュメント
    ├── usage.md                      # 導入・運用ガイド
    └── design/                       # design-driven-dev 設計書群
```
