# アーキテクチャ設計書

本ドキュメントでは、`ue5-ai-pipeline` が「ゲーム内容に依存しない汎用パイプライン」として成立している設計上のポイントとデータフローを解説します。

---

## 1. 設計方針：疎結合な 4 層構造

```mermaid
flowchart TD
    L1["Layer 1: ID契約層<br/>Assets/assets_manifest.json"]
    L2["Layer 2: 3D生成・テクスチャ・リグ層<br/>generate_ref_images.py / generate_3d.py / paint_3d.py / blender_autorig.py / manage_candidates.py"]
    L3["Layer 3: UE5自動化層<br/>ue_import_assets.py / UnrealBuildTool"]
    L4["Layer 4: エージェント連携層<br/>skills/ue5-game-pipeline/SKILL.md"]

    L1 --> L2
    L2 --> L3
    L4 -. "オンデマンド参照" .-> L1
    L4 -. "CLI実行" .-> L2
    L4 -. "ビルド/検証" .-> L3
```

### Layer 1: ID 契約（Single Source of Truth）
- ゲームプロジェクト側の C++ コードやレベルは、アセットが「白箱か・ローカル AI 生成か・Blender で手直しした外部モデルか」を一切意識しません。
- すべての参照は **`assets_manifest.json` の `id`（例：`char_oni`）** を起点とし、UE 5.6 Interchange の出力規約（`<ue_path>/<id>/StaticMeshes/<id>.<id>`）で一意に解決されます。
- これにより、モデル差し替えのための手書き対応表や C++ 書き換えが不要になります。

### Layer 2: プラガブル 3D 生成・テクスチャ合成・自動リギング
- **`procedural` プロバイダ**：Python 標準ライブラリのみでバイナリ glTF 2.0（`.glb`）を生成。外部ライブラリ不要でミリ秒単位の白箱出力が可能。
- **`local_http` プロバイダ**：`Assets/References/<id>.png` を Base64 送信し、ローカル CUDA サーバー（`Hunyuan3D-2mini`）から `.glb` を取得。
- **`trimesh` 自動正規化パイプライン**：
  1. 連結成分分解（`split`）により最大メッシュ本体以外（浮遊ゴミ／フローター）を自動除去
  2. `target_height_cm`（メートル換算）へ厳密スケーリング
  3. X/Z 中央・Y 最小（足元）を原点 `(0, 0, 0)` に平行移動し、UE5（Z-up / cm）へ無補正で接地
- **`paint_3d.py`（2K PBR テクスチャ合成）**：`Hunyuan3D-2 Paint`（`enable_model_cpu_offload()` で 16GB VRAM 収容）により4万ポリゴン最適化＋UV展開＋フルカラーテクスチャを焼き付け。
- **`blender_autorig.py`（Headless 自動リギング＆アニメーション）**：Blender 5.3.1 を `--background` 起動し、メッシュ断面計測から17ボーン人型リグを構築（`ARMATURE_AUTO` → `ARMATURE_ENVELOPE` フォールバック）＋`Idle`/`Run` をベイク。エンジン非依存の標準 `.glb`（GLB ヘッダー検証付き）と UE 5.6 取り込み用 `.fbx`（PNG テクスチャ付き）を同時出力。

### Layer 3: UE 5.6 ヘッドレス自動化
- `UnrealEditor-Cmd.exe -run=pythonscript -NullRHI` により、GUI を開かずに `.glb` / `.fbx` を一括 `.uasset` 化。
- `Assets/Rigged/<id>/<id>.fbx`（または `.glb`）が存在すれば自動的にリグ済みアセットを優先取り込みし、`SkeletalMesh`・`Skeleton`・`PhysicsAsset`・`AnimSequence`（`Idle`/`Run`）を生成。さらに `used_with_skeletal_mesh=True` を立てたクリーンな専用 PBR マテリアル（`M_<id>`）を自動生成・割り当て。
- プロップ（`StaticMesh`）は Nanite を無効化し、ヘッドレス安全な `BodySetup.collision_trace_flag = CTF_USE_COMPLEX_AS_SIMPLE` を自動設定。
- 結果を機械可読な `Assets/import_report.json` に出力し、全アセットのインポート成否を自動検証。
- C++ ビルドは `Engine\Build\BatchFiles\Build.bat` を経由して `UnrealBuildTool` を直接実行。

### Layer 4: 環境非依存＆エージェント連携
- `UE_ROOT` は引数・環境変数・`.env`・標準インストール先探索の順で自動解決し、絶対パスをコードに持ちません。
- PyTorch 等の大容量ランタイム・モデルキャッシュは `.venv-3d/`・`.tools/`・`.cache/` に隔離し、すべて `.gitignore` 対象とすることで GitHub リポジトリを軽量に保ちます。

