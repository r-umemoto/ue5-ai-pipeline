# UE5 AI Game Pipeline (`ue5-ai-pipeline`)

**Unreal Engine 5.6+ 向け・ゲーム非依存の AI 駆動ゲーム開発＆無料ローカル 3D アセット自動生成パイプライン**

仕様とアセット定義（`assets_manifest.json`）から、**白箱プロトタイプ生成 → C++ 自動ビルド検証 → ローカル GPU による無料 3D モデル生成 → 2K PBR テクスチャ合成 → Headless Blender 自動リギング＆アニメーションベイク → 360度比較プレビュー＆人間選定 → UE 5.6 ヘッドレス自動インポート** までを一気通貫で自動化する汎用ツールキットです。

---

## 解決する課題（ビジネス・開発価値）

| 従来のゲーム開発におけるボトルネック | 本パイプラインによる解決 |
| :--- | :--- |
| 3D アセット待ちでゲームプレイ検証が止まる | **Phase A（白箱即生成）** で正確なサイズ・原点・色分けの `.glb` を数秒で投入し、ロジック検証を先行 |
| 3D 生成 AI のクラウド API 課金・回数制限 | ローカル GPU（`SDXL-Turbo` + `Hunyuan3D-2mini`）により **完全無料・無制限** で生成 |
| AI 生成モデルのスケール崩れ・原点ズレ・浮遊ゴミ | `trimesh` で **浮遊メッシュ自動除去・目標高さ(cm)正規化・足元中央ピボット化** を自動適用 |
| 手作業での UE インポートやパス管理の属人化 | **ID 契約（`assets_manifest.json`）＋ UE 5.6 ヘッドレス Python** によりコード変更ゼロで差し替え |
| 「AI 任せ」ではアート品質の納得感が出ない | **複数シード生成 → ブラウザ 360度比較プレビュー → 1コマンド採用（`adopt`）** で人間の目視選定を統合 |

---

## 全体アーキテクチャ

```mermaid
flowchart LR
    Manifest["assets_manifest.json<br/>(ゲーム側ID契約)"] --> CLI["ue_pipeline.ps1<br/>(汎用CLI)"]

    subgraph Gen["3Dアセット生成（プロバイダ切替）"]
        CLI -- "Phase A: 白箱" --> Proc["Procedural .glb<br/>(標準ライブラリのみ・即生成)"]
        CLI -- "Phase B: 参照画像" --> T2I["SDXL-Turbo<br/>(ローカル無料・単体フィギュア補正)"]
        T2I --> I23D["Hunyuan3D-2mini<br/>(ローカルCUDA API・無料)"]
        CLI -- "外部モデル" --> Ext["Blender / 外部 .glb・.fbx"]
    end

    Proc --> Norm["trimesh 自動正規化<br/>(浮遊ゴミ除去 / 高さcm / 足元原点)"]
    I23D --> Norm
    Norm --> Paint["Hunyuan3D-2 Paint<br/>(2K PBRテクスチャ合成)"]
    Paint --> Rig["Headless Blender<br/>(17ボーン自動リグ & Idle/Runベイク)"]
    Ext -- "静的 .glb" --> Norm
    Ext -- "リグ済み .fbx/.glb<br/>(adopt -Rigged)" --> Curate

    Rig --> Curate{"人間による選定 / 差し替え<br/>(candidates / preview.html / adopt)"}
    Curate --> UEImp["UE 5.6 ヘッドレス Python<br/>(SkeletalMesh / AnimSequence / PBR自動インポート)"]
    CLI -- "C++ 検証" --> UBT["UnrealBuildTool<br/>(C++ ビルド検証)"]

    UEImp --> Game["UE 5.6 ゲームプロジェクト<br/>(/Game/Generated/...)"]
    UBT --> Game
```

---

## 主な機能

