# Unity Engine Adapter (isolated [PSCustomObject] with module-bound ScriptBlocks).

$adapterDir = Split-Path -Parent $MyInvocation.MyCommand.Path

$mod = New-Module -ScriptBlock {
    param([string]$AdapterDir)

    $script:AdapterDir = $AdapterDir
    $script:AllowedTextureExts = @(".png", ".jpg", ".jpeg", ".tga", ".webp")

    function Invoke-UnityExternalWithTimeout {
        param(
            [Parameter(Mandatory = $true)]
            [string]$FilePath,

            [string[]]$Arguments = @(),

            [int]$TimeoutSeconds = 600,

            [string]$StepLabel = "Unity command"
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

    function Resolve-UnityExe {
        param([hashtable]$Context)

        $explicit = $null
        if ($Context.Params -and $Context.Params["UnityExe"]) {
            $explicit = $Context.Params["UnityExe"]
        } elseif ($Context.Params -and $Context.Params["EngineExe"]) {
            $explicit = $Context.Params["EngineExe"]
        }

        if ($explicit -and (Test-Path -LiteralPath $explicit)) { return $explicit }
        if ($env:UNITY_EXE -and (Test-Path -LiteralPath $env:UNITY_EXE)) { return $env:UNITY_EXE }
        if ($Context.DotEnv -and $Context.DotEnv.ContainsKey("UNITY_EXE") -and $Context.DotEnv["UNITY_EXE"] -and (Test-Path -LiteralPath $Context.DotEnv["UNITY_EXE"])) {
            return $Context.DotEnv["UNITY_EXE"]
        }

        $hubRoot = "C:\Program Files\Unity\Hub\Editor"
        if (Test-Path -LiteralPath $hubRoot) {
            $versions = Get-ChildItem -LiteralPath $hubRoot -Directory -ErrorAction SilentlyContinue | Sort-Object Name -Descending
            foreach ($v in $versions) {
                $cand = Join-Path $v.FullName "Editor\Unity.exe"
                if (Test-Path -LiteralPath $cand) { return $cand }
            }
        }

        throw "ToolchainMissing: Could not locate Unity.exe. Set UNITY_EXE, pass -UnityExe / -EngineExe, or install via Unity Hub."
    }

    function Write-JsonAtomic {
        param(
            [Parameter(Mandatory = $true)]
            [string]$Path,

            [Parameter(Mandatory = $true)]
            $Object
        )

        $tmpPath = "$Path.tmp"
        $json = $Object | ConvertTo-Json -Depth 10
        [System.IO.File]::WriteAllText($tmpPath, $json, (New-Object System.Text.UTF8Encoding($false)))
        if (Test-Path -LiteralPath $Path) {
            Remove-Item -LiteralPath $Path -Force
        }
        Move-Item -LiteralPath $tmpPath -Destination $Path -Force
    }
} -ArgumentList $adapterDir

[PSCustomObject]@{
    Name = "unity"

    TestProject = $mod.NewBoundScriptBlock({
        param([string]$ProjectDir)
        if (-not $ProjectDir -or -not (Test-Path -LiteralPath $ProjectDir)) { return $false }
        $projVer = Join-Path $ProjectDir "ProjectSettings\ProjectVersion.txt"
        if (Test-Path -LiteralPath $projVer) { return $true }
        $assetsDir = Join-Path $ProjectDir "Assets"
        $pkgManifest = Join-Path $ProjectDir "Packages\manifest.json"
        if ((Test-Path -LiteralPath $assetsDir) -and (Test-Path -LiteralPath $pkgManifest)) { return $true }
        return $false
    })

    Init = $mod.NewBoundScriptBlock({
        param([hashtable]$Context)
        $targetDir = [System.IO.Path]::GetFullPath($Context.ProjectDir)
        $name = $Context.Params["Name"]
        $mapName = if ($Context.Params["MapName"]) { $Context.Params["MapName"] } else { "MainArena" }
        $force = [bool]$Context.Params["Force"]

        if (-not $name) {
            $leaf = Split-Path -Leaf $targetDir
            $parts = ($leaf -replace "^unity-", "") -split "[^a-zA-Z0-9]+" | Where-Object { $_ -ne "" }
            $name = ($parts | ForEach-Object { $_.Substring(0,1).ToUpper() + $_.Substring(1) }) -join ""
            if (-not $name) { $name = "MyUnityGame" }
        }
        if ($name -notmatch "^[A-Za-z][A-Za-z0-9_]*$") {
            throw "ValidationError: Invalid -Name '$name'. Use a valid C# PascalCase identifier (e.g. UnitySmokeTest)."
        }

        $templateDir = Join-Path $script:AdapterDir "templates\urp-base"
        if (-not (Test-Path -LiteralPath $templateDir)) {
            throw "Template directory not found: $templateDir"
        }

        Write-Host "[unity-adapter] Initializing Unity URP project '$name' at $targetDir (Scene: $mapName)"
        New-Item -ItemType Directory -Path $targetDir -Force | Out-Null

        $files = Get-ChildItem -LiteralPath $templateDir -Recurse -File
        foreach ($f in $files) {
            $rel = $f.FullName.Substring($templateDir.Length).TrimStart('\', '/')
            $destPath = Join-Path $targetDir $rel
            $destParent = Split-Path -Parent $destPath
            New-Item -ItemType Directory -Path $destParent -Force | Out-Null

            if ((Test-Path -LiteralPath $destPath) -and -not $force) {
                Write-Host "[unity-adapter]   skip (exists): $rel"
                continue
            }
            $content = Get-Content -LiteralPath $f.FullName -Raw -Encoding UTF8
            $content = $content.Replace("{{PROJECT_NAME}}", $name).Replace("{{MAP_NAME}}", $mapName)
            [System.IO.File]::WriteAllText($destPath, $content, (New-Object System.Text.UTF8Encoding($false)))
            Write-Host "[unity-adapter]   created: $rel"
        }
    })

    Build = $mod.NewBoundScriptBlock({
        param([hashtable]$Context)
        $unityExe = Resolve-UnityExe -Context $Context
        $timeout = if ($Context.Params["TimeoutSeconds"] -gt 0) { [int]$Context.Params["TimeoutSeconds"] } else { 1800 }
        $logFile = Join-Path $Context.ProjectDir "Logs\unity_build.log"
        New-Item -ItemType Directory -Path (Split-Path -Parent $logFile) -Force | Out-Null

        Write-Host "`n=== Building Unity Project (Batchmode) ==="
        Write-Host "[unity-adapter] UNITY_EXE : $unityExe"
        Write-Host "[unity-adapter] Project   : $($Context.ProjectDir)"
        Invoke-UnityExternalWithTimeout -FilePath $unityExe -Arguments @(
            "-batchmode", "-quit", "-nographics", "-projectPath", $Context.ProjectDir, "-logFile", $logFile
        ) -TimeoutSeconds $timeout -StepLabel "Unity batchmode build"
    })

    Import = $mod.NewBoundScriptBlock({
        param([hashtable]$Context)
        $pyExe = $Context.PythonExe
        if (-not $pyExe -or -not (Test-Path -LiteralPath $pyExe)) {
            throw "CoreToolMissing: Python executable not found for Unity manifest resolution."
        }

        $projectDir = [System.IO.Path]::GetFullPath($Context.ProjectDir)
        $assetsRootFull = [System.IO.Path]::GetFullPath((Join-Path $projectDir "Assets"))
        $assetsRootPrefix = $assetsRootFull.TrimEnd('\') + "\"
        $generatedDir = Join-Path $projectDir "Assets\Generated"
        $riggedRoot = Join-Path $projectDir "Assets\Rigged"
        $reportPath = Join-Path $projectDir "Assets\import_report.json"

        $manifestScript = Join-Path $Context.PipelineRoot "core\manifest.py"
        $resolveArgs = @(
            $manifestScript, "resolve",
            "--project", $projectDir,
            "--engine", "unity",
            "--base-prefix", "Assets/Generated",
            "--override-key", "asset_dir",
            "--allowed-root", "Assets/"
        )
        if ($Context.Params["Only"]) {
            $resolveArgs += @("--only", $Context.Params["Only"])
        }

        $manifestOut = & $pyExe @resolveArgs 2>&1
        if ($LASTEXITCODE -ne 0) {
            throw "ValidationError: Manifest resolution failed: $($manifestOut -join [Environment]::NewLine)"
        }
        $resolved = ($manifestOut -join [Environment]::NewLine) | ConvertFrom-Json
        $targets = @($resolved.targets)
        if ($targets.Count -eq 0) {
            throw "ValidationError: No targets returned from manifest resolution."
        }

        # Pre-index all manifest asset IDs for cross-ID texture collision prevention
        $allIdSet = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::OrdinalIgnoreCase)
        foreach ($idItem in @($resolved.all_ids)) {
            [void]$allIdSet.Add([string]$idItem)
        }

        # Pre-index Assets/Generated/ files ONCE (O(1) directory listing)
        $generatedFiles = @()
        if (Test-Path -LiteralPath $generatedDir) {
            $generatedFiles = @(Get-ChildItem -LiteralPath $generatedDir -File -ErrorAction SilentlyContinue)
        }

        Write-Host "`n=== Importing Generated Assets into Unity Project (Editor-free Staging & Swap) ==="
        $results = @()
        $importedCount = 0
        $failedCount = 0

        foreach ($t in $targets) {
            $aid = [string]$t.id
            $destRel = ([string]$t.dest_path).Replace("/", "\")
            $destDirFull = [System.IO.Path]::GetFullPath((Join-Path $projectDir $destRel))
            $assetDestDir = [System.IO.Path]::GetFullPath((Join-Path $destDirFull $aid))

            # Double-verify canonical root containment inside <project>\Assets\
            if (-not $assetDestDir.StartsWith($assetsRootPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
                $failedCount++
                $results += [ordered]@{
                    id             = $aid
                    status         = "import_failed"
                    source_kind    = $null
                    source         = $null
                    imported_paths = @()
                }
                Write-Warning "[unity-adapter] Rejected out-of-root destination for '$aid': $assetDestDir"
                continue
            }

            # Resolve source artifact priority: rigged_fbx -> rigged_glb -> static_glb
            $riggedFbx = Join-Path $riggedRoot "$aid\$aid.fbx"
            $riggedGlb = Join-Path $riggedRoot "$aid\$aid.glb"
            $staticGlb = Join-Path $generatedDir "$aid.glb"

            $srcPath = $null
            $sourceKind = $null
            if (Test-Path -LiteralPath $riggedFbx) {
                $srcPath = [System.IO.Path]::GetFullPath($riggedFbx)
                $sourceKind = "rigged_fbx"
            } elseif (Test-Path -LiteralPath $riggedGlb) {
                $srcPath = [System.IO.Path]::GetFullPath($riggedGlb)
                $sourceKind = "rigged_glb"
            } elseif (Test-Path -LiteralPath $staticGlb) {
                $srcPath = [System.IO.Path]::GetFullPath($staticGlb)
                $sourceKind = "static_glb"
            }

            if (-not $srcPath) {
                $failedCount++
                $results += [ordered]@{
                    id             = $aid
                    status         = "missing_file"
                    source_kind    = $null
                    source         = $null
                    imported_paths = @()
                }
                Write-Warning "[unity-adapter] Missing generated asset for '$aid'."
                continue
            }

            # Prevent source/destination overlap or self-deletion
            $assetDestPrefix = $assetDestDir.TrimEnd('\') + "\"
            if ($srcPath.StartsWith($assetDestPrefix, [System.StringComparison]::OrdinalIgnoreCase) -or
                $srcPath.Equals($assetDestDir, [System.StringComparison]::OrdinalIgnoreCase)) {
                $failedCount++
                $results += [ordered]@{
                    id             = $aid
                    status         = "import_failed"
                    source_kind    = $sourceKind
                    source         = $srcPath
                    imported_paths = @()
                }
                Write-Warning "[unity-adapter] Rejected overlapping source/destination for '$aid': $srcPath vs $assetDestDir"
                continue
            }

            $stagingDir = Join-Path $destDirFull ".$aid.staging.$PID"
            $backupDir = Join-Path $destDirFull ".$aid.backup.$PID"
            $movedToBackup = $false

            try {
                New-Item -ItemType Directory -Path $destDirFull -Force | Out-Null

                # Clean up stale .<id>.staging.* / .<id>.backup.* remnants safely
                Get-ChildItem -LiteralPath $destDirFull -Directory -Force -ErrorAction SilentlyContinue | Where-Object {
                    $_.Name -like ".$aid.staging.*" -or $_.Name -like ".$aid.backup.*"
                } | ForEach-Object {
                    Remove-Item -LiteralPath $_.FullName -Recurse -Force -ErrorAction SilentlyContinue
                }

                New-Item -ItemType Directory -Path $stagingDir -Force | Out-Null

                # Stage primary mesh
                $stagedRelFiles = @()
                $meshFileName = Split-Path -Leaf $srcPath
                Copy-Item -LiteralPath $srcPath -Destination (Join-Path $stagingDir $meshFileName) -Force
                $stagedRelFiles += $meshFileName

                # Stage companion textures (strictly whitelisted extensions & non-colliding stems)
                if ($sourceKind -eq "rigged_fbx" -or $sourceKind -eq "rigged_glb") {
                    $rigAssetDir = Join-Path $riggedRoot $aid
                    $rigTexFiles = @(Get-ChildItem -LiteralPath $rigAssetDir -File -ErrorAction SilentlyContinue | Where-Object {
                        $script:AllowedTextureExts -contains $_.Extension.ToLowerInvariant()
                    })
                    foreach ($tf in $rigTexFiles) {
                        Copy-Item -LiteralPath $tf.FullName -Destination (Join-Path $stagingDir $tf.Name) -Force
                        $stagedRelFiles += $tf.Name
                    }
                } else {
                    foreach ($gf in $generatedFiles) {
                        $ext = $gf.Extension.ToLowerInvariant()
                        if ($script:AllowedTextureExts -notcontains $ext) { continue }
                        $stem = [System.IO.Path]::GetFileNameWithoutExtension($gf.Name)
                        $matchesExact = $stem.Equals($aid, [System.StringComparison]::OrdinalIgnoreCase)
                        $matchesPrefixed = $stem.StartsWith("${aid}_", [System.StringComparison]::OrdinalIgnoreCase)
                        if (-not ($matchesExact -or $matchesPrefixed)) { continue }
                        if ((-not $matchesExact) -and $allIdSet.Contains($stem)) { continue }

                        Copy-Item -LiteralPath $gf.FullName -Destination (Join-Path $stagingDir $gf.Name) -Force
                        $stagedRelFiles += $gf.Name
                    }
                }

                # Conditional backup only if destination already exists
                if (Test-Path -LiteralPath $assetDestDir) {
                    Move-Item -LiteralPath $assetDestDir -Destination $backupDir -Force
                    $movedToBackup = $true
                }

                # Atomic swap into place
                Move-Item -LiteralPath $stagingDir -Destination $assetDestDir -Force

                # Remove backup after successful swap
                if ($movedToBackup -and (Test-Path -LiteralPath $backupDir)) {
                    Remove-Item -LiteralPath $backupDir -Recurse -Force -ErrorAction SilentlyContinue
                }

                $destRelForward = ([string]$t.dest_path).TrimEnd('/')
                $importedPaths = @($stagedRelFiles | ForEach-Object { "$destRelForward/$aid/$_" })

                $importedCount++
                $results += [ordered]@{
                    id             = $aid
                    status         = "imported"
                    source_kind    = $sourceKind
                    source         = $srcPath
                    imported_paths = $importedPaths
                }
                Write-Host "[unity-adapter] Imported '$aid' ($sourceKind) -> $destRelForward/$aid/"
            } catch {
                if (Test-Path -LiteralPath $stagingDir) {
                    Remove-Item -LiteralPath $stagingDir -Recurse -Force -ErrorAction SilentlyContinue
                }
                if ($movedToBackup -and (Test-Path -LiteralPath $backupDir) -and -not (Test-Path -LiteralPath $assetDestDir)) {
                    try {
                        Move-Item -LiteralPath $backupDir -Destination $assetDestDir -Force
                    } catch {
                        Write-Warning "[unity-adapter] Rollback restore failed for '$aid': $_"
                    }
                }
                $failedCount++
                $results += [ordered]@{
                    id             = $aid
                    status         = "import_failed"
                    source_kind    = $sourceKind
                    source         = $srcPath
                    imported_paths = @()
                }
                Write-Warning "[unity-adapter] Failed importing '$aid': $_"
            }
        }

        $report = [ordered]@{
            engine         = "unity"
            project_dir    = $projectDir
            generated_at   = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
            total_count    = $targets.Count
            imported_count = $importedCount
            failed_count   = $failedCount
            results        = $results
        }
        Write-JsonAtomic -Path $reportPath -Object $report
        Write-Host "[unity-adapter] Wrote report: $reportPath ($importedCount/$($targets.Count) imported)"
    })

    Map = $mod.NewBoundScriptBlock({
        param([hashtable]$Context)
        throw "NotSupportedError: Unity adapter does not support headless 'map' command. Author or edit Unity scenes inside the Unity Editor."
    })

    Test = $mod.NewBoundScriptBlock({
        param([hashtable]$Context)
        $unityExe = Resolve-UnityExe -Context $Context
        $timeout = if ($Context.Params["TimeoutSeconds"] -gt 0) { [int]$Context.Params["TimeoutSeconds"] } else { 600 }
        $resultsXml = Join-Path $Context.ProjectDir "Logs\unity_test_results.xml"
        $logFile = Join-Path $Context.ProjectDir "Logs\unity_test.log"
        New-Item -ItemType Directory -Path (Split-Path -Parent $logFile) -Force | Out-Null

        $testArgs = @(
            "-batchmode", "-nographics", "-projectPath", $Context.ProjectDir,
            "-runTests", "-testPlatform", "EditMode",
            "-testResults", $resultsXml,
            "-logFile", $logFile
        )
        if ($Context.Params["Filter"]) {
            $testArgs += @("-testFilter", $Context.Params["Filter"])
        }

        Write-Host "`n=== Running Unity EditMode Tests (Batchmode) ==="
        Invoke-UnityExternalWithTimeout -FilePath $unityExe -Arguments $testArgs -TimeoutSeconds $timeout -StepLabel "Unity EditMode tests"
    })
}
