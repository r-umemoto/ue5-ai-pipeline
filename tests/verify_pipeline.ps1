<#
.SYNOPSIS
  Mechanical verification suite for engine-agnostic-pipeline (Phase 7).
  Runs unit tests, static isolation checks, contract checks, and E2E scenarios.
#>
$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$GamePipeline = Join-Path $RepoRoot "game_pipeline.ps1"
$UePipeline = Join-Path $RepoRoot "ue_pipeline.ps1"

. (Join-Path $RepoRoot "core\python_resolver.ps1")
. (Join-Path $RepoRoot "core\adapter_loader.ps1")

$pyExe = Resolve-CorePython -PipelineRoot $RepoRoot
if (-not $pyExe) {
    throw "No Python executable found for verification."
}

$tmpRoot = Join-Path ([System.IO.Path]::GetTempPath()) ("game_pipeline_verify_" + [Guid]::NewGuid().ToString("N").Substring(0, 8))
New-Item -ItemType Directory -Path $tmpRoot -Force | Out-Null

function Assert-True {
    param([bool]$Condition, [string]$Message)
    if (-not $Condition) {
        throw "ASSERTION FAILED: $Message"
    }
    Write-Host "  [PASS] $Message"
}

try {
    Write-Host "============================================================"
    Write-Host " [1/5] Unit Tests: tests/test_manifest.py"
    Write-Host "============================================================"
    & $pyExe -m unittest (Join-Path $RepoRoot "tests\test_manifest.py") -v
    if ($LASTEXITCODE -ne 0) { throw "test_manifest.py failed (exit code $LASTEXITCODE)" }
    Write-Host "  [PASS] All manifest unit tests passed."

    Write-Host "`n============================================================"
    Write-Host " [2/5] Static Core Isolation & Adapter Contract Checks"
    Write-Host "============================================================"
    $coreFiles = @(
        (Join-Path $RepoRoot "core\env.ps1"),
        (Join-Path $RepoRoot "core\python_resolver.ps1"),
        (Join-Path $RepoRoot "core\adapter_loader.ps1"),
        (Join-Path $RepoRoot "core\manifest.py")
    )
    $coreScriptFiles = @(
        (Join-Path $RepoRoot "scripts\generate_3d.py"),
        (Join-Path $RepoRoot "scripts\generate_ref_images.py"),
        (Join-Path $RepoRoot "scripts\paint_3d.py"),
        (Join-Path $RepoRoot "scripts\blender_autorig.py"),
        (Join-Path $RepoRoot "scripts\manage_candidates.py")
    )

    $engineForbiddenPattern = 'UE_ROOT|UNITY_EXE|UnrealEditor|import unreal'
    $hitsEngine = @(Select-String -Path ($coreFiles + $coreScriptFiles) -Pattern $engineForbiddenPattern)
    Assert-True ($hitsEngine.Count -eq 0) "Zero UE_ROOT/UNITY_EXE/UnrealEditor/import unreal references in Core layer (found: $($hitsEngine.Count))"

    $pathForbiddenPattern = '/Game/Generated|Assets/Generated'
    $hitsPath = @(Select-String -Path $coreFiles -Pattern $pathForbiddenPattern)
    Assert-True ($hitsPath.Count -eq 0) "Zero /Game/Generated or Assets/Generated constants in core/ (found: $($hitsPath.Count))"

    $adapters = @(Get-AvailableAdapters -PipelineRoot $RepoRoot)
    $adapterNames = @($adapters | ForEach-Object { $_.Name })
    Assert-True (($adapterNames -contains "ue5") -and ($adapterNames -contains "unity")) "Discovered & contract-validated adapters: $($adapterNames -join ', ')"

    # Verify UE5 template uses dynamic tokens instead of hardcoded 5.6 / Unreal5_6
    $ueTplDir = Join-Path $RepoRoot "adapters\ue5\templates\cpp-base"
    $uprojTpl = Get-Content -LiteralPath (Join-Path $ueTplDir "__PROJECT_NAME__.uproject") -Raw
    $tgtTpl = Get-Content -LiteralPath (Join-Path $ueTplDir "Source\__PROJECT_NAME__.Target.cs") -Raw
    $edTgtTpl = Get-Content -LiteralPath (Join-Path $ueTplDir "Source\__PROJECT_NAME__Editor.Target.cs") -Raw
    Assert-True ($uprojTpl -match '\{\{UE_VERSION\}\}' -and $uprojTpl -notmatch '"5\.6"') "UE5 .uproject template uses {{UE_VERSION}} token"
    Assert-True ($tgtTpl -match '\{\{UE_INCLUDE_ORDER\}\}' -and $tgtTpl -notmatch 'Unreal5_6') "UE5 Target.cs template uses {{UE_INCLUDE_ORDER}} token"
    Assert-True ($edTgtTpl -match '\{\{UE_INCLUDE_ORDER\}\}' -and $edTgtTpl -notmatch 'Unreal5_6') "UE5 Editor.Target.cs template uses {{UE_INCLUDE_ORDER}} token"

    Write-Host "`n============================================================"
    Write-Host " [3/5] E2E Scenario 1: UE5 init dynamic version detection"
    Write-Host "============================================================"
    $ue57Dir = Join-Path $tmpRoot "ue5-ver57"
    & $GamePipeline init -Project $ue57Dir -Engine ue5 -Name Demo57 -UeRoot "D:\FakeEpic\UE_5.7"
    $uproj57 = Get-Content -LiteralPath (Join-Path $ue57Dir "Demo57.uproject") -Raw
    $tgt57 = Get-Content -LiteralPath (Join-Path $ue57Dir "Source\Demo57.Target.cs") -Raw
    Assert-True ($uproj57 -match '"EngineAssociation":\s*"5\.7"') "UE_5.7 UeRoot expands EngineAssociation to 5.7"
    Assert-True ($tgt57 -match 'EngineIncludeOrderVersion\.Unreal5_7') "UE_5.7 UeRoot expands IncludeOrderVersion to Unreal5_7"
    $unreplaced57 = @(Get-ChildItem -LiteralPath $ue57Dir -Recurse -File | Select-String -Pattern '\{\{[A-Z0-9_]+\}\}')
    Assert-True ($unreplaced57.Count -eq 0) "Zero unreplaced {{...}} tokens in UE_5.7 scaffolded project"

    $ueFallbackDir = Join-Path $tmpRoot "ue5-fallback"
    & $GamePipeline init -Project $ueFallbackDir -Engine ue5 -Name DemoFallback -UeRoot "D:\FakeEpic\CustomBuild"
    $uprojFb = Get-Content -LiteralPath (Join-Path $ueFallbackDir "DemoFallback.uproject") -Raw
    $tgtFb = Get-Content -LiteralPath (Join-Path $ueFallbackDir "Source\DemoFallback.Target.cs") -Raw
    Assert-True ($uprojFb -match '"EngineAssociation":\s*"5\.6"') "Unmatched UeRoot falls back EngineAssociation to 5.6"
    Assert-True ($tgtFb -match 'EngineIncludeOrderVersion\.Unreal5_6') "Unmatched UeRoot falls back IncludeOrderVersion to Unreal5_6"

    # Negative test: init -Engine auto must fail
    $autoInitFailed = $false
    try {
        & $GamePipeline init -Project (Join-Path $tmpRoot "auto-init-fail") -Engine auto -Name BadAuto
    } catch {
        if ($_.Exception.Message -match "ValidationError") {
            $autoInitFailed = $true
        }
    }
    Assert-True $autoInitFailed "init -Engine auto rejected with ValidationError"

    Write-Host "`n============================================================"
    Write-Host " [4/5] E2E Scenario 2: Unity init + generate + auto import (UE-free)"
    Write-Host "============================================================"
    $prevUeRoot = $env:UE_ROOT
    try {
        $env:UE_ROOT = ""
        $unityDir = Join-Path $tmpRoot "unity-smoke"
        & $GamePipeline init -Project $unityDir -Engine unity -Name UnitySmokeTest
        Assert-True (Test-Path -LiteralPath (Join-Path $unityDir "ProjectSettings\ProjectVersion.txt")) "Unity project scaffolded ProjectVersion.txt"
        Assert-True (Test-Path -LiteralPath (Join-Path $unityDir "Assets\assets_manifest.json")) "Unity project scaffolded v2 assets_manifest.json"

        & $GamePipeline generate -Project $unityDir -Provider procedural
        Assert-True (Test-Path -LiteralPath (Join-Path $unityDir "Assets\Generated\char_player.glb")) "Core procedural generate produced char_player.glb without UE"
        Assert-True (Test-Path -LiteralPath (Join-Path $unityDir "Assets\Generated\prop_obstacle.glb")) "Core procedural generate produced prop_obstacle.glb without UE"

        # Add a companion texture and a decoy texture belonging to another asset
        [System.IO.File]::WriteAllBytes((Join-Path $unityDir "Assets\Generated\char_player_albedo.png"), [byte[]]@(137,80,78,71))
        [System.IO.File]::WriteAllBytes((Join-Path $unityDir "Assets\Generated\prop_obstacle.png"), [byte[]]@(137,80,78,71))

        & $GamePipeline import -Project $unityDir -Engine auto
        $reportPath = Join-Path $unityDir "Assets\import_report.json"
        $report = Get-Content -LiteralPath $reportPath -Raw | ConvertFrom-Json
        Assert-True ($report.engine -eq "unity") "import_report.json engine == 'unity' (auto-detected)"
        Assert-True ($report.total_count -eq 2 -and $report.imported_count -eq 2 -and $report.failed_count -eq 0) "import_report.json 2/2 imported, 0 failed"
        Assert-True (@($report.results).Count -eq 2) "import_report.json results.Count == total_count"
        Assert-True (Test-Path -LiteralPath (Join-Path $unityDir "Assets\Generated\Characters\char_player\char_player.glb")) "char_player.glb staged & swapped into Assets/Generated/Characters/char_player/"
        Assert-True (Test-Path -LiteralPath (Join-Path $unityDir "Assets\Generated\Characters\char_player\char_player_albedo.png")) "Companion texture char_player_albedo.png copied"
        Assert-True (-not (Test-Path -LiteralPath (Join-Path $unityDir "Assets\Generated\Characters\char_player\prop_obstacle.png"))) "Other asset texture NOT copied into char_player/"

        # Verify no leftover staging or backup dirs
        $leftovers = @(Get-ChildItem -LiteralPath (Join-Path $unityDir "Assets\Generated") -Recurse -Directory -Force | Where-Object {
            $_.Name -like "*.staging.*" -or $_.Name -like "*.backup.*"
        })
        Assert-True ($leftovers.Count -eq 0) "Zero leftover .staging.* or .backup.* directories"

        # Verify static_glb -> rigged_fbx upgrade cleans orphaned .glb
        $riggedCharDir = Join-Path $unityDir "Assets\Rigged\char_player"
        New-Item -ItemType Directory -Path $riggedCharDir -Force | Out-Null
        [System.IO.File]::WriteAllBytes((Join-Path $riggedCharDir "char_player.fbx"), [byte[]]@(75,97,121,100,97,114,97))
        & $GamePipeline import -Project $unityDir -Engine auto -Only char_player
        $reportOnly = Get-Content -LiteralPath $reportPath -Raw | ConvertFrom-Json
        Assert-True ($reportOnly.total_count -eq 1 -and $reportOnly.imported_count -eq 1 -and @($reportOnly.results)[0].id -eq "char_player") "-Only char_player imported strictly 1/1 asset (char_player)"
        Assert-True (Test-Path -LiteralPath (Join-Path $unityDir "Assets\Generated\Characters\char_player\char_player.fbx")) "rigged_fbx imported on upgrade"
        Assert-True (-not (Test-Path -LiteralPath (Join-Path $unityDir "Assets\Generated\Characters\char_player\char_player.glb"))) "Old static_glb removed cleanly on rigged_fbx upgrade (no orphan)"

        # Negative test: Unity map must fail with NotSupportedError
        $unityMapRejected = $false
        try {
            & $GamePipeline map -Project $unityDir -Engine auto
        } catch {
            if ($_.Exception.Message -match "NotSupportedError") {
                $unityMapRejected = $true
            }
        }
        Assert-True $unityMapRejected "Unity map command rejected with NotSupportedError"
    } finally {
        $env:UE_ROOT = $prevUeRoot
    }

    Write-Host "`n============================================================"
    Write-Host " [5/5] E2E Scenario 3: ue_pipeline.ps1 backward compatibility"
    Write-Host "============================================================"
    $ueWrapDir = Join-Path $tmpRoot "ue5-wrap-test"
    & $UePipeline init -Project $ueWrapDir -Name WrapTest -UeRoot "D:\FakeEpic\UE_5.6"
    Assert-True (Test-Path -LiteralPath (Join-Path $ueWrapDir "WrapTest.uproject")) "ue_pipeline.ps1 delegates init to game_pipeline.ps1 -Engine ue5"

    $monsterEaterDir = "D:\workspace\ue5-monster-eater"
    if (Test-Path -LiteralPath $monsterEaterDir) {
        $detected = Resolve-EngineAdapter -PipelineRoot $RepoRoot -Engine "auto" -ProjectDir $monsterEaterDir
        Assert-True ($detected.Name -eq "ue5") "Auto-detection identifies D:\workspace\ue5-monster-eater as 'ue5'"

        $meOut = & $pyExe (Join-Path $RepoRoot "core\manifest.py") resolve `
            --project $monsterEaterDir --engine ue5 `
            --base-prefix "/Game/Generated" --override-key "ue_path" --legacy-key "ue_path" --allowed-root "/Game/"
        if ($LASTEXITCODE -ne 0) { throw "Failed resolving v1 manifest for ue5-monster-eater" }
        $meJson = ($meOut -join [Environment]::NewLine) | ConvertFrom-Json
        Assert-True ($meJson.schema_version -eq 1 -and @($meJson.targets).Count -gt 0) "v1 manifest in ue5-monster-eater resolved cleanly ($($meJson.targets.Count) assets)"
    } else {
        Write-Host "  [SKIP] D:\workspace\ue5-monster-eater not present on this machine."
    }

    Write-Host "`n============================================================"
    Write-Host " ALL MECHANICAL VERIFICATIONS PASSED (EXIT 0)"
    Write-Host "============================================================"
    exit 0
} finally {
    if (Test-Path -LiteralPath $tmpRoot) {
        Remove-Item -LiteralPath $tmpRoot -Recurse -Force -ErrorAction SilentlyContinue
    }
}
