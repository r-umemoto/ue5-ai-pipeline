<#
.SYNOPSIS
  Game-agnostic UE5 AI development pipeline CLI.

.EXAMPLE
  .\ue_pipeline.ps1 all -Project "D:\workspace\ue5-onigokko"
#>
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet("refs", "generate", "paint", "rig", "build", "import", "all", "candidates", "adopt")]
    [string]$Command,

    [Parameter(Mandatory = $true)]
    [string]$Project,

    [ValidateSet("procedural", "local_http")]
    [string]$Provider = "procedural",

    [ValidateSet("Development", "DebugGame", "Shipping")]
    [string]$Configuration = "Development",

    [string]$Only,

    [string]$Id,

    [int]$Count = 3,

    [int]$BaseSeed = 1000,

    [string]$Variant,

    [string]$File,

    [switch]$Rigged,

    [switch]$NoImport,

    [switch]$Force,

    [string]$UeRoot
)

$ErrorActionPreference = "Stop"
$PipelineRoot = Split-Path -Parent $MyInvocation.MyCommand.Path

function Load-DotEnv {
    param([string]$EnvPath)
    $map = @{}
    if (Test-Path -LiteralPath $EnvPath) {
        foreach ($line in Get-Content -LiteralPath $EnvPath) {
            $t = $line.Trim()
            if ($t -eq "" -or $t.StartsWith("#")) { continue }
            $idx = $t.IndexOf("=")
            if ($idx -gt 0) {
                $k = $t.Substring(0, $idx).Trim()
                $v = $t.Substring($idx + 1).Trim().Trim('"').Trim("'")
                $map[$k] = $v
            }
        }
    }
    return $map
}

function Resolve-UeRoot {
    param([string]$Explicit, [hashtable]$DotEnv)
    if ($Explicit -and (Test-Path -LiteralPath $Explicit)) { return $Explicit }
    if ($env:UE_ROOT -and (Test-Path -LiteralPath $env:UE_ROOT)) { return $env:UE_ROOT }
    if ($DotEnv.ContainsKey("UE_ROOT") -and (Test-Path -LiteralPath $DotEnv["UE_ROOT"])) { return $DotEnv["UE_ROOT"] }

    foreach ($cand in @(
        "C:\Program Files\Epic Games\UE_5.6",
        "D:\Epic Games\UE_5.6",
        "C:\Program Files\Epic Games\UE_5.5"
    )) {
        if (Test-Path -LiteralPath $cand) { return $cand }
    }
    throw "Could not locate Unreal Engine installation. Set UE_ROOT environment variable or create .env from .env.example."
}

$dotEnv = Load-DotEnv -EnvPath (Join-Path $PipelineRoot ".env")
$ueDir = Resolve-UeRoot -Explicit $UeRoot -DotEnv $dotEnv
$projectDir = (Resolve-Path -LiteralPath $Project).Path
$uprojectFiles = @(Get-ChildItem -LiteralPath $projectDir -Filter "*.uproject" -File)
if ($uprojectFiles.Count -eq 0) {
    throw "No .uproject file found in $projectDir"
}
$uprojectFile = $uprojectFiles[0].FullName
$projectName = [System.IO.Path]::GetFileNameWithoutExtension($uprojectFile)

$uePython = Join-Path $ueDir "Engine\Binaries\ThirdParty\Python3\Win64\python.exe"
$ueBuildBat = Join-Path $ueDir "Engine\Build\BatchFiles\Build.bat"
$ueEditorCmd = Join-Path $ueDir "Engine\Binaries\Win64\UnrealEditor-Cmd.exe"

Write-Host "[ue-pipeline] UE_ROOT : $ueDir"
Write-Host "[ue-pipeline] Project : $uprojectFile ($projectName)"

function Invoke-Generate {
    Write-Host "`n=== [1/3] Generating 3D Assets (provider: $Provider) ==="
    $genScript = Join-Path $PipelineRoot "scripts\generate_3d.py"
    if ($dotEnv.ContainsKey("LOCAL_3D_AI_URL") -and -not $env:LOCAL_3D_AI_URL) {
        $env:LOCAL_3D_AI_URL = $dotEnv["LOCAL_3D_AI_URL"]
    }
    $pyExe = $uePython
    $venvPy = Join-Path $PipelineRoot ".venv-3d\Scripts\python.exe"
    if ($Provider -eq "local_http" -and (Test-Path -LiteralPath $venvPy)) {
        $pyExe = $venvPy
    }
    $genArgs = @($genScript, "--project", $projectDir, "--provider", $Provider)
    if ($Only) { $genArgs += @("--only", $Only) }
    & $pyExe @genArgs
    if ($LASTEXITCODE -ne 0) { throw "3D asset generation failed (exit code $LASTEXITCODE)." }
}

