# Core environment loader (engine-agnostic).

function Load-DotEnv {
    param(
        [Parameter(Mandatory = $true)]
        [string]$EnvPath
    )

    $map = @{}
    if (Test-Path -LiteralPath $EnvPath) {
        foreach ($line in Get-Content -LiteralPath $EnvPath -Encoding UTF8) {
            $t = $line.Trim()
            if ($t -eq "" -or $t.StartsWith("#")) { continue }
            $idx = $t.IndexOf("=")
            if ($idx -gt 0) {
                $k = $t.Substring(0, $idx).Trim()
                $v = $t.Substring($idx + 1).Trim().Trim('"').Trim("'")
                $map[$k] = $v
            }
        }
    }
    return $map
}
