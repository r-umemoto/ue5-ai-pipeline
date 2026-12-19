# 03. 状態遷移・クリティカルパスシーケンス設計 — Engine-Agnostic Game AI Pipeline

## パイプライン実行ライフサイクル状態遷移 (`stateDiagram-v2`)

`game_pipeline.ps1` の 1 回の CLI 実行における全状態と異常系・タイムアウト・非対応コマンド遷移を定義する。  
`adopt` は Core 処理を先行させ `-NoImport` 指定時はエンジン解決を完全にバイパスするなど、すべてのシーケンス図と 100% 整合する。

```mermaid
stateDiagram-v2
    [*] --> CliParsing : "CLI 起動 (game_pipeline.ps1 / ue_pipeline.ps1)"

    CliParsing --> ValidationError : "引数不正 / 必須パラメータ欠落 / init で -Engine auto"
    CliParsing --> CommandRouting : "引数検証成功"

    CommandRouting --> CoreOnlyExec : "refs / generate / paint / rig / candidates"
    CommandRouting --> AdoptCoreExec : "adopt"
    CommandRouting --> EngineResolution : "init / build / import / map / test / all"

    state CoreOnlyExec {
        [*] --> ResolveCorePython
        ResolveCorePython --> RunCoreScript : "Python / Blender 解決成功"
        ResolveCorePython --> CoreToolMissing : "venv / Python / Blender 未導入"
        RunCoreScript --> CoreSuccess : "exit code == 0"
        RunCoreScript --> CoreExecFailed : "exit code != 0 / タイムアウト / 中断"
    }

    CoreOnlyExec --> Completed : "CoreSuccess"
    CoreOnlyExec --> Failed : "CoreToolMissing / CoreExecFailed"

    state AdoptCoreExec {
        [*] --> RunAdoptScript : "manage_candidates.py adopt"
        RunAdoptScript --> AdoptDoneNoImport : "exit 0 かつ -NoImport 指定"
        RunAdoptScript --> AdoptNeedsImport : "exit 0 かつ -NoImport 未指定"
        RunAdoptScript --> AdoptFailed : "exit != 0 / タイムアウト"
    }

    AdoptCoreExec --> Completed : "AdoptDoneNoImport"
    AdoptCoreExec --> EngineResolution : "AdoptNeedsImport (import フェーズへ)"
    AdoptCoreExec --> Failed : "AdoptFailed"

    state EngineResolution {
        [*] --> ExplicitEngine : "-Engine <name>"
        [*] --> AutoDetectEngine : "-Engine auto"
        AutoDetectEngine --> EngineSelected : "単一 Adapter の TestProject が true"
        AutoDetectEngine --> EngineAmbiguous : "複数一致 or 0 件一致"
        AutoDetectEngine --> AdapterLoadError : "Adapter ロード失敗 / 契約違反"
        ExplicitEngine --> EngineSelected : "Adapter ロード & 契約検証成功"
        ExplicitEngine --> AdapterLoadError : "Adapter 不在 / 契約違反"
    }

    EngineResolution --> AdapterDispatch : "EngineSelected"
    EngineResolution --> Failed : "EngineAmbiguous / AdapterLoadError"

    state AdapterDispatch {
        [*] --> InitStep : "init"
        [*] --> AllPipelineStep : "all"
        [*] --> SingleEngineStep : "build / import / map / test / adopt-import"

        InitStep --> StepDone : "スキャフォールド完了"
        InitStep --> StepError : "テンプレート不在 / 権限エラー"

        AllPipelineStep --> AllCoreGen : "Core: generate"
        AllCoreGen --> AllEngineBuild : "exit 0"
        AllCoreGen --> StepError : "exit != 0"
        AllEngineBuild --> ImportPrep : "build exit 0"
        AllEngineBuild --> ToolchainMissing : "UE_ROOT / UNITY_EXE 未導入"
        AllEngineBuild --> StepError : "build 失敗 / タイムアウト"

        SingleEngineStep --> ImportPrep : "import / adopt-import"
        SingleEngineStep --> StepDone : "build / map / test 成功"
        SingleEngineStep --> NotSupportedError : "エンジン非対応コマンド (例: Unity map)"
        SingleEngineStep --> ToolchainMissing : "UE_ROOT / UNITY_EXE 未導入"
        SingleEngineStep --> StepError : "外部プロセス非ゼロ終了 / タイムアウト"

        ImportPrep --> RunImport : "既存 import_report.json を削除 (失効処理)"
        ImportPrep --> StepError : "レポート削除失敗 (I/O・権限エラー)"
        RunImport --> ReportCheck : "Adapter.Import 完了"
        RunImport --> ToolchainMissing : "UE_ROOT 等ツールチェーン未導入"
        RunImport --> StepError : "前検証エラー (空マニフェスト / 不正パス) / タイムアウト"

        ReportCheck --> StepDone : "total_count > 0 && failed_count == 0 && imported + failed == total"
        ReportCheck --> StepError : "レポート欠落 / total_count == 0 / failed_count > 0"
    }

    AdapterDispatch --> Completed : "StepDone"
    AdapterDispatch --> Failed : "StepError / NotSupportedError / ToolchainMissing"

    ValidationError --> Failed
    Completed --> [*] : "exit 0"
    Failed --> [*] : "exit != 0 (エラー詳細出力)"
```

