# 利用ガイド＆運用マニュアル

## 1. 前提条件

- **Unreal Engine 5.6+**（標準パス `C:\Program Files\Epic Games\UE_5.6`、カスタム先の場合は環境変数 `UE_ROOT` または `.env` で指定）
- **Visual Studio 2022 / Build Tools 2022**（C++ ゲーム開発ツールチェーン）
- **（ローカル 3D AI 利用時）** NVIDIA GPU（VRAM 16GB 推奨、RTX 4070 Ti SUPER にて検証済み）
- **（自動リギング `rig` 利用時）** Blender 5.x（`winget install --id BlenderFoundation.Blender -e` で導入可能、標準パスを自動検出）

---

## 2. 初回セットアップ

```powershell
# リポジトリを取得
git clone https://github.com/r-umemoto/ue5-ai-pipeline.git
cd ue5-ai-pipeline

# （任意）UEのインストール先が標準以外の場合のみ .env を作成
Copy-Item .env.example .env

# （ローカル無料 3D AI を使う場合のみ・初回1回）
.\scripts\setup_hunyuan3d.ps1
# （2K PBR テクスチャ合成 `paint` を使う場合のみ・初回1回）
.\scripts\setup_texgen.ps1

# （Antigravity から自動認識させたい場合のみ・初回1回）
.\scripts\register_agy_skill.ps1
```

---

## 3. コマンドリファレンス

すべてのコマンドは `-Project "<UE5プロジェクトのルート>"` を指定して実行します。

| コマンド | 役割 | 主なオプション |
| :--- | :--- | :--- |
| `all` | `generate` → `build` → `import` を一括実行 | `-Provider procedural\|local_http` |
| `refs` | `assets_manifest.json` の `prompt` から参照 PNG を無料生成 | `-Only <id>`, `-Force`（既存上書き） |
| `generate` | 3D メッシュ（`.glb`）を生成＆サイズ/原点正規化 | `-Provider`, `-Only <id>` |
| `paint` | 2K PBR テクスチャ合成（16GB VRAM 向け CPU オフロード） | `-Only <id>` |
| `rig` | Headless Blender で17ボーン自動リグ＆`Idle`/`Run` をベイク | `-Only <id>` |
| `candidates` | 指定 ID の候補を複数シード生成＋360度 `preview.html` 出力 | `-Id <id>`, `-Count 3`, `-Provider` |
| `adopt` | 候補または外部モデル（静的 `.glb` / リグ済み `.fbx`・`.glb`）を本番採用＋UE 自動インポート | `-Id <id>`, `-Variant <v>` or `-File <path>`, `-Rigged` |
| `build` | `UnrealBuildTool` で C++ Editor ターゲットをビルド | `-Configuration Development` |
| `import` | `UnrealEditor-Cmd.exe` で `.glb`/`.fbx` をヘッドレス自動インポート（PBR/コリジョン設定込み） | — |

---

## 4. 推奨ワークフロー

### Phase A：白箱プロトタイプ（ゲームロジックを最速で固める）
1. ゲームリポジトリに `Assets/assets_manifest.json` を作成。
2. 白箱一括ビルド＆インポート：
   ```powershell
   .\ue_pipeline.ps1 all -Project "D:\workspace\my-game" -Provider procedural
   ```
3. UE Editor で Play し、操作感・ルール・バランスを検証。

### Phase B：ローカル無料 3D モデルへの差し替え
1. **参照画像の用意**（お好みの画像を `Assets/References/<id>.png` に置くか、ローカル AI で自動生成）：
   ```powershell
   .\ue_pipeline.ps1 refs -Project "D:\workspace\my-game"
   ```
   ※ 既存の画像は `-Force` を付けない限り上書きされません。
2. **ローカル 3D サーバーを起動**（別ターミナル）：
   ```powershell
   .\scripts\start_3d_server.ps1
   ```
