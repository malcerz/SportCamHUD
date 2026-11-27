# P10.50 — Naprawa stref czasowych i DST (zegar HUD)

- Data: 2026-11-27
- Katalog: `C:\_DEV\SportCamHUD-generic`, gałąź `main`
- Commit bazowy: `b6595402fd57f7997fdb70b4836ad3aba75a321b`
- **Commit końcowy: `10ff3945eb05bc54de334da90b8ab9f0be46ddc5`** (wypchnięty na `origin/main`)
- **Status: PASS** (z ograniczeniami wymienionymi w sekcji 8)

## 1. Stan wejściowy

Working tree: zmodyfikowany `def_layout.json` użytkownika (nie dotykany, nie commitowany) oraz nieśledzone raporty. Python 3.10 (`C:\Python`, PATH, Start_SportCamHUD.cmd) ma tzdata 2025b. Python 3.14 (`pythoncore-3.14-64`, ABI natywnego `.pyd` GPMF) **nie ma** pakietu `tzdata` (ani `requests`/`psutil`).

## 2. Dokładna przyczyna

Nie było podwójnej konwersji ani błędnego znacznika. Wszystkie wejścia GUI przekazywały do potoku HUD **stały offset `tz_offset_hours=2`**, a zegar liczony był jako `UTC + timedelta(hours=2)`:

| Miejsce | Kod przed poprawką |
|---|---|
| podgląd `src/gui/qt/tabs/render_tab.py` | `tz_offset_hours=2` |
| eksport `src/gui/qt/_mixins/render_mixin.py` | `tz_offset_hours=2` |
| przygotowany HUD `src/gui/qt/_mixins/project_mixin.py` | `tz_offset_hours=2` |
| `src/render_preparation.py` (get_or_build, builder, wywołanie compass/telemetry) | domyślnie `2.0`, jawnie `2.0` |
| `src/render_telemetry_cache.py` | `float(manifest.get("tz_offset_hours", 2.0))` |

