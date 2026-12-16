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
    [string]$GitBundle = "",

    [Parameter(Mandatory = $false)]
    [string]$ExpectedBaseCommit = "",

    [Parameter(Mandatory = $false)]
    [string]$ExpectedTargetCommit = "",

    [Parameter(Mandatory = $false)]
    [string]$ValidationBranch = "",

    [Parameter(Mandatory = $false)]
    [string]$Branch = "main",

    [Parameter(Mandatory = $false)]
    [string]$PythonExe = "",

    [Parameter(Mandatory = $false)]
    [string[]]$TestModules = @(),

    [switch]$AllowMissingPytest,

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

function Test-PythonVersionCompatible {
    param(
        [Parameter(Mandatory = $true)][string]$ExePath,
        [int]$MinMajor = 3,
        [int]$MinMinor = 14
    )
    if (-not (Test-Path -LiteralPath $ExePath -PathType Leaf)) {
        return $false
    }
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & $ExePath -c "import sys; raise SystemExit(0 if sys.version_info[:2] >= ($MinMajor, $MinMinor) else 1)" 2>$null | Out-Null
        return ($LASTEXITCODE -eq 0)
    }
    catch {
        return $false
    }
    finally {
        $ErrorActionPreference = $prevEap
    }
}

function Resolve-ProjectPython {
    param(
        [Parameter(Mandatory = $true)][string]$RepoDir,
        [string]$ExplicitPython = "",
        [switch]$RequirePytest
    )
    if ($ExplicitPython) {
        if (-not (Test-PythonVersionCompatible -ExePath $ExplicitPython)) {
            throw "Wskazany interpreter Python jest nieobecny lub niezgodny (wymagany >= 3.14): $ExplicitPython"
        }
        if ($RequirePytest) {
            $prevEap = $ErrorActionPreference
            $ErrorActionPreference = "Continue"
            try {
                & $ExplicitPython -c "import pytest" 2>$null | Out-Null
                if ($LASTEXITCODE -ne 0) {
                    throw "Wskazany interpreter Python 3.14+ nie posiada modulu pytest: $ExplicitPython"
                }
            }
            finally {
                $ErrorActionPreference = $prevEap
            }
        }
        return $ExplicitPython
    }

    $candidates = New-Object System.Collections.Generic.List[string]
    foreach ($localCand in @(
        (Join-Path $RepoDir ".venv\Scripts\python.exe"),
        (Join-Path $RepoDir "python\python.exe")
    )) {
        if (Test-Path -LiteralPath $localCand -PathType Leaf) {
            $candidates.Add($localCand)
        }
    }

    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        if (Get-Command py -ErrorAction SilentlyContinue) {
            $py314 = (& py -3.14 -c "import sys; print(sys.executable)" 2>$null | Select-Object -First 1)
            if ($LASTEXITCODE -eq 0 -and $py314) {
                $candidates.Add($py314.Trim())
            }
        }
        foreach ($cmdPy in @(Get-Command python -All -ErrorAction SilentlyContinue)) {
            if ($cmdPy -and $cmdPy.Source -and ($cmdPy.Source -notmatch "\\WindowsApps\\python\.exe$")) {
                $candidates.Add($cmdPy.Source)
            }
        }
        $localCores = Get-ChildItem -Path (Join-Path $env:LOCALAPPDATA "Python") -Directory -Filter "pythoncore-3.14*" -ErrorAction SilentlyContinue |
            Sort-Object Name -Descending
        foreach ($dir in $localCores) {
            $candExe = Join-Path $dir.FullName "python.exe"
            if (Test-Path -LiteralPath $candExe -PathType Leaf) {
                $candidates.Add($candExe)
            }
        }
    }
    finally {
        $ErrorActionPreference = $prevEap
    }

    $compat = New-Object System.Collections.Generic.List[string]
    foreach ($cand in ($candidates | Select-Object -Unique)) {
        if (Test-PythonVersionCompatible -ExePath $cand) {
            $compat.Add($cand)
        }
    }
    if ($compat.Count -eq 0) {
        throw "Nie znaleziono interpretera Python >= 3.14 (sprawdzono .venv, python\\python.exe, py -3.14 oraz PATH)."
    }

    if ($RequirePytest) {
        $ErrorActionPreference = "Continue"
        try {
            foreach ($cand in $compat) {
                & $cand -c "import pytest" 2>$null | Out-Null
                if ($LASTEXITCODE -eq 0) {
                    return $cand
                }
            }
        }
        finally {
            $ErrorActionPreference = $prevEap
        }
        return ""
    }
    return $compat[0]
}