3. **複数案を作って 360度プレビューで選ぶ**（または `generate` で一括適用）：
   ```powershell
   .\ue_pipeline.ps1 candidates -Project "D:\workspace\my-game" -Id char_oni -Count 3 -Provider local_http
   # -> <project>/Assets/Candidates/char_oni/preview.html をブラウザで開いて確認
   .\ue_pipeline.ps1 adopt -Project "D:\workspace\my-game" -Id char_oni -Variant seed_1001
   ```
4. **3D サーバーを停止（Ctrl+C）して VRAM を解放**してから、テクスチャ合成・自動リギング・UE インポートを実行：
   ```powershell
   .\ue_pipeline.ps1 paint -Project "D:\workspace\my-game"
   .\ue_pipeline.ps1 rig -Project "D:\workspace\my-game"
   .\ue_pipeline.ps1 import -Project "D:\workspace\my-game"
   ```

### Phase C：外部モデル（Blender / プロ制作アセット）へのハイブリッド差し替え
```powershell
# 静的モデル（.glb）の差し替え（自動正規化＋UEインポート）
.\ue_pipeline.ps1 adopt -Project "D:\workspace\my-game" -Id char_oni -File "D:\Models\oni_final.glb"

# リグ＆アニメーション済みモデル（.fbx またはスキン付き .glb）の差し替え（ボーン・アニメ無傷で Assets/Rigged/ へ採用）
.\ue_pipeline.ps1 adopt -Project "D:\workspace\my-game" -Id char_oni -File "D:\Models\pro_oni_rigged.fbx" -Rigged
```

### Phase D：UE5 側での製品品質仕上げ（70 → 100点）
- パイプラインは UE5 標準の `SkeletalMesh` / `Skeleton` / `AnimSequence` を生成するため、仕上げ段階ではそのまま UE5 エディタ上で以下を積み増せます：
  - **ロコモーションの精密化（フットスライディング解消）**：`Animation Blueprint` での `BlendSpace 1D` / `Root Motion` / `Stride Warping`＋`Foot IK` の導入
  - **演出・配布準備**：BGM/SE、VFX、タイトル・設定 UI、および `Shipping` ビルドのパッケージング

---

## 5. `assets_manifest.json` スキーマ例

```json
{
  "schema_version": 1,
  "game": "Onigokko",
  "assets": [
    {
      "id": "char_oni",
      "category": "Character",
      "prompt": "stylized red Japanese oni demon with small horns and tiger-stripe loincloth",
      "shape": "cylinder",
      "target_height_cm": 180,
      "target_width_cm": 70,
      "target_depth_cm": 70,
      "color_hex": "#E53935",
      "ue_path": "/Game/Generated/Characters"
    }
  ]
}
```

---

## 6. よくあるハマりどころと対策

- **`Unable to build while Live Coding is active`**：Unreal Editor が起動中だと `build` がロックされます。Editor を閉じてから `build` を実行してください。
- **SM6 / Nanite や `LIGHTING NEEDS TO BE REBUILT` 警告**：新規 UE5 プロジェクトの `Config/DefaultEngine.ini` に以下を入れておくとクリーンになります：
  ```ini
  [/Script/WindowsTargetPlatform.WindowsTargetSettings]
  DefaultGraphicsRHI=DefaultGraphicsRHI_DX12
  +D3D12TargetedShaderFormats=PCD3D_SM6

  [/Script/Engine.RendererSettings]
  r.AllowStaticLighting=False
  ```
- **動的スポーンした AI キャラが動かない**：`ACharacter` コンストラクタに `AutoPossessAI = EAutoPossessAI::PlacedInWorldOrSpawned;` を指定してください。
- **VRAM 不足対策**：16GB VRAM 環境では、`refs`（SDXL-Turbo）完了後にプロセスが自動終了して VRAM を解放してから `start_3d_server.ps1`（Hunyuan3D-2mini）を起動してください。
