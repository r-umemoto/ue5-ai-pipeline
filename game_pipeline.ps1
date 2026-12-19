<#
.SYNOPSIS
  Engine-agnostic Game AI development pipeline CLI.

.EXAMPLE
  .\game_pipeline.ps1 init -Project "D:\workspace\my-unity-game" -Engine unity -Name MyUnityGame
  .\game_pipeline.ps1 generate -Project "D:\workspace\my-unity-game" -Provider procedural
  .\game_pipeline.ps1 import -Project "D:\workspace\my-unity-game" -Engine auto
#>
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet("init", "refs", "generate", "paint", "rig", "build", "import", "map", "test", "all", "candidates", "adopt")]
    [string]$Command,

    [Parameter(Mandatory = $true)]
    [string]$Project,

    [string]$Engine = "auto",

    [string]$Name,

    [string]$MapName = "MainArena",

    [string]$Filter,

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

    [string]$EngineExe,

    [string]$UeRoot,

    [string]$UnityExe,

    [int]$TimeoutSeconds = 0
)

$ErrorActionPreference = "Stop"
$PipelineRoot = Split-Path -Parent $MyInvocation.MyCommand.Path

# Load Core utilities & Adapter Contract (100% engine-agnostic)
. (Join-Path $PipelineRoot "core\env.ps1")
. (Join-Path $PipelineRoot "core\python_resolver.ps1")
. (Join-Path $PipelineRoot "adapters\adapter_contract.ps1")
. (Join-Path $PipelineRoot "core\adapter_loader.ps1")

$dotEnv = Load-DotEnv -EnvPath (Join-Path $PipelineRoot ".env")

# --- Phase: CliParsing validation ---
if ($Command -eq "init" -and $Engine -ieq "auto") {
    throw "ValidationError: Command 'init' requires an explicit -Engine <name> (cannot use -Engine auto on a new directory)."
}
if (($Command -eq "candidates" -or $Command -eq "adopt") -and -not $Id) {
    throw "ValidationError: Command '$Command' requires -Id <asset_id>."
}

function Invoke-CoreProcess {
    param(
        [Parameter(Mandatory = $true)]
        [string]$FilePath,

        [string[]]$Arguments = @(),

        [int]$DefaultTimeout = 600,

        [string]$StepLabel = "Core command"
    )

    $effectiveTimeout = if ($TimeoutSeconds -gt 0) { $TimeoutSeconds } else { $DefaultTimeout }
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $FilePath
    $psi.UseShellExecute = $false
    if ($psi.PSObject.Properties.Name -contains "ArgumentList") {
        foreach ($arg in $Arguments) {
            [void]$psi.ArgumentList.Add([string]$arg)
        }
    } else {
        $escaped = $Arguments | ForEach-Object {
            $s = [string]$_
            if ($s -match '[\s"]') { '"' + ($s -replace '"', '\"') + '"' } else { $s }
        }
        $psi.Arguments = ($escaped -join " ")
    }

    $proc = [System.Diagnostics.Process]::Start($psi)
    $timeoutMs = [Math]::Max(1, $effectiveTimeout) * 1000
    if (-not $proc.WaitForExit($timeoutMs)) {
        try {
            & taskkill /PID $proc.Id /T /F 2>$null | Out-Null
        } catch {
            try { $proc.Kill() } catch {}
        }
        throw "TimeoutError: $StepLabel exceeded timeout of ${effectiveTimeout}s."
    }

    if ($proc.ExitCode -ne 0) {
        throw "$StepLabel failed (exit code $($proc.ExitCode))."
    }
}

function Get-CorePythonOrThrow {
    param([switch]$RequireVenv)
    $py = Resolve-CorePython -PipelineRoot $PipelineRoot -RequireVenv:$RequireVenv
    if (-not $py) {
        throw "CoreToolMissing: Python executable not found (.venv-3d or PATH python/py -3)."
    }
    return $py
}

