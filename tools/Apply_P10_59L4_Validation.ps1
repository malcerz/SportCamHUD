<#
.SYNOPSIS
    Offline-safe checkout updater and app-local runtime validator for SportCamHUD (P10.59L4/L6).

.DESCRIPTION
    Supports BOTH -CloneFresh and updating an existing checkout without losing user layouts,
    private fonts (e.g. Digital-7), custom graphics, presets, queue, or preferences.
    Provisions missing app-local VC++ and Python runtime DLLs (msvcp140.dll, vcruntime140.dll,
    vcruntime140_1.dll, python/python3*.dll) strictly from trusted local sources offline,
    verifying x64 PE machine architecture (0x8664), Authenticode publisher signature, and SHA-256.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $false)]
    [string]$TargetPath = (Split-Path -Parent $PSScriptRoot),

    [Parameter(Mandatory = $false)]
    [string]$SourceRepo = "",

    [Parameter(Mandatory = $false)]
    [string]$BundleZip = "",

    [Parameter(Mandatory = $false)]
    [string]$Branch = "main",

    [switch]$CloneFresh,

    [switch]$ArchiveLegacy,

    [switch]$SkipDistCheck,

    [Parameter(Mandatory = $false)]
    [string]$BackupRoot = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Write-Info([string]$Msg) {
    Write-Host "[P10.59L6 APPLY] $Msg"
}

function Test-PeX64 {
    param([Parameter(Mandatory = $true)][string]$Path)
    $fs = [System.IO.File]::OpenRead($Path)
    try {
        $br = New-Object System.IO.BinaryReader($fs)
        if ($fs.Length -lt 64) { return $false }
        $mz = $br.ReadUInt16()
        if ($mz -ne 0x5A4D) { return $false }
        $fs.Seek(60, [System.IO.SeekOrigin]::Begin) | Out-Null
        $peOffset = $br.ReadInt32()
        if ($peOffset -lt 0 -or ($peOffset + 6) -gt $fs.Length) { return $false }
        $fs.Seek($peOffset, [System.IO.SeekOrigin]::Begin) | Out-Null
        $peSig = $br.ReadUInt32()
        if ($peSig -ne 0x00004550) { return $false }
        $machine = $br.ReadUInt16()
        return ($machine -eq 0x8664)
    }
    finally {
        $fs.Dispose()
    }
}

function Assert-TrustedRuntimeDll {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][ValidateSet("vcruntime", "python")][string]$Kind
    )
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw "Brak pliku DLL: $Path"
    }
    if (-not (Test-PeX64 -Path $Path)) {
        throw "Nieprawidlowa architektura PE (oczekiwano x64 / 0x8664): $Path"
    }
    $sig = Get-AuthenticodeSignature -FilePath $Path
    if ($sig.Status -ne [System.Management.Automation.SignatureStatus]::Valid -or $null -eq $sig.SignerCertificate) {
        throw "Odrzucono DLL bez waznego podpisu Authenticode ($($sig.Status)): $Path"
    }
    $subj = $sig.SignerCertificate.Subject
    if ($Kind -eq "vcruntime" -and ($subj -notmatch "Microsoft Corporation")) {
        throw "Odrzucono VC++ DLL od niezaufanego wydawcy ($subj): $Path"
    }
    if ($Kind -eq "python" -and ($subj -notmatch "Python Software Foundation|Microsoft Corporation")) {
        throw "Odrzucono Python DLL od niezaufanego wydawcy ($subj): $Path"
    }
    return (Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash.ToLowerInvariant()
}

