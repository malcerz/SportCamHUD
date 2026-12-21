<#
.SYNOPSIS
    Generates a human-readable WACK_SUMMARY.md from a Windows App Certification Kit XML report.
    Correctly extracts InnerText of RESULT elements, OPTIONAL flags, message counts,
    mandatory issues, OVERALL_RESULT, and tested package identity.
#>
param(
    [Parameter(Mandatory = $true)]
    [string]$XmlPath,
    [Parameter(Mandatory = $true)]
    [string]$OutSummaryPath,
    [int]$AppCertExitCode = -1,
    [string]$PackageFullName = "",
    [string]$PackageVersion = ""
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $XmlPath)) {
    throw "WACK XML report not found: $XmlPath"
}

[xml]$doc = Get-Content -Path $XmlPath -Encoding UTF8
$reportNode = $doc.REPORT
$overall = [string]$reportNode.GetAttribute("OVERALL_RESULT")
$wackVersion = [string]$reportNode.GetAttribute("VERSION")
$appType = [string]$reportNode.GetAttribute("APP_TYPE")
$genTime = [string]$reportNode.GetAttribute("ReportGenerationTime")

# Extract tested package identity from XML when not passed explicitly
$manifestNode = $doc.SelectSingleNode("//PackageManifest")
$xmlPkgFull = if ($manifestNode) { [string]$manifestNode.GetAttribute("PackageFullName") } else { "" }
$identNode = $doc.SelectSingleNode("//PackageManifest/Package/Identity")
$xmlPkgVer = if ($identNode) { [string]$identNode.GetAttribute("Version") } else { "" }
$xmlPkgArch = if ($identNode) { [string]$identNode.GetAttribute("ProcessorArchitecture") } else { "" }
$xmlPkgPub = if ($identNode) { [string]$identNode.GetAttribute("Publisher") } else { "" }

if (-not $PackageFullName) { $PackageFullName = $xmlPkgFull }
if (-not $PackageVersion) { $PackageVersion = $xmlPkgVer }

$tests = $doc.SelectNodes("//TEST")
$rows = @()
$mandatoryIssues = @()
$counts = @{
    PASS_OPT_TRUE = 0; PASS_OPT_FALSE = 0
    FAIL_OPT_TRUE = 0; FAIL_OPT_FALSE = 0
    WARNING_OPT_TRUE = 0; WARNING_OPT_FALSE = 0
    OTHER = 0
    TOTAL_MESSAGES = 0
}

foreach ($t in $tests) {
    $idx = [string]$t.GetAttribute("INDEX")
    $name = ([string]$t.GetAttribute("NAME")) -replace "\|", "/"
    $optRaw = ([string]$t.GetAttribute("OPTIONAL")).Trim().ToLowerInvariant()
    $optBool = ($optRaw -eq "true")
    $optLabel = if ($optBool) { "true" } else { "false" }

    $resNode = $t.SelectSingleNode("RESULT")
    $res = if ($resNode) { $resNode.InnerText.Trim().ToUpperInvariant() } else { "UNKNOWN" }

    $desc = (([string]$t.GetAttribute("DESCRIPTION")) -replace "\s+", " ").Trim() -replace "\|", "/"
    if ($desc.Length -gt 140) { $desc = $desc.Substring(0, 140) + "..." }

    $msgNodes = $t.SelectNodes(".//MESSAGE")
    $msgTexts = @()
    if ($msgNodes) {
        foreach ($m in $msgNodes) {
            $mt = (([string]$m.GetAttribute("TEXT")) -replace "\s+", " ").Trim()
            if ($mt) { $msgTexts += $mt }
        }
    }
    $msgCount = $msgTexts.Count
    $counts.TOTAL_MESSAGES += $msgCount

    if ($res -eq "PASS") {
        if ($optBool) { $counts.PASS_OPT_TRUE++ } else { $counts.PASS_OPT_FALSE++ }
    } elseif ($res -eq "FAIL") {
        if ($optBool) { $counts.FAIL_OPT_TRUE++ } else { $counts.FAIL_OPT_FALSE++ }
    } elseif ($res -eq "WARNING") {
        if ($optBool) { $counts.WARNING_OPT_TRUE++ } else { $counts.WARNING_OPT_FALSE++ }
    } else {
        $counts.OTHER++
    }

    $row = [PSCustomObject]@{
        Index = $idx
        Name = $name
        Optional = $optLabel
        Result = $res
        MessageCount = $msgCount
        Messages = $msgTexts
        Description = $desc
    }
    $rows += $row

    if (-not $optBool -and $res -ne "PASS") {
        $mandatoryIssues += $row
    }
}

