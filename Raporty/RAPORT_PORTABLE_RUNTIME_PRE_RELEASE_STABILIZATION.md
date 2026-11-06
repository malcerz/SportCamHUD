# RAPORT — stabilizacja runtime i manifestów przed portable EXE (Windows 11 x64)

Data: 2026-11-05 · Sprzęt: wyłącznie RTX 5070 Ti (brak Intel, AMD, Quadro P400). DLL NVIDIA RTX `db946fc2877964f67367207f67293c6483d4767e90abdafd0100749c925453d1` **nie zmieniana** w tym etapie (hash sprawdzony na końcu).
Zmiany w repozytorium: `pyproject.toml` (`version`), nowe narzędzie `tools/rtx_hud_gui_shutdown_check.py`, ten raport. Żadnej DLL, manifestu, `def_layout.json` (SHA `1b971ad2…`) ani cache map nie modyfikowano.

## 1. Macierz bibliotek (rzeczywiste pliki, SHA256)
| plik | rozmiar B | SHA256 | stan względem manifestu |
|---|---|---|---|
| `runtime/generic/bin/telem_d3d11_generic.dll` | 683299 | `6eae9ab13e5ab6742fe360ace97734dbc51be92b39ac6b3ad8dacd60a51725c5` | brak wpisu w runtime_manifest.json (Generic: ffmpeg_runtime_manifest.json / provision_runtime) |
| `runtime/generic/bin/telem_d3d11_generic_nobind.dll` | 683299 | `633e55eba4a0d2162118c64f5d27409af36fda5ec72a633c503cee8b23f2f47f` | brak wpisu w runtime_manifest.json (Generic: ffmpeg_runtime_manifest.json / provision_runtime) |
| `runtime/generic/bin/telem_trackup_rotate.dll` | 15872 | `8b2e9790c798ad7320c083be426e0e8b2cdbb4cec8de4831ef9718c4403e8a7e` | brak wpisu w runtime_manifest.json (Generic: ffmpeg_runtime_manifest.json / provision_runtime) |
| `runtime/generic/bin/avcodec-63.dll` | 97830912 | `f958e8ae31ce50b58e228c354411e406cd46c0021a6d250e90cf007fe65740d3` | brak wpisu w runtime_manifest.json (Generic: ffmpeg_runtime_manifest.json / provision_runtime) |
| `runtime/generic/bin/avformat-63.dll` | 20256256 | `8c0615789d41737051cf082351d4b9c869dd2f0abac4b792ff838041638752e5` | brak wpisu w runtime_manifest.json (Generic: ffmpeg_runtime_manifest.json / provision_runtime) |
| `runtime/generic/bin/avutil-61.dll` | 3160576 | `e289456490e190e0d74aa34980aeaa68903a6656248e2e7ef830e17acd80eb49` | brak wpisu w runtime_manifest.json (Generic: ffmpeg_runtime_manifest.json / provision_runtime) |
| `runtime/generic/bin/swresample-7.dll` | 486912 | `d240955beb927ff2fb46cc4f80f83db20a10a9b9032f4092a10f492836fb0213` | brak wpisu w runtime_manifest.json (Generic: ffmpeg_runtime_manifest.json / provision_runtime) |
| `runtime/generic/bin/swscale-10.dll` | 2421760 | `89df1925fc718639cb13e849bc940dca114a10e97d93f8fdfd6c14369941a964` | brak wpisu w runtime_manifest.json (Generic: ffmpeg_runtime_manifest.json / provision_runtime) |
| `runtime/intel/bin/telem_intel_native.dll` | 252416 | `b158f173a09a50ad5e3dcf3240ce2e4fe8bb5daaa529300232b8bf074aa6ce49` | NIEZGODNY (manifest 247808 B, dafa1b9b) |
| `runtime/amd/bin/telem_amd_native.dll` | 297984 | `bbca75fbd0dfc5d7cbb61922e92f8d5f049b4305dd18335315667e6e5e54ca5f` | zgodny |
| `runtime/amd/bin/libwinpthread-1.dll` | 66467 | `1bbd639c9be4bc7517beb0fac9ac13502d270e9bf07fcd223de8cc40d9c15408` | zgodny |
| `runtime/nvidia/bin/telem_nvenc_native.dll` | 3930200 | `db946fc2877964f67367207f67293c6483d4767e90abdafd0100749c925453d1` | zgodny |
| `runtime/nvidia/bin/telem_nvenc_p400.dll` | 1745920 | `9ae958ea1983b430921e23389365dd81f308897d82744056ebaef353f280ace3` | NIEZGODNY (manifest 1783808 B, b6255731) |
| `runtime/nvidia/bin/telem_nvenc_p400_cull.dll` | 1797120 | `ca63aa129c18cc159eb31f5540b2bfbfa1e74bd91020b4142b5eb0a49d7f1234` | brak wpisu w runtime_manifest.json |
| `runtime/common/ffmpeg/ffmpeg.exe` | 223938560 | `d95d1567c9865eb935df2da1cc0315004c3ef37e0b983b47af66ab8cf3e1e133` | zgodny |
| `runtime/common/ffmpeg/ffprobe.exe` | 223724544 | `68fdc500201dc0c2635938e7e995a70f75d0070eed402761fdf4559fbebdd8c3` | zgodny |
| `runtime/common/telemetry/gpmf/telem_gpmf_native.pyd` | 392704 | `a47757fcdf26d680a5455f024ea64976d0c923f81184bb83d06391d0afcbdaa0` | zgodny |
| `libmpv-2.dll` | 119725568 | `7079ebfba8459573a45279f2cc23feb6b228b47c43821cf0620fa5eff9ae1ca1` | brak wpisu w runtime_manifest.json (Generic: ffmpeg_runtime_manifest.json / provision_runtime) |

