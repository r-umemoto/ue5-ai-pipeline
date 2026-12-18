# UE5 AI Game Pipeline (`ue5-ai-pipeline`)

**Unreal Engine 5.6+ 向け・ゲーム非依存の AI 駆動ゲーム開発＆無料ローカル 3D アセット自動生成パイプライン**

仕様とアセット定義（`assets_manifest.json`）から、**白箱プロトタイプ生成 → C++ 自動ビルド検証 → ローカル GPU による無料 3D モデル生成 → 360度比較プレビュー＆人間選定 → UE 5.6 ヘッドレス自動インポート** までを一気通貫で自動化する汎用ツールキットです。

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
        CLI -- "外部モデル" --> Ext["Blender / 外部 .glb"]
    end

    Proc --> Norm["trimesh 自動正規化<br/>(浮遊ゴミ除去 / 高さcm / 足元原点)"]
    I23D --> Norm
    Ext --> Norm

    Norm --> Curate{"人間による選定<br/>(candidates / preview.html / adopt)"}
    Curate --> UEImp["UE 5.6 ヘッドレス Python<br/>(Interchange 自動インポート)"]
    CLI -- "C++ 検証" --> UBT["UnrealBuildTool<br/>(C++ ビルド検証)"]

    UEImp --> Game["UE 5.6 ゲームプロジェクト<br/>(/Game/Generated/...)"]
    UBT --> Game
```

---

## 主な機能

- **ゲーム非依存＆パス非依存設計**：`UE_ROOT` 自動検出と `-Project` 引数により、どの UE5 プロジェクトからも共通利用可能
- **2段階アセット生成（`procedural` / `local_http`）**：白箱で高速にゲームループを固め、C++ コードを1行も変えずに本番 3D モデルへ差し替え
- **完全無料ローカル AI スタック**：`stabilityai/sdxl-turbo`（Text-to-Image）＋ `tencent/Hunyuan3D-2mini`（Image-to-3D）を独立仮想環境 `.venv-3d` に隔離
- **品質ガードレール**：キャラシート化防止プロンプト補正 ＋ `trimesh` 最大連結成分抽出による浮遊ゴミ（フローター）自動除去
- **Human-in-the-Loop 選定（`candidates` / `adopt`）**：複数候補をブラウザで 360度比較できるスタンドアロン HTML（`<model-viewer>`）を自動出力し、採用履歴を `adopted_assets.json` に記録
- **外部 `.glb` 無痛差し替え**：終盤に Blender 等でブラッシュアップした外部モデルを `adopt -File <path.glb>` で即座に差し替え可能
- **Antigravity オンデマンド Skill 同梱**：`skills/ue5-game-pipeline/SKILL.md` を同梱し、AI エージェントから自律実行可能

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

# 5. 本番 3D 生成 → UE 5.6 自動差し替え
.\ue_pipeline.ps1 generate -Project "D:\workspace\ue5-onigokko" -Provider local_http
.\ue_pipeline.ps1 import -Project "D:\workspace\ue5-onigokko"
```

詳細な手順・コマンド一覧・トラブルシューティングはドキュメントを参照してください：
- [アーキテクチャ設計書 (`docs/architecture.md`)](./docs/architecture.md)
- [利用ガイド＆運用マニュアル (`docs/usage.md`)](./docs/usage.md)

---

## 実証デモ（Showcase）

- **[ue5-onigokko](https://github.com/r-umemoto/ue5-onigokko)**：本パイプラインのみで構築した UE 5.6.1 C++ 鬼ごっこゲーム（鬼・逃走者・木箱・石柱の全4アセットをローカル無料 AI で生成→自動インポート、カウントダウン・タイマー・ダッシュスタミナ・障害物回避 AI・純 C++ HUD までエディタ手作業ゼロで実装）

---

## 検証済み動作環境

| 項目 | 検証済み構成 |
| :--- | :--- |
| **OS** | Windows 11 (64-bit) / PowerShell (`pwsh`) |
| **Game Engine** | Unreal Engine 5.6.1 (DirectX 12 / SM6 / Interchange / PythonScriptPlugin) |
| **C++ Toolchain** | Visual Studio Build Tools 2022 (MSVC 14.38) |
| **GPU** | NVIDIA GeForce RTX 4070 Ti SUPER (16GB VRAM) |
| **Local AI Runtime** | Python 3.11 / PyTorch 2.6.0+cu124 / diffusers 0.32.2 / transformers 4.49.0 / trimesh |

---

## 今後の拡張ロードマップ

- [ ] `assets_manifest.json` の指定に応じた UE5 コリジョン（SimpleBox / Convex）自動生成
- [ ] Hunyuan3D-2 テクスチャ合成（`--enable_tex`＋省 VRAM オフロード）＆ UE マテリアル自動適用
- [ ] キャラクター向け Auto-Rig ＋ UE 5.6 IK Retargeter 連携によるアニメーション自動適用
