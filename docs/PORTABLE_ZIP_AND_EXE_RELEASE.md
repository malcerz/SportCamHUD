# SportCamHUD — Budowanie wydania Portable ZIP i samodzielnego EXE

Dokument opisuje odtwarzalną procedurę budowy pakietu **Portable ZIP** oraz **samodzielnego pliku EXE** dla Windows x64 na podstawie wybranego commita z gałęzi `main`.

---

## 1. Wymagania wstępne

- System Windows x64 (wbudowany kompilator `.NET Framework 4.x`: `C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe`).
- Środowisko Python projektu (z zależnościami z `pyproject.toml`, `PySide6`, `pefile`).
- Zweryfikowany lokalny runtime w drzewie roboczym (lub dostęp do GitHub Releases dla `tools/provision_runtime.py`).
- Brak prywatnych danych i ustawień w pakiecie — kod oraz `def_layout.json` są eksportowane bezpośrednio z wskazanego commita Git (`git archive` / `git show`), nie z niecommitowanych zmian roboczych.

Sprawdzenie kompletności runtime przed budową:

```powershell
python tools/provision_runtime.py --check --vendors common,amd,intel,nvidia,generic,generic_pascal,app
```

---

## 2. Budowa katalogu Portable i archiwum ZIP

1. Wygeneruj staging portable z konkretnego commita (np. `HEAD` lub pełny hash commita):

```powershell
$COMMIT = (git rev-parse HEAD).Trim()
$SHORT = $COMMIT.Substring(0, 7)
$TAG = "p10-54c-$SHORT"
$STAGE = "dist\$TAG\SportCamHUD"

python tools/build_portable_release.py --commit $COMMIT --target $STAGE
```

Skrypt:
- eksportuje kod aplikacji i domyślny `def_layout.json` / `presets/` z commita `$COMMIT`,
- kopiuje i weryfikuje SHA-256 bibliotek GPU/FFmpeg/telemetry z `runtime/runtime_manifest.json` oraz manifestów Generic/Pascal,
- rasteryzuje mistrzowskie ikony PNG z SVG (`src/assets/icons/svg`),
- pakuje izolowany runtime CPython wraz z domknięciem zależności aplikacji,
- weryfikuje importy oraz brak plików z listy zabronionej (`tests/`, `__pycache__/`, `.log`, `.bak`, `.pdb`, `.mp4`, `.fit`),
- generuje `portable_manifest.json` i `build_meta.json`.

2. Spakuj katalog `$STAGE` do archiwum ZIP z korzeniem `SportCamHUD/` oraz zapisz plik `.sha256`:

```powershell
$ZIP = "dist\$TAG\SportCamHUD-1.15-$TAG-win64-portable.zip"
python -c "import hashlib, pathlib, zipfile; stage=pathlib.Path(r'$STAGE'); zp=pathlib.Path(r'$ZIP'); files=sorted(p for p in stage.rglob('*') if p.is_file()); zf=zipfile.ZipFile(zp,'w',zipfile.ZIP_DEFLATED,compresslevel=6); [zf.write(p,'SportCamHUD/'+p.relative_to(stage).as_posix()) for p in files]; zf.close(); assert zipfile.ZipFile(zp).testzip() is None; h=hashlib.sha256(zp.read_bytes()).hexdigest(); pathlib.Path(str(zp)+'.sha256').write_text(f'{h}  {zp.name}\n',encoding='utf-8',newline='\n'); print(zp.stat().st_size, h)"
```

*(Wskazówka: dla dużych plików zamiast `read_bytes()` zalecane jest strumieniowe liczenie SHA-256 w blokach 8 MiB.)*

---

## 3. Budowa samodzielnego pliku EXE (SFX Launcher)

Samodzielny plik EXE składa się z lekkiego launchera GUI `.NET Framework 4.x x64` (`tools/sfx_launcher/SportCamHUDLauncher.cs`), bajt w bajt doklejonego archiwum Portable ZIP oraz 24-bajtowego trailera (`int64` długość ładunku + magic `SCHUD-SFX-PAYLD1`).

