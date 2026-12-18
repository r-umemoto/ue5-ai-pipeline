<#
.SYNOPSIS
  Set up the free local 3D generation AI (Tencent Hunyuan3D-2) in an isolated
  virtual environment under <pipeline>\.venv-3d and <pipeline>\.tools\Hunyuan3D-2.
  Model weights are cached under <pipeline>\.cache\huggingface.
#>
param(
    [string]$UeRoot
)

$ErrorActionPreference = "Stop"
$PipelineRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)

function Resolve-BasePython {
    param([string]$ExplicitUeRoot)
    $candidates = @()
    if ($ExplicitUeRoot) { $candidates += (Join-Path $ExplicitUeRoot "Engine\Binaries\ThirdParty\Python3\Win64\python.exe") }
    if ($env:UE_ROOT) { $candidates += (Join-Path $env:UE_ROOT "Engine\Binaries\ThirdParty\Python3\Win64\python.exe") }
    $candidates += "C:\Program Files\Epic Games\UE_5.6\Engine\Binaries\ThirdParty\Python3\Win64\python.exe"
    foreach ($p in $candidates) {
        if (Test-Path -LiteralPath $p) { return $p }
    }
    throw "Base Python 3.11 not found. Pass -UeRoot or install Python 3.11."
}

$basePy = Resolve-BasePython -ExplicitUeRoot $UeRoot
$venvDir = Join-Path $PipelineRoot ".venv-3d"
$toolsDir = Join-Path $PipelineRoot ".tools"
$hyDir = Join-Path $toolsDir "Hunyuan3D-2"
$cacheDir = Join-Path $PipelineRoot ".cache\huggingface"

New-Item -ItemType Directory -Path $toolsDir -Force | Out-Null
New-Item -ItemType Directory -Path $cacheDir -Force | Out-Null

if (-not (Test-Path -LiteralPath $venvDir)) {
    Write-Host "[setup_hunyuan3d] Creating Python venv at $venvDir ..."
    & $basePy -m venv $venvDir
    if ($LASTEXITCODE -ne 0) { throw "Failed to create venv." }
}

$venvPy = Join-Path $venvDir "Scripts\python.exe"
Write-Host "[setup_hunyuan3d] Upgrading pip ..."
& $venvPy -m pip install --upgrade pip wheel setuptools
if ($LASTEXITCODE -ne 0) { throw "pip upgrade failed." }

if (-not (Test-Path -LiteralPath $hyDir)) {
    Write-Host "[setup_hunyuan3d] Cloning Tencent/Hunyuan3D-2 ..."
    git clone --depth 1 https://github.com/Tencent/Hunyuan3D-2.git $hyDir
    if ($LASTEXITCODE -ne 0) { throw "git clone Hunyuan3D-2 failed." }
} else {
    Write-Host "[setup_hunyuan3d] Hunyuan3D-2 already cloned at $hyDir"
}

Write-Host "[setup_hunyuan3d] Installing PyTorch (CUDA 12.4, >=2.6) ..."
& $venvPy -m pip install --upgrade torch torchvision --index-url https://download.pytorch.org/whl/cu124
if ($LASTEXITCODE -ne 0) { throw "PyTorch CUDA install failed." }

Write-Host "[setup_hunyuan3d] Installing Hunyuan3D-2 requirements + pinned transformers 4.x ..."
& $venvPy -m pip install -r (Join-Path $hyDir "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "Hunyuan3D-2 requirements install failed." }

& $venvPy -m pip install "transformers==4.49.0" "diffusers==0.32.2" "huggingface-hub>=0.25,<1.0"
if ($LASTEXITCODE -ne 0) { throw "Pinned transformers/diffusers install failed." }

& $venvPy -m pip install -e $hyDir --no-deps
if ($LASTEXITCODE -ne 0) { throw "Hunyuan3D-2 editable install failed." }

Write-Host "[setup_hunyuan3d] Verifying CUDA visibility in PyTorch ..."
& $venvPy -c "import torch; print('PyTorch:', torch.__version__, 'CUDA available:', torch.cuda.is_available(), 'Device:', torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'NONE')"
if ($LASTEXITCODE -ne 0) { throw "CUDA verification failed." }

Write-Host "[setup_hunyuan3d] Setup complete!"
