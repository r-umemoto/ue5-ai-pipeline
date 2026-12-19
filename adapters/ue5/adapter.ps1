# UE5 Engine Adapter (isolated [PSCustomObject] with module-bound ScriptBlocks).

$adapterDir = Split-Path -Parent $MyInvocation.MyCommand.Path

$mod = New-Module -ScriptBlock {
    param([string]$AdapterDir)

    $script:AdapterDir = $AdapterDir

    function Invoke-ExternalWithTimeout {
        param(
            [Parameter(Mandatory = $true)]
            [string]$FilePath,

            [string[]]$Arguments = @(),

            [int]$TimeoutSeconds = 600,

            [string]$StepLabel = "External command"
        )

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
        $timeoutMs = [Math]::Max(1, $TimeoutSeconds) * 1000
        if (-not $proc.WaitForExit($timeoutMs)) {
            try {
                & taskkill /PID $proc.Id /T /F 2>$null | Out-Null
            } catch {
                try { $proc.Kill() } catch {}
            }
            throw "TimeoutError: $StepLabel exceeded timeout of ${TimeoutSeconds}s."
        }

        if ($proc.ExitCode -ne 0) {
            throw "$StepLabel failed (exit code $($proc.ExitCode))."
        }
    }

    function Resolve-UeRootString {
        param([hashtable]$Context)

        $explicit = $null
        if ($Context.Params -and $Context.Params["UeRoot"]) {
            $explicit = $Context.Params["UeRoot"]
        } elseif ($Context.Params -and $Context.Params["EngineExe"]) {
            $explicit = $Context.Params["EngineExe"]
        }

        if ($explicit) { return $explicit }
        if ($env:UE_ROOT) { return $env:UE_ROOT }
        if ($Context.DotEnv -and $Context.DotEnv.ContainsKey("UE_ROOT") -and $Context.DotEnv["UE_ROOT"]) {
            return $Context.DotEnv["UE_ROOT"]
        }

        foreach ($cand in @(
            "C:\Program Files\Epic Games\UE_5.6",
            "D:\Epic Games\UE_5.6",
            "C:\Program Files\Epic Games\UE_5.5"
        )) {
            if (Test-Path -LiteralPath $cand) { return $cand }
        }
        return $null
    }

    function Resolve-UeRootExisting {
        param([hashtable]$Context)

        $explicit = $null
        if ($Context.Params -and $Context.Params["UeRoot"]) {
            $explicit = $Context.Params["UeRoot"]
        } elseif ($Context.Params -and $Context.Params["EngineExe"]) {
            $explicit = $Context.Params["EngineExe"]
        }

        if ($explicit -and (Test-Path -LiteralPath $explicit)) { return $explicit }
        if ($env:UE_ROOT -and (Test-Path -LiteralPath $env:UE_ROOT)) { return $env:UE_ROOT }
        if ($Context.DotEnv -and $Context.DotEnv.ContainsKey("UE_ROOT") -and $Context.DotEnv["UE_ROOT"] -and (Test-Path -LiteralPath $Context.DotEnv["UE_ROOT"])) {
            return $Context.DotEnv["UE_ROOT"]
        }

        foreach ($cand in @(
            "C:\Program Files\Epic Games\UE_5.6",
            "D:\Epic Games\UE_5.6",
            "C:\Program Files\Epic Games\UE_5.5"
        )) {
            if (Test-Path -LiteralPath $cand) { return $cand }
        }
        throw "ToolchainMissing: Could not locate Unreal Engine installation. Set UE_ROOT, pass -UeRoot / -EngineExe, or configure .env."
    }

    function Resolve-UeVersionInfo {
        param([string]$UeRootCandidate)

        if ($UeRootCandidate -and ($UeRootCandidate -match 'UE_(\d+)\.(\d+)')) {
            $major = $Matches[1]
            $minor = $Matches[2]
            return @{
                Version      = "$major.$minor"
                IncludeOrder = "Unreal${major}_${minor}"
            }
        }
        return @{
            Version      = "5.6"
            IncludeOrder = "Unreal5_6"
        }
    }

    function Resolve-UProjectInfo {
        param([string]$ProjectDir)

        $uprojectFiles = @(Get-ChildItem -LiteralPath $ProjectDir -Filter "*.uproject" -File -ErrorAction SilentlyContinue)
        if ($uprojectFiles.Count -eq 0) {
            throw "No .uproject file found in $ProjectDir"
        }
        $uprojectFile = $uprojectFiles[0].FullName
        $projectName = [System.IO.Path]::GetFileNameWithoutExtension($uprojectFile)
        return @{
            File = $uprojectFile
            Name = $projectName
        }
    }
} -ArgumentList $adapterDir