Dodatkowo `runtime/intel/bin` i `runtime/amd/bin` zawierają pliki `*.bak*` (historyczne kopie DLL) — do wykluczenia z paczki portable.

## 2. Rozbieżności manifestów (`runtime/runtime_manifest.json` vs dysk)
1. **Intel `telem_intel_native.dll`**: manifest 247 808 B / `dafa1b9b…`, dysk 252 416 B / `b158f173…`.
2. **Intel FFmpeg (7 wpisów `required:true`)**: manifest oczekuje `intel/bin/avcodec-63, avdevice-63, avfilter-12, avformat-63, avutil-61, swresample-7, swscale-10`; **żadnego z nich nie ma w `runtime/intel/bin`**. Pięć (avcodec, avformat, avutil, swresample, swscale) istnieje w `runtime/generic/bin` i ma **identyczne SHA256** jak wpisy Intel; `avdevice-63` i `avfilter-12` nie istnieją nigdzie. DLL Intel ładuje się poprawnie tylko po dodaniu `runtime/generic/bin` do katalogów DLL (`src/runtime_paths.py` robi to dla każdego vendora). Manifest odzwierciedla starszy układ (FFmpeg per-vendor), kod — wspólny katalog Generic: **niespójność kontraktu izolacji runtime** (AGENTS §20: pliki vendora tylko u vendora; FFmpeg współdzielony w `common`).
3. **NVIDIA Pascal `telem_nvenc_p400.dll`**: manifest 1 783 808 B / `b6255731…` (`required:false`), dysk 1 745 920 B / `9ae958ea…`.
4. **Brak wpisów w manifeście**: `telem_nvenc_p400_cull.dll` (`ca63aa12…`), Generic (`telem_d3d11_generic.dll`, `…_nobind.dll`, `telem_trackup_rotate.dll`); FFmpeg Generic ma własny manifest, który **weryfikuje się poprawnie** (5/5), `tools/provision_runtime.py --check` → `provision: OK` (common, amd, generic, app).
5. NVIDIA RTX: wpis zgodny (zaktualizowany w P2).
6. Obserwacja: `runtime/telemetry_parser/.../telemetry_parser.cp314-win_amd64.pyd` (CPython 3.14) przy interpreterze 3.10.11 używanym w tej sesji — wersja Pythona w paczce portable musi być uzgodniona (NOT TESTED).