### 状態遷移のエッジケース処理方針
- **`init -Engine auto` の拒否**: 新規ディレクトリには既存エンジンシグネチャが存在しないため、`CliParsing` 段階で `ValidationError` とし `-Engine <name>` の明示指定を要求する。
- **空マニフェスト / 不一致 `-Only` の拒否**: `assets[]` が 0 件、または `-Only <id>` が 1 件も一致しない場合は `ValidationError` で即時失敗させ、空成功 (`total_count == 0`) を禁止する。
- **古いレポートの事前失効 (`ImportPrep`)**: `Adapter.Import` 起動前に既存の `Assets/import_report.json`（および `.tmp`）を削除し、インポートプロセスがクラッシュした際に前回成功レポートを誤読する事故を防ぐ。
- **複数エンジンシグネチャ混在 (`EngineAmbiguous`)**: 複数 Adapter の `TestProject` が `$true` を返した場合は推測せず即座に `Failed` とし、`-Engine` 明示指定を促す。
- **Unity `map` コマンド (`NotSupportedError`)**: Unity `map` 実行時は `-File` の有無にかかわらず無条件に明示的な `NotSupported` 例外（非ゼロ終了）を返す。

---

## クリティカルパス・シーケンス図

### シーケンス 1: エンジン非依存 Core 実行 (`generate -Provider procedural`)
Unreal Engine も Unity も未インストールの環境で、Core コマンドが Adapter やエンジンパスに一切触れずに完結する経路。

```mermaid
sequenceDiagram
    actor User
    participant CLI as "game_pipeline.ps1"
    participant Env as "core/env.ps1"
    participant PyRes as "core/python_resolver.ps1"
    participant Gen as "scripts/generate_3d.py"
    participant Man as "core/manifest.py"
    participant FS as "File System"

    User->>CLI: "game_pipeline.ps1 generate -Project <dir> -Provider procedural"
    CLI->>Env: "Load-DotEnv (.env)"
    Env->>FS: "READ .env (存在する場合のみ)"
    Env-->>CLI: "dotEnv hashtable"

    Note over CLI: "Core コマンドのため Adapter Loader / UE_ROOT / UNITY_EXE は一切参照しない"

    CLI->>PyRes: "Resolve-CorePython (PipelineRoot)"
    PyRes->>FS: "STAT .venv-3d/Scripts/python.exe -> PATH python / py -3"
    PyRes-->>CLI: "pyExe path"

    CLI->>Gen: "exec pyExe scripts/generate_3d.py --project <dir> --provider procedural"
    Gen->>Man: "load_manifest(<dir>/Assets/assets_manifest.json)"
    Man->>FS: "READ Assets/assets_manifest.json (1回のみ)"
    Man-->>Gen: "validated non-empty assets[]"

    loop "各アセット (メモリ上配列)"
        Gen->>FS: "WRITE Assets/Generated/<id>.glb"
    end

    Gen-->>CLI: "exit code 0"
    CLI-->>User: "Command 'generate' completed successfully (exit 0)"
```

---