function Copy-VerifiedDll {
    param(
        [Parameter(Mandatory = $true)][string]$SourceFile,
        [Parameter(Mandatory = $true)][string]$DestFile,
        [Parameter(Mandatory = $true)][ValidateSet("vcruntime", "python")][string]$Kind
    )
    $srcHash = Assert-TrustedRuntimeDll -Path $SourceFile -Kind $Kind
    $destDir = Split-Path -Parent $DestFile
    if (-not (Test-Path -LiteralPath $destDir)) {
        New-Item -ItemType Directory -Path $destDir -Force | Out-Null
    }
    if (Test-Path -LiteralPath $DestFile -PathType Leaf) {
        try {
            $dstHash = Assert-TrustedRuntimeDll -Path $DestFile -Kind $Kind
            if ($dstHash -eq $srcHash) {
                return [PSCustomObject]@{ File = $DestFile; Status = "ok_existing"; Sha256 = $dstHash; Source = $SourceFile }
            }
        }
        catch {
            Write-Info "Istniejący plik nie przeszedł weryfikacji — zostanie zastąpiony: $DestFile"
        }
    }
    $tmp = "$DestFile.tmp.$([System.Diagnostics.Process]::GetCurrentProcess().Id)"
    Copy-Item -LiteralPath $SourceFile -Destination $tmp -Force
    $copiedHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $tmp).Hash.ToLowerInvariant()
    if ($copiedHash -ne $srcHash) {
        Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue
        throw "Niezgodnosc SHA-256 po skopiowaniu $SourceFile -> $DestFile ($copiedHash != $srcHash)"
    }
    Move-Item -LiteralPath $tmp -Destination $DestFile -Force
    return [PSCustomObject]@{ File = $DestFile; Status = "copied"; Sha256 = $copiedHash; Source = $SourceFile }
}

function Get-TrustedPythonBasePrefix {
    $candidates = @()
    foreach ($cmd in @("py -3.14", "python")) {
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        try {
            $parts = $cmd -split " "
            if ($parts.Count -eq 2) {
                $p = & $parts[0] $parts[1] -c "import sys; print(sys.base_prefix)" 2>$null
            } else {
                $p = & $parts[0] -c "import sys; print(sys.base_prefix)" 2>$null
            }
            if ($LASTEXITCODE -eq 0 -and $p) {
                $pTrim = ($p | Select-Object -First 1).Trim()
                if ($pTrim -and (Test-Path -LiteralPath $pTrim -PathType Container)) {
                    $candidates += $pTrim
                }
            }
        }
        catch {}
        finally {
            $ErrorActionPreference = $prevEap
        }
    }
    $localPy = Get-ChildItem -Path (Join-Path $env:LOCALAPPDATA "Python") -Directory -Filter "pythoncore-3.14*" -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty FullName
    if ($localPy) { $candidates += $localPy }
    return ($candidates | Select-Object -Unique)
}

function Backup-UserData {
    param(
        [Parameter(Mandatory = $true)][string]$RepoDir,
        [Parameter(Mandatory = $true)][string]$BackupDir
    )
    New-Item -ItemType Directory -Path $BackupDir -Force | Out-Null

    # 1. Migrate legacy dirty repo def_layout.json into per-user LOCALAPPDATA config before update
    $repoLayout = Join-Path $RepoDir "def_layout.json"
    $userConfigDir = Join-Path $env:LOCALAPPDATA "SportCamHUD\config"
    $userLayout = Join-Path $userConfigDir "def_layout.json"
    if (Test-Path -LiteralPath $repoLayout -PathType Leaf) {
        Copy-Item -LiteralPath $repoLayout -Destination (Join-Path $BackupDir "repo_def_layout.json") -Force
        if (-not (Test-Path -LiteralPath $userLayout -PathType Leaf)) {
            $isDirty = $false
            if (Test-Path -LiteralPath (Join-Path $RepoDir ".git")) {
                $st = & git -C $RepoDir status --porcelain -- def_layout.json 2>$null
                if ($LASTEXITCODE -eq 0 -and $st) { $isDirty = $true }
            }
            if ($isDirty) {
                New-Item -ItemType Directory -Path $userConfigDir -Force | Out-Null
                Copy-Item -LiteralPath $repoLayout -Destination $userLayout -Force
                Write-Info "Zmigrwano lokalny zmodyfikowany def_layout.json -> $userLayout"
            }
        }
    }

    foreach ($sub in @(
        @{ Src = (Join-Path $env:LOCALAPPDATA "SportCamHUD\config"); Name = "local_config" },
        @{ Src = (Join-Path $env:LOCALAPPDATA "SportCamHUD\presets"); Name = "local_presets" },
        @{ Src = (Join-Path $env:LOCALAPPDATA "SportCamHUD\session"); Name = "local_session" },
        @{ Src = (Join-Path $env:APPDATA "SportCamHUD"); Name = "roaming" },
        @{ Src = (Join-Path $RepoDir "presets"); Name = "repo_presets" },
        @{ Src = (Join-Path $RepoDir "wzor"); Name = "repo_wzor" },
        @{ Src = (Join-Path $RepoDir "fonts"); Name = "repo_fonts" }
    )) {
        if (Test-Path -LiteralPath $sub.Src -PathType Container) {
            $dst = Join-Path $BackupDir $sub.Name
            Copy-Item -LiteralPath $sub.Src -Destination $dst -Recurse -Force
        }
    }
    Write-Info "Kopia bezpieczenstwa danych uzytkownika zapisana w: $BackupDir"
}