---

## 2. Human-in-the-Loop 選定＆外部モデル差し替えフロー

AI の自動生成スピードと、人間によるアートディレクション（目視選定・終盤のブラッシュアップ）を両立するシーケンスです。

```mermaid
sequenceDiagram
    actor Human as 開発者 / デザイナー
    participant CLI as ue_pipeline.ps1
    participant AI as Local AI (SDXL / Hunyuan3D)
    participant UE as UE 5.6 (Headless Python)

    Note over Human,UE: パターンA: パイプライン内で複数候補から選定
    Human->>CLI: candidates -Id char_oni -Count 3 -Provider local_http
    CLI->>AI: シード違いで3案の .glb を生成＋正規化
    AI-->>CLI: seed_1000.glb / seed_1001.glb / seed_1002.glb
    CLI-->>Human: Assets/Candidates/char_oni/preview.html を出力
    Human->>Human: ブラウザで360度回転比較して採用案を決定
    Human->>CLI: adopt -Id char_oni -Variant seed_1001
    CLI->>UE: 正規化＆ヘッドレス自動インポート＋adopted_assets.json記録
    UE-->>Human: ゲーム内キャラがコード変更ゼロで差し替わり

    Note over Human,UE: パターンB: 外部ツール(Blender等)の静的モデル / リグ済みモデルへ差し替え
    Human->>CLI: adopt -Id char_oni -File "D:\Models\oni_final.glb"（または pro_rigged.fbx -Rigged）
    CLI->>UE: 静的は正規化・リグ済みはボーン/アニメ無傷のまま Assets/Rigged/ へ配置＆自動インポート
    UE-->>Human: 本番モデルへ無痛差し替え完了
```

---

## 3. 設計上の意思決定（ADR / トレードオフの整理）

| 論点 | 避けたアンチパターン | 採用した設計と判断理由 |
| :--- | :--- | :--- |
| **3D モデルの選定と外部差し替え** | モデル生成を完全別リポジトリ化し、人間が手書きドキュメントで「キャラ⇔モデル」を管理する | `assets_manifest.json` の ID を唯一の契約とし、序盤は `candidates`→`preview.html`→`adopt -Variant` で高速選定、終盤は `adopt -File` で外部 `.glb` へ無痛差し替えできる二段構えを採用 |
| **リポジトリ構成と環境依存** | 1つの UE プロジェクト内にツールや絶対パスを直書きする | 汎用パイプライン（`ue5-ai-pipeline`）とゲーム本体（`ue5-onigokko` 等）を分離。`UE_ROOT` 自動検出と `.venv-3d`/`.cache/` 隔離により、どの PC でも `git clone` だけで再現可能 |
| **AI エージェント連携のスコープ** | 常駐ルール（`AGENTS.md`）としてグローバル登録し、すべてのチャットでゲーム開発ルールを読み込む | リポジトリ同梱のオンデマンド `Skill`（`skills.json` 参照）とし、普段の他業務チャットを汚さず、UE5 開発時のみ自動起動する構成を採用 |
| **VRAM 16GB 環境での推論安定性** | Text-to-Image と Image-to-3D を同一プロセスで常駐させて OOM を起こす | `refs`（SDXL-Turbo）と `start_3d_server.ps1`（Hunyuan3D-2mini）をプロセス分離し、フェーズごとに GPU メモリを完全解放する運用を採用 |

---

## 4. 実機検証からパイプラインへ還元した改善事例

実証プロジェクト（`ue5-onigokko`）の実機テストで発生した不具合を、個別修正で終わらせず汎用パイプライン側へ仕組み化しました。

1. **AI 生成キャラの周囲にゴミが付着する問題**
   - **原因特定**：参照画像（`SDXL-Turbo`）が `"T-pose"` / `"3D model"` 等の語に反応して複数ポーズのキャラクター設定画を描いてしまい、`Hunyuan3D-2mini` がおまけのミニキャラまで 3D 化していた。
   - **パイプライン側での根本対策**：`generate_ref_images.py` に単体フィギュア化プロンプト補正を追加し、さらに `generate_3d.py` の `trimesh` 正規化に最大連結成分抽出（浮遊ゴミ自動除去）を標準搭載（実測で `char_oni` から 42 個の独立ゴミ塊を自動カット）。
2. **白箱円柱メッシュが縦に半分欠けて見える問題**
   - **原因特定**：手続き型 `.glb` 生成時の側面三角形の巻き順が内向きでバックフェースカリングが発生。
   - **パイプライン側での根本対策**：`generate_3d.py` の右手法線・反時計回り巻き順を修正。
