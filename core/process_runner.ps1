# Shared engine-agnostic external process execution helper with timeout and process-tree kill.

function Invoke-ExternalProcess {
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
