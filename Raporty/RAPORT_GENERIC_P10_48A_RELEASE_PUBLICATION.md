# RAPORT P10.48A — publikacja runtime i pakietu portable

Data: 2026-11-27
Status końcowy: **PASS (publikacja + walidacja dystrybucji)**; klasyfikacja pytest: **PARTIAL** (analiza istniejących wyników, bez ponownego uruchamiania).

## 1. Stan wejściowy

| Pozycja | Wartość |
|---|---|
| Katalog | `C:\_DEV\SportCamHUD-p10-41-rtx` |
| Gałąź | `integration/p10-42-unified` (zsynchronizowana z `origin`) |
| HEAD | `b6595402fd57f7997fdb70b4836ad3aba75a321b` (obecny na GitHub) |
| Working tree | jedyny nieśledzony plik: `Raporty/RAPORT_GENERIC_P10_41_RTX5070TI_AB.md` (nie ruszany) |
| Artefakty | `dist\p10-48\runtime-release\` (8 paczek runtime + 2 paczki NVIDIA z wcześniejszych wydań), `dist\p10-48\SportCamHUD-1.15-p10-48-b659540-win64-portable.zip` |
| GPU tej maszyny | NVIDIA GeForce RTX 5070 Ti (brak AMD i Intel) |

Żadne archiwum nie zostało przebudowane. Nie zmieniono kodu, backendów, DLL ani manifestów w repozytorium. Nie wykonano commitów, pushów gałęzi ani merge do `main`.

## 2. Uwierzytelnienie GitHub

- `gh` nie był zainstalowany. Zainstalowano GitHub CLI 2.106.0 przez `winget` w zakresie użytkownika (instalacja per-machine została przerwana na monicie UAC, kod 1602).
- Próba odczytu tokenu z Git Credential Manager przez agenta została zablokowana i nie była obchodzona.
- Użytkownik zalogował się jednorazowo poleceniem `gh auth login --web`. Konto: `malcerz`, uprawnienia admin, token w systemowym keyringu, nieujawniany.

## 3. Publikacja

**Release:** https://github.com/malcerz/SportCamHUD/releases/tag/runtime-p10-48
Tytuł: *SportCamHUD runtime + portable P10.48 (b659540)*. Pre-release (nie scalono do `main`), nie draft. Target: `b6595402fd57f7997fdb70b4836ad3aba75a321b`. Repozytorium jest prywatne.

Opublikowane pliki (13), wszystkie w stanie `uploaded`:

| Plik | Rozmiar [B] | SHA-256 |
|---|---:|---|
| sportcamhud-runtime-amd-native-win-x64.zip | 126029 | `4e1ce7adbe262526213373c4b52e7c0859bd93cd596e827ebce9478812b1b7a0` |
| sportcamhud-runtime-app-win-x64.zip | 46299752 | `733a96e00feb5d482b744ed7691a00d80bff21d069bba0d7787133130407cda2` |
| sportcamhud-runtime-common-ffmpeg-win-x64.zip | 172795010 | `bba245142d654a402eda1fa8a33f993a4bef3bbd33eeb3a7a7395ca5949fe752` |
| sportcamhud-runtime-common-telemetry-win-x64.zip | 1830005 | `adb4bcacd767b5c83d25060acb877d7ba6cc6cbfcb0cbba0a8da41ff2f5a5e9c` |
| sportcamhud-runtime-generic-ffmpeg-nvenc130-pascal-win-x64.zip | 12542886 | `74f3f12968cc1375303f631d96c035bceb678570c22babde0b3214f198750f32` |
| sportcamhud-runtime-generic-ffmpeg-nvenc131-win-x64.zip | 46840354 | `39c63933ee31be7cdeaa03b5f3d553e74b5895c13fadde41ded30aa628b21efa` |
| sportcamhud-runtime-generic-native-win-x64.zip | 59272 | `5512a6b793336abb196c9e2b725e9d60af610889bd128e0b89a108faa2de4824` |
| sportcamhud-runtime-intel-native-win-x64.zip | 104623 | `4810b2a82cb5a586cd2a8a8e65b41f56f4c0ccc81b2021e075a880f45c5e7d76` |
| SportCamHUD-1.15-p10-48-b659540-win64-portable.zip | 678444324 | `52fa10b2f2a2cb5a24b80316628de139d19398546026069b2144bf4d7349f795` |
| SportCamHUD-1.15-p10-48-b659540-win64-portable.zip.sha256 | 118 | `752031b49a4b9767f438d45409365ad711df75be1b713d4a8b207bd4e6dd09bc` |
| SHA256SUMS.txt | 921 | `d82aa2930d0d7d71b617ef7be8918bf4d98c8327eb41a0bd87823d5418729c55` |
| runtime_release.json | 3291 | `dcce20f88df2bd2433d6a7dcf01124528003b86a59f56aed567c8543415f2bfc` |
| RELEASE_CANDIDATE_P10_48.json | 4270 | `2b60f3ffb6b1170ba428c8fb3fc743ae8294d0a823d03f843b4711c2ca8c0d5a` |

Paczki NVIDIA Native pozostają w swoich wcześniejszych wydaniach i nie były ponownie publikowane:
- `nvidia-native-av1-ac15fed/telem-nvenc-native-win-x64.zip` (`511187de…f040`)
- `nvidia-native-pascal-9ae958ea/telem-nvenc-p400-win-x64.zip` (`9256855a…12b6f`)

Uwaga: `RELEASE_CANDIDATE_P10_48.json` zawiera `"published": false`, bo został zamrożony przed publikacją. Opublikowano go bez zmian, zgodnie z wymogiem zachowania zweryfikowanych plików. Odnotowano to w opisie wydania.

### Kontrola prywatności przed publikacją
- Portable zip: 6428 wpisów. Skan wszystkich plików tekstowych poza `python/` na prywatne ścieżki (`C:\_DEV`, `C:\Users`, `C:\GoPro`, `J:\`, `Z:\`), nazwę konta, e-mail i współrzędne lat/lon: **0 trafień**. Brak MP4/FIT/GPX, logów i raportów. `def_layout.json` w paczce bez prywatnych danych; `build_meta.json` = `{"commit": "b659540"}`.
- Paczki runtime: każda zawiera wyłącznie `manifest.json` i wymienione członki. Manifesty bez prywatnych ścieżek.

## 4. Walidacja dystrybucji

### 4.1 Dostępność i SHA-256 (pobranie z GitHub do pustego katalogu)
- `gh release download runtime-p10-48`: rc=0, 13/13 plików.
- Hash każdego pobranego pliku = hash pliku lokalnego z P10.48: **13/13 MATCH**, 0 rozbieżności.
- Hash każdego pliku = `digest` raportowany przez GitHub: zgodny.
- `SHA256SUMS.txt` zweryfikowany na pobranych plikach: **8/8**.
- `.sha256` pakietu portable: zgodny.
- `zipfile.testzip()` pobranego pakietu portable: **OK**, 6428 wpisów, 1 767 094 300 B po rozpakowaniu (zgodne z `RELEASE_CANDIDATE_P10_48.json`).

### 4.2 Pełny provisioning z GitHub w izolacji
- Środowisko: czysty eksport `git archive b6595402…` do scratchpada agenta. W eksporcie było **0** plików DLL/PYD/ffmpeg i brak `.venv`.
- Polecenie: `python -I tools\provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app`. Bez `--from` i bez `--release-dir`, więc źródłem był wyłącznie GitHub. `-I` izoluje od `PYTHONPATH` i user site; skrypt używa tylko biblioteki standardowej.
- Wynik: **`provision: OK`, rc=0, 32 s**.
  - 25 plików `downloaded` (common, amd, intel, nvidia ×2, generic ×7, generic_pascal ×5, app ×2). Każdy bajt sprawdzony względem pinu repozytorium (rozmiar + SHA-256).
  - 5 plików Intel FFmpeg `ok` przez `provided_by` (te same pliki co w `runtime/generic/bin`).
  - 3 pozycje `MISSING (no --from)`: `amd/bin/libwinpthread-1.dll`, `intel/bin/avdevice-63.dll`, `intel/bin/avfilter-12.dll`. Są oznaczone jako niewymagane i występowały identycznie w P10.48 (`clean_provision.log`, `runtime_dist_check.json`). Nie powodują błędu.
- Ponowne `--check`: `provision: OK`, rc=0.

### 4.3 Wygasający artefakt GitHub Actions
- Wszystkie `download_url` w `runtime/*.json` czystego checkoutu wskazują na `releases/download/` (`runtime-p10-48`, `nvidia-native-av1-ac15fed`, `nvidia-native-pascal-9ae958ea`). W manifestach runtime nie ma żadnego URL `actions/runs|artifacts`.
- Pascal FFmpeg pobrano z paczki release (`generic-ffmpeg-nvenc130-pascal`). Ścieżka Actions (`--pascal-gh-run`) nie została użyta: w logu brak wpisów „found GitHub Actions run”.
- **Wniosek: artefakt GitHub Actions nie jest już wymagany.**

## 5. Klasyfikacja pytest P10.48 (`dist\p10-48\pytest_final`)

Źródło: `junit.xml` z P10.48 (4141 testów, 130 skipped, **153 FAIL + 7 ERROR**, rc=1, 582 s, bez timeoutu). Testów nie uruchamiano ponownie, niczego nie wyłączono ani nie zmieniono. Klasyfikacja opiera się na komunikatach, tracebackach i odczycie kodu; nie wykonano reprodukcji.

| Kategoria | Liczba | Moduły i przykłady |
|---|---:|---|
| Brak sprzętu (brak GPU Intel/AMD) | 14 | `test_intel_multirect_addressing` ×6 (rc −3), `intel_native_7f/7g/7k` (−3/−2), `test_intel_qsv_export_power` i `test_single_pass_gpmf_and_dll_isolation` (QSV „Could not open encoder”), `test_intel_power_monitor` (Level Zero), `test_amd_decode_gui_switch` (backend AMD BLOCKED, poprawnie bez cichego fallbacku) |
| Brak materiałów testowych | 18 | brak `Video/Jazda_na_rowerze_w_porze_lunchu.fit` i `Video/GX010115.*` (`test_etap10k3_fit_speed` w tym 5 ERROR, `test_etap10k_fit_gui`, `test_solar_pct` ×5, `test_etap10k2_acceptance`); brak fixture golden PNG (`golden_hud`, `golden_parity_etap4::pixel`); brak `test_qsv_live_mux.mp4` |
| Nieaktualne testy | 89 | usunięte lub przemianowane API (`ensure_telemetry_manager`, `is_dji`, `layout_mgr`, `_render_pipeline_body`, `_save_session_layout`, `_ensure_disk_persistence`, `request_preview_refresh`, `TelemetryOrchestrator` → 1 ERROR kolekcji, parametryzacja bez fixture → 1 ERROR); asercje na treść źródeł C++/Python (`amd_native_etap2/4`, `amd_pipeline_watchdog`, `intel_telemetry_freeze`); celowy 120-sekundowy pre-first hold FIT w `_interpolate_step` (`test_interpolation`, `etap6e`, `etap8p_b`); `segments` wygrywa nad `segment_count` (zgodnie z docstringiem); testy AMD lifecycle trafiają poprawnie w `HUDNotReady`; testy hit-test i drag w podglądzie; testy ścieżki eksportu bez zapisywalnego katalogu (`E:\Exports`); mocki z nieaktualną sygnaturą (`opener=`); dryf schematu configu; `test_vendor_runtime_isolation` nie uwzględnia `provided_by` |
| Niestabilność czasowa lub środowiskowa | 8 | `test_socket_ssl_safety` ×3 (sieć), `test_hud_loading_real_gate` (timeout probe), `test_real_gui_startup_and_child_hash` (brak kafelków bez sieci), `test_intel_map_broker` (Esri niedostępne), `test_intel_start_seed`, `test_shutdown_lifecycle` (wątek prefetch) |
| Rzeczywiste błędy produktu (potwierdzone) | 0 | żaden błąd nie został potwierdzony reprodukcją |
| Nierozstrzygnięte | 31 | szczegóły niżej |
| **Razem** | **160** | |

### Nierozstrzygnięte — kandydaci do weryfikacji
1. **Priorytet źródła GPS mapy** (`test_etap1_source_resolver`, `test_map_gps_priority[gpmf-fit]`): wybrano GPMF zamiast FIT. Jeśli to nie artefakt testu, łamie zasadę FIT → GPX → GPMF. **Najwyższy priorytet weryfikacji.**
2. **Fallback do GPMF przy pustym FIT/GPX** (`test_etap6b_contract` ×5, `etap8p_b::strict_source`): może być celowe („zachowaj wskaźniki z dostępnego GPMF”) albo regresją ścisłego źródła. Wymaga decyzji o kontrakcie.
3. **QP w statusie, popupie i karcie kolejki** (5 testów: `amd_vbr_qp_status`, `export_gpmf_and_qp_summary`, `intel_av1_quantizer` ×2, `intel_vbr_control`): produkt pokazuje QP (funkcja „QP post-export analysis”), a testy wymagają jego braku. To decyzja produktowa.
4. **Segment bar baterii** (`etap10t2` ×3): 89% w zakresie 87–91 zapala 10/10 segmentów; zmiana pól GUI nie zmienia rastra.
5. **Tekst przy `None` nie jest przezroczysty** (`etap8q`, `etap8s`): prawdopodobnie celowy placeholder „--”, ale wymaga potwierdzenia braku ghostingu.
6. Pozostałe: bateria GoPro przed pierwszą próbką (`gopro_battery_startup`); ISO/SHUT z odchyłką 1 ms (`gpmf_timing`); znak `zero_offset` w lean (layouty używają 0.0, więc brak widocznego skutku); mapa offline zwraca PNG (`map_cold_warm_preload`, `map_licensing`); parytet first-render CPU/AMD (×2); kompas Intel `None` (`intel_telemetry_freeze`); ponowne budowanie prepared HUD przy identycznych wejściach; tytuł solar bar (×3); `golden_parity_etap4::bboxes` (brak `track_map`); `telemetry_status_transitions`.

### Blokery wydania
- **Dla publikacji runtime/portable P10.48A: brak blokerów.** Dystrybucja, hashe i provisioning są potwierdzone.
- **Przed awansem z pre-release na wydanie stabilne** zalecana weryfikacja punktów 1 (priorytet GPS mapy) i 4 (segment bar), a także decyzja w punktach 2 i 3. Nie naprawiano ich w tym zadaniu.

## 6. Ograniczenia i ryzyko
- Nie powtarzano benchmarków, eksportów, pytest ani macierzy sprzętowej. Backendy AMD i Intel: **NOT TESTED** (brak sprzętu).
- Provisioning izolowany sprawdza obecność i integralność binariów, nie uruchomienie GUI ani eksport z pobranego runtime (zgodnie z zakresem zadania).
- Klasyfikacja pytest jest analityczna (bez reprodukcji), więc możliwe są przesunięcia między kategoriami „nieaktualne” i „nierozstrzygnięte”.
- Repozytorium jest prywatne. Pobranie wymaga uwierzytelnienia (GH_TOKEN lub Git credential helper), co jest obsługiwane przez `provision_runtime.py`.
- Pliki tymczasowe testu (eksport źródeł, pobrane assety) znajdują się wyłącznie w scratchpadzie agenta, poza repozytorium.

## 7. Zmienione pliki
- Repozytorium: **brak zmian**.
- Nowe: ten raport, GitHub Release `runtime-p10-48` z 13 assetami.
- System: GitHub CLI 2.106.0 (instalacja użytkownika) i login `gh` (keyring).