- **ゲーム非依存＆パス非依存設計**：`UE_ROOT` 自動検出と `-Project` 引数により、どの UE5 プロジェクトからも共通利用可能
- **2段階アセット生成（`procedural` / `local_http`）**：白箱で高速にゲームループを固め、C++ コードを1行も変えずに本番 3D モデルへ差し替え
- **完全無料ローカル AI スタック**：`stabilityai/sdxl-turbo`（参照画像）＋ `tencent/Hunyuan3D-2mini`（3D化）＋ `Hunyuan3D-2 Paint`（2K PBRテクスチャ合成）を独立仮想環境 `.venv-3d` に隔離
- **100% CLI ヘッドレス自動リギング＆アニメーション（`rig`）**：Blender `--background` で17ボーン人型リグと `Idle`/`Run` を自動ベイクし、汎用 `.glb` と UE 5.6 用 `.fbx` を同時出力（UE5 側で `SkeletalMesh`・`AnimSequence`・専用 PBR マテリアルを自動設定）
- **品質ガードレール**：キャラシート化防止プロンプト補正 ＋ `trimesh` 最大連結成分抽出による浮遊ゴミ（フローター）自動除去
- **Human-in-the-Loop 選定（`candidates` / `adopt`）**：複数候補をブラウザで 360度比較できるスタンドアロン HTML（`<model-viewer>`）を自動出力し、採用履歴を `adopted_assets.json` に記録
- **ハイブリッド外部差し替え（静的 `.glb` / リグ済み `.fbx`・`.glb`）**：終盤に Blender 等でブラッシュアップしたモデルやプロ制作のリグ済みアセットを `adopt -File <path> [-Rigged]` でボーン・アニメ無傷のまま即座に差し替え可能
- **Antigravity マルチエージェントプラグイン同梱（常駐ルールなし）**：`ue-gameplay-engineer`（C++・HUD・ビルド）と `ue-asset-artist`（参照画像目視検品・3D生成・360度プレビュー）の2専門サブエージェント＋3スキルを同梱し、ゲーム開発時のみオンデマンド起動

---

## 設計上の意思決定（Design Decisions）

本プロジェクトは「AI にコードを書かせる」だけでなく、**実運用で破綻しやすいポイントを事前に防ぐ設計判断**を重視して構築しています（詳細は [docs/architecture.md](./docs/architecture.md)）。

1. **ID 契約による「パイプライン内選定」と「外部モデル納品」の両立**
   - 3D 生成を完全に別ツール化すると「どのキャラにどのモデルを割り当てるか」の手書き対応表が発生して破綻します。逆に全自動一発生成では品質の納得感が出ません。
   - `assets_manifest.json` の ID を唯一の契約とし、`adopt -Variant`（パイプライン内の目視選定）と `adopt -File`（外部 Blender 等の完成モデル差し替え）を同一フローで統合しました。
2. **汎用パイプラインとゲーム本体の完全分離（2リポジトリ＆パス非依存）**
   - ビルド生成物や約 20GB の AI モデルキャッシュをゲーム側リポジトリから隔離し、`UE_ROOT` 自動検出＋`-Project` 引数により任意の環境・任意のゲームへそのまま横展開可能にしています。
3. **コンテキスト分離＆無汚染のオンデマンド・マルチエージェント設計**
   - 常駐ルール（`AGENTS.md`）を置かないオンデマンドプラグインとして本体リポジトリに同居させ、通常業務チャットへの影響をゼロに保ちつつ、UE5 開発時のみ役割別の専門サブエージェントを並列・分離起動します。
4. **実機検証の失敗をパイプライン側へ還元（再発防止）**
   - 実機テストで発見した「キャラ参照画像の設定画化による3Dゴミ混入」「UE 5.6 の動的 AIController 未付与・SM6/ライティング警告」等を、個別ゲームの応急処置で終わらせず、プロンプト自動補正・`trimesh` 浮遊ゴミ自動除去・スキル知識として汎用パイプライン側へ還元しました。

---

## マルチエージェント分業構成（Antigravity プラグイン）

`.\scripts\register_agy_skill.ps1` を実行すると、`~/.gemini/config/plugins.json` へコピー不要で参照登録されます（常駐ルール 0 件のため、ゲーム以外の会話には影響しません）。

| 役割 | サブエージェント / スキル | 担当範囲・品質ゲート |
| :--- | :--- | :--- |
| **統括（Coordinator）** | `ue5-game-pipeline` Skill | 要件整理、ID 契約の合意、専門エージェントへの並列委譲、人間へのプレビュー提示＆承認管理 |
| **ゲームプレイ実装** | `ue-gameplay-engineer` / `ue5-cpp-gameplay` | `Source/` C++・AI・純 C++ HUD・`DefaultEngine.ini`・レベル自動生成・`UnrealBuildTool` ビルド検証 |
| **3D アセット＆検品** | `ue-asset-artist` / `ue5-3d-asset-art` | `assets_manifest.json`・`SDXL-Turbo` 参照画像生成＋**必須目視検品**・`Hunyuan3D-2mini` 生成・`candidates`/`adopt`・VRAM 解放 |

---

## クイックスタート

