# Dynamic Engine Adapter Discovery & Resolution (engine-agnostic).
# Loads each adapters/<engine>/adapter.ps1 in an isolated child scope (&) to prevent function collisions.

function Get-AvailableAdapters {
    param(
        [Parameter(Mandatory = $true)]
        [string]$PipelineRoot
    )

    $contractPath = Join-Path $PipelineRoot "adapters\adapter_contract.ps1"
    if (-not (Test-Path -LiteralPath $contractPath)) {
        throw "AdapterLoadError: Contract file not found: $contractPath"
    }
    . $contractPath

    $adaptersRoot = Join-Path $PipelineRoot "adapters"
    if (-not (Test-Path -LiteralPath $adaptersRoot)) {
        throw "AdapterLoadError: Adapters directory not found: $adaptersRoot"
    }

    $adapters = @()
    $dirs = Get-ChildItem -LiteralPath $adaptersRoot -Directory | Sort-Object Name
    foreach ($dir in $dirs) {
        $scriptPath = Join-Path $dir.FullName "adapter.ps1"
        if (-not (Test-Path -LiteralPath $scriptPath)) { continue }

        try {
            $adapterObj = & $scriptPath
        } catch {
            throw "AdapterLoadError: Failed loading adapter '$($dir.Name)' from ${scriptPath}: $_"
        }

        Assert-AdapterContract -Adapter $adapterObj -ExpectedName $dir.Name
        $adapters += $adapterObj
    }

    if ($adapters.Count -eq 0) {
        throw "AdapterLoadError: No valid adapters found under $adaptersRoot"
    }
    return $adapters
}

function Resolve-EngineAdapter {
    param(
        [Parameter(Mandatory = $true)]
        [string]$PipelineRoot,

        [Parameter(Mandatory = $true)]
        [string]$Engine,

        [string]$ProjectDir
    )

    $adapters = @(Get-AvailableAdapters -PipelineRoot $PipelineRoot)
    $availableNames = ($adapters | ForEach-Object { $_.Name }) -join ", "

    if ($Engine -eq "auto") {
        if (-not $ProjectDir -or -not (Test-Path -LiteralPath $ProjectDir)) {
            throw "EngineAmbiguous: Cannot auto-detect engine because project directory does not exist: $ProjectDir"
        }

        $matched = @()
        foreach ($a in $adapters) {
            $isMatch = $false
            try {
                $res = & $a.TestProject $ProjectDir
                $isMatch = [bool]$res
            } catch {
                throw "AdapterLoadError: TestProject failed for adapter '$($a.Name)': $_"
            }
            if ($isMatch) {
                $matched += $a
            }
        }

        if ($matched.Count -eq 0) {
            throw "EngineAmbiguous: Could not detect engine in '$ProjectDir'. Specify -Engine <$availableNames>."
        }
        if ($matched.Count -gt 1) {
            $matchedNames = ($matched | ForEach-Object { $_.Name }) -join ", "
            throw "EngineAmbiguous: Multiple engine signatures matched '$ProjectDir' ($matchedNames). Specify -Engine explicitly."
        }
        return $matched[0]
    }

    $found = $adapters | Where-Object { $_.Name -ieq $Engine } | Select-Object -First 1
    if (-not $found) {
        throw "AdapterLoadError: Unknown engine '$Engine'. Available engines: $availableNames"
    }
    return $found
}
