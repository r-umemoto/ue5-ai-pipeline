<#
.SYNOPSIS
  Start the local free 3D generation AI HTTP server (Hunyuan3D-2mini) on CUDA.
  All HuggingFace and rembg model caches are kept inside <pipeline>\.cache\.
#>
param(
    [string]$BindHost = "127.0.0.1",
    [int]$Port = 8080,
    [string]$ModelPath = "tencent/Hunyuan3D-2mini",
    [switch]$EnableTex
)

$ErrorActionPreference = "Stop"
$PipelineRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$venvPy = Join-Path $PipelineRoot ".venv-3d\Scripts\python.exe"
$hyDir = Join-Path $PipelineRoot ".tools\Hunyuan3D-2"
$cacheDir = Join-Path $PipelineRoot ".cache"

if (-not (Test-Path -LiteralPath $venvPy)) {
    throw "3D AI venv not found. Run .\scripts\setup_hunyuan3d.ps1 first."
}

$env:HF_HOME = Join-Path $cacheDir "huggingface"
$env:U2NET_HOME = Join-Path $cacheDir "u2net"
$env:HY3DGEN_MODELS = Join-Path $cacheDir "hy3dgen"
New-Item -ItemType Directory -Path $env:HF_HOME, $env:U2NET_HOME, $env:HY3DGEN_MODELS -Force | Out-Null

$serverArgs = @(
    (Join-Path $hyDir "api_server.py"),
    "--host", $BindHost,
    "--port", "$Port",
    "--model_path", $ModelPath,
    "--device", "cuda"
)
if ($EnableTex) {
    $serverArgs += "--enable_tex"
}

Write-Host "[3d-server] Starting Hunyuan3D-2 API server at http://${BindHost}:${Port} (model: $ModelPath)"
Write-Host "[3d-server] Cache dir: $cacheDir"

Push-Location $hyDir
try {
    & $venvPy @serverArgs
} finally {
    Pop-Location
}