## 3. Status Intel i Pascal (proweniencja)
Identyfikatory git-blob policzone z plików: Intel `69859c36`, P400 `3f0c419f`, P400 cull `acc25f06`, AMD `6ecf3987`.
**Intel `b158f173…` (252 416 B): UNVERIFIED.** Źródło: Raport `RAPORT_GENERIC_D3D11_P0` wymienia dokładnie ten hash jako „nietknięty” w drzewie roboczym, a `RAPORT_GENERIC_D3D11_P1E` jako blob `69859c36` „ze snapshotu” (inny niż nieśledzona wersja użytkownika `b5d7bdc3`). Hash `b158f173` **nie występuje w żadnym raporcie walidacji** Intela; manifest (`dafa1b9b`, 247 808 B) odpowiada innej, starszej przebudowie (raport z 19–20.10). Kopie `*.bak*` mają inne rozmiary (246 272…278 528 B) — żadna nie jest wersją z manifestu. Brak sprzętu Intel (próba `d3d11va` vendor 0x8086 → błąd) → wymaga ponownego testu sprzętowego. Zachowana bez zmian; manifest **nie** zaktualizowany.
**Pascal `telem_nvenc_p400.dll` `9ae958ea…` (1 745 920 B): UNVERIFIED.** To blob `3f0c419f` = wersja śledzona w snapshocie `5e0cc0f`, a nie zwalidowana wersja użytkownika `b6255731…` (1 783 808 B; raporty P13–P16, `RAPORT_NVIDIA_P400_MAP_PERFORMANCE`: hash zgodny co do bitu, benchmarki). `RAPORT_GENERIC_D3D11_P1E` wprost zaznacza: „wersja ze snapshotu, nie bieżąca nieśledzona wersja użytkownika; P400 niedostępny — test BLOCKED”. Wiarygodnego raportu walidacji dla `9ae958ea` brak; wersja zwalidowana nie jest dostępna w tym katalogu ani w `C:\_DEV\SportCamHUD` (nie dotykano; katalog nie istnieje na dysku `C:\_DEV`). Nie podmieniano, nie przyjmowano manifestu. Wymaga: odzyskania `b6255731…` od użytkownika i testu na Quadro P400.

## 4. Spójność wersji
Stan: `src/version.py: APP_VERSION='1.15'` (jedyne źródło dla GUI/loga/tytułu „SportCamHUD v1.15”), `APP_BUILD_COMMIT` (z `build_meta.json` lub `.git`; w tym drzewie `.git` uszkodzony → `unknown`), `pyproject.toml: version="1.0"` (nieaktualne), nazwa pakietu `bikeridehud`, opis „BikeRideHUD…”, skrypty `bikeridehud`/`telem`, URL `…/TeleM`; ścieżki: `%LOCALAPPDATA%\SportCamHUD` (migracja z BikeRideHUD), `scripts/*portable*` z fallbackiem `BikeRideHUD-portable`.
**Wykonano (identyfikator techniczny, bez nowego numeru):** `pyproject.toml` `version = "1.15"` (kopia: `scratch/rtx_hud_p0/pyproject.toml.bak`) → `test_app_version_is_v1` PASS.
**Zaproponowany schemat (do decyzji użytkownika):** MAJOR.MINOR (obecnie 1.15) z jednym źródłem prawdy `src/version.py`; `pyproject.toml` czyta wersję dynamicznie (`dynamic=["version"]`, `[tool.setuptools.dynamic] version = {attr = "src.version.APP_VERSION"}`) — wtedy ten sam test sprawdza spójność bez ręcznej synchronizacji; build portable zapisuje `build_meta.json` (`commit`, `version`, data) i nazwę katalogu `SportCamHUD-<version>-win64`. Miejsca do synchronizacji: `src/version.py`, `pyproject.toml`, `build_meta.json`, nazwa paczki, metadane EXE (ProductVersion/FileVersion), `runtime_manifest.json` `description`. Do decyzji (nie zmieniano): zmiana nazwy pakietu/skryptów z `bikeridehud` na `sportcamhud`, opis i URL; numer wydania portable.