$totalPass = $counts.PASS_OPT_TRUE + $counts.PASS_OPT_FALSE
$totalFail = $counts.FAIL_OPT_TRUE + $counts.FAIL_OPT_FALSE
$totalWarn = $counts.WARNING_OPT_TRUE + $counts.WARNING_OPT_FALSE

$exitNote = if ($AppCertExitCode -ge 0) {
    "``$AppCertExitCode`` *(uwaga: kod wyjscia 0 z appcert.exe oznacza jedynie poprawne wykonanie narzedzia, NIE automatyczny wynik PASS certyfikacji)*"
} else {
    "``N/A`` *(podsumowanie wygenerowane offline z XML)*"
}

$lines = @(
    "# Windows App Certification Kit (WACK) — Summary",
    "",
    "## Package Identity & Run Metadata",
    "",
    "- **PackageFullName:** ``$PackageFullName``",
    "- **Package Version:** ``$PackageVersion``",
    "- **Architecture:** ``$xmlPkgArch``",
    "- **Publisher:** ``$xmlPkgPub``",
    "- **APP_TYPE:** ``$appType``",
    "- **WACK Version:** ``$wackVersion``",
    "- **ReportGenerationTime:** ``$genTime``",
    "- **appcert.exe Exit Code:** $exitNote",
    "- **OVERALL_RESULT:** ``$overall``",
    "- **XML Report:** ``$XmlPath``",
    "",
    "## Summary Counts",
    "",
    "| Category | Mandatory (``OPTIONAL=false``) | Optional (``OPTIONAL=true``) | Total |",
    "|---|---:|---:|---:|",
    "| **PASS** | $($counts.PASS_OPT_FALSE) | $($counts.PASS_OPT_TRUE) | $totalPass |",
    "| **WARNING** | $($counts.WARNING_OPT_FALSE) | $($counts.WARNING_OPT_TRUE) | $totalWarn |",
    "| **FAIL** | $($counts.FAIL_OPT_FALSE) | $($counts.FAIL_OPT_TRUE) | $totalFail |",
    "| **OTHER** | - | - | $($counts.OTHER) |",
    "| **Total Tests** | $($counts.PASS_OPT_FALSE + $counts.WARNING_OPT_FALSE + $counts.FAIL_OPT_FALSE) | $($counts.PASS_OPT_TRUE + $counts.WARNING_OPT_TRUE + $counts.FAIL_OPT_TRUE) | $($rows.Count) |",
    "",
    "- **Total Messages:** ``$($counts.TOTAL_MESSAGES)``",
    "- **Mandatory Issues (``OPTIONAL=false`` and ``RESULT != PASS``):** ``$($mandatoryIssues.Count)``",
    "",
    "## Mandatory Issues (OPTIONAL=false)",
    ""
)

if ($mandatoryIssues.Count -eq 0) {
    $lines += "None — all mandatory tests passed."
} else {
    foreach ($mi in $mandatoryIssues) {
        $lines += "### [INDEX $($mi.Index)] $($mi.Name) — **$($mi.Result)** ($($mi.MessageCount) messages)"
        $lines += ""
        foreach ($mt in $mi.Messages) {
            $lines += "- $mt"
        }
        $lines += ""
    }
}

$lines += @(
    "## All Test Results",
    "",
    "| INDEX | Test | OPTIONAL | RESULT | Messages | Description |",
    "|---:|---|---|---|---:|---|"
)

foreach ($r in $rows) {
    $lines += "| $($r.Index) | $($r.Name) | ``$($r.Optional)`` | **$($r.Result)** | $($r.MessageCount) | $($r.Description) |"
}

$nonPassWithMsgs = $rows | Where-Object { $_.MessageCount -gt 0 }
if ($nonPassWithMsgs) {
    $lines += ""
    $lines += "## Messages by Test"
    $lines += ""
    foreach ($r in $nonPassWithMsgs) {
        $lines += "### [INDEX $($r.Index)] $($r.Name) — ``OPTIONAL=$($r.Optional)``, **$($r.Result)** ($($r.MessageCount) messages)"
        $lines += ""
        foreach ($mt in $r.Messages) {
            $lines += "- $mt"
        }
        $lines += ""
    }
}

$outDir = Split-Path -Parent $OutSummaryPath
if ($outDir -and -not (Test-Path $outDir)) {
    New-Item -ItemType Directory -Path $outDir -Force | Out-Null
}
$lines | Set-Content -Path $OutSummaryPath -Encoding UTF8
Write-Host "Summary written to: $OutSummaryPath (OVERALL_RESULT=$overall, PASS=$totalPass, WARNING=$totalWarn, FAIL=$totalFail, MANDATORY_ISSUES=$($mandatoryIssues.Count))"
