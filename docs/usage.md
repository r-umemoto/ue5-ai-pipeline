# 利用ガイド＆運用マニュアル

## 1. 前提条件

- **PowerShell 7 (`pwsh`)** および **Python 3.10+**
- **UE5 利用時**：Unreal Engine 5.x（`Epic Games\UE_*` を降順で自動検出。カスタム先の場合は環境変数 `UE_ROOT`・`-UeRoot`・`.env` で指定）および Visual Studio 2022 / Build Tools 2022
- **Unity 利用時**：Unity Editor（`Unity\Hub\Editor` を降順で自動検出。`init` / `generate` / `import` は Unity 未インストール環境でも動作）
- **（ローカル 3D AI 利用時）** NVIDIA GPU（VRAM 16GB 推奨、RTX 4070 Ti SUPER にて検証済み）
- **（自動リギング `rig` 利用時）** Blender 5.x（`winget install --id BlenderFoundation.Blender -e` で導入可能、標準パスを自動検出）

---

## 2. 初回セットアップ

```powershell
# リポジトリを取得
git clone https://github.com/r-umemoto/ue5-ai-pipeline.git
cd ue5-ai-pipeline

# （任意）エンジンパスやローカル3DサーバーURLをカスタマイズする場合のみ .env を作成
Copy-Item .env.example .env

# （ローカル無料 3D AI を使う場合のみ・初回1回）
.\scripts\setup_hunyuan3d.ps1
# （2K PBR テクスチャ合成 `paint` を使う場合のみ・初回1回）
.\scripts\setup_texgen.ps1

# （Antigravity プラグイン登録 & 環境に合わせた mcp_config.json 自動生成）
.\scripts\register_agy_skill.ps1

# 動作確認（UE5/Unity 未インストールでも完走）
.\tests\verify_pipeline.ps1
```

---

## 3. コマンドリファレンス（`game_pipeline.ps1`）

すべてのコマンドは `-Project "<プロジェクトルート>"` を指定して実行します。`-Engine` は既定で `auto`（プロジェクト内容から `ue5` / `unity` を自動判定、`init` のみ `-Engine ue5` または `-Engine unity` を明示）。
※ 従来の `.\ue_pipeline.ps1` も `-Engine ue5` 互換ラッパーとしてそのまま利用できます。

| コマンド | 役割 | 主なオプション |
| :--- | :--- | :--- |
| `init` | エンジン別テンプレートから新規プロジェクト雛形を生成 | `-Engine ue5\|unity`, `-Name <Name>`, `-MapName <Map>` |
| `all` | `generate` → `build` → `import` を一括実行 | `-Engine auto`, `-Provider procedural\|local_http` |
| `refs` | `assets_manifest.json` の `prompt` から参照 PNG を無料生成 | `-Only <id>`, `-Force`（既存上書き） |
| `generate` | 3D メッシュ（`.glb`）を生成＆サイズ/原点正規化 | `-Provider`, `-Only <id>` |
| `paint` | 2K PBR テクスチャ合成（16GB VRAM 向け CPU オフロード） | `-Only <id>` |
| `rig` | Headless Blender で17ボーン自動リグ＆`Idle`/`Run` をベイク | `-Only <id>` |
| `candidates` | 指定 ID の候補を複数シード生成＋360度 `preview.html` 出力 | `-Id <id>`, `-Count 3`, `-Provider` |
| `adopt` | 候補または外部モデル（静的 `.glb` / リグ済み `.fbx`・`.glb`）を本番採用＋自動インポート | `-Engine auto`, `-Id <id>`, `-Variant <v>` or `-File <path>`, `-Rigged` |
| `build` | ターゲットエンジン向けビルドを実行（UE5 UBT / Unity batchmode） | `-Engine auto`, `-Configuration Development` |
| `import` | ターゲットエンジンへ `.glb`/`.fbx` を自動インポート（`import_report.json` 検証込み） | `-Engine auto`, `-Only <id>` |
| `map` | ヘッドレスでマップ生成スクリプトを実行（UE5 対応） | `-Engine auto`, `-File <script.py>` |
| `test` | ターゲットエンジンの自動テストを実行（UE Automation / Unity EditMode） | `-Engine auto`, `-Filter <filter>` |

---

## 4. 推奨ワークフロー