function Resolve-BlenderExe {
    $cmd = Get-Command blender -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $dirs = Get-ChildItem "C:\Program Files\Blender Foundation" -Directory -ErrorAction SilentlyContinue | Sort-Object Name -Descending
    foreach ($d in $dirs) {
        $exe = Join-Path $d.FullName "blender.exe"
        if (Test-Path -LiteralPath $exe) { return $exe }
    }
    throw "CoreToolMissing: Blender not found. Install via: winget install --id BlenderFoundation.Blender -e"
}

function New-AdapterContext {
    param(
        [Parameter(Mandatory = $true)]
        [string]$ProjectDirPath,

        [string]$OverrideOnly = $null
    )

    $effectiveOnly = if ($OverrideOnly) { $OverrideOnly } else { $Only }
    $pyExe = Resolve-CorePython -PipelineRoot $PipelineRoot

    return @{
        PipelineRoot = $PipelineRoot
        ProjectDir   = $ProjectDirPath
        DotEnv       = $dotEnv
        PythonExe    = $pyExe
        Params       = @{
            Name           = $Name
            MapName        = $MapName
            Configuration  = $Configuration
            Filter         = $Filter
            File           = $File
            Force          = [bool]$Force
            Only           = $effectiveOnly
            EngineExe      = $EngineExe
            UeRoot         = $UeRoot
            UnityExe       = $UnityExe
            TimeoutSeconds = $TimeoutSeconds
        }
    }
}

function Invoke-ImportWithContract {
    param(
        [Parameter(Mandatory = $true)]
        $Adapter,

        [Parameter(Mandatory = $true)]
        [hashtable]$Context
    )

    # ImportPrep: Invalidate stale import_report.json and .tmp before invoking Adapter.Import
    $reportPath = Join-Path $Context.ProjectDir "Assets\import_report.json"
    $reportTmp = "$reportPath.tmp"
    if (Test-Path -LiteralPath $reportPath) {
        Remove-Item -LiteralPath $reportPath -Force
    }
    if (Test-Path -LiteralPath $reportTmp) {
        Remove-Item -LiteralPath $reportTmp -Force
    }

    & $Adapter.Import $Context

    $report = Assert-ImportReport -ReportPath $reportPath
    Write-Host "[game-pipeline] Import report ($($report.engine)): $($report.imported_count)/$($report.total_count) assets imported."
}

# --- Core-only command handlers ---

function Invoke-CoreGenerate {
    param([string]$ProjectDirPath)
    Write-Host "`n=== Generating 3D Assets (provider: $Provider) ==="
    $genScript = Join-Path $PipelineRoot "scripts\generate_3d.py"
    if ($dotEnv.ContainsKey("LOCAL_3D_AI_URL") -and -not $env:LOCAL_3D_AI_URL) {
        $env:LOCAL_3D_AI_URL = $dotEnv["LOCAL_3D_AI_URL"]
    }
    $pyExe = Get-CorePythonOrThrow
    $genArgs = @($genScript, "--project", $ProjectDirPath, "--provider", $Provider)
    if ($Only) { $genArgs += @("--only", $Only) }
    Invoke-CoreProcess -FilePath $pyExe -Arguments $genArgs -DefaultTimeout 600 -StepLabel "3D asset generation"
}

function Invoke-CoreRefs {
    param([string]$ProjectDirPath)
    Write-Host "`n=== Generating Local Studio Reference Images (SDXL-Turbo) ==="
    $script = Join-Path $PipelineRoot "scripts\generate_ref_images.py"
    $venvPy = Get-CorePythonOrThrow -RequireVenv
    $env:HF_HOME = Join-Path $PipelineRoot ".cache\huggingface"
    New-Item -ItemType Directory -Path $env:HF_HOME -Force | Out-Null

    $refArgs = @($script, "--project", $ProjectDirPath)
    if ($Only)  { $refArgs += @("--only", $Only) }
    if ($Force) { $refArgs += "--force" }
    Invoke-CoreProcess -FilePath $venvPy -Arguments $refArgs -DefaultTimeout 600 -StepLabel "Reference image generation"
}