## 5. TelemetryOrchestrator
Ustalenia: komponent opisany w `RAPORT_AUTO_FIT_SELECTION_ASYNC.md` (singleton: deduplikacja zapytań remote, odrzucanie spóźnionych wyników, priorytet wyboru ręcznego, brak przełączania Garmin↔Strava, brak okien modalnych) oraz w §21 AGENTS.md — **§21 nie istnieje w `AGENTS.md` tego drzewa** (kończy się na §20), `resolve_telemetry_source_for_video` też nie istnieje. **Żaden plik `src` nie importuje ani nie wywołuje `TelemetryOrchestrator`**; `controller.clear_project()` i `load_tab` go nie powiadamiają, aplikacja uruchamia się, ładuje projekty i eksportuje bez niego (wszystkie testy GUI/eksportu powyżej).
Zastępstwo częściowe: `LoadTab._autofit_gen` (generacja + `cancel_ev`) odrzuca spóźnione wyniki (`request_gen == self._autofit_gen`) oraz `resolve_local_fit()` / `run_auto_telemetry_preflight()` realizują lokalne i zdalne dopasowanie. Niezweryfikowane w kodzie: deduplikacja remote, priorytet wyboru ręcznego, izolacja providerów (testy `test_auto_telemetry_source_order.py` nie da się zebrać).
Auto-FIT: lokalne dopasowanie na danych tego etapu (`GX010414.mp4` w katalogu z FIT startującym 4 min 43 s po początku wideo) zwróciło `None` — nie rozstrzygnięto, czy to zamierzona polityka nakładania się; testy `test_autofit_no_gps_recovery` (2 FAIL) były niezaliczone już w bazie sprzed zmian.
**Wniosek:** to **brakująca funkcja względem dokumentacji i testu (przeniesiona z innej gałęzi?)**, nie blokada uruchomienia i nie błąd działania ładowania. Zgodnie z poleceniem nie tworzono modułu; kontrakt jest jednoznaczny wyłącznie na papierze (raport + 600-liniowy test) — **decyzja użytkownika**: odtworzyć z gałęzi źródłowej albo usunąć/zarchiwizować test i raport.

## 6. Zamykanie rzeczywistego GUI
`tools/rtx_hud_gui_shutdown_check.py`: **produkcyjne `main()`** (QApplication, AppController, MainWindow, pętla Qt), scenariusz sterowany QTimerami, zamknięcie `window.close()`, brak `os._exit`; osobny proces na scenariusz; ocena: kod wyjścia, `QApplication returned rc=0`, brak procesów potomnych (10 s na zniknięcie), artefakty.
| scenariusz | wynik |
|---|---|
| samo uruchomienie | exit 0, brak potomnych — PASS |
| wczytanie MP4/FIT | exit 0 — PASS |
| + podgląd | exit 0 — PASS |
| krótki eksport NVIDIA Native (10 s, 300 kl.) zakończony | exit 0, MP4: HEVC Main10/HLG, AAC, rotacja −180°, 300 kl.; log: `audio=copy` (LIVE MUX), `NVML: … energia 0.031 Wh` — PASS |
| eksport anulowany po 4 s | exit 0 (2 przebiegi bez potomnych) — PASS; w pierwszym przebiegu jeden `ffmpeg.exe` był jeszcze żywy w chwili pierwszego sprawdzenia i zniknął przed kolejnym (przejściowy wyścig, nie powtórzył się) |
| 3 kolejne eksporty w jednej sesji (zmiana rozdzielczości/projektu) | exit 0 — PASS |
Crash Qt/PySide6 przy niszczeniu D3D11 w **produkcyjnym** zamykaniu: **nie wystąpił** w 8 przebiegach (w narzędziach parytetu występował bez `closeEvent`/`aboutToQuit`; produkcyjna kolejność: anulowanie renderu → terminate dzieci → zatrzymanie prefetch → `aboutToQuit` → wyjście). Zapis kolejki i ustawień przy zamknięciu: ustawienia izolowane w `TELEM_CONFIG_DIR` (nie ruszano użytkownika); trwałość kolejki — testy `test_export_queue_scheduler_lifecycle` 12/12; w tym GUI-checku NOT TESTED osobno.

## 7. Test 1080p / 4K (DLL `db946fc2`)
* Wybór „1080p” dla źródła 4K: wynik zawsze 3840×2160 (opcja ignorowana przez NVIDIA Native).
* Źródło 1080p (klip 10 s zrobiony ffmpeg-iem w `scratch/rtx_hud_p0/res_clips/`; oryginał nietknięty): **eksport NIE działa** — `[CLIP ERROR] Clip 0 resolution mismatch: 1920x1088 vs config 3840x2160`, `RuntimeError: SetVideoSequence failed`. Przyczyna: potok natywny ma na sztywno 3840×2160 (`nvidia_native_exporter.py` `width=3840,height=2160`, `canvas_w/h`, `nvidia_native_preview.py`). Awaria jest czysta (wątek kończy się, GUI żyje i zamyka się z kodem 0), ale użytkownik z materiałem 1080p nie wyeksportuje go backendem NVIDIA Native. **To ograniczenie istniejące od dawna (nie regresja DLL), do decyzji produktowej przed „uniwersalnym” portable.**
* Sekwencja w jednej sesji 4K → 1080p (błąd) → 4K: oba 4K poprawne (300 kl., 231,7 FPS, `hud_d2d_ms` 0,56), HUD po nieudanym 1080p **identyczny** z HUD przed (46 571 px HUD, różnice 0), brak resztek poprzedniego obrazu, brak `[D2D ERROR]`; ABI 656 B (`test_nvidia_telemetry_abi` 5/5). Wymiary cache D2D — wnioskowane z poprawnego 4K po niepowodzeniu; wariant 1080p z poprawnym HUD **NOT TESTED** (backend go nie obsługuje).

