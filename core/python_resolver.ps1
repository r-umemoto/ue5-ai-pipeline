# Core Python resolver (completely engine-agnostic).
# Resolution order:
#   1. <PipelineRoot>\.venv-3d\Scripts\python.exe
#   2. System PATH: python / py -3
#   3. Optional caller-supplied -FallbackPaths <string[]>

function Resolve-CorePython {
    param(
        [Parameter(Mandatory = $true)]
        [string]$PipelineRoot,

        [string[]]$FallbackPaths = @(),

        [switch]$RequireVenv
    )

    $venvPy = Join-Path $PipelineRoot ".venv-3d\Scripts\python.exe"
    if (Test-Path -LiteralPath $venvPy) {
        return $venvPy
    }

    if ($RequireVenv) {
        throw "3D AI venv not found at '$venvPy'. Run .\scripts\setup_hunyuan3d.ps1 first."
    }

    $pyCmd = Get-Command python -ErrorAction SilentlyContinue
    if ($pyCmd -and $pyCmd.Source -and (Test-Path -LiteralPath $pyCmd.Source)) {
        # Avoid Windows Store stub (WindowsApps\python.exe) when it doesn't actually work
        if ($pyCmd.Source -notlike "*\Microsoft\WindowsApps\*") {
            return $pyCmd.Source
        }
    }

    $pyLauncher = Get-Command py -ErrorAction SilentlyContinue
    if ($pyLauncher -and $pyLauncher.Source) {
        try {
            $resolved = & $pyLauncher.Source -3 -c "import sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $resolved) {
                $resolvedPath = ($resolved | Select-Object -First 1).Trim()
                if ($resolvedPath -and (Test-Path -LiteralPath $resolvedPath)) {
                    return $resolvedPath
                }
            }
        } catch {
            # Ignore launcher failure and continue to fallbacks
        }
    }

    foreach ($cand in $FallbackPaths) {
        if ($cand -and (Test-Path -LiteralPath $cand)) {
            return $cand
        }
    }

    return $null
}