function Invoke-CorePaint {
    param([string]$ProjectDirPath)
    Write-Host "`n=== Painting Full-Color PBR Textures (Hunyuan3D-2 Paint, CPU Offload) ==="
    $script = Join-Path $PipelineRoot "scripts\paint_3d.py"
    $venvPy = Get-CorePythonOrThrow -RequireVenv
    $cacheDir = Join-Path $PipelineRoot ".cache"
    $env:HF_HOME = Join-Path $cacheDir "huggingface"
    $env:U2NET_HOME = Join-Path $cacheDir "u2net"
    $env:HY3DGEN_MODELS = Join-Path $cacheDir "hy3dgen"
    New-Item -ItemType Directory -Path $env:HF_HOME, $env:U2NET_HOME, $env:HY3DGEN_MODELS -Force | Out-Null

    $paintArgs = @($script, "--project", $ProjectDirPath)
    if ($Only) { $paintArgs += @("--only", $Only) }
    Invoke-CoreProcess -FilePath $venvPy -Arguments $paintArgs -DefaultTimeout 600 -StepLabel "3D texture painting"
}

function Invoke-CoreRig {
    param([string]$ProjectDirPath)
    Write-Host "`n=== Auto-Rigging & Baking Idle/Run Animations (Headless Blender) ==="
    $blenderExe = Resolve-BlenderExe
    $rigScript = Join-Path $PipelineRoot "scripts\blender_autorig.py"
    $manifestPath = Join-Path $ProjectDirPath "Assets\assets_manifest.json"
    if (-not (Test-Path -LiteralPath $manifestPath)) {
        throw "ValidationError: Manifest not found: $manifestPath"
    }

    $manifest = Get-Content -LiteralPath $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $targets = @($manifest.assets | Where-Object {
        if ($Only) { $_.id -eq $Only } else { ($_.category -ieq "Character") -or ($_.rig -eq $true) }
    })
    if ($targets.Count -eq 0) {
        throw "ValidationError: No character/riggable assets matched."
    }

    foreach ($asset in $targets) {
        $aid = $asset.id
        $inGlb = Join-Path $ProjectDirPath "Assets\Generated\$aid.glb"
        $outGlb = Join-Path $ProjectDirPath "Assets\Rigged\$aid\$aid.glb"
        if (-not (Test-Path -LiteralPath $inGlb)) {
            throw "Input mesh missing: $inGlb"
        }
        Write-Host "[game-pipeline] Rigging '$aid' with $blenderExe ..."
        $rigArgs = @(
            "--background", "--factory-startup", "--python-exit-code", "1",
            "--python", $rigScript, "--", "--input", $inGlb, "--output", $outGlb
        )
        if ($asset.PSObject.Properties.Name -contains "rig_profile" -and $asset.rig_profile) {
            $rigArgs += @("--profile", [string]$asset.rig_profile)
        }
        Invoke-CoreProcess -FilePath $blenderExe -Arguments $rigArgs -DefaultTimeout 600 -StepLabel "Blender auto-rigging for '$aid'"
    }
}

function Invoke-CoreCandidates {
    param([string]$ProjectDirPath)
    Write-Host "`n=== Generating $Count Candidates for '$Id' (provider: $Provider) ==="
    $script = Join-Path $PipelineRoot "scripts\manage_candidates.py"
    if ($dotEnv.ContainsKey("LOCAL_3D_AI_URL") -and -not $env:LOCAL_3D_AI_URL) {
        $env:LOCAL_3D_AI_URL = $dotEnv["LOCAL_3D_AI_URL"]
    }
    $pyExe = Get-CorePythonOrThrow
    Invoke-CoreProcess -FilePath $pyExe -Arguments @(
        $script, "candidates", "--project", $ProjectDirPath, "--id", $Id,
        "--count", "$Count", "--base-seed", "$BaseSeed", "--provider", $Provider
    ) -DefaultTimeout 600 -StepLabel "Candidate generation"
}