## 8. Regresje (kanoniczne pliki testów, osobno)
vendor_runtime_isolation 13 pass / **1 fail (manifest Intel)**; nvidia_dll_selector 28 / **1 fail (hash Pascal)**; real_gui_startup_and_child_hash 4 / 1 fail (test kafelków w cache map — pre-existing); app_bootstrap_contract 3/3; generic_universal 5/5; generic_d3d11_selection 23/23; generic_qsv_initialization 4 skip (brak Intel); generic_nvml_monitor 3/3; generic_widget_cache 4/4; generic_preview_tap 6/6; nvidia_telemetry_abi 5/5; rtx_hud_p0 16 + 1 skip; indicator_availability 9/9 (po synchronizacji wersji); dynamic_export_backends 17 + 2 skip; export_queue_scheduler_lifecycle 12/12; power_final_snapshot 7/7; intel_backend 13/13; intel_power_monitor 12/12. Pełny katalog nie był ponownie uruchamiany (zmiany: tylko `pyproject.toml` i narzędzie testowe); poprzedni pełny przebieg: 199 niepowodzeń bazowych, 0 nowych.
Zachowane i sprawdzone w eksportach GUI: HEVC Main10/HLG, AAC przez LIVE MUX (`audio=copy`), brak wydzielania audio i końcowego remuksu, rotacja −180°, monitoring W/Wh (NVML), kolejka (testy), cache HUD (kolejne eksporty identyczne).
Testy sprzętowe Intel / AMD / Pascal: **NOT TESTED** (brak sprzętu).

## 9. Realne blokady budowania portable EXE
1. Intel: `telem_intel_native.dll` UNVERIFIED i niezgodna z manifestem; brak 7 plików FFmpeg w `runtime/intel/bin` (kod polega na `runtime/generic/bin`; `avdevice`/`avfilter` nigdzie) — trzeba zdecydować układ FFmpeg i zaktualizować manifest po weryfikacji na sprzęcie Intel.
2. Pascal: dysk ma niezwalidowaną wersję `9ae958ea` (snapshot), zwalidowana `b6255731` poza tym drzewem; wymagany odzysk i test na P400.
3. Manifest niekompletny: brak wpisów dla Generic DLL i `telem_nvenc_p400_cull.dll`; pliki `*.bak*` w runtime.
4. Wersja/nazwa: schemat numerowania i nazwa pakietu do decyzji (pyproject zsynchronizowany do 1.15).
5. NVIDIA Native tylko 3840×2160 — 1080p kończy błędem (decyzja: komunikat/fallback do Generic).
6. Wersja Pythona w paczce vs `telemetry_parser` cp314 oraz `TelemetryOrchestrator` (brak względem dokumentacji) — do rozstrzygnięcia.
Nie blokują: zamykanie GUI, RTX Native, Generic na tym sprzęcie.

## 10. Status
| obszar | status |
|---|---|
| Audyt bibliotek | **PASS** (zrobiony); manifest Intel/P400 — **UNVERIFIED**, bez zmian |
| Intel, Pascal | **UNVERIFIED / NOT TESTED** (brak sprzętu) |
| Spójność wersji | **PARTIAL** (pyproject = 1.15; schemat i nazwa do decyzji) |
| TelemetryOrchestrator | **udokumentowane** — brak funkcji względem dokumentacji, bez kodu |
| Zamykanie GUI | **PASS** (8 przebiegów, exit 0, brak potomnych) |
| 1080p | **FAIL (ograniczenie produktu)**; 4K **PASS** |
| Regresje | **PASS** dla zakresu zmian; 3 niezaliczone znane (Intel manifest, Pascal hash, kafelki map) |
| **Całość** | **PARTIAL** — NVIDIA RTX gotowa; portable zablokowany pkt 1–3 i 5 z §9 |