### シーケンス 2: 動的エンジン自動検出 + Unity ヘッドレスインポート (`import -Engine auto`)
隔離 `[PSCustomObject]` Adapter による衝突なしプローブ、パス重複・トラバーサル検証、クリーン置換コピー、個別エラー捕捉と原子的レポート書込を定義する。

```mermaid
sequenceDiagram
    actor User
    participant CLI as "game_pipeline.ps1"
    participant Loader as "core/adapter_loader.ps1"
    participant UE5 as "UE5 Adapter Obj"
    participant Unity as "Unity Adapter Obj"
    participant Man as "core/manifest.py"
    participant FS as "File System"

    User->>CLI: "game_pipeline.ps1 import -Project <unity_dir> -Engine auto"
    CLI->>Loader: "Resolve-EngineAdapter -Engine auto -ProjectDir <unity_dir>"

    Loader->>Loader: "Discover adapters/*/adapter.ps1 & load each in child scope"
    Loader->>Loader: "Assert-AdapterContract (各 Adapter オブジェクト検証)"

    Loader->>UE5: "UE5.TestProject.Invoke(<unity_dir>)"
    UE5->>FS: "STAT *.uproject"
    UE5-->>Loader: "false"

    Loader->>Unity: "Unity.TestProject.Invoke(<unity_dir>)"
    Unity->>FS: "STAT ProjectSettings/ProjectVersion.txt OR (Assets/ AND Packages/manifest.json)"
    Unity-->>Loader: "true"

    Loader-->>CLI: "selected = Unity Adapter Obj"

    CLI->>FS: "DELETE Assets/import_report.json (事前失効処理)"
    CLI->>Unity: "Unity.Import.Invoke($ctx)"
    Unity->>Man: "exec pyExe core/manifest.py resolve --project <unity_dir> --engine unity --base-prefix Assets/Generated --override-key asset_dir --allowed-root Assets/"
    Man->>FS: "READ Assets/assets_manifest.json (1回のみ・パス検証含む)"
    Man-->>Unity: "JSON: validated non-empty targets[]"

    loop "各アセット (try/catch で個別隔離)"
        Unity->>FS: "STAT Assets/Rigged/<id>/<id>.fbx -> .glb -> Assets/Generated/<id>.glb"
        alt "ソース欠落"
            Unity->>Unity: "failed_count++, status='missing_file'"
        else "dest_dir/<id> がソースと重複・包含関係"
            Unity->>Unity: "failed_count++, status='import_failed' (自己削除防止)"
        else "正常ソース存在"
            Unity->>FS: "STAGE source + 許可テクスチャのみ -> <dest_dir>/.<id>.staging.<pid>/"
            Note over Unity,FS: "Generated/ 配下は .png/.jpg/.jpeg/.tga/.webp かつ <id>.<ext> or <id>_<suffix>.<ext> のみ (他アセット id 一致・メッシュ除外)"
            Unity->>FS: "SWAP <dest_dir>/<id>/ -> .backup.<pid>/, .staging.<pid>/ -> <dest_dir>/<id>/"
            alt "STAGE / SWAP 中に例外発生"
                Unity->>FS: "ROLLBACK: .backup.<pid>/ を <dest_dir>/<id>/ へ復元 & .staging.<pid>/ 削除"
                Unity->>Unity: "failed_count++, status='import_failed'"
            else "スワップ成功"
                Unity->>FS: "DELETE .backup.<pid>/"
                Unity->>Unity: "imported_count++, status='imported'"
            end
        end
    end

    Unity->>FS: "WRITE Assets/import_report.json.tmp -> MOVE Assets/import_report.json (原子的置換)"
    Unity-->>CLI: "return"

    CLI->>FS: "READ Assets/import_report.json (1回のみ)"
    alt "total_count > 0 && failed_count == 0 && imported + failed == total"
        CLI-->>User: "Import report: N/N imported (exit 0)"
    else "検証失敗"
        CLI-->>User: "Error: import failed or empty (exit 1)"
    end
```

---

### シーケンス 3: 後方互換ラッパー `ue_pipeline.ps1` と動的 UE バージョン初期化 (`init` / `all`)