Arytmetyka: `frame_data.py`, `frame_renderer.py`, `telemetry_precompute.py`, `telemetry_presentation_batch.py`, tablice napisów w `render_preparation.py`. Latem (CEST = UTC+2) wynik przypadkowo był poprawny; od 25.10.2026 (CET = UTC+1) zegar pokazywał +1 h (06:00 → 07:00). Dodatkowo: klucz cache telemetrii na dysku nie zawierał strefy (napisy +2 h były cache'owane), lista aktywności Garmin/Strava wyświetlała godziny **UTC**.

Znaczniki źródłowe są poprawnie UTC: GPMF GPS9/GPSU, FIT `timestamp`, GPX `Z`, Garmin `startTimeGMT`.

## 3. Sposób obsługi stref czasowych

Nowy moduł `src/local_time.py`:
- `to_local(dt_utc, spec)` — UTC (naive = UTC) → czas ścienny **dla danej chwili**, z regułami DST daty nagrania (nie daty eksportu).
- Spec strefy (picklowalny, JSON): klucz IANA (`Europe/Warsaw`), `"system"` (reguły OS przez `astimezone()`), liczba = historyczny stały offset (zgodność wsteczna).
- `resolve_display_timezone(layout)`: `SPORTCAMHUD_TIMEZONE` → layout `display_timezone` / `global.display_timezone` → strefa systemu (Windows `TimeZoneKeyName` → IANA, z weryfikacją zgodności offsetów styczeń/lipiec z OS; nieznana strefa → `"system"`). **Brak wpisanej na stałe strefy polskiej**; na tej maszynie: `Central European Standard Time → Europe/Warsaw (tzdata 2025b)`.
- Brak tzdata (Python 3.14): IANA niedostępne → log `[TIMEZONE] ... using OS rules via astimezone()` i reguły DST Windows (przetestowane, sekcja 5).
- Batch formatter: szybka ścieżka ze stałym offsetem, gdy strefa nie zmienia offsetu w klipie; w przeciwnym razie konwersja per unikalna sekunda UTC.
- Klucz cache telemetrii zawiera `display_tz` (stare cache +2 h unieważnione); manifest zapisuje spec strefy.
- Nazwa pliku eksportu, panel informacji MP4, lista/nazwy aktywności używają tej samej strefy. Offset FIT `local_timestamp` jest używany tylko jako fallback i diagnostyka niezgodności.
- Pakowanie: `tzdata` w `pyproject.toml` i `APP_REQUIREMENTS` (`tools/build_portable_release.py`); `local_time.tzdata_version()` importuje `tzdata`, więc skan importów pakietu go wymaga.

Względna oś czasu telemetrii i klatek, `frame_index_map`, offsety synchronizacji (ręczne/auto) i LIVE MUX **nie zostały zmienione** — zmienia się wyłącznie tekst czasu ściennego.

## 4. Zmienione pliki

`src/local_time.py` (nowy), `tests/test_timezone_dst.py` (nowy), `src/indicators/frame_data.py`, `src/ffmpeg/frame_renderer.py`, `src/ffmpeg/intel_native_exporter.py` (usunięte `or 0.0`), `src/render_preparation.py`, `src/render_telemetry_cache.py`, `src/telemetry_precompute.py`, `src/telemetry_presentation_batch.py`, `src/video_helpers.py`, `src/gui/qt/_mixins/render_mixin.py`, `src/gui/qt/_mixins/project_mixin.py`, `src/gui/qt/tabs/render_tab.py`, `src/gui/qt/tabs/load_tab.py`, `src/gui/qt/mp4_inspector.py`, `src/integrations/activity_provider.py`, `src/integrations/auto_telemetry_preflight.py`, `pyproject.toml`, `tools/build_portable_release.py`, `tools/generic_d3d11_real_export.py` (opcja `--nvidia-codec`). Zakończenia linii zachowane (edycje bajtowe; pliki mieszane CRLF/`\r\r\n`).

## 5. Testy DST (`tests/test_timezone_dst.py`, 22 testy)

| UTC | Oczekiwane Europe/Warsaw | Wynik |
|---|---|---|
| 24.10.2026 05:00 | 07:00 | PASS |
| 25.10.2026 00:59 | 02:59 | PASS |
| 25.10.2026 01:00 | 02:00 | PASS |
| 26.10.2026 05:00 | 06:00 | PASS |
| 28.03.2027 00:59 | 01:59 | PASS |
| 28.03.2027 01:00 | 03:00 | PASS |

Dodatkowo PASS: zgłoszony przypadek (05:00 UTC listopad → 06:00), nagranie letnie/zimowe niezależnie od daty eksportu, dwukrotna 02:30 jesienią (UTC+2 / UTC+1), północ i Sylwester, UTC / America/New_York (zmiana 1.11) / Asia/Tokyo, legacy offset, rozstrzyganie env/layout/system, klucz cache, przejście DST wewnątrz klipu w batch formatterze i w wektorowym cache (120 klatek, brak utraty klatek, monotoniczna siatka UTC, round-trip zapisu/odczytu cache), `prepare_overlay_frame_data` (naive i aware UTC), nazwa pliku eksportu, fallback reguł OS bez tzdata.

| Interpreter | Wynik |
|---|---|
| Python 3.14 + tzdata (kopia w PYTHONPATH, bez modyfikacji instalacji) | 22 passed |
| Python 3.14 bez tzdata | 1 passed (fallback OS), 21 skipped |
| Python 3.10 (tzdata 2025b) | 22 passed |

Regresja ukierunkowana (Python 3.10, 15 plików): **212 passed, 6 failed, 11 skipped**. Wszystkie 6 niepowodzeń występuje identycznie na nietkniętym `git archive HEAD` (b659540) — **istniejące wcześniej**, niezwiązane (DummySignals, fast builder STEP/GPX, brak golden PNG, prepared Intel HUD identity). Kod wyjścia pytest na 3.10 = 1 także z powodu znanej awarii teardown `conftest.py` (`shutil.rmtree(onexc=)` wymaga Pythona ≥ 3.12). Pełny pytest nie był uruchamiany.

## 6. Synchronizacja FIT / GPMF / MP4 (materiał rzeczywisty)

| Plik | MP4 creation_time | GPMF (resolver) | FIT | Lokalnie (nowe) | Stare (+2 h) |
|---|---|---|---|---|---|
| Lato: `Video/GX020079.mp4` (kanoniczny) | 04:28:04Z (start sesji) | GPS9 04:55:50.8 UTC (rozdział 2, STMP sesyjne) | `GX020079.fit` 2026-07-20 04:30–04:57 UTC, local_timestamp +2 h | **06:55:50 CEST (UTC+2)** | 06:55:50 |
| Zima: `GX010413.mp4` (niekanoniczny) | 11:56:26Z | GPS9 11:56:25.26 UTC | `2026-11-01_12-56-20.fit` 11:56:20–13:45:52 UTC, local_timestamp +1 h | **12:56:25 CET (UTC+1)** | 13:56:25 (błąd) |

- Parowanie zimowe zweryfikowane treścią (pokrycie zakresu UTC FIT i GPS), nie nazwą — **niekanoniczne** (brak w BENCHMARKS.md). Nazwa pliku FIT (12-56-20) = czas lokalny CET, zgodny z wynikiem.
- `creation_time` GoPro jest tu UTC (≈1 s od GPS), ale dla rozdziałów jest to start **sesji**; priorytet GPS9 > GPSU > creation_time zachowany.
- Kanoniczny FIT `GX020079.fit` ma inny dzień (20.07) niż film (05.08) — para nie nadaje się do walidacji czasu bezwzględnego; zegar HUD pochodzi z GPS filmu.
- DJI: kod używa kotwicy UTC (`clip_start_utc`), brak materiału DJI — **NOT TESTED**.

## 7. Eksporty rzeczywiste (kanoniczny harness `tools/generic_d3d11_real_export.py`, 120 klatek, izolowane APPDATA/LOCALAPPDATA/TEMP na J:)

| Przebieg | Backend / enkoder | Wyjście | Kod | Zegar kl. 0 → kl. 119 | Podgląd GUI |
|---|---|---|---|---|---|
| zima Generic HEVC | generic_d3d11 / hevc_nvenc, RTX 5070 Ti, fallback none | HEVC Main10 HLG 3840×2160, 120 pakietów, AAC 187 pakietów, 4.004 s | 0, 75 s | 12:56:25 → 12:56:29, data 2026-11-01 | 12:56:2x (zgodny) |
| zima NVIDIA Native AV1 | native D3D11 / NVENC AV1 | AV1 Main HLG 3840×2160, 120 pakietów, AAC 188 | 0, 69 s | 12:56:25 → 12:56:29 | NOT TESTED (offscreen: czarny podgląd) |
| lato Generic HEVC | generic_d3d11 / hevc_nvenc | HEVC Main10 HLG, 120 pakietów, AAC 187 | 0, 15 s | 06:55:50 → 06:55:54, 2026-08-05 | 06:55:54 (zgodny) |
| lato NVIDIA Native AV1 | native D3D11 / NVENC AV1 | AV1 Main HLG, 120 pakietów, AAC 188 | 0, 12 s | 06:55:50 → 06:55:54 | NOT TESTED (offscreen) |

Wszystkie: brak `0xC0000005`/Traceback, brak pozostawionych procesów potomnych, audio z LIVE MUX (brak plików pośrednich). Eksportowany MP4 nie ma `creation_time` (`-map_metadata -1`, zachowanie dotychczasowe — nie ma czego przesuwać). Hashe `def_layout.json`, `active_layout.json`, `app_preferences.json`, `export_queue.json` identyczne przed/po (backup: `J:\pip\tmp\p1050_userbackup`).

## 8. Ograniczenia i NOT TESTED

- Podgląd NVIDIA Native w trybie offscreen nie jest przechwytywany — NOT TESTED (ścieżka statycznego podglądu `prepare_overlay_frame_data` jest wspólna i przetestowana).
- AMD Native, Intel Native, CPU: brak sprzętu / nieuruchamiane — NOT TESTED (zmiana dotyczy wspólnej warstwy tekstów czasu; testy jednostkowe ją pokrywają).
- Cięcia A/B, kolejka, zapis/odczyt projektu: brak zmian w logice (strefa rozstrzygana przy starcie eksportu z layoutu; mapowanie klatek nienaruszone) — nie wykonano osobnego eksportu z cięciem — NOT TESTED.
- DJI — NOT TESTED (brak materiału).
- Brak GUI do wyboru strefy; konfiguracja: `SPORTCAMHUD_TIMEZONE` lub klucz layoutu `display_timezone`.
- **Python 3.14 nie ma `tzdata`**: aplikacja działa poprawnie na regułach DST Windows, ale budowa paczki portable (`dist_closure`) wymaga teraz zainstalowanego `tzdata` w interpreterze budującym (`py -3.14 -m pip install tzdata`). Paczki portable nie przebudowywano.

## 9. Znaleziony osobny problem (NIE naprawiony — poza zakresem)

`src/multifile._resolve_from_gpmf`: ścieżka natywna „light metadata” (cp314) zwraca `start_dt_utc` **początku sesji** dla plików rozdziałów GoPro (GX02…), pomijając kontrolę STMP „file-local vs sesja”, którą wykonuje ścieżka Python. Dowód: `GX020414.mp4` → 12:51:37 UTC, a pierwszy fix GPS 13:21:31.5 UTC (różnica = długość GX010414, 1793.9 s); `GX020079.mp4` → native 04:28:05 vs ścieżka Python 04:55:50.8. Na Pythonie 3.14 drugi i kolejne rozdziały otwierane samodzielnie mogą mieć zegar/telemetrię przesunięte o długość poprzednich rozdziałów. Niezależne od stref czasowych.

## 10. Ryzyko regresji

Niskie. Teksty daty/godziny zmieniają się tylko poza CEST lub poza Polską. Stare cache telemetrii zostaną jednorazowo przebudowane (nowy klucz). Wydajność: `to_local` per sekunda/klatka (µs); ścieżka batch zachowuje szybki tryb wektorowy, gdy w klipie nie ma zmiany DST.

## 11. Wydajność

Nie mierzono (zadanie korekcyjne; 120 klatek służyło weryfikacji poprawności, nie FPS).

## 12. ntfy

Wysłano na temat `MalcerzPOP` (HTTP 200): status PASS, SHA 10ff394, ścieżka raportu.