3. **UE 5.6 実機固有の落とし穴（SM6・静的ライティング・動的 AI・コリジョン・Interchange）**
   - **パイプライン側での根本対策**：`DefaultEngine.ini` の DX12/SM6・`r.AllowStaticLighting=False`、動的スポーン時の `AutoPossessAI = PlacedInWorldOrSpawned`、静的 `.glb` 上書き時の白マテリアル化防止（事前フォルダ削除）と `CTF_USE_COMPLEX_AS_SIMPLE` 自動設定を標準化。
4. **UE 5.6 glTF Interchange の骨格アニメ非対応＆FBX マテリアル未結線問題**
   - **原因特定**：①UE 5.6 の glTF Interchange は `.glb` 内の `AnimSequence` をスキップする制約があり、②FBX Interchange は埋め込みテクスチャを `Texture2D` として取り込むものの `Material_0` の `BaseColor` 結線と `used_with_skeletal_mesh` フラグを落とすケースがあった。
   - **パイプライン側での根本対策**：`blender_autorig.py` が汎用 `.glb` と UE5 用 `.fbx`（PNG テクスチャ付き）を同時出力し、`ue_import_assets.py` が `SkeletalMesh` 用にクリーンな PBR マテリアル（`M_<id>`、`used_with_skeletal_mesh=True`）を自動生成・全スロット割り当てする仕組みを標準搭載。

---

## 5. パイプラインと UE5 仕上げの責務境界（精密アニメーション・複雑モデルへの考え方）

- **パイプラインの責務（0 → 70点）**：テキスト仕様から「遊べる C++ コア」「フルカラー PBR モデル」「標準ボーン構造の `SkeletalMesh`＋基本 `Idle`/`Run`」までを 100% CLI で自動生成し、ゲーム性の検証速度を最大化する。
- **UE5 側・ハイブリッド差し替えの責務（70 → 100点）**：
  - **フットスライディング（スケート感）の解消**：移動速度と歩幅の厳密同期はアセット品質ではなくゲーム側のロコモーション制御の問題であるため、仕上げ段階では出力済みの標準 `SkeletalMesh`/`AnimSequence` をそのまま UE5 の `Animation Blueprint`（`BlendSpace 1D` / `Root Motion` / `Stride Warping`＋`Foot IK`）へ接続する。
  - **複雑モデルのリギング精度**：ルールベース 17 ボーンでは破綻しやすい複雑な衣装・装備・非人型モデルは、`adopt -File <pro_rigged.fbx> -Rigged` でプロ制作リグへ差し替えるか、将来的に `rig` ステージ内部を AI Auto-Rigging モデル（UniRig 系等）へ置換して対応する。

---

## 6. リポジトリ構成

```text
ue5-ai-pipeline/
├── plugin.json                       # Antigravity オンデマンドプラグイン定義（常駐ルールなし）
├── ue_pipeline.ps1                   # 統一CLIエントリポイント
├── .env.example                      # UE_ROOT / LOCAL_3D_AI_URL 設定見本
├── docs/
│   ├── architecture.md               # 本ドキュメント
│   └── usage.md                      # 導入・運用ガイド
├── agents/                           # 責務分離された専門サブエージェント群
│   ├── ue-gameplay-engineer.md       # UE 5.6 C++・AI・HUD・レベル・ビルド専任
│   └── ue-asset-artist.md            # manifest・参照画像目視検品・3D生成・リグ・採用専任
├── skills/                           # 役割別のオンデマンド手順書
│   ├── ue5-game-pipeline/SKILL.md    # 統括コーディネータ用
│   ├── ue5-cpp-gameplay/SKILL.md     # C++実装・UE 5.6標準知識
│   └── ue5-3d-asset-art/SKILL.md     # 3D生成・テクスチャ・リグ・VRAM管理
└── scripts/
    ├── generate_ref_images.py        # ローカル無料 Text-to-Image (SDXL-Turbo)
    ├── generate_3d.py                # 3D生成CLI (procedural / local_http + trimesh正規化)
    ├── paint_3d.py                   # 2K PBRテクスチャ合成 (Hunyuan3D-2 Paint, CPUオフロード)
    ├── blender_autorig.py            # Headless Blender 自動リギング＆Idle/Runベイク (.glb + .fbx)
    ├── manage_candidates.py          # 複数候補生成・360度プレビューHTML・採用台帳 (静的/リグ済み対応)
    ├── ue_import_assets.py           # UE 5.6 ヘッドレス Python 自動インポータ (PBR/コリジョン自動設定)
    ├── setup_hunyuan3d.ps1           # 独立仮想環境＆PyTorch CUDA＆Hunyuan3D-2構築
    ├── setup_texgen.ps1              # テクスチャ合成用 CUDA 12.4 隔離ビルド環境構築
    ├── start_3d_server.ps1           # ローカル 3D API サーバー起動
    └── register_agy_skill.ps1        # Antigravity plugins.json 参照登録（コピー不要）
```