```mermaid
sequenceDiagram
    actor User
    participant UEWrap as "ue_pipeline.ps1"
    participant CLI as "game_pipeline.ps1"
    participant Loader as "core/adapter_loader.ps1"
    participant UE5 as "UE5 Adapter Obj"
    participant UEImp as "adapters/ue5/ue_import_assets.py"
    participant FS as "File System"

    User->>UEWrap: "ue_pipeline.ps1 init -Project <dir> -Name MyGame -UeRoot D:/Epic/UE_5.7"
    UEWrap->>CLI: "delegate @PSBoundParameters -Engine ue5"
    CLI->>Loader: "Resolve-EngineAdapter -Engine ue5"
    Loader-->>CLI: "selected = UE5 Adapter Obj"

    CLI->>UE5: "UE5.Init.Invoke($ctx)"
    UE5->>UE5: "Resolve-UeVersion (UE_ROOT -> regex UE_(\d+)\.(\d+) -> 5.7 / Unreal5_7)"
    UE5->>FS: "READ adapters/ue5/templates/cpp-base/**/*"
    UE5->>FS: "WRITE <dir>/**/* ({{PROJECT_NAME}}, {{MAP_NAME}}, {{UE_VERSION}}, {{UE_INCLUDE_ORDER}} 置換)"
    UE5-->>CLI: "return"
    CLI-->>UEWrap: "exit 0"
    UEWrap-->>User: "Command 'init' completed successfully"

    Note over User,FS: "--- all コマンド実行時 (generate -> build -> import) ---"

    User->>UEWrap: "ue_pipeline.ps1 all -Project <dir>"
    UEWrap->>CLI: "delegate all -Project <dir> -Engine ue5"
    CLI->>CLI: "Core: Invoke-Generate (scripts/generate_3d.py)"
    CLI->>UE5: "UE5.Build.Invoke($ctx) (UBT Build.bat -WaitMutex)"
    CLI->>FS: "DELETE Assets/import_report.json (事前失効処理)"
    CLI->>UE5: "UE5.Import.Invoke($ctx) (UnrealEditor-Cmd -run=pythonscript)"
    UE5->>UEImp: "exec adapters/ue5/ue_import_assets.py"
    UEImp->>FS: "READ Assets/assets_manifest.json (via core/manifest.py, allowed_root=/Game/)"
    UEImp->>FS: "WRITE /Game/Generated/... & Assets/import_report.json (engine='ue5', 原子的置換)"
    UEImp-->>UE5: "exit 0"
    UE5-->>CLI: "return"
    CLI->>FS: "READ & VALIDATE Assets/import_report.json (total > 0 && failed == 0)"
    CLI-->>User: "Command 'all' completed successfully (exit 0)"
```

---

### シーケンス 4: アセット採用フロー (`adopt [-NoImport]`)

```mermaid
sequenceDiagram
    actor User
    participant CLI as "game_pipeline.ps1"
    participant Cand as "scripts/manage_candidates.py"
    participant Loader as "core/adapter_loader.ps1"
    participant Adapter as "Selected Adapter Obj"
    participant FS as "File System"

    User->>CLI: "game_pipeline.ps1 adopt -Project <dir> -Id char_player -Variant v2 [-NoImport]"
    CLI->>Cand: "exec pyExe scripts/manage_candidates.py adopt --project <dir> --id char_player --variant v2"
    Cand->>FS: "COPY candidate -> Assets/Generated/char_player.glb (or Rigged/)"
    Cand-->>CLI: "exit code 0"

    alt "-NoImport 指定"
        Note over CLI: "EngineResolution / Adapter ロードを一切行わずに正常終了"
        CLI-->>User: "Command 'adopt' completed successfully (exit 0)"
    else "-NoImport 未指定"
        CLI->>Loader: "Resolve-EngineAdapter"
        Loader-->>CLI: "Selected Adapter Obj"
        CLI->>CLI: "$ctx.Params.Only = $Id (採用アセット単体のみインポート対象化)"
        CLI->>FS: "DELETE Assets/import_report.json (事前失効処理)"
        CLI->>Adapter: "Adapter.Import.Invoke($ctx)"
        Adapter->>FS: "Import asset & atomic WRITE Assets/import_report.json"
        Adapter-->>CLI: "return"
        CLI->>FS: "READ & VALIDATE Assets/import_report.json"
        CLI-->>User: "Command 'adopt' completed successfully (exit 0)"
    end
```