function Invoke-Build {
    Write-Host "`n=== [2/3] Building UE5 C++ Target (${projectName}Editor Win64 $Configuration) ==="
    & $ueBuildBat "${projectName}Editor" Win64 $Configuration "-Project=$uprojectFile" -WaitMutex -FromMsBuild
    if ($LASTEXITCODE -ne 0) { throw "UE5 C++ build failed (exit code $LASTEXITCODE)." }
}

function Invoke-Import {
    Write-Host "`n=== [3/3] Importing Generated Assets into UE5 (Headless Python) ==="
    $impScript = Join-Path $PipelineRoot "scripts\ue_import_assets.py"
    $env:UE_PIPELINE_PROJECT_DIR = $projectDir
    & $ueEditorCmd $uprojectFile -run=pythonscript "-script=$impScript" -unattended -nop4 -nosplash -NullRHI
    if ($LASTEXITCODE -ne 0) { throw "UE5 Python asset import failed (exit code $LASTEXITCODE)." }

    $reportPath = Join-Path $projectDir "Assets\import_report.json"
    if (-not (Test-Path -LiteralPath $reportPath)) {
        throw "Import finished without producing $reportPath"
    }
    $report = Get-Content -LiteralPath $reportPath -Raw | ConvertFrom-Json
    Write-Host "[ue-pipeline] Import report: $($report.imported_count)/$($report.total_count) assets imported."
    if ($report.failed_count -gt 0) {
        throw "One or more assets failed to import. See $reportPath"
    }
}

function Invoke-Candidates {
    if (-not $Id) { throw "Command 'candidates' requires -Id <asset_id>." }
    Write-Host "`n=== Generating $Count Candidates for '$Id' (provider: $Provider) ==="
    $script = Join-Path $PipelineRoot "scripts\manage_candidates.py"
    if ($dotEnv.ContainsKey("LOCAL_3D_AI_URL") -and -not $env:LOCAL_3D_AI_URL) {
        $env:LOCAL_3D_AI_URL = $dotEnv["LOCAL_3D_AI_URL"]
    }
    $pyExe = $uePython
    $venvPy = Join-Path $PipelineRoot ".venv-3d\Scripts\python.exe"
    if (Test-Path -LiteralPath $venvPy) { $pyExe = $venvPy }

    & $pyExe $script candidates --project $projectDir --id $Id --count $Count --base-seed $BaseSeed --provider $Provider
    if ($LASTEXITCODE -ne 0) { throw "Candidate generation failed (exit code $LASTEXITCODE)." }
}

function Invoke-Adopt {
    if (-not $Id) { throw "Command 'adopt' requires -Id <asset_id>." }
    Write-Host "`n=== Adopting 3D Asset for '$Id' ==="
    $script = Join-Path $PipelineRoot "scripts\manage_candidates.py"
    $pyExe = $uePython
    $venvPy = Join-Path $PipelineRoot ".venv-3d\Scripts\python.exe"
    if (Test-Path -LiteralPath $venvPy) { $pyExe = $venvPy }

    $adoptArgs = @($script, "adopt", "--project", $projectDir, "--id", $Id)
    if ($Variant) { $adoptArgs += @("--variant", $Variant) }
    if ($File)    { $adoptArgs += @("--file", $File) }
    if ($Rigged)  { $adoptArgs += "--rigged" }
    & $pyExe @adoptArgs
    if ($LASTEXITCODE -ne 0) { throw "Asset adoption failed (exit code $LASTEXITCODE)." }

    if (-not $NoImport) {
        Invoke-Import
    }
}

