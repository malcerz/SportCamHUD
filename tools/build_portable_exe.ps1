# SportCamHUD One-Command Portable EXE Build Script for Windows 11 x64
[CmdletBinding()]
param(
    [switch]$SkipNuitka,
    [switch]$SkipZip
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Definition
$RepoRoot = (Resolve-Path "$ScriptDir\..").Path

Set-Location $RepoRoot

$ArgsList = @()
if ($SkipNuitka) { $ArgsList += "--skip-nuitka" }
if ($SkipZip)    { $ArgsList += "--skip-zip" }

Write-Host "=======================================================" -ForegroundColor Cyan
Write-Host " SportCamHUD Portable EXE Build Pipeline" -ForegroundColor Cyan
Write-Host " Repo: $RepoRoot" -ForegroundColor Cyan
Write-Host "=======================================================" -ForegroundColor Cyan

python "$RepoRoot\tools\build_portable_exe.py" @ArgsList

if ($LASTEXITCODE -ne 0) {
    Write-Host "[!] Build failed with exit code $LASTEXITCODE" -ForegroundColor Red
    exit $LASTEXITCODE
}

Write-Host "[+] Build script finished successfully!" -ForegroundColor Green