function Get-TrustedPythonBasePrefix {
    $candidates = @()
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        if (Get-Command py -ErrorAction SilentlyContinue) {
            $p = & py -3.14 -c "import sys; print(sys.base_prefix)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $p) {
                $pTrim = ($p | Select-Object -First 1).Trim()
                if ($pTrim -and (Test-Path -LiteralPath $pTrim -PathType Container)) {
                    $candidates += $pTrim
                }
            }
        }
        foreach ($cmdPy in @(Get-Command python -All -ErrorAction SilentlyContinue)) {
            if ($cmdPy -and $cmdPy.Source -and (Test-PythonVersionCompatible -ExePath $cmdPy.Source)) {
                $p = & $cmdPy.Source -c "import sys; print(sys.base_prefix)" 2>$null
                if ($LASTEXITCODE -eq 0 -and $p) {
                    $pTrim = ($p | Select-Object -First 1).Trim()
                    if ($pTrim -and (Test-Path -LiteralPath $pTrim -PathType Container)) {
                        $candidates += $pTrim
                    }
                }
            }
        }
    }
    catch {}
    finally {
        $ErrorActionPreference = $prevEap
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
    if ($GitBundle) {
        if (-not (Test-Path -LiteralPath $GitBundle -PathType Leaf)) {
            throw "Brak pliku git bundle: $GitBundle"
        }
        if (-not (Test-Path -LiteralPath (Join-Path $target ".git"))) {
            throw "Katalog docelowy dla -GitBundle nie jest repozytorium Git: $target"
        }
        $curHead = (& git -C $target rev-parse HEAD).Trim()
        if ($LASTEXITCODE -ne 0 -or -not $curHead) {
            throw "Nie mozna odczytac HEAD w $target"
        }
        $curBranch = (& git -C $target branch --show-current).Trim()

        if ($ExpectedBaseCommit) {
            $prevEap = $ErrorActionPreference
            $ErrorActionPreference = "Continue"
            try {
                & git -C $target cat-file -e "$ExpectedBaseCommit^{commit}" 2>$null | Out-Null
                $hasBase = ($LASTEXITCODE -eq 0)
                if (-not $hasBase) {
                    $hasOrigin = ((& git -C $target remote 2>$null) -contains "origin")
                    if ($hasOrigin) {
                        Write-Info "Brak lokalnego commita bazowego $ExpectedBaseCommit — proba git fetch origin..."
                        & git -C $target fetch origin 2>$null | Out-Null
                        & git -C $target cat-file -e "$ExpectedBaseCommit^{commit}" 2>$null | Out-Null
                        $hasBase = ($LASTEXITCODE -eq 0)
                    }
                }
            }
            finally {
                $ErrorActionPreference = $prevEap
            }
            if (-not $hasBase) {
                throw "Brak commita bazowego bundle ($ExpectedBaseCommit) w $target. Pobierz brakujaca baze ('git fetch origin') lub uzyj pelnego bundle zawierajacego przodka aktualnego HEAD ($curHead)."
            }
        }

        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        try {
            $verifyOut = (& git -C $target bundle verify $GitBundle 2>&1 | Out-String)
            $verifyEc = $LASTEXITCODE
        }
        finally {
            $ErrorActionPreference = $prevEap
        }
        if ($verifyEc -ne 0) {
            throw "Weryfikacja git bundle nie powiodla sie (brak wymaganego commita bazowego w $target): $verifyOut"
        }

        & git -C $target fetch $GitBundle "refs/heads/*:refs/remotes/bundle_apply/*"
        if ($LASTEXITCODE -ne 0) {
            throw "git fetch z bundle nie powiodl sie."
        }
        $targetCommit = $ExpectedTargetCommit
        if (-not $targetCommit) {
            $targetCommit = (& git -C $target rev-parse "refs/remotes/bundle_apply/$Branch").Trim()
            if ($LASTEXITCODE -ne 0 -or -not $targetCommit) {
                throw "Nie znaleziono galezi '$Branch' w bundle $GitBundle"
            }
        }

        if ($curHead -ne $targetCommit) {
            $prevEap = $ErrorActionPreference
            $ErrorActionPreference = "Continue"
            try {
                & git -C $target merge-base --is-ancestor $curHead $targetCommit 2>$null | Out-Null
                $canFf = ($LASTEXITCODE -eq 0)
            }
            finally {
                $ErrorActionPreference = $prevEap
            }
            if ($canFf) {
                if ($curBranch -ne $Branch) {
                    throw "Oczekiwano galezi '$Branch' w $target (aktualna: '$curBranch'). Przelacz recznie lub podaj -ValidationBranch."
                }
                Write-Info "Fast-forward $Branch ($curHead -> $targetCommit) z offline bundle..."
                & git -C $target merge --ff-only $targetCommit
                if ($LASTEXITCODE -ne 0) {
                    throw "git merge --ff-only do $targetCommit nie powiodl sie."
                }
            }
            else {
                $divCommits = ((& git -C $target log --oneline "$targetCommit..$curHead" 2>$null) -join "; ")
                if ($ValidationBranch) {
                    $bakBranch = "backup/pre-validation-$stamp"
                    & git -C $target branch $bakBranch $curHead
                    if ($LASTEXITCODE -ne 0) { throw "Nie udalo sie utworzyc galezi zapasowej $bakBranch" }
                    Write-Info "Rozbiezna historia na '$curBranch' ($divCommits) — pozostawiam '$curBranch' bez zmian i tworze osobna galaz '$ValidationBranch' @ $targetCommit."
                    & git -C $target checkout -B $ValidationBranch $targetCommit
                    if ($LASTEXITCODE -ne 0) { throw "Nie udalo sie przelaczyc na galaz walidacyjna $ValidationBranch" }
                }
                else {
                    throw "Wykryto rozbiezna historie na galezi '$curBranch' ($curHead vs $targetCommit; lokalne commity: $divCommits). Nie wymuszam scalenia ani resetu. Podaj -ValidationBranch <nazwa>, aby utworzyc osobna galaz walidacyjna bez naruszania '$curBranch'."
                }
            }
        }
        else {
            Write-Info "Repozytorium jest juz na docelowym commicie $targetCommit."
        }
    }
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

$projectPy = Resolve-ProjectPython -RepoDir $target -ExplicitPython $PythonExe
Write-Info "Wybrany interpreter projektu (>= 3.14): $projectPy"

if ($ArchiveLegacy) {
    $provScript = Join-Path $target "tools\provision_runtime.py"
    if (Test-Path -LiteralPath $provScript -PathType Leaf) {
        Write-Info "Uruchamianie kontrolowanej archiwizacji znanych starych bibliotek (--archive-legacy)..."
        & $projectPy $provScript --archive-legacy
        if ($LASTEXITCODE -ne 0) { throw "provision_runtime.py --archive-legacy nie powiodl sie ($LASTEXITCODE)" }
    }
}

if (-not $SkipDistCheck) {
    $provScript = Join-Path $target "tools\provision_runtime.py"
    if (Test-Path -LiteralPath $provScript -PathType Leaf) {
        & $projectPy $provScript --check --no-download
        if ($LASTEXITCODE -ne 0) { throw "provision_runtime.py --check --no-download nie powiodl sie ($LASTEXITCODE)" }
    }
    $distScript = Join-Path $target "tools\runtime_dist_check.py"
    if (Test-Path -LiteralPath $distScript -PathType Leaf) {
        & $projectPy $distScript $target --dev-tree --load-intel
        if ($LASTEXITCODE -ne 0) { throw "runtime_dist_check.py nie powiodl sie ($LASTEXITCODE)" }
    }
}

if ($TestModules -and $TestModules.Count -gt 0) {
    $testPy = Resolve-ProjectPython -RepoDir $target -ExplicitPython $PythonExe -RequirePytest
    if (-not $testPy) {
        if ($AllowMissingPytest) {
            Write-Info "Uwaga: brak modulu pytest w srodowisku Python >= 3.14 (pominieto na wyrazne -AllowMissingPytest)."
        }
        else {
            throw "Brak modulu pytest w zadnym z wykrytych interpreterow Python >= 3.14 (odmawiam uruchomienia testow na starszym Pythonie z PATH)."
        }
    }
    else {
        Write-Info "Uruchamianie testow weryfikacyjnych ($testPy): $($TestModules -join ', ')"
        Push-Location $target
        try {
            & $testPy -m pytest @TestModules -q
            if ($LASTEXITCODE -ne 0) {
                throw "Testy weryfikacyjne pytest nie przeszly (kod wyjscia: $LASTEXITCODE)."
            }
        }
        finally {
            Pop-Location
        }
    }
}

Write-Info "ZAKONCZONO POMYSLNIE: $target"