```powershell
# 1. 白箱生成 → C++ビルド → UE 5.6 自動インポートを一括実行
.\ue_pipeline.ps1 all -Project "D:\workspace\ue5-onigokko"

# 2. 無料ローカル 3D 生成 AI の初回セットアップ（1回のみ）
.\scripts\setup_hunyuan3d.ps1

# 3. 参照画像生成（ローカル SDXL-Turbo）
.\ue_pipeline.ps1 refs -Project "D:\workspace\ue5-onigokko"

# 4. ローカル 3D サーバー起動（別ターミナル）
.\scripts\start_3d_server.ps1

# 5. 本番 3D 生成 → 2K PBR テクスチャ合成 → 自動リギング → UE 5.6 自動差し替え
.\ue_pipeline.ps1 generate -Project "D:\workspace\ue5-onigokko" -Provider local_http
# （別ターミナルの start_3d_server.ps1 を停止して VRAM 解放後）
.\ue_pipeline.ps1 paint -Project "D:\workspace\ue5-onigokko"
.\ue_pipeline.ps1 rig -Project "D:\workspace\ue5-onigokko"
.\ue_pipeline.ps1 import -Project "D:\workspace\ue5-onigokko"

# 6. （任意）外部で仕上げたリグ済みモデルへのハイブリッド差し替え
.\ue_pipeline.ps1 adopt -Project "D:\workspace\ue5-onigokko" -Id char_oni -File "D:\Models\pro_oni_rigged.fbx" -Rigged
```

詳細な手順・コマンド一覧・トラブルシューティングはドキュメントを参照してください：
- [アーキテクチャ設計書 (`docs/architecture.md`)](./docs/architecture.md)
- [利用ガイド＆運用マニュアル (`docs/usage.md`)](./docs/usage.md)

---

## 実証デモ（Showcase）

