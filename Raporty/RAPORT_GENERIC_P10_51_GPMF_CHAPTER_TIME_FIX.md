# P10.51 — Kotwica czasowa rozdziałów GoPro (GPMF native/Python)

- Data: 2026-11-27, katalog `C:\_DEV\SportCamHUD-generic`, gałąź `main`
- Commit bazowy: `10ff3945eb05bc54de334da90b8ab9f0be46ddc5`
- Commity: `2b4d693` (źródła + testy), `3e885a6` (powtarzalny build), `6bf9dec` (pin runtime, mapa, dopasowanie)
- **Commit końcowy: `6bf9decabdc793470e930097492b49eb57ed2725`** (wypchnięty na `origin/main`)
- Release: `gpmf-native-2b4d693` (nowy, prerelease) — `telem-gpmf-native-win-x64.zip`
- **Status: PASS** (ograniczenia w sekcji 9)

## 1. Dokładna przyczyna

**Native** (`src/native/common/gpmf/gpmf_extractor.cpp`): kotwica = `GPS9_abs − (STMP·1e-6 + s·0.1)`. STMP GoPro liczy od początku **sesji nagrania**, więc w pliku rozdziału (GX02…) STMP zaczyna się od ~1793 s i kotwica wypadała na początek sesji (początek GX01…). Skutek uboczny: kanały IMU/ISO/ekspozycja/temperatura (kotwica + STMP) były przesunięte o ~30 min względem kanałów GPS (czas absolutny GPS).

**Python** (`src/multifile._first_absolute_time_from_parsed`): wykrywał „STMP not file-local”, ale wtedy brał **pierwszy fix GPS jako początek pliku** — błędne przy opóźnionym fixie. Dodatkowo ścieżka GPSU nigdy nie działała na prawdziwych plikach: `_parse_gpsu_datetime` nie rozpoznawał formatu `yymmddhhmmss.sss`.

## 2. Naprawa (jedna reguła w obu parserach)

- `session_offset` = najmniejszy STMP payloadu 0, gdy ≥ 2 s (rozdział > 1), w przeciwnym razie 0.
- STMP jest „real-time”, gdy minimalny STMP payloadu 1 − payloadu 0 ∈ [0,5 s; 2 s] (wyklucza TimeWarp/timelapse — wtedy pozycja lokalna = 0).
- `local_s = STMP/1e6 − session_offset + próbka·0,1`; `kotwica = czas GPS − local_s`.
- Kolejność: GPS9 (pierwsza próbka z pozycją ≠ (0,0)) → GPSU strumienia GPS5 (ta sama reguła STMP) → pierwsza próbka; strażnik wiarygodności `local_s ∈ [−1 s, czas trwania + 1 s]`.
- Nie używa numeru pliku ani utożsamienia pierwszego fixa z pierwszą klatką.
- Native zwraca `anchor_method`, `session_offset_s`, `stmp_realtime`; `multifile` odrzuca moduł bez `anchor_method` (stary binarny) i parsuje w Pythonie — szybki parser natywny pozostaje domyślny.
- Unieważnione cache: gpmf_light v2, telem_time v3, processed telemetry v7, kontrakt mapy v2.

Pliki: `gpmf_extractor.cpp/.h`, `gpmf_bindings.cpp`, `src/multifile.py`, `src/telemetry_native_gpmf.py`, `src/telemetry_processed_cache.py`, `src/map_gps.py`, `src/integrations/activity_matcher.py`, `src/render_preparation.py`, `tools/build_gpmf_native.py` (nowy), `runtime/runtime_manifest.json`, testy: `tests/test_gpmf_chapter_time.py` (nowy), `test_multifile_etap3_clip_time.py`, `test_amd_final_temperature_parity.py`.

## 3. Wyniki przed / po (UTC; native = moduł cp314)

| Plik | Typ | Przed (native) | Po (native) | Po (Python) | Δ native−Python |
|---|---|---|---|---|---|
| GX010413 | rozdz. 1, fix po 79,8 s | 11:56:25.262 | 11:56:25.262 | 11:56:25.262 | 0.000 ms |
| GX010414 | rozdz. 1 | 12:51:37.703 | 12:51:37.703 | 12:51:37.703 | 0.000 ms |
| **GX020414** | rozdz. 2 | **12:51:37.630** | **13:21:31.467** | 13:21:31.467 | 0.000 ms |
| **GX020079** | rozdz. 2 | **04:28:05.020** | **04:55:50.739** | 04:55:50.739 | 0.000 ms |
| GX010469 | rozdz. 1 (zima) | 13:56:47.453 | 13:56:47.453 | 13:56:47.453 | 0.000 ms |
| GX020387 | HERO8, GPS5/GPSU, rozdz. 2 | 14:35:06.394 | 14:35:06.336 | 14:35:06.336 | 0.000 ms |
| GH010442 | HERO8 TimeWarp, GPSU | 20:11:37.935 | 20:11:37.935 | 20:11:37.935 | 0.001 ms |

