<#
.SYNOPSIS
  Build Hunyuan3D-2 Paint C++/CUDA extensions (differentiable_renderer &
  custom_rasterizer) on Windows without installing a system-wide CUDA Toolkit.
  Uses an isolated micromamba CUDA 12.4 toolchain inside .tools\cuda124.
#>
param(
    [string]$CudaArch = "8.9"
)

$ErrorActionPreference = "Stop"
$PipelineRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$venvPy = Join-Path $PipelineRoot ".venv-3d\Scripts\python.exe"
$toolsDir = Join-Path $PipelineRoot ".tools"
$mmDir = Join-Path $toolsDir "micromamba"
$mmExe = Join-Path $mmDir "micromamba.exe"
$cudaHome = Join-Path $toolsDir "cuda124"
$hyDir = Join-Path $toolsDir "Hunyuan3D-2"

if (-not (Test-Path -LiteralPath $venvPy)) {
    throw "Run .\scripts\setup_hunyuan3d.ps1 first."
}

# Locate official Python 3.11 headers/libs (UE bundled Python strips Python.h)
$py311Candidates = @(
    "$env:LOCALAPPDATA\Programs\Python\Python311",
    "C:\Program Files\Python311"
)
$py311 = $null
foreach ($c in $py311Candidates) {
    if (Test-Path -LiteralPath "$c\include\Python.h") { $py311 = $c; break }
}
if (-not $py311) {
    throw "Python 3.11 C headers (Python.h) not found. Install via: winget install --id Python.Python.3.11 -e"
}

$vcvars = "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat"
if (-not (Test-Path -LiteralPath $vcvars)) {
    $vcvars = "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat"
}
if (-not (Test-Path -LiteralPath $vcvars)) {
    throw "Visual Studio 2022 C++ Build Tools (vcvars64.bat) not found."
}

# Ensure isolated CUDA 12.4 compiler + math headers via micromamba
New-Item -ItemType Directory -Path $mmDir -Force | Out-Null
if (-not (Test-Path -LiteralPath $mmExe)) {
    $tarBz2 = Join-Path $mmDir "micromamba.tar.bz2"
    Invoke-WebRequest -Uri "https://micro.mamba.pm/api/micromamba/win-64/latest" -OutFile $tarBz2
    tar -xf $tarBz2 -C $mmDir --strip-components=2 Library/bin/micromamba.exe
    Remove-Item $tarBz2 -Force -ErrorAction SilentlyContinue
}

if (-not (Test-Path -LiteralPath "$cudaHome\bin\nvcc.exe")) {
    & $mmExe create -y -p $cudaHome -c nvidia -c conda-forge `
        "cuda-version=12.4" "cuda-nvcc=12.4.*" "cuda-cudart-dev=12.4.*" "cuda-cccl=12.4.*" `
        "libcusparse-dev" "libcublas-dev" "libcusolver-dev" "libcurand-dev"
    if ($LASTEXITCODE -ne 0) { throw "Failed to create isolated CUDA 12.4 toolchain." }
}

& $venvPy -m pip uninstall -y kernels 2>$null

$nvTarget = Get-ChildItem $cudaHome -Recurse -Filter "target" -ErrorAction SilentlyContinue |
    Where-Object { $_.Directory.Name -eq "nv" } | Select-Object -First 1
$ccclInc = if ($nvTarget) { Split-Path -Parent $nvTarget.Directory.FullName } else { "$cudaHome\include" }

$bat = Join-Path $toolsDir "build_texgen.bat"
@"
@echo off
call "$vcvars"
set "CUDA_HOME=$cudaHome"
set "CUDA_PATH=$cudaHome"
set "DISTUTILS_USE_SDK=1"
set "TORCH_CUDA_ARCH_LIST=$CudaArch"
set "NVCC_APPEND_FLAGS=-allow-unsupported-compiler -DCCCL_IGNORE_MSVC_TRADITIONAL_PREPROCESSOR_WARNING"
set "INCLUDE=$py311\include;$cudaHome\include;$cudaHome\Library\include;$ccclInc;%INCLUDE%"
set "LIB=$py311\libs;$cudaHome\lib\x64;$cudaHome\Library\lib\x64;%LIB%"
set "PATH=$PipelineRoot\.venv-3d\Scripts;$cudaHome\bin;%PATH%"
cd /d "$hyDir\hy3dgen\texgen\differentiable_renderer"
"$venvPy" setup.py build_ext --inplace
if errorlevel 1 exit /b 1
cd /d "$hyDir\hy3dgen\texgen\custom_rasterizer"
"$venvPy" -m pip install --no-build-isolation --no-deps .
"@ | Set-Content -LiteralPath $bat -Encoding ASCII

try {
    cmd /c $bat
    if ($LASTEXITCODE -ne 0) { throw "Texgen extension build failed." }
} finally {
    Remove-Item -LiteralPath $bat -Force -ErrorAction SilentlyContinue
}

& $venvPy -c "import torch, custom_rasterizer; from hy3dgen.texgen.differentiable_renderer.mesh_processor import meshVerticeInpaint; print('[setup_texgen] OK:', torch.__version__)"
if ($LASTEXITCODE -ne 0) { throw "Texgen import verification failed." }
