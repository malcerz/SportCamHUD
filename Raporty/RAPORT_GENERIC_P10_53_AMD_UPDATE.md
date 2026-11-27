# P10.53 — aktualizacja stanowiska AMD do wspólnego main

**Stanowisko:** AMD (host GMCTecR7) — AMD Ryzen 7 7730U, AMD Radeon Graphics (iGPU), Windows 11.  
P10.53 definiuje testy dla RTX, Surface i P400; na decyzję użytkownika wykonano **odpowiednik dla AMD**
(Generic AMF + AMD Native). **STATUS: PASS** dla aktualizacji i walidacji; jeden przedistniejący defekt danych GPMF
zgłoszony w sekcji 6 (bez zmian kodu, zgodnie z zakresem).

## 1. Repozytorium i zabezpieczenie

- `C:\_DEV\SportCamHUD-generic`, gałąź `main`, **`68ef4dccdd7f9930c16eeb75b260bc493d2b07ae`** = `origin/main`
  (już zaktualizowane w P10.52B; fast-forward niepotrzebny). Brak zmian w plikach śledzonych.
- Backup przed zadaniem: `%USERPROFILE%\Backups\SportCamHUD_P10_53_20261127_121324` (def_layout.json, presets,
  manifest, HEAD, status; SHA256SUMS 14/14 OK). `stash@{0}` (P10.46) nietknięty.
- Bez reset/clean/force push, bez nowych gałęzi i katalogów roboczych w repozytorium; kodu produktu nie zmieniano.

## 2. Runtime

| Element | Wynik |
|---|---|
| Python dla `Start_SportCamHUD.cmd` (brak `.venv` → `python` z PATH) | **3.14.7 x64** (`pythoncore-3.14-64`) |
| Zależności pyproject | PySide6 6.11.1, numpy 2.5.1, Pillow 12.3.0, opencv 5.0.0, fitparse 1.2.0, orjson 3.11.9, python-mpv (OK w kontekście aplikacji), pyopencl 2026.1.2, requests 2.34.2, psutil 7.2.2, **tzdata 2026.6** |
| `provision_runtime.py --vendors common,amd,generic,app --check` | **OK** (wymiana nie była potrzebna) |
| Manifest FFmpeg Generic | 0 niezgodności |

Rzeczywiście załadowane biblioteki (mapy pamięci procesu, SHA-256 prefiks):

| Plik | SHA-256 |
|---|---|
| `runtime/common/telemetry/gpmf/telem_gpmf_native.pyd` | `befea03c3f3001a2…` (= wymagany) |
| `runtime/amd/bin/telem_amd_native.dll` | `87ecec8505a11acc…` (= wymagany) |
| `runtime/generic/bin/telem_d3d11_generic.dll` | `12bfc1be5adf322a…` (= manifest) |
| `avcodec-63 / avformat-63 / avutil-61 / swresample-7` | `f958e8ae… / 8c061578… / e2894564… / d240955b…` (= manifest) |
| `libmpv-2.dll` | `7079ebfba8459573…` |

Natywny parser GPMF dostępny (`is_native_gpmf_available() = True`, metoda kotwicy `gps9_stmp_v2`).

## 3. Izolacja layoutu testowego

- Layout testowy = kopia layoutu projektu GX020079 + widoczny kompas (gauge, heading, x 75 / y 45) + Lean
  `calibration=0`, `zero_offset=5`. Pliki MP4 skopiowane do katalogu tymczasowego sesji z layoutem testowym obok;
  pliki użytkownika (MP4, layouty, def_layout.json) nietknięte.
- **Sprawdzono harness:** przy oryginalnym MP4 z layoutem projektu obok, `--layout` (przypisanie `ctrl.layout`)
  jest **nadpisywany** przy ładowaniu projektu (kompas wyłączony, `zero_offset=0`). Przy izolowanej kopii
  stosowana jest konfiguracja testowa. Ograniczenie harnessu, bez zmian kodu.

## 4. Eksporty (kanoniczny `tools/generic_d3d11_real_export.py`, 120 klatek, HEVC Main10 HLG)

| Przebieg | Źródła | RC | Klatki | Orientacja | Audio LIVE MUX | Backend / enkoder | Fallback | FPS | Zamknięcie |
|---|---|---|---|---|---|---|---|---|---|
| Generic, GX020079 (kanon.) | FIT+GPMF | 0 | 120/120 | displaymatrix −180 | AAC copy 187 | generic_d3d11 / amf_native | none | steady 31,6 | OK |
| AMD Native, GX020079 | FIT+GPMF | 0 | 120/120 | wypalona | AAC live_mux 188 | amd / AMF P010 | none | 23,4 | OK |
| Generic, GX010447 (zima, garaż) | tylko GPMF | 0 | 120/120 | displaymatrix −180 | AAC copy 187 | generic_d3d11 / amf_native | none | steady 32,8 | OK |
| AMD Native, GX010447 | tylko GPMF | 0 | 120/120 | wypalona | AAC live_mux 188 | amd / AMF | none | 23,2 | OK |
| Generic, GX010449 (zima, wyjazd) | tylko GPMF | 0 | 120/120 | displaymatrix −180 | AAC copy 187 | generic_d3d11 / amf_native | none | — | OK |
| AMD Native, GX010449 | tylko GPMF | 0 | 120/120 | wypalona | AAC live_mux 188 | amd / AMF | none | 23,2 | OK |

- Pełne dekodowanie: 0 błędów (6/6). Brak pośrednich plików audio. Po testach 0 procesów python/ffmpeg.
  Każdy przebieg zakończony `GUI closeEvent complete`.