Python GPSU przed naprawą: brak wyniku (`no_gps_time`) dla obu plików HERO8. Light metadata = pełna ekstrakcja natywna we wszystkich przypadkach.

Ciągłość rozdziałów: koniec GX010414 = 12:51:37.703 + 1793.792 s = 13:21:31.495; początek GX020414 = 13:21:31.467 (|Δ| = 28 ms < 0,2 s).

**Parytet kanałów stary vs nowy moduł** (pełna ekstrakcja): rozdziały 1 — wszystkie kanały bit-identyczne. Rozdziały 2 — wartości identyczne w każdym kanale; znaczniki czasu kanałów GPS bez zmian, kanały IMU/ISO/ekspozycja/temperatura przesunięte o stałą równą zmianie kotwicy (+1793.837184 s GX020414, +1665.718912 s GX020079), czyli zgodne z GPS. GX020387: wszystkie kanały −57.651 ms. Czas ekstrakcji bez zmian (0,01–0,13 s).

## 4. Synchronizacja (P10.48A)

- **Mapa FIT → GPX → GPMF**: wcześniej `gps_source: gpmf` w layoucie wymuszał trasę GoPro mimo poprawnego FIT (testy `test_map_gps_priority[gpmf-fit]`, `test_map_source_prioritizes_external_gps_with_camera_fallback` — FAIL także na bazie). Teraz poprawny FIT, potem GPX, zawsze wygrywa; `gpmf` działa jako starsza preferencja tylko przy braku trasy zewnętrznej (diagnoza `external fit GPS route preferred over the camera`). Dotyczy wyłącznie trasy mapy — źródła pozostałych wskaźników bez zmian.
- **Automatyczne dopasowanie wg UTC**: rozdział 2 sam (GX020414) przy FIT obejmującym go w 100% dostawał wynik 0,57 (< 0,60) i był odrzucany („No local candidates met safe match criteria”), bo kara za różnicę startu/czasu trwania. Teraz pełne pokrycie zakresu UTC → minimum progu wyboru: `needs_selection`, wynik 0,60, pokrycie 1,0. Projekt 2-rozdziałowy: 0,634, pokrycie 1,0; GX010413: 0,893. Auto-akceptacja bez zmian.
- **Oś czasu rzeczywista** (`build_timeline_from_paths`, 3.14, bez cache): GX020414 sam i w projekcie [GX010414, GX020414] → start 13:21:31.467 UTC, `gpmf_gps9 exact`, przesunięcie globalne 1793.792 s, pokrycie FIT 835,5/835,5 s.
- Ręczne przesunięcia synchronizacji: kod nietknięty (`telemetry_sync_offset_s`).
- Para FIT: `2026-11-01_12-56-20.fit` dopasowana treścią (zakres UTC 11:56:20–13:45:51), niekanoniczna. GX020079.fit nie użyty jako wzorzec czasu (inna data).

## 5. Testy

| Zestaw | Python 3.14 | Python 3.10 |
|---|---|---|
| `test_gpmf_chapter_time.py` (synthetic + real native/Python) | PASS (w tym 6 natywnych real) | PASS (natywne SKIP — pyd cp314) |
| `test_timezone_dst.py` | PASS (tzdata 2026f) | PASS |
| multifile (etap3/timeline/4a/4b/avg_speed), map_gps_priority, source_resolver, map_sync, temperature parity, gpmf timing/cache/IMU, runtime provisioning, smartsync | 227 passed; 8 FAIL wcześniej istniejących (gpmf_cache ×3, gpmf_timing ×1, cache button ×1, canonical_export_60 — brak `C:\GoPro\…`, map_gps_priority ×2 → **naprawione**) | 141 passed (mapa/chapter/DST/clip-time) |
| Przed naprawą natywne testy real (stary moduł) | 6 FAIL (oczekiwane — dowód błędu) | — |

Wszystkie pozostałe błędy potwierdzone identycznie na kopii bazowej `10ff394` (3.10 i 3.14). `test_amd_final_temperature_parity` — naprawiony regres testu z P10.50 (klucz cache zawiera `display_tz`). Pełny pytest nie był uruchamiany.

## 6. Eksporty rzeczywiste (kanoniczny harness, Python 3.14, natywny parser GPMF, izolowane APPDATA/TEMP na J:)