Wymagane pliki źródłowe i konfiguracyjne w repozytorium:
- `tools/build_sfx_exe.py` — generator `BuildInfo.cs`, kompilator stubu `csc.exe`, sklejanie EXE i zapis `.sha256` oraz `sfx_build_info.json`,
- `tools/sfx_launcher/SportCamHUDLauncher.cs` — kod launchera/samorozpakowywacza,
- `tools/sfx_launcher/SportCamHUD.exe.manifest` — manifest Windows (`asInvoker`, `PerMonitorV2`, `longPathAware`),
- `assets/SportCam.ico` — ikona aplikacji.

Polecenie budowy EXE:

```powershell
$EXE_DIR = "dist\$TAG\exe"
$EXE_NAME = "SportCamHUD-1.15-$TAG-win64.exe"

python tools/build_sfx_exe.py `
  --zip $ZIP `
  --sha256-file "$ZIP.sha256" `
  --out-dir $EXE_DIR `
  --name $EXE_NAME
```

Opcjonalnie można przekazać `--file-version 1.15.54.0` (domyślnie `1.15.54.0`).

### Zachowanie launchera EXE
- **Bez uprawnień administratora (`asInvoker`) i bez konsoli**. SFX uruchamia `python\python.exe -s -E SportCamHUD.py` z flagą `CREATE_NO_WINDOW` i kieruje standardowe strumienie do `NUL`. Procesy potomne zachowują własne potoki komunikacji. Krytyczne błędy uruchomienia są sygnalizowane w GUI.
- Szczegółowe logi są domyślnie wyłączone. Aby zapisywać je obok MP4, zaznacz **Zapisuj logi eksportu** w **Ustawienia → Diagnostyka** i zapisz ustawienia. Harness może wymusić zapis przez `SPORTCAMHUD_FORCE_EXPORT_LOGS=1`. Starsze narzędzia pomiarowe AMD mogą przywrócić plik profilowania przez `TELEM_AMD_PROFILE_SIDECAR=1`.
- **Jednorazowe rozpakowanie**: rozpakowuje ładunek do `%LOCALAPPDATA%\Programs\SportCamHUD` (lub ścieżki z `SPORTCAMHUD_INSTALL_DIR`) po uprzedniej weryfikacji SHA-256 całego ładunku. Kolejne uruchomienia sprawdzają `.sfx_install.json` i startują bezpośrednio bez ponownego rozpakowywania.
- **Bezpieczeństwo i równoczesność**:
  - Mutex `Local\SportCamHUD.SFX.Install` serializuje proces instalacji/aktualizacji — równoczesne uruchomienie dwóch instancji powoduje, że druga instancja czeka na zakończenie rozpakowania pierwszej i pomija ekstrakcję.
  - Ochrona przed *path traversal* (`Path.GetFullPath` + weryfikacja prefiksu katalogu docelowego), zapis przez pliki tymczasowe `*.sfxtmp`, weryfikacja rozmiaru i SHA-256 każdego pliku względem `portable_manifest.json`, obsługa długich ścieżek (`\\?\`).
  - Przy aktualizacji zachowywane są `def_layout.json`, zmodyfikowane lub dodane pliki w `presets/` oraz wszystkie dane poza katalogiem aplikacji (`%APPDATA%\SportCamHUD`, cache map w `%USERPROFILE%\.telem_map_tiles` i `%LOCALAPPDATA%\SportCamHUD\cache`).
- **Przełączniki diagnostyczne launchera:** `--sfx-extract-only`, `--sfx-verify[=raport.json]`, `--sfx-reinstall`, `--sfx-quiet`.

---

## 4. Walidacja przed publikacją

```powershell
# Sprawdzenie rozpakowanego runtime (manifest + importy DLL + eksporty Intel)
<katalog_portable>\python\python.exe -s -E tools\runtime_dist_check.py <katalog_portable> --load-intel
python tools\runtime_dist_check.py <katalog_portable> --load-intel

# Weryfikacja integralności rozpakowanego EXE
<sciezka_exe> --sfx-verify=verify.json --sfx-quiet
```

Dodatkowo zalecane jest uruchomienie w czystym środowisku (`PATH=C:\Windows\System32;C:\Windows;C:\Windows\System32\Wbem`, bez zmiennych `PYTHON*` i z izolowanymi `USERPROFILE`/`APPDATA`/`LOCALAPPDATA`/`TEMP`) testu startu i zamknięcia aplikacji oraz krótkiego eksportu przez `tools/generic_d3d11_real_export.py`.
