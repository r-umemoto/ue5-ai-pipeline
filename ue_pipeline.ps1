<#
.SYNOPSIS
  Backward-compatible UE5 wrapper for game_pipeline.ps1 (-Engine ue5).

.EXAMPLE
  .\ue_pipeline.ps1 all -Project "D:\workspace\ue5-onigokko"
#>
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet("init", "refs", "generate", "paint", "rig", "build", "import", "map", "test", "all", "candidates", "adopt")]
    [string]$Command,

    [Parameter(Mandatory = $true)]
    [string]$Project,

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

    [string]$UeRoot
)

$ErrorActionPreference = "Stop"
$PipelineRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$gamePipeline = Join-Path $PipelineRoot "game_pipeline.ps1"

$forward = @{}
foreach ($kv in $PSBoundParameters.GetEnumerator()) {
    $forward[$kv.Key] = $kv.Value
}
$forward["Engine"] = "ue5"

& $gamePipeline @forward