function Invoke-Refs {
    Write-Host "`n=== Generating Local Studio Reference Images (SDXL-Turbo) ==="
    $script = Join-Path $PipelineRoot "scripts\generate_ref_images.py"
    $venvPy = Join-Path $PipelineRoot ".venv-3d\Scripts\python.exe"
    if (-not (Test-Path -LiteralPath $venvPy)) {
        throw "3D AI venv not found. Run .\scripts\setup_hunyuan3d.ps1 first."
    }
    $env:HF_HOME = Join-Path $PipelineRoot ".cache\huggingface"
    New-Item -ItemType Directory -Path $env:HF_HOME -Force | Out-Null

    $refArgs = @($script, "--project", $projectDir)
    if ($Only)  { $refArgs += @("--only", $Only) }
    if ($Force) { $refArgs += "--force" }
    & $venvPy @refArgs
    if ($LASTEXITCODE -ne 0) { throw "Reference image generation failed (exit code $LASTEXITCODE)." }
}

function Invoke-Paint {
    Write-Host "`n=== Painting Full-Color PBR Textures (Hunyuan3D-2 Paint, CPU Offload) ==="
    $script = Join-Path $PipelineRoot "scripts\paint_3d.py"
    $venvPy = Join-Path $PipelineRoot ".venv-3d\Scripts\python.exe"
    if (-not (Test-Path -LiteralPath $venvPy)) {
        throw "3D AI venv not found. Run .\scripts\setup_hunyuan3d.ps1 first."
    }
    $cacheDir = Join-Path $PipelineRoot ".cache"
    $env:HF_HOME = Join-Path $cacheDir "huggingface"
    $env:U2NET_HOME = Join-Path $cacheDir "u2net"
    $env:HY3DGEN_MODELS = Join-Path $cacheDir "hy3dgen"
    New-Item -ItemType Directory -Path $env:HF_HOME, $env:U2NET_HOME, $env:HY3DGEN_MODELS -Force | Out-Null

    $paintArgs = @($script, "--project", $projectDir)
    if ($Only) { $paintArgs += @("--only", $Only) }
    & $venvPy @paintArgs
    if ($LASTEXITCODE -ne 0) { throw "3D texture painting failed (exit code $LASTEXITCODE)." }
}

function Resolve-BlenderExe {
    $cmd = Get-Command blender -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $dirs = Get-ChildItem "C:\Program Files\Blender Foundation" -Directory -ErrorAction SilentlyContinue | Sort-Object Name -Descending
    foreach ($d in $dirs) {
        $exe = Join-Path $d.FullName "blender.exe"
        if (Test-Path -LiteralPath $exe) { return $exe }
    }
    throw "Blender not found. Install via: winget install --id BlenderFoundation.Blender -e"
}

function Invoke-Rig {
    Write-Host "`n=== Auto-Rigging & Baking Idle/Run Animations (Headless Blender) ==="
    $blenderExe = Resolve-BlenderExe
    $rigScript = Join-Path $PipelineRoot "scripts\blender_autorig.py"
    $manifestPath = Join-Path $projectDir "Assets\assets_manifest.json"
    if (-not (Test-Path -LiteralPath $manifestPath)) { throw "Manifest not found: $manifestPath" }

    $manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
    $targets = @($manifest.assets | Where-Object {
        if ($Only) { $_.id -eq $Only } else { ($_.category -ieq "Character") -or ($_.rig -eq $true) }
    })
    if ($targets.Count -eq 0) { throw "No character/riggable assets matched." }

    foreach ($asset in $targets) {
        $aid = $asset.id
        $inGlb = Join-Path $projectDir "Assets\Generated\$aid.glb"
        $outGlb = Join-Path $projectDir "Assets\Rigged\$aid\$aid.glb"
        if (-not (Test-Path -LiteralPath $inGlb)) { throw "Input mesh missing: $inGlb" }
        Write-Host "[ue-pipeline] Rigging '$aid' with $blenderExe ..."
        & $blenderExe --background --factory-startup --python-exit-code 1 --python $rigScript -- --input $inGlb --output $outGlb
        if ($LASTEXITCODE -ne 0) { throw "Blender auto-rigging failed for '$aid' (exit code $LASTEXITCODE)." }
    }
}

switch ($Command) {
    "refs"       { Invoke-Refs }
    "generate"   { Invoke-Generate }
    "paint"      { Invoke-Paint }
    "rig"        { Invoke-Rig }
    "build"      { Invoke-Build }
    "import"     { Invoke-Import }
    "candidates" { Invoke-Candidates }
    "adopt"      { Invoke-Adopt }
    "all" {
        Invoke-Generate
        Invoke-Build
        Invoke-Import
    }
}

Write-Host "`n[ue-pipeline] Command '$Command' completed successfully."