function Restore-ExtraRepoAssets {
    param(
        [Parameter(Mandatory = $true)][string]$RepoDir,
        [Parameter(Mandatory = $true)][string]$BackupDir
    )
    foreach ($pair in @(
        @{ Bak = "repo_presets"; Rel = "presets" },
        @{ Bak = "repo_wzor"; Rel = "wzor" },
        @{ Bak = "repo_fonts"; Rel = "fonts" }
    )) {
        $srcDir = Join-Path $BackupDir $pair.Bak
        if (-not (Test-Path -LiteralPath $srcDir -PathType Container)) { continue }
        $dstBase = Join-Path $RepoDir $pair.Rel
        Get-ChildItem -Path $srcDir -Recurse -File | ForEach-Object {
            $relSub = $_.FullName.Substring($srcDir.Length).TrimStart('\', '/')
            $targetFile = Join-Path $dstBase $relSub
            if (-not (Test-Path -LiteralPath $targetFile -PathType Leaf)) {
                $parent = Split-Path -Parent $targetFile
                if (-not (Test-Path -LiteralPath $parent)) {
                    New-Item -ItemType Directory -Path $parent -Force | Out-Null
                }
                Copy-Item -LiteralPath $_.FullName -Destination $targetFile -Force
                Write-Info "Przywrocono dodatkowy plik uzytkownika: $($pair.Rel)\$relSub"
            }
        }
    }
}

function Repair-AppLocalRuntimeDlls {
    param(
        [Parameter(Mandatory = $true)][string]$RepoDir,
        [string]$TrustedSourceDir = ""
    )
    $vcNames = @("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll")
    $sys32 = Join-Path $env:SystemRoot "System32"
    $pyPrefixes = @(Get-TrustedPythonBasePrefix)

    $vcSearchDirs = New-Object System.Collections.Generic.List[string]
    $pySearchDirs = New-Object System.Collections.Generic.List[string]
    if ($TrustedSourceDir -and (Test-Path -LiteralPath $TrustedSourceDir -PathType Container)) {
        $vcSearchDirs.Add((Join-Path $TrustedSourceDir "python"))
        $vcSearchDirs.Add((Join-Path $TrustedSourceDir "runtime\generic\bin"))
        $pySearchDirs.Add((Join-Path $TrustedSourceDir "python"))
    }
    $pySearchDirs.Add((Join-Path $RepoDir "python"))
    foreach ($p in $pyPrefixes) {
        $vcSearchDirs.Add($p)
        $pySearchDirs.Add($p)
    }
    $vcSearchDirs.Add($sys32)

    $results = New-Object System.Collections.Generic.List[object]

    # Resolve and copy VC++ runtime DLLs into python/ and existing runtime bins
    $vcTargets = @((Join-Path $RepoDir "python"))
    foreach ($rtRel in @("runtime\generic\bin", "runtime\amd\bin")) {
        $rtDir = Join-Path $RepoDir $rtRel
        if (Test-Path -LiteralPath $rtDir -PathType Container) {
            $vcTargets += $rtDir
        }
    }

    foreach ($dll in $vcNames) {
        $src = $null
        foreach ($d in ($vcSearchDirs | Select-Object -Unique)) {
            $cand = Join-Path $d $dll
            if (Test-Path -LiteralPath $cand -PathType Leaf) {
                try {
                    $null = Assert-TrustedRuntimeDll -Path $cand -Kind "vcruntime"
                    $src = $cand
                    break
                }
                catch {
                    Write-Info "Pominieto zrodlo VC++ ($cand): $_"
                }
            }
        }
        if (-not $src) {
            throw "Nie znaleziono offline zaufanego pliku $dll (brak internetu celowo dozwolony tylko dla lokalnych zrodel zaufanych)."
        }
        foreach ($destDir in $vcTargets) {
            $results.Add((Copy-VerifiedDll -SourceFile $src -DestFile (Join-Path $destDir $dll) -Kind "vcruntime"))
        }
    }

    # Resolve and copy Python core DLLs (python3.dll and python3*.dll)
    $pyDestDir = Join-Path $RepoDir "python"
    if (-not (Test-Path -LiteralPath $pyDestDir)) {
        New-Item -ItemType Directory -Path $pyDestDir -Force | Out-Null
    }
    $pyFilesFound = @{}
    foreach ($d in ($pySearchDirs | Select-Object -Unique)) {
        if (-not (Test-Path -LiteralPath $d -PathType Container)) { continue }
        Get-ChildItem -Path $d -File -Filter "python3*.dll" -ErrorAction SilentlyContinue | ForEach-Object {
            if ($_.Name -match "^python3(\d+)?\.dll$" -and -not $pyFilesFound.ContainsKey($_.Name.ToLowerInvariant())) {
                try {
                    $null = Assert-TrustedRuntimeDll -Path $_.FullName -Kind "python"
                    $pyFilesFound[$_.Name.ToLowerInvariant()] = $_.FullName
                }
                catch {
                    Write-Info "Pominieto zrodlo Python DLL ($($_.FullName)): $_"
                }
            }
        }
    }
    if (-not $pyFilesFound.ContainsKey("python3.dll")) {
        throw "Nie znaleziono offline zaufanej biblioteki python\python3.dll."
    }
    $hasVersionedPy = $false
    foreach ($k in $pyFilesFound.Keys) {
        if ($k -match "^python3\d+\.dll$") { $hasVersionedPy = $true }
    }
    if (-not $hasVersionedPy) {
        throw "Nie znaleziono offline zaufanej biblioteki python\python3XX.dll (np. python314.dll)."
    }
    foreach ($entry in ($pyFilesFound.GetEnumerator() | Sort-Object Name)) {
        $destFile = Join-Path $pyDestDir (Split-Path -Leaf $entry.Value)
        $results.Add((Copy-VerifiedDll -SourceFile $entry.Value -DestFile $destFile -Kind "python"))
    }
    return $results
}

$target = [System.IO.Path]::GetFullPath($TargetPath)
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
if (-not $BackupRoot) {
    $BackupRoot = Join-Path $env:LOCALAPPDATA "SportCamHUD\backups\p10_59l6_$stamp"
}

if ($CloneFresh) {
    if (-not $SourceRepo) {
        throw "-CloneFresh wymaga -SourceRepo (sciezka lub URL zrodlowego repozytorium)."
    }
    if (Test-Path -LiteralPath $target) {
        $existingItems = @(Get-ChildItem -LiteralPath $target -Force -ErrorAction SilentlyContinue)
        if ($existingItems.Count -gt 0) {
            throw "Katalog docelowy dla -CloneFresh nie jest pusty: $target"
        }
    }
    Backup-UserData -RepoDir $target -BackupDir $BackupRoot
    Write-Info "Klonowanie swiezego checkoutu ($Branch) -> $target"
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & git clone --branch $Branch $SourceRepo $target 2>&1 | Out-Null
        $cloneEc = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $prevEap
    }
    if ($cloneEc -ne 0) { throw "git clone zakonczony bledem ($cloneEc)" }
    if ((Test-Path -LiteralPath $SourceRepo -PathType Container) -and (Test-Path -LiteralPath (Join-Path $SourceRepo "runtime"))) {
        $dstRt = Join-Path $target "runtime"
        if (-not (Test-Path -LiteralPath $dstRt)) {
            Copy-Item -LiteralPath (Join-Path $SourceRepo "runtime") -Destination $dstRt -Recurse -Force
        }
    }
}
else {
    if (-not (Test-Path -LiteralPath $target -PathType Container)) {
        throw "Brak istniejacego katalogu checkoutu: $target"
    }
    Backup-UserData -RepoDir $target -BackupDir $BackupRoot
    if ($BundleZip) {
        if (-not (Test-Path -LiteralPath $BundleZip -PathType Leaf)) {
            throw "Brak paczki aktualizacyjnej ZIP: $BundleZip"
        }
        Write-Info "Rozpakowywanie paczki przyrostowej (bez nadpisywania layoutu i presetow uzytkownika)..."
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $zip = [System.IO.Compression.ZipFile]::OpenRead($BundleZip)
        try {
            foreach ($entry in $zip.Entries) {
                if (-not $entry.FullName -or $entry.FullName.EndsWith("/")) { continue }
                $rel = $entry.FullName.Replace('/', '\').TrimStart('\')
                $outFile = [System.IO.Path]::GetFullPath((Join-Path $target $rel))
                if (-not $outFile.StartsWith($target, [System.StringComparison]::OrdinalIgnoreCase)) {
                    throw "Niedozwolona sciezka w ZIP: $($entry.FullName)"
                }
                $outParent = Split-Path -Parent $outFile
                if (-not (Test-Path -LiteralPath $outParent)) {
                    New-Item -ItemType Directory -Path $outParent -Force | Out-Null
                }
                [System.IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $outFile, $true)
            }
        }
        finally {
            $zip.Dispose()
        }
    }
    Restore-ExtraRepoAssets -RepoDir $target -BackupDir $BackupRoot
}

Write-Info "Sprawdzanie i uzupelnianie app-local DLL offline..."
$dllReport = Repair-AppLocalRuntimeDlls -RepoDir $target -TrustedSourceDir $SourceRepo
$copiedCount = @($dllReport | Where-Object { $_.Status -eq "copied" }).Count
Write-Info "App-local DLL: sprawdzono=$($dllReport.Count), skopiowano=$copiedCount"

if ($ArchiveLegacy) {
    $provScript = Join-Path $target "tools\provision_runtime.py"
    if (Test-Path -LiteralPath $provScript -PathType Leaf) {
        Write-Info "Uruchamianie kontrolowanej archiwizacji znanych starych bibliotek (--archive-legacy)..."
        & py -3.14 $provScript --archive-legacy
        if ($LASTEXITCODE -ne 0) { throw "provision_runtime.py --archive-legacy nie powiodl sie ($LASTEXITCODE)" }
    }
}

if (-not $SkipDistCheck) {
    $provScript = Join-Path $target "tools\provision_runtime.py"
    if (Test-Path -LiteralPath $provScript -PathType Leaf) {
        & py -3.14 $provScript --check
        if ($LASTEXITCODE -ne 0) { throw "provision_runtime.py --check nie powiodl sie ($LASTEXITCODE)" }
    }
    $distScript = Join-Path $target "tools\runtime_dist_check.py"
    if (Test-Path -LiteralPath $distScript -PathType Leaf) {
        & py -3.14 $distScript $target --dev-tree --load-intel
        if ($LASTEXITCODE -ne 0) { throw "runtime_dist_check.py nie powiodl sie ($LASTEXITCODE)" }
    }
}

Write-Info "ZAKONCZONO POMYSLNIE: $target"