function Invoke-CoreAdopt {
    param([string]$ProjectDirPath)
    Write-Host "`n=== Adopting 3D Asset for '$Id' ==="
    $script = Join-Path $PipelineRoot "scripts\manage_candidates.py"
    $pyExe = Get-CorePythonOrThrow
    $adoptArgs = @($script, "adopt", "--project", $ProjectDirPath, "--id", $Id)
    if ($Variant) { $adoptArgs += @("--variant", $Variant) }
    if ($File)    { $adoptArgs += @("--file", $File) }
    if ($Rigged)  { $adoptArgs += "--rigged" }
    Invoke-CoreProcess -FilePath $pyExe -Arguments $adoptArgs -DefaultTimeout 600 -StepLabel "Asset adoption"
}

# --- Command Routing ---

if ($Command -eq "init") {
    $targetDir = [System.IO.Path]::GetFullPath($Project)
    $adapter = Resolve-EngineAdapter -PipelineRoot $PipelineRoot -Engine $Engine -ProjectDir $targetDir
    $ctx = New-AdapterContext -ProjectDirPath $targetDir
    & $adapter.Init $ctx
    Write-Host "`n[game-pipeline] Command 'init' ($($adapter.Name)) completed successfully."
    exit 0
}

if (-not (Test-Path -LiteralPath $Project)) {
    throw "ValidationError: Project directory does not exist: $Project"
}
$projectDir = (Resolve-Path -LiteralPath $Project).Path

switch ($Command) {
    "refs"       { Invoke-CoreRefs -ProjectDirPath $projectDir }
    "generate"   { Invoke-CoreGenerate -ProjectDirPath $projectDir }
    "paint"      { Invoke-CorePaint -ProjectDirPath $projectDir }
    "rig"        { Invoke-CoreRig -ProjectDirPath $projectDir }
    "candidates" { Invoke-CoreCandidates -ProjectDirPath $projectDir }

    "adopt" {
        Invoke-CoreAdopt -ProjectDirPath $projectDir
        if (-not $NoImport) {
            $adapter = Resolve-EngineAdapter -PipelineRoot $PipelineRoot -Engine $Engine -ProjectDir $projectDir
            $ctx = New-AdapterContext -ProjectDirPath $projectDir -OverrideOnly $Id
            Invoke-ImportWithContract -Adapter $adapter -Context $ctx
        }
    }

    "build" {
        $adapter = Resolve-EngineAdapter -PipelineRoot $PipelineRoot -Engine $Engine -ProjectDir $projectDir
        $ctx = New-AdapterContext -ProjectDirPath $projectDir
        & $adapter.Build $ctx
    }

    "import" {
        $adapter = Resolve-EngineAdapter -PipelineRoot $PipelineRoot -Engine $Engine -ProjectDir $projectDir
        $ctx = New-AdapterContext -ProjectDirPath $projectDir
        Invoke-ImportWithContract -Adapter $adapter -Context $ctx
    }

    "map" {
        $adapter = Resolve-EngineAdapter -PipelineRoot $PipelineRoot -Engine $Engine -ProjectDir $projectDir
        $ctx = New-AdapterContext -ProjectDirPath $projectDir
        & $adapter.Map $ctx
    }

    "test" {
        $adapter = Resolve-EngineAdapter -PipelineRoot $PipelineRoot -Engine $Engine -ProjectDir $projectDir
        $ctx = New-AdapterContext -ProjectDirPath $projectDir
        & $adapter.Test $ctx
    }

    "all" {
        $adapter = Resolve-EngineAdapter -PipelineRoot $PipelineRoot -Engine $Engine -ProjectDir $projectDir
        Invoke-CoreGenerate -ProjectDirPath $projectDir
        $ctx = New-AdapterContext -ProjectDirPath $projectDir
        & $adapter.Build $ctx
        Invoke-ImportWithContract -Adapter $adapter -Context $ctx
    }
}

Write-Host "`n[game-pipeline] Command '$Command' completed successfully."
