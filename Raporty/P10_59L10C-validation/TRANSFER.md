# SportCamHUD P10.59L10c — Transfer paczki walidacyjnej (DELLUCK / poza siecią domową)

- **Repozytorium:** `https://github.com/malcerz/SportCamHUD`
- **Gałąź transferu:** `reports`
- **Ścieżka archiwum w repozytorium:** `Raporty/P10_59L10C-validation/SportCamHUD-P10_59L10C-delluck-standalone.zip`
- **Oczekiwany SHA-256 ZIP:** `e3e4a68ad6607c17b9fbbecf77212fba2bd36c0875fb99431d9e78e0fc9a6b13`
- **Rozmiar ZIP:** `154654` B
- **Baza publiczna (`1.19.0`):** `cb3b6fc6d12c9e39950fedc35292e0c3e9de08bd` (`origin/main`)
- **Commit docelowy (`main`):** `8ddd9251c45e62638e585a977096b885bbb52648` (`P10.59L10b: GPU 2x box-prefilter + Lanczos-3 scaler for Generic D3D11`)
- **Nowa DLL Generic (`runtime/generic/bin/sc_h_d3d11_generic.dll`):**
  - Rozmiar: `120320` B
  - SHA-256: `8cd36776631e14029041bba08d938fcb98b5cb5d97ce0aebab33e5d8c2809053`
  - Licencja: `GPL-3.0-or-later` (źródła w `cb3b6fc` + `SportCamHUD-cb3b6fc-to-8ddd9251.bundle`: `src/native/generic/d3d11_generic/`, `tools/build_generic_d3d11.py`, `LICENSE`, `THIRD_PARTY_NOTICES.txt`)
- **Kopia rollback (`rollback/sc_h_d3d11_generic.dll.1.19.0`):**
  - Rozmiar: `116736` B
  - SHA-256: `8bb2a2a8d26eb4de7898b4361688a83e1ba9db8c5482c8be25209b01ee90fc73`

## 1. Pobranie paczki z gałęzi `reports`

### Wariant A — przez `git` (zalecany, zapis binarny bezpieczny w PowerShell 5.1)

```powershell
$zipOut = "C:\_DEV\SportCamHUD-P10_59L10C-delluck-standalone.zip"
git -C C:\_DEV\SportCamHUD-generic fetch origin reports
cmd /c "git -C C:\_DEV\SportCamHUD-generic cat-file blob origin/reports:Raporty/P10_59L10C-validation/SportCamHUD-P10_59L10C-delluck-standalone.zip > `"$zipOut`""
```

### Wariant B — bezpośrednie pobranie HTTP z GitHub (`raw`)

```powershell
$zipOut = "C:\_DEV\SportCamHUD-P10_59L10C-delluck-standalone.zip"
$url = "https://raw.githubusercontent.com/malcerz/SportCamHUD/reports/Raporty/P10_59L10C-validation/SportCamHUD-P10_59L10C-delluck-standalone.zip"
Invoke-WebRequest -Uri $url -OutFile $zipOut -UseBasicParsing
```

## 2. Weryfikacja SHA-256 po pobraniu

```powershell
$expected = "e3e4a68ad6607c17b9fbbecf77212fba2bd36c0875fb99431d9e78e0fc9a6b13"
$actual = (Get-FileHash -Algorithm SHA256 -LiteralPath "C:\_DEV\SportCamHUD-P10_59L10C-delluck-standalone.zip").Hash.ToLowerInvariant()
if ($actual -ne $expected) { throw "SHA-256 mismatch: $actual != $expected" }
Write-Host "SHA-256 OK: $actual"
```

## 3. Rozpakowanie i aktualizacja stanowiska

```powershell
Expand-Archive -LiteralPath "C:\_DEV\SportCamHUD-P10_59L10C-delluck-standalone.zip" -DestinationPath "C:\_DEV\SportCamHUD-P10_59L10C-validation" -Force
cd C:\_DEV\SportCamHUD-P10_59L10C-validation
powershell -ExecutionPolicy Bypass -File .\Apply_P10_59L10C_Validation.ps1 -TargetPath C:\_DEV\SportCamHUD-generic
```

Powrót (rollback do DLL `1.19.0`):

```powershell
powershell -ExecutionPolicy Bypass -File .\Rollback_P10_59L10C.ps1 -TargetPath C:\_DEV\SportCamHUD-generic
```
