<#
.SYNOPSIS
  Register this repository's skills/ directory in ~/.gemini/config/skills.json
  so Antigravity discovers the ue5-game-pipeline skill on demand without copying files.
#>
$ErrorActionPreference = "Stop"
$PipelineRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$SkillsDir = (Join-Path $PipelineRoot "skills").Replace('\', '/')
$ConfigDir = Join-Path $env:USERPROFILE ".gemini\config"
$SkillsJson = Join-Path $ConfigDir "skills.json"

New-Item -ItemType Directory -Path $ConfigDir -Force | Out-Null

if (Test-Path -LiteralPath $SkillsJson) {
    $data = Get-Content -LiteralPath $SkillsJson -Raw | ConvertFrom-Json
    $entries = @()
    if ($data.entries) { $entries = @($data.entries) }
} else {
    $data = [pscustomobject]@{ entries = @() }
    $entries = @()
}

$exists = $false
foreach ($e in $entries) {
    if ($e.path -and ($e.path.Replace('\', '/').TrimEnd('/') -ieq $SkillsDir.TrimEnd('/'))) {
        $exists = $true
        break
    }
}

if (-not $exists) {
    $entries += [pscustomobject]@{ path = $SkillsDir }
    $outObj = [ordered]@{}
    if ($data.PSObject.Properties.Name -contains "inherits") {
        $outObj["inherits"] = $data.inherits
    }
    $outObj["entries"] = $entries
    ($outObj | ConvertTo-Json -Depth 6) | Set-Content -LiteralPath $SkillsJson -Encoding UTF8
    Write-Output "Registered '$SkillsDir' in $SkillsJson"
} else {
    Write-Output "Already registered '$SkillsDir' in $SkillsJson"
}