| Przebieg | Wynik | Zegar HUD |
|---|---|---|
| `generic_d3d11_real_export.py` GX020414 + FIT, 120 kl., Generic | rc 0, 20,9 s, hevc_nvenc RTX 5070 Ti, fallback none, HEVC Main10 HLG 3840×2160, 120 pakietów, AAC 187 (LIVE MUX), brak procesów potomnych | kl. 0 **14:21:31 CET** (13:21:31 UTC), kl. 119 14:21:35; podgląd GUI 14:21:34; przed naprawą byłoby 13:51:37 i GPS 30 min poza filmem |
| `cut_export_probe.py direct generic`, cięcie [2,0–3,0] s, 120 kl. | rc 0, 25040→25010 klatek HUD, 120 pakietów, AAC 189 | kl. 59 14:21:33, kl. 60 14:21:34 (skok dokładnie 1 s), czas aktywności FIT 01:05:59 → 01:06:00 — brak duplikatów/pominięć |

Log: `resolved from native gpmf light metadata (2026-11-01 13:21:31.467) method=gps9_stmp_v2 session_offset=1793.837184s`. Strefa: `Europe/Warsaw (tzdata 2026f)` — naprawa DST z P10.50 zachowana.

## 7. Dystrybucja runtime

- Build: `tools/build_gpmf_native.py` (WinLibs 14.2.0 g++ — na maszynie brak MSVC; clang+statyczny libstdc++ ma niezgodne symbole TLS `std::call_once`), pybind11 3.1.0, cp314. **Powtarzalny**: dwa buildy tego samego commita bajtowo identyczne (`befea03c…`, 670 720 B). Importy: tylko `python314.dll` + UCRT.
- Manifest: `common/telemetry/gpmf/telem_gpmf_native.pyd` → SHA `befea03c3f3001a2ff651f2bae87e787a45fac4853df50224257485bf4fe74b1`, `source_commit 2b4d693…`, `download_url …/gpmf-native-2b4d693/telem-gpmf-native-win-x64.zip`.
- Release `gpmf-native-2b4d693`: 1 asset (270 662 B). **Historyczne release’y nienaruszone** (`runtime-p10-48` nadal zawiera poprzedni moduł; kopia też w `J:\pip\tmp\p1051_backup`).
- Weryfikacja: pobranie przez `provision_runtime.download_release_asset` + `extract_from_package` → SHA zgodny z pinem; `provision_runtime.py --check --vendors common` → `provision: OK`.
- Python 3.14: doinstalowano `tzdata 2026.6`, `pybind11 3.1.0` (build), oraz brakujące zależności aplikacji `requests 2.32.5`, `psutil 7.2.2`, `python-mpv 1.0.8`, `pyopencl`, `garminconnect`. `dist_closure(APP_REQUIREMENTS)` na 3.14 rozwiązuje komplet (27 pakietów, tzdata 2026.6) — przyszły pakiet portable zawiera tzdata. Paczki portable nie przebudowywano.

## 8. Ryzyko regresji

- Rozdziały 1 / pojedyncze pliki: brak zmian (bit-identyczne kanały i kotwice).
- Rozdziały ≥ 2: zmiana zamierzona (poprawna kotwica, spójne IMU/GPS).
- GPS5/GPSU: przesunięcie ≤ ~0,1 s dla GPSU w payloadzie 0; poprawa przy opóźnionym GPSU.
- Moduł budowany innym toolchainem (MinGW g++ zamiast MSVC) — sprawdzony parytetem wszystkich kanałów na 7 plikach i eksportem; tak samo budowane jest NVIDIA Native DLL.
- Mapa: layouty z `gps_source: gpmf` pokażą trasę FIT/GPX, jeśli jest — zgodnie z priorytetem FIT → GPX → GPMF.
- Pliki cache zostaną jednorazowo przebudowane.

## 9. Ograniczenia / NOT TESTED

- NVIDIA/AMD/Intel Native eksport na rozdziale 2 — NOT TESTED w tym zadaniu (wymagany był Generic; kotwica jest wspólna).
- Kotwica rozdziału > 1 zawiera stałe przesunięcie ≈ opóźnienie pierwszego STMP czujników (~30–90 ms; z pliku samego nie do usunięcia) — w GX020414 ciągłość z rozdziałem 1: 28 ms.
- Opóźniony fix GPS9 dalej niż 2000 payloadów (~33 min) w trybie metadata-only natywnie spada na GPSU — nie dotyczy testowanych plików.
- DJI: brak zmian, brak materiału — NOT TESTED.
- Trzeci i dalsze rozdziały (GX03…): brak takiego materiału — NOT TESTED (reguła nie zależy od numeru rozdziału; pokryta testem syntetycznym).

## 10. ntfy

(uzupełnione poniżej)

Wysłano na temat `MalcerzPOP` (HTTP 200): PASS, SHA 6bf9dec, ścieżka raportu.