### Phase A：白箱プロトタイプ（ゲームロジックを最速で固める）
```powershell
# UE5 の場合
.\game_pipeline.ps1 init -Engine ue5 -Project "D:\workspace\my-ue5-game" -Name "MyGame" -MapName "MainArena"
.\game_pipeline.ps1 all  -Engine auto -Project "D:\workspace\my-ue5-game" -Provider procedural

# Unity の場合（Unity エディタ未起動のまま白箱インポートまで完了）
.\game_pipeline.ps1 init     -Engine unity -Project "D:\workspace\my-unity-game" -Name "MyUnityGame"
.\game_pipeline.ps1 generate -Project "D:\workspace\my-unity-game" -Provider procedural
.\game_pipeline.ps1 import   -Engine auto -Project "D:\workspace\my-unity-game"
```

### Phase B：ローカル無料 3D モデルへの差し替え（UE5 / Unity 共通）
1. **参照画像の用意**（お好みの画像を `Assets/References/<id>.png` に置くか、ローカル AI で自動生成）：
   ```powershell
   .\game_pipeline.ps1 refs -Project "D:\workspace\my-game"
   ```
   ※ 既存の画像は `-Force` を付けない限り上書きされません。生成後は必ず目視検品してください。
2. **ローカル 3D サーバーを起動**（別ターミナル）：
   ```powershell
   .\scripts\start_3d_server.ps1
   ```
3. **複数案を作って 360度プレビューで選ぶ**（または `generate` で一括適用）：
   ```powershell
   .\game_pipeline.ps1 candidates -Project "D:\workspace\my-game" -Id char_oni -Count 3 -Provider local_http
   # -> <project>/Assets/Candidates/char_oni/preview.html をブラウザで開いて確認
   .\game_pipeline.ps1 adopt -Engine auto -Project "D:\workspace\my-game" -Id char_oni -Variant seed_1001
   ```
4. **3D サーバーを停止（Ctrl+C）して VRAM を解放**してから、テクスチャ合成・自動リギング・インポートを実行：
   ```powershell
   .\game_pipeline.ps1 paint  -Project "D:\workspace\my-game"
   .\game_pipeline.ps1 rig    -Project "D:\workspace\my-game"
   .\game_pipeline.ps1 import -Engine auto -Project "D:\workspace\my-game"
   ```

### Phase C：外部モデル（Blender / プロ制作アセット）へのハイブリッド差し替え
```powershell
# 静的モデル（.glb）の差し替え（自動正規化＋エンジン自動インポート）
.\game_pipeline.ps1 adopt -Engine auto -Project "D:\workspace\my-game" -Id char_oni -File "D:\Models\oni_final.glb"

# リグ＆アニメーション済みモデル（.fbx またはスキン付き .glb）の差し替え（ボーン・アニメ無傷で Assets/Rigged/ へ採用）
.\game_pipeline.ps1 adopt -Engine auto -Project "D:\workspace\my-game" -Id char_oni -File "D:\Models\pro_oni_rigged.fbx" -Rigged
```

---

## 5. `assets_manifest.json` スキーマ例（v2 推奨・v1 後方互換）

```json
{
  "schema_version": 2,
  "game": "MyGame",
  "assets": [
    {
      "id": "char_player",
      "category": "Character",
      "prompt": "stylized game hero character, single figurine",
      "shape": "cylinder",
      "target_height_cm": 170,
      "target_width_cm": 60,
      "target_depth_cm": 60,
      "color_hex": "#1E88E5",
      "rig": true
    }
  ]
}
```

---

## 6. よくあるハマりどころと対策

- **`Unable to build while Live Coding is active`（UE5）**：Unreal Editor が起動中だと `build` がロックされます。Editor を閉じてから `build` を実行してください。
- **SM6 / Nanite や `LIGHTING NEEDS TO BE REBUILT` 警告（UE5）**：`game_pipeline.ps1 init -Engine ue5` が生成する `Config/DefaultEngine.ini` に DX12/SM6 と `r.AllowStaticLighting=False` が既定設定されています。
- **動的スポーンした AI キャラが動かない（UE5）**：`ACharacter` コンストラクタに `AutoPossessAI = EAutoPossessAI::PlacedInWorldOrSpawned;` を指定してください。
- **VRAM 不足対策**：16GB VRAM 環境では、`refs`（SDXL-Turbo）完了後にプロセスが自動終了して VRAM を解放してから `start_3d_server.ps1`（Hunyuan3D-2mini）を起動してください。
