<#
.SYNOPSIS
  Register this repository as an on-demand Antigravity plugin in
  ~/.gemini/config/plugins.json without copying files (exposes skills/ and agents/,
  with zero always-on rules so non-game conversations are unaffected).
#>
$ErrorActionPreference = "Stop"
$PipelineRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$ParentDir = (Split-Path -Parent $PipelineRoot).Replace('\', '/')
$PluginDirName = Split-Path -Leaf $PipelineRoot

$ConfigDir = Join-Path $env:USERPROFILE ".gemini\config"
$PluginsJson = Join-Path $ConfigDir "plugins.json"
$SkillsJson = Join-Path $ConfigDir "skills.json"

New-Item -ItemType Directory -Path $ConfigDir -Force | Out-Null

# Generate local mcp_config.json dynamically from runtime paths (ignored by Git)
. (Join-Path $PipelineRoot "core\python_resolver.ps1")
$resolvedPy = Resolve-CorePython -PipelineRoot $PipelineRoot
if (-not $resolvedPy) {
    $resolvedPy = Join-Path $PipelineRoot ".venv-3d\Scripts\python.exe"
}
$mcpServerScript = Join-Path $PipelineRoot "adapters\ue5\ue5_mcp_server.py"
$mcpConfigPath = Join-Path $PipelineRoot "mcp_config.json"
$mcpConfigObj = [ordered]@{
    mcpServers = [ordered]@{
        "ue5-editor" = [ordered]@{
            command = $resolvedPy
            args    = @($mcpServerScript)
        }
    }
}
($mcpConfigObj | ConvertTo-Json -Depth 6) | Set-Content -LiteralPath $mcpConfigPath -Encoding UTF8
Write-Output "Generated local MCP config at $mcpConfigPath (python: $resolvedPy)"

# Register plugin entry in plugins.json (one-level scan with include_only)
if (Test-Path -LiteralPath $PluginsJson) {
    $data = Get-Content -LiteralPath $PluginsJson -Raw | ConvertFrom-Json
    $entries = @()
    if ($data.entries) { $entries = @($data.entries) }
} else {
    $data = [pscustomobject]@{ entries = @() }
    $entries = @()
}

$exists = $false
foreach ($e in $entries) {
    if ($e.path -and ($e.path.Replace('\', '/').TrimEnd('/') -ieq $ParentDir.TrimEnd('/'))) {
        if ($e.include_only -and ($e.include_only -contains $PluginDirName)) {
            $exists = $true
            break
        }
    }
}

if (-not $exists) {
    $entries += [pscustomobject]@{
        path         = $ParentDir
        include_only = @($PluginDirName)
    }
    $outObj = [ordered]@{}
    if ($data.PSObject.Properties.Name -contains "inherits") {
        $outObj["inherits"] = $data.inherits
    }
    $outObj["entries"] = $entries
    ($outObj | ConvertTo-Json -Depth 6) | Set-Content -LiteralPath $PluginsJson -Encoding UTF8
    Write-Output "Registered plugin '$PluginDirName' (from '$ParentDir') in $PluginsJson"
} else {
    Write-Output "Already registered plugin '$PluginDirName' in $PluginsJson"
}

# Remove older loose skills.json entry if it points to this repo's skills/ to avoid duplicates
$OldSkillsPath = (Join-Path $PipelineRoot "skills").Replace('\', '/')
if (Test-Path -LiteralPath $SkillsJson) {
    $sData = Get-Content -LiteralPath $SkillsJson -Raw | ConvertFrom-Json
    if ($sData.entries) {
        $kept = @($sData.entries | Where-Object { $_.path.Replace('\', '/').TrimEnd('/') -ine $OldSkillsPath.TrimEnd('/') })
        if ($kept.Count -ne @($sData.entries).Count) {
            if ($kept.Count -eq 0 -and -not ($sData.PSObject.Properties.Name -contains "inherits")) {
                Remove-Item -LiteralPath $SkillsJson -Force
                Write-Output "Cleaned up redundant loose entry in $SkillsJson"
            } else {
                @{ entries = $kept } | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $SkillsJson -Encoding UTF8
                Write-Output "Removed redundant loose entry from $SkillsJson"
            }
        }
    }
}
