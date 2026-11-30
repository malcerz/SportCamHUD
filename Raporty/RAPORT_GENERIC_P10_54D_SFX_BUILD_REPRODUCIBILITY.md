# SportCamHUD — P10.54D: utrwalenie mechanizmu budowania EXE

- **Data:** 2026-11-30
- **Stanowisko:** AMD Ryzen 7 7730U with Radeon Graphics (`gfx90c`, Windows 11, CPython `3.14.7`)
- **Repozytorium / gałąź:** `C:\_DEV\SportCamHUD-generic`, `main`
- **Commit bazowy:** `cab4a7791a0246faae416308a88bb0b2cdaffaa7`
- **Commit końcowy (`main`):** `1c9117aec431d0f89304ddcf0f0fe28bdcb1d9e3`
- **Opublikowane pakiety P10.54C:** niezmienione (brak błędów wykrytych w mechanizmie EXE)
- **Status końcowy:** **PASS**

---

## 1. Zakres i wykonane działania

1. **Zabezpieczenie i publikacja źródeł budowania EXE na `main`:**
   - `tools/build_sfx_exe.py` (`143` linie) — generator `BuildInfo.cs`, kompilacja stubu `.NET Framework 4.x x64` przez `csc.exe`, doklejenie payloadu ZIP + 24-bajtowy trailer `SCHUD-SFX-PAYLD1`, zapis `.sha256` oraz `sfx_build_info.json`.
   - `tools/sfx_launcher/SportCamHUDLauncher.cs` (`796` linii) — samorozpakowywacz/launcher GUI x64 (`Subsystem=2`, `CREATE_NO_WINDOW`).
   - `tools/sfx_launcher/SportCamHUD.exe.manifest` (`25` linii) — `asInvoker`, `PerMonitorV2`, `longPathAware`.
   - Potwierdzono, że wymagane wejścia współdzielone (`assets/SportCam.ico`, `tools/build_portable_release.py`) były już śledzone na `main`.
2. **Dokumentacja budowania ZIP i EXE:**
   - Dodano pełną instrukcję w `docs/PORTABLE_ZIP_AND_EXE_RELEASE.md` (wymagania wstępne, `provision_runtime.py --check`, `build_portable_release.py`, pakowanie ZIP + `.sha256`, `build_sfx_exe.py`, opis zachowania launchera i przełączników `--sfx-*`, komendy walidacji).
   - Zaktualizowano `README.md` o sekcję szybkiego budowania Portable ZIP i EXE z linkiem do nowej dokumentacji.
3. **Testy regresyjne budowania SFX:**
   - Dodano `tests/test_sfx_build_reproducibility.py` (2 testy kontraktowe i odtwarzalności: brak prywatnych ścieżek/kluczy/sieci oraz pełny cykl budowy EXE z syntetycznego ZIP, kontrola PE x64 GUI, ekstrakcja + `--sfx-verify`, odrzucenie uszkodzonego payloadu).
4. **Synchronizacja raportów z gałęzią `reports`:**
   - Zsynchronizowano `Raporty/RAPORT_GENERIC_P10_54C_FINAL_ZIP_EXE_RELEASE.md` oraz `Raporty/RAPORT_GENERIC_P10_54D_SFX_BUILD_REPRODUCIBILITY.md` na gałęzi `reports`.

---

## 2. Audyt niezależności od prywatnych ścieżek, ustawień i kluczy

- Skan statyczny `tools/build_sfx_exe.py`, `tools/sfx_launcher/SportCamHUDLauncher.cs` i `tools/sfx_launcher/SportCamHUD.exe.manifest`: **0** wystąpień nazw użytkownika, lokalnych ścieżek (`C:\_DEV`), tokenów (`ghp_`, `github_pat_`), kluczy API ani odwołań sieciowych (`WebClient`, `HttpClient`, `WebRequest`, `Socket`).
- `build_sfx_exe.py` używa wyłącznie ścieżek względem `Path(__file__).resolve().parent.parent`, standardowego kompilatora Windows (`C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe`) oraz metadanych z `portable_manifest.json` i `build_meta.json` wewnątrz przekazanego ZIP.
- Kod aplikacji (`src/`), biblioteki GPU oraz LIVE MUX nie były modyfikowane.

---

## 3. Weryfikacja bezpieczeństwa, aktualizacji i równoczesności (EXE P10.54C)

Wszystkie testy wykonano w czystym, izolowanym środowisku (`PATH=C:\Windows\System32;C:\Windows;C:\Windows\System32\Wbem`, izolowane `USERPROFILE`, `APPDATA`, `LOCALAPPDATA`, `TEMP`, `SPORTCAMHUD_INSTALL_DIR`):

| Test | Wynik | Dowód |
|---|---|---|
| Audyt statyczny źródeł SFX | **PASS** | Brak prywatnych ścieżek, kluczy, haseł i wywołań sieciowych |
| Uszkodzony EXE (1 odwrócony bajt ładunku) | **PASS** | Odrzucony przed zapisem (`rc=2`, `files_written=0`) |
| Ucięty EXE (`400 MiB`) | **PASS** | Odrzucony przed zapisem (`rc=2`, `files_written=0`) |
| Aktualizacja z zachowaniem ustawień użytkownika | **PASS** | Symulacja starszego `build_id=1.14-0000000-older`: zachowane `def_layout.json`, zmodyfikowany `presets/cycling_dashboard_v1.json`, własny `presets/moj_wlasny_preset.json`, wszystkie dane w `%APPDATA%\SportCamHUD`, `%LOCALAPPDATA%\SportCamHUD\cache` i `.telem_map_tiles`; uszkodzony `src/camera_identity.py` przywrócony; niezmieniony stary plik usunięty, zmodyfikowany przez użytkownika zachowany; `--sfx-verify` `rc=0` |
| Równoczesne uruchomienie 2 instancji EXE (zimny start / pierwsza ekstrakcja) | **PASS** | Obie instancje uruchomione równocześnie: mutex `Local\SportCamHUD.SFX.Install` zserializował ekstrakcję (`install begin=1`, `install done=1`, `extraction skipped=1` w `sfx_launcher.log`); oba okna GUI otwarte w `43,92 s` (PID `11448`, `1816`), oba zamknięte czysto `rc=0`; końcowy `--sfx-verify` `7052/7052` OK, `tmp_leftovers=0` |
| Równoczesne uruchomienie 2 instancji EXE (ciepły start) | **PASS** | Obie instancje pominęły ekstrakcję i otworzyły okna GUI w `6,01 s` (PID `37452`, `22516`), obie zamknięte czysto `rc=0` |
| `pytest tests/test_sfx_build_reproducibility.py -v` | **PASS** | `2 passed in 2.21s` (budowa syntetycznego EXE z `main`, kontrola nagłówka PE `0x8664`/`Subsystem=2`, ekstrakcja + `--sfx-verify`, odrzucenie uszkodzonego EXE) |

---

## 4. Podsumowanie końcowe

- **Repozytorium `main`:** `1c9117aec431d0f89304ddcf0f0fe28bdcb1d9e3` (wypchnięty na `origin/main`).
- **Gałąź `reports`:** zsynchronizowana z `origin/reports` wraz z raportami `P10.54C` i `P10.54D`.
- **Opublikowane pakiety `portable-p10-54c-cab4a77`:** nieprzebudowywane (wszystkie kontrole przeszły bez wykrytych błędów).
- **Ustawienia użytkownika (`def_layout.json`, `app_preferences.json`, `export_queue.json`):** nienaruszone.
