# P10.52 — poprawki HUD i telemetrii na AMD (Ryzen 7 7730U) — STATUS: PARTIAL (przerwane limitem użycia)

## Stan wejściowy / aktualizacja
- Backup: `%USERPROFILE%\Backups\SportCamHUD_P10_52_20261127_100246` (def_layout, presets, 2 kolidujące pliki nieśledzone, stary pyd, manifest; SHA256SUMS zweryfikowane 18/18). `stash@{0}` (P10.46) nietknięty.
- `main` fast-forward z 04f1c77 do `6bf9dec` (baza zadania). Stary pyd zachowany jako `telem_gpmf_native.pyd.bak_before_p10_52`.
- `provision_runtime --vendors common,amd,generic,app`: OK; pyd SHA-256 `befea03c…74b1` = oczekiwany; parser natywny dostępny.
- Python 3.14.7: doinstalowano `tzdata 2026.6` (brakowało). Bundlowany `python\` nadal bez tzdata (nie zmieniano).

## Diagnoza i poprawki (niezacommitowane, tylko working tree)
| Problem | Wynik | Przyczyna / poprawka |
|---|---|---|
| Brak reakcji na zmianę liczby segmentów | **POTWIERDZONY, naprawiony** | `bar._resolve_segment_count` preferował legacy `segments` nad polem GUI `segment_count` (6 FAIL w `test_etap10t2`). Odwrócono precedencję; edytor synchronizuje oba pola „Liczba segmentów” (zweryfikowane offscreen). |
| Nieprawidłowe wypełnienie baterii | **POTWIERDZONY, naprawiony** | (1) jw.; (2) renderery stylu dostawały wartość już znormalizowaną do % zakresu → podwójna normalizacja przy min/max ≠ 0..100; teraz surowa wartość; (3) sygnatura `widget_cache` liczyła segmenty z domyślnym 30 i inną normalizacją → możliwy nieaktualny raster. |
| Nakładanie SOLAR / wartość % | **POTWIERDZONY, naprawiony** | Layout projektu `GX020079.layout.json` (`label_offset_y=12`) stawia tytuł w wierszu wartości; wartość śledząca marker nachodziła na tytuł przy 7–9%. Ruler poziomy przesuwa teraz wartość obok tytułu (bez zmiany layoutu). Przed/po: kolizja 7/8/9% → brak. |
| Znak zero_offset Lean | **POTWIERDZONY, naprawiony** | `zero_offset` był aliasem `calibration` (dodawany, ignorowany przy obecnym `calibration`). Teraz `roll + calibration − zero_offset` (zgodnie z docstringiem i `telemetry_imu`). Zaktualizowano sprzeczną asercję w `test_layout_ownership_and_lean_calibration.py`. NVIDIA Native nadal czyta stary wariant (nie zmieniano — NOT TESTED). |
| Symbol ° temperatury | **POTWIERDZONY, naprawiony** | Jednostka `C`/`ºC`/`℃` dawała „21.4 C”; compositor normalizuje do `°C` dla wskaźników temperatury. |
| Temperatura bez części dziesiętnej | **NIE ODTWORZONO** | `decimals=0` daje „38°C”; layout użytkownika ma jawnie `decimals: 1`. Polityka bez zmian. |
| Unit X/Y | **CZĘŚCIOWO** | Wykresy/tekst: testy PASS. Gauge nie obsługuje Unit X/Y — pola usunięto z panelu gauge (wcześniej bez efektu). |
| Ghosting przy brakujących wartościach | **NIE ODTWORZONO w Pillow** | 15/15 wskaźników: canvas reużywany = świeży render (0 px). `test_etap8q::none_visibility` (goły `None`, ścieżka nieużywana w produkcji) pozostaje FAIL jak przed zmianą. Nie sprawdzono na eksportach. |

Zmienione pliki: `src/indicators/bar.py`, `widget_cache.py`, `lean.py`, `compositor.py`, `src/gui/qt/models.py`, `src/gui/qt/widgets/property_editor.py`, `tests/test_layout_ownership_and_lean_calibration.py`.

## Testy
- 39 plików testów wskaźników: przed 20 FAIL, po **14 FAIL / 463 PASS** — wszystkie pozostałe FAIL przedistniejące (brak niekanonicznego FIT w `test_solar_pct`, nieaktualne API w `test_gui_logic…`, `test_chart_schema_has_no_dead_fields`, `test_solar_bar_title_clean` zależny od `label_offset_y` layoutu, `etap8q` jw.).
- Bazowe eksporty (przed poprawkami, 60 kl., FIT+GPMF): Generic AMD RC 0 (amf_native, Main10/HLG, LIVE MUX copy, bez fallbacku), AMD Native RC 0; CPU 32 kl. ze zrzutem HUD Pillow.

## Kolorystyka AMD — diagnoza wstępna (NIEUKOŃCZONA)
- Odtworzono: czerwienie HUD (wskazówka, trasa, wykres HR) w AMD Native pomarańczowe, białe podziałki przygaszone; HUD Pillow i Generic — czysta czerwień. Różnica powstaje **po** HUD, w kompozycji AMD Native.
- Trop: AMD Native miesza HUD przez D3D11 VideoProcessor z przestrzenią wyjściową BT.709 (studio), a strumień jest tagowany BT.2020/HLG; Generic koduje RGB HUD macierzą BT.2020. Nie zweryfikowano pomiarem YUV ani nie poprawiono.

## NIE WYKONANO
Poprawka kolorów AMD Native; testy źródeł telemetrii (tylko GPMF / FIT+GPMF / GPX+GPMF / niekompletne); 4 eksporty walidacyjne po 120 kl.; testy source_resolver/map_gps_priority/timezone_dst/gpmf_chapter_time; commit/push na main; sprawdzenie synchronizatora raportów; ntfy.

## Status: PARTIAL — przerwane limitem użycia. Brak commitu; końcowy SHA = baza `6bf9dec`.
