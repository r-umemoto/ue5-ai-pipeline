# Adapter Contract & Standardized Import Report Validator.

function Assert-AdapterContract {
    param(
        [Parameter(Mandatory = $true)]
        $Adapter,

        [string]$ExpectedName
    )

    if ($null -eq $Adapter) {
        throw "AdapterLoadError: Adapter script returned null."
    }

    if (-not ($Adapter.PSObject.Properties.Name -contains "Name")) {
        throw "AdapterLoadError: Adapter object is missing required property 'Name'."
    }
    if (-not ($Adapter.Name -is [string]) -or [string]::IsNullOrWhiteSpace($Adapter.Name)) {
        throw "AdapterLoadError: Adapter 'Name' must be a non-empty string."
    }
    if ($ExpectedName -and ($Adapter.Name -ne $ExpectedName)) {
        throw "AdapterLoadError: Adapter Name '$($Adapter.Name)' does not match directory '$ExpectedName'."
    }

    $requiredMethods = @("TestProject", "Init", "Build", "Import", "Map", "Test")
    foreach ($m in $requiredMethods) {
        if (-not ($Adapter.PSObject.Properties.Name -contains $m)) {
            throw "AdapterLoadError: Adapter '$($Adapter.Name)' is missing required ScriptBlock '$m'."
        }
        $val = $Adapter.$m
        if (-not ($val -is [scriptblock])) {
            throw "AdapterLoadError: Adapter '$($Adapter.Name)' member '$m' must be a [scriptblock]."
        }
    }
}

function Assert-ImportReport {
    param(
        [Parameter(Mandatory = $true)]
        [string]$ReportPath
    )

    if (-not (Test-Path -LiteralPath $ReportPath)) {
        throw "ImportReportError: Import finished without producing $ReportPath"
    }

    try {
        $report = Get-Content -LiteralPath $ReportPath -Raw -Encoding UTF8 | ConvertFrom-Json
    } catch {
        throw "ImportReportError: Failed to parse JSON at ${ReportPath}: $_"
    }

    $total = [int]$report.total_count
    $imported = [int]$report.imported_count
    $failed = [int]$report.failed_count
    $results = @($report.results)

    if ($total -le 0) {
        throw "ImportReportError: total_count must be > 0 (got $total) in $ReportPath"
    }
    if (($imported + $failed) -ne $total) {
        throw "ImportReportError: imported_count ($imported) + failed_count ($failed) != total_count ($total) in $ReportPath"
    }
    if ($results.Count -ne $total) {
        throw "ImportReportError: results.Count ($($results.Count)) != total_count ($total) in $ReportPath"
    }
    if ($failed -gt 0) {
        throw "ImportReportError: $failed/$total assets failed to import. See $ReportPath"
    }

    return $report
}