[PSCustomObject]@{
    Name = "ue5"

    TestProject = $mod.NewBoundScriptBlock({
        param([string]$ProjectDir)
        if (-not $ProjectDir -or -not (Test-Path -LiteralPath $ProjectDir)) { return $false }
        $uprojects = @(Get-ChildItem -LiteralPath $ProjectDir -Filter "*.uproject" -File -ErrorAction SilentlyContinue)
        return ($uprojects.Count -gt 0)
    })

    Init = $mod.NewBoundScriptBlock({
        param([hashtable]$Context)
        $targetDir = [System.IO.Path]::GetFullPath($Context.ProjectDir)
        $name = $Context.Params["Name"]
        $mapName = if ($Context.Params["MapName"]) { $Context.Params["MapName"] } else { "MainArena" }
        $force = [bool]$Context.Params["Force"]

        if (-not $name) {
            $leaf = Split-Path -Leaf $targetDir
            $parts = ($leaf -replace "^ue5-", "") -split "[^a-zA-Z0-9]+" | Where-Object { $_ -ne "" }
            $name = ($parts | ForEach-Object { $_.Substring(0,1).ToUpper() + $_.Substring(1) }) -join ""
            if (-not $name) { $name = "MyUE5Game" }
        }
        if ($name -notmatch "^[A-Za-z][A-Za-z0-9_]*$") {
            throw "ValidationError: Invalid -Name '$name'. Use a valid C++ PascalCase identifier (e.g. MonsterEater)."
        }

        $ueRootStr = Resolve-UeRootString -Context $Context
        $verInfo = Resolve-UeVersionInfo -UeRootCandidate $ueRootStr

        $templateDir = Join-Path $script:AdapterDir "templates\cpp-base"
        if (-not (Test-Path -LiteralPath $templateDir)) {
            throw "Template directory not found: $templateDir"
        }

        Write-Host "[ue5-adapter] Initializing UE $($verInfo.Version) C++ project '$name' at $targetDir (Map: $mapName, IncludeOrder: $($verInfo.IncludeOrder))"
        New-Item -ItemType Directory -Path $targetDir -Force | Out-Null

        $files = Get-ChildItem -LiteralPath $templateDir -Recurse -File
        foreach ($f in $files) {
            $rel = $f.FullName.Substring($templateDir.Length).TrimStart('\', '/')
            $destRel = $rel.Replace("__PROJECT_NAME__", $name)
            $destPath = Join-Path $targetDir $destRel
            $destParent = Split-Path -Parent $destPath
            New-Item -ItemType Directory -Path $destParent -Force | Out-Null

            if ((Test-Path -LiteralPath $destPath) -and -not $force) {
                Write-Host "[ue5-adapter]   skip (exists): $destRel"
                continue
            }
            $content = Get-Content -LiteralPath $f.FullName -Raw -Encoding UTF8
            $content = $content.Replace("{{PROJECT_NAME}}", $name)
            $content = $content.Replace("{{MAP_NAME}}", $mapName)
            $content = $content.Replace("{{UE_VERSION}}", $verInfo.Version)
            $content = $content.Replace("{{UE_INCLUDE_ORDER}}", $verInfo.IncludeOrder)
            [System.IO.File]::WriteAllText($destPath, $content, (New-Object System.Text.UTF8Encoding($false)))
            Write-Host "[ue5-adapter]   created: $destRel"
        }
    })

    Build = $mod.NewBoundScriptBlock({
        param([hashtable]$Context)
        $ueDir = Resolve-UeRootExisting -Context $Context
        $uproj = Resolve-UProjectInfo -ProjectDir $Context.ProjectDir
        $config = if ($Context.Params["Configuration"]) { $Context.Params["Configuration"] } else { "Development" }
        $timeout = if ($Context.Params["TimeoutSeconds"] -gt 0) { [int]$Context.Params["TimeoutSeconds"] } else { 1800 }

        $ueBuildBat = Join-Path $ueDir "Engine\Build\BatchFiles\Build.bat"
        if (-not (Test-Path -LiteralPath $ueBuildBat)) {
            throw "ToolchainMissing: Build.bat not found at $ueBuildBat"
        }

        Write-Host "`n=== Building UE5 C++ Target ($($uproj.Name)Editor Win64 $config) ==="
        Write-Host "[ue5-adapter] UE_ROOT : $ueDir"
        Write-Host "[ue5-adapter] Project : $($uproj.File)"
        Invoke-ExternalWithTimeout -FilePath $ueBuildBat -Arguments @(
            "$($uproj.Name)Editor", "Win64", $config, "-Project=$($uproj.File)", "-WaitMutex", "-FromMsBuild"
        ) -TimeoutSeconds $timeout -StepLabel "UE5 C++ build"
    })

    Import = $mod.NewBoundScriptBlock({
        param([hashtable]$Context)
        $ueDir = Resolve-UeRootExisting -Context $Context
        $uproj = Resolve-UProjectInfo -ProjectDir $Context.ProjectDir
        $timeout = if ($Context.Params["TimeoutSeconds"] -gt 0) { [int]$Context.Params["TimeoutSeconds"] } else { 600 }

        $ueEditorCmd = Join-Path $ueDir "Engine\Binaries\Win64\UnrealEditor-Cmd.exe"
        if (-not (Test-Path -LiteralPath $ueEditorCmd)) {
            throw "ToolchainMissing: UnrealEditor-Cmd.exe not found at $ueEditorCmd"
        }

        $impScript = Join-Path $script:AdapterDir "ue_import_assets.py"
        if (-not (Test-Path -LiteralPath $impScript)) {
            throw "UE5 import script not found: $impScript"
        }

        Write-Host "`n=== Importing Generated Assets into UE5 (Headless Python) ==="
        $prevProj = $env:UE_PIPELINE_PROJECT_DIR
        $prevOnly = $env:UE_PIPELINE_ONLY
        $prevRoot = $env:UE_PIPELINE_ROOT
        try {
            $env:UE_PIPELINE_PROJECT_DIR = $Context.ProjectDir
            $env:UE_PIPELINE_ROOT = $Context.PipelineRoot
            if ($Context.Params["Only"]) {
                $env:UE_PIPELINE_ONLY = $Context.Params["Only"]
            } else {
                Remove-Item Env:UE_PIPELINE_ONLY -ErrorAction SilentlyContinue
            }

            Invoke-ExternalWithTimeout -FilePath $ueEditorCmd -Arguments @(
                $uproj.File, "-run=pythonscript", "-script=$impScript", "-unattended", "-nop4", "-nosplash", "-NullRHI"
            ) -TimeoutSeconds $timeout -StepLabel "UE5 Python asset import"
        } finally {
            $env:UE_PIPELINE_PROJECT_DIR = $prevProj
            $env:UE_PIPELINE_ONLY = $prevOnly
            $env:UE_PIPELINE_ROOT = $prevRoot
        }
    })

    Map = $mod.NewBoundScriptBlock({
        param([hashtable]$Context)
        $ueDir = Resolve-UeRootExisting -Context $Context
        $uproj = Resolve-UProjectInfo -ProjectDir $Context.ProjectDir
        $timeout = if ($Context.Params["TimeoutSeconds"] -gt 0) { [int]$Context.Params["TimeoutSeconds"] } else { 600 }

        $ueEditorCmd = Join-Path $ueDir "Engine\Binaries\Win64\UnrealEditor-Cmd.exe"
        if (-not (Test-Path -LiteralPath $ueEditorCmd)) {
            throw "ToolchainMissing: UnrealEditor-Cmd.exe not found at $ueEditorCmd"
        }

        $fileParam = $Context.Params["File"]
        $mapScript = if ($fileParam) { (Resolve-Path -LiteralPath $fileParam).Path } else { Join-Path $Context.ProjectDir "Scripts\create_map.py" }
        if (-not (Test-Path -LiteralPath $mapScript)) {
            throw "Map generation script not found: $mapScript"
        }

        Write-Host "`n=== Generating UE5 Map via Headless Python ($mapScript) ==="
        Invoke-ExternalWithTimeout -FilePath $ueEditorCmd -Arguments @(
            $uproj.File, "-run=pythonscript", "-script=$mapScript", "-unattended", "-nop4", "-nosplash", "-NullRHI"
        ) -TimeoutSeconds $timeout -StepLabel "Headless UE5 map generation"
    })

    Test = $mod.NewBoundScriptBlock({
        param([hashtable]$Context)
        $ueDir = Resolve-UeRootExisting -Context $Context
        $uproj = Resolve-UProjectInfo -ProjectDir $Context.ProjectDir
        $timeout = if ($Context.Params["TimeoutSeconds"] -gt 0) { [int]$Context.Params["TimeoutSeconds"] } else { 600 }

        $ueEditorCmd = Join-Path $ueDir "Engine\Binaries\Win64\UnrealEditor-Cmd.exe"
        if (-not (Test-Path -LiteralPath $ueEditorCmd)) {
            throw "ToolchainMissing: UnrealEditor-Cmd.exe not found at $ueEditorCmd"
        }

        $testFilter = if ($Context.Params["Filter"]) { $Context.Params["Filter"] } else { "$($uproj.Name).Core" }
        Write-Host "`n=== Running UE5 Automation Tests ($testFilter) ==="
        Invoke-ExternalWithTimeout -FilePath $ueEditorCmd -Arguments @(
            $uproj.File, "-ExecCmds=Automation RunTests $testFilter; Quit",
            "-unattended", "-nop4", "-nosplash", "-NullRHI", "-stdout", "-FullStdOutLogOutput",
            "-TestExit=Automation Test Queue Empty"
        ) -TimeoutSeconds $timeout -StepLabel "UE5 Automation tests"
    })
}