- **[ue5-onigokko](https://github.com/r-umemoto/ue5-onigokko)**：本パイプラインのみで構築した UE 5.6.1 C++ 鬼ごっこゲーム（鬼・逃走者・木箱・石柱の全4アセットをローカル無料 AI で生成→2K PBR テクスチャ合成→自動リギング＆`Idle`/`Run` ベイク→自動インポート、カウントダウン・タイマー・ダッシュスタミナ・障害物回避 AI・純 C++ HUD までエディタ手作業ゼロで実装）

![UE5 Onigokko 実機プレイデモ](https://raw.githubusercontent.com/r-umemoto/ue5-onigokko/main/docs/gameplay_demo.gif)

---

## 動作環境・依存ツール＆ライブラリ

### 検証済み動作環境

| 項目 | 検証済み構成 |
| :--- | :--- |
| **OS / Shell** | Windows 11 (64-bit) / PowerShell 7 (`pwsh`) |
| **Game Engine** | Unreal Engine 5.6.1 (DirectX 12 / SM6 / Interchange) |
| **C++ Toolchain** | Visual Studio Build Tools 2022 (MSVC 14.38 + Windows SDK) |
| **GPU（ローカルAI利用時）** | NVIDIA GeForce RTX 4070 Ti SUPER (VRAM 16GB / CUDA 12.4) |
| **空きディスク容量** | 約 20GB 以上（ローカルAI利用時の `.venv-3d`・モデルキャッシュ `.cache/` 用） |

### 依存ツール（全モード共通）
- **Unreal Engine 5.6+**：`UnrealBuildTool`、`UnrealEditor-Cmd.exe`、同梱 `Python 3.11.8`、標準プラグイン（`PythonScriptPlugin` / `EditorScriptingUtilities` / `Interchange`）
- **Git**：リポジトリ管理および `Hunyuan3D-2` 取得用
- ※ **白箱モード（`-Provider procedural`）は外部 Python ライブラリ不要**（Python 標準ライブラリのみで `.glb` を生成）

### 依存ライブラリ＆AIモデル（ローカル無料 3D AI モード：`setup_hunyuan3d.ps1` で `.venv-3d` に自動導入）

| ライブラリ / モデル | 用途 | 検証済みバージョン / 備考 |
| :--- | :--- | :--- |
| **PyTorch / torchvision** | CUDA GPU 推論基盤 | `torch 2.6.0+cu124` / `torchvision 0.21.0+cu124` |
| **diffusers / transformers** | 画像・3D 拡散モデル推論 | `diffusers 0.32.2` / `transformers 4.49.0` / `huggingface-hub <1.0` |
| **Tencent/Hunyuan3D-2** | ローカル Image-to-3D API サーバー | `tencent/Hunyuan3D-2mini`（`fastapi` / `uvicorn`） |
| **stabilityai/sdxl-turbo** | ローカル Text-to-Image 参照画像生成 | 4ステップ高速推論（FP16） |
| **rembg** | 参照画像の自動背景透過 | `Hunyuan3D-2` 内部前処理（`onnxruntime`） |
| **trimesh** | `.glb` 浮遊ゴミ除去・高さ＆原点正規化 | `trimesh 5.x` |
| **Blender (Headless)** | キャラクター自動リギング＆`Idle`/`Run` ベイク（`rig`） | `Blender 5.3.1`（`--background --python`、`.glb`＋`.fbx` 出力） |
| **`<model-viewer>`** | 360度比較プレビュー HTML（`candidates`） | Google Model Viewer v4.0.0（ブラウザ表示用） |

> **ライセンス注記**：生成に利用する各オープンウェイトモデル（`Hunyuan3D-2`、`SDXL-Turbo` 等）は、それぞれの配布元が定めるライセンス条件に従ってご利用ください。商用案件ではプロバイダ層を商用ライセンス対応モデル／外部ツール（Blender・Tripo 3D API 等）へ差し替えて同一パイプラインで運用可能です。

---

## 現在の適用範囲・技術的課題と運用方針（Known Limitations）

本パイプラインは **「0 → 70点（遊べるコア・フルカラーモデル・基本スケルトン）を数分で完全自動生成する」** 領域に最適化しています。精密なアニメーション表現や複雑なキャラクター構造には現時点で以下の技術的課題があり、**UE5 側での仕上げ（70 → 100点）** および **ハイブリッド差し替え** を前提とした責務分離を採用しています。

| 課題領域 | 現状の限界 | パイプライン／運用上のアプローチ |
| :--- | :--- | :--- |
| **精密なロコモーション（フットスライディング／スケート感）** | In-place の `Idle`/`Run` 2クリップ切替＋簡易 `PlayRate` 同期のため、加減速時や歩幅と実移動速度のズレで足が滑って見える場合がある（見下ろし視点・デフォルメ作品では許容範囲だが、精密アクションには不足） | パイプラインは UE5 標準の `SkeletalMesh` / `Skeleton` / `AnimSequence` として出力するため、製品仕上げ時は UE5 側の **Animation Blueprint（`BlendSpace 1D` / `Root Motion` / `Stride Warping`＋`Foot IK` / `Motion Matching`）** へそのまま接続して解消する |
| **複雑なモデルでの自動リギング精度** | `blender_autorig.py` は身長比ベースの 17 ボーン配置＋エンベロープウェイトのため、マント・スカート・尻尾・武器持ち・非対称鎧・四足獣などでは関節位置やスキンウェイトが破綻しやすい | `rig` ステージを標準 `.glb`/`.fbx` 契約で疎結合化しているため、①将来的な **AI Auto-Rigging モデル（UniRig 系等）** への差し替えが容易、②主役キャラ等だけ `adopt -File <pro_rigged.fbx> -Rigged` でプロ制作リグへ無痛差し替えできるハイブリッド運用に対応 |
| **ストア公開・商用利用時の追加要素** | BGM/SE、VFX（ヒット演出等）、タイトル／設定 UI、配布用 `Shipping` パッケージング、および利用モデルの商用ライセンス確認はパイプライン外 | プロトタイプで面白さを検証した作品に対してのみ、音・演出・UI を追加し、商用利用時はプロバイダ層を商用ライセンス対応モデルや外部制作アセットへ差し替える |

---

## 今後の拡張ロードマップ

- [x] Hunyuan3D-2 テクスチャ合成（`paint` コマンド：16GB VRAM 向け CPU オフロード＋4万ポリゴン最適化＋UE PBR マテリアル自動インポート）
- [x] `assets_manifest.json` の指定に応じた UE5 コリジョン（ComplexAsSimple）自動生成＆Nanite警告防止
- [x] キャラクター向け Headless Blender 自動リギング＆`Idle`/`Run` アニメーションベイク（`rig` コマンド：`.glb`＋UE 5.6 `SkeletalMesh`/`AnimSequence` 完全CLIインポート＋リグ済み外部 `adopt -Rigged` 対応）
- [ ] ロコモーション精度向上（`Walk`/`Run`/`Sprint` マルチクリップ生成 ＋ UE5 `BlendSpace 1D` / `Stride Warping` / `Foot IK` テンプレート自動連携によるフットスライディング解消）
- [ ] AI ベース自動リギング（UniRig 系等のローカル推論モデル）への `rig` ステージ差し替えによる複雑モデル（マント・装備品・非人型）対応
- [ ] マルチエンジン対応（アセット生成・正規化・360度選定層を共通化し、Unity 向け `Unity -batchmode` / `glTFast` 接続アダプタを追加）