- Klipy zimowe bez FIT (pliki FIT z folderów nagrań nie są parami kanonicznymi — nie użyto ich).
- Pierwsza seria (4 przebiegi) nie wystartowała: błąd mojego skryptu (utrata `\` w ścieżce). Aplikacja zgłosiła
  brak pliku, harness zakończył się po timeoucie gotowości 600 s z RC 1 i poprawnym zamknięciem. Powtórzono.

## 5. Kontrole funkcjonalne

| Kontrola | Wynik | Dowód |
|---|---|---|
| Czas zimowy (CET) | **PASS** | GX010447: 13:59:16 UTC → HUD 14:59:20 (+4 s); GX010449: 08:24:58,6 UTC → 09:25:02 (+3 s) |
| Synchronizacja GPMF | **PASS** | kotwica `gps9_stmp_v2`, `session_offset=0`; daty HUD 2026-11-16 / 11-17 / 08-05 |
| HUD i podgląd | **PASS** | `preview_first.bgra` 6/6; zrzut GUI: pixmapa mieści się w etykiecie (4/4 z `--grab-gui-at`) |
| Prędkość / wysokość / dystans przy samym GPMF | **PASS z defektem danych** | wartości z GPMF; skale auto (dystans/wysokość) zawyżone przez próbki bez fixu — sekcja 6 |
| Kompas wizualnie | **PASS** | GX010449: tarcza kompasu, **281°** w Generic i AMD Native (klatka 119). GX010447/GX020079: hybryda „unavailable” (za krótka kalibracja), HUD poprawnie pokazuje „--°” |
| Lean z `zero_offset=5` | **PASS** | GX020079 klatka 60: −2,8° (P10.52B przy `zero_offset=0`: +2,2° → przesunięcie −5,0°); GX010449: −4,7° w obu backendach |
| Lean Generic ↔ Native | **PASS** (AMD) | identyczne wartości we wszystkich klatkach. Zgodność z NVIDIA Native: **NOT TESTED** (brak sprzętu) |
| Orientacja, HLG, LIVE MUX | **PASS** | tabela w sekcji 4 |
| Pełne dekodowanie | **PASS** | 0 błędów |
| Zamknięcie aplikacji | **PASS** | closeEvent, brak procesów potomnych |

## 6. Wykryty defekt (przedistniejący, bez zmian kodu)

**Próbki GPS bez fixu nie są odfiltrowane z toru dystansu i wysokości GPMF.** Klip GX010449 (start w garażu):
natywny parser zwraca na początku pozycje ok. 22,68°N 3,42°E, wysokości 3–9 km i skoki dystansu do
3 241 654 m między sąsiednimi próbkami. Tor dystansu sięga 53 491 km. W HUD daje to skalę dystansu
0–5349 km i wysokości 29–8430 m (auto-skala), a wartości w tym oknie pokazują „0.0 KM” / „-- m”.
Narusza to zasadę AGENTS §5 (GPSFix=0 nie może tworzyć skoków dystansu).

Wynik jest identyczny dla poprzedniego modułu `52bfceb3` (sprzed P10.51), więc to **nie jest regresja**
P10.51/P10.52B. Moduł nie udostępnia pola fix (brak klucza `fix`, kanał `GPS9` obecny). Mapa ma własny filtr
(`MAP GPS SOURCE`) i rysuje trasę poprawnie. Zalecane osobne zadanie: przekazać fix/DOP z GPS9 i odrzucać
próbki bez fixu w torach dystansu, wysokości i prędkości.

## 7. Zbędne katalogi (do decyzji użytkownika; nic nie usunięto)

| Katalog / plik | Rozmiar |
|---|---|
| `C:\_DEV\SportCamHUD` (historyczny) | 1,7 GB |
| `C:\_DEV\SportCamHUD_Intel_P10_18` | 1,7 GB |
| `C:\_DEV\SportCamHUD_Intel_Staging` | 1,7 GB |
| `C:\_DEV\SportCamHUD-p10-40-ci` | 1,9 GB |
| `C:\_DEV\SportCamHUD-packages` | 731 MB |
| `C:\_DEV\gen_clean` | 478 MB |
| `C:\_DEV\SportCamHUD-nvidia-av1-fix` | 355 MB |
| `C:\_DEV\SportCamHUD_P10_11..16A_BACKUP` (6 katalogów) | ok. 29 MB |
| `C:\_DEV\P10_8_AMD_Integration_20261120` | 23 MB |
| `C:\_DEV\*.zip` (Intel transfer/staging, 4 pliki) | ok. 2,0 GB |
| `SportCamHUD-generic\scratch` | 2,6 GB |
| `SportCamHUD-generic\dist` / `cache` / `build` / `debug` | 261 MB / 114 MB / 14 MB / 2,6 MB |
| `%USERPROFILE%\Backups\SportCamHUD_P10_46_*` | 5,0 GB |
| Kopie binariów w `runtime\` (`*.bak*`, `*.before*`, `generic\bin\obj`) | ok. 4,3 MB |
| 12 raportów/NTFY w katalogu głównym repozytorium (nieśledzone) | < 1 MB |

## 8. Ograniczenia

- Testy RTX/Surface/P400 z P10.53 nie dotyczą tego stanowiska; NVIDIA/Intel: **NOT TESTED**.
- Kompas widoczny tylko na klipie, dla którego kalibracja hybrydy się udała; na krótkich klipach status
  „unavailable” jest prawidłowy.
- Raport zapisany w centralnym katalogu AMD. Synchronizator raportów na tym stanowisku nadal nie jest
  skonfigurowany (P10.52B), więc raport nie został automatycznie opublikowany na gałęzi `reports`.
