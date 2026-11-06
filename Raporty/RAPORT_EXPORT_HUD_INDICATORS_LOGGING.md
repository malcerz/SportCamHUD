# RAPORT: Lista aktywnych wskaźników HUD w logach eksportu

**Task (id 1edf):** dodać do logu eksportu sekcję `[HUD INDICATORS]` (per wskaźnik: typ, pole, źródło, pozycja, rozmiar, widoczność, czcionka, efekty, status, powód) oraz `[HUD SUMMARY]` (Configured / Submitted / Skipped, renderer, czas HUD ms/frame lub "not measured").

**Status:** PARTIAL — NVIDIA Native D3D11 zweryfikowany na realnym sprzęcie (6 scenariuszy). Pozostałe backendy: kod podłączony, brak walidacji runtime (brak sprzętu).

## Initial state

- `git status`, `git branch --show-current`, `git rev-parse --short HEAD` **nie działają**: plik `.git` wskazuje na nieistniejący worktree `C:/_DEV/SportCamHUD/.git/worktrees/SportCamHUD-generic-p2c`. Nie naprawiano (naprawa wymagałaby zmian w `.git`, poza zakresem). Lista zmienionych plików poniżej pochodzi z historii sesji, nie z `git diff`.
- Ostatnie commity przed zmianą (wg kontekstu sesji): `9652d51`, `21e1297`, `3c227b8`.
- `def_layout.json` nietknięty. Oryginalne MP4/FIT nietknięte (tylko odczyt).
- DLL nie były przebudowywane. Renderery GPU nie były zmieniane.

## Changed files

| Plik | Zmiana |
|---|---|
| `src/export_hud_report.py` | NOWY. Wspólna logika diagnostyki: `build_indicator_records`, `format_indicator_section`, `format_hud_summary`, `log_hud_indicator_section`, `log_hud_summary`. |
| `src/ffmpeg/nvidia_native_exporter.py` | Po `telem_nvenc_set_indicators` zbierane `submitted_keys` i `indicators_accepted`; wpis `[HUD INDICATORS]` przed renderem; `[HUD SUMMARY]` po `[NVIDIA PIPELINE STATS]` (czas z `pipe_stats.hud_d2d_ms`). |
| `src/ffmpeg/streaming.py` | Blok dla backendów nie-AMD (Generic D3D11, Generic→CPU x265, Intel, CPU x265, FFmpeg streaming). `submission_reported=False`, więc status nigdy nie przyjmuje SUBMITTED. Podsumowanie przed każdym `return`. |
| `src/gui/qt/_mixins/render_mixin.py` | Blok dla `encoder in ("amd","amd_native")`: sekcja i podsumowanie z backendem "AMD Native D3D11". Dla AMD streaming pomija sekcję, żeby nie dublować. |
| `tests/test_export_hud_report.py` | NOWY. 13 testów jednostkowych. |
| `tools/nvidia_short_real_export.py` | Dodany argument `--log` (w praktyce nieskuteczny, patrz RISKS); doprecyzowany `--fit=` = tylko GPMF. |

## Exact implementation (skrót)

Statusy:

- `SKIPPED` — "disabled in layout (enabled=false)" lub powód dostępności z `compute_indicator_availability` (np. `no source available (configured=gpx)`), lub "no renderer descriptor built for this indicator", lub "renderer rejected the indicator submission".
- `SUBMITTED` — tylko gdy backend raportuje submisję i klucz jest w liście zaakceptowanych deskryptorów.
- `CONFIGURED` — włączony i dostępny, ale backend nie raportuje submisji (CPU, Generic, Intel, AMD).
- `RENDERED` — **nigdy nie emitowany**. Żaden backend nie potwierdza rysowania per wskaźnik; linia brzmi `Rendered: not reported by any backend`.
- `HUD rendering time` — tylko z realnego pomiaru (NVIDIA: `hud_d2d_ms`, już istniejący w pipeline). Dla pozostałych: `not measured by this backend`.

`Configured` = wszystkie wpisy w `layout["indicators"]` (także wyłączone). `Active` = włączone i dostępne. `Skipped` = reszta.

## Real sample section (NVIDIA, L2_multi_fit, z `nvidia_short_export.log`)

```text
[HUD INDICATORS]
Backend: NVIDIA Native D3D11
Configured: 32
Active: 5
Skipped: 27
Submitted: 5
Rendered: not reported by any backend (no per-indicator draw confirmation)
11. fit_distance_text
Type: bar
Field: distance
Source: fit
Position: x=50, y=7.42
Size: 60
Visible: yes
Font: Digital-7 Mono PL
Effects: shadow=not set, outline=1
Status: SUBMITTED
...
28. speed_text
Type: gauge
Field: speed_text
Source: fit
Position: x=50, y=90.7
Size: 15
Visible: yes
Font: Digital-7 Mono PL
Effects: shadow=not set, outline=1
Status: SUBMITTED
...
[HUD SUMMARY]
Configured: 32
Submitted: 5
Skipped: 27
Renderer: NVIDIA Native D3D11 (NVENC)
HUD rendering time: 2.529 ms/frame
```

Wyłączony wskaźnik ma `Status: SKIPPED` i `Reason: disabled in layout (enabled=false)`.

Blok dla L3b (brak danych) — `temp_text`:

```text
29. temp_text
Type: text
Field: temp_text
Source: gpx
Status: SKIPPED
Reason: no source available (configured=gpx)
```

## Configuration conformance

Porównanie liczby wpisów w logu z konfiguracją (liczba bloków `^\d+\. ` w sekcji vs `Configured:`):

| Run | Layout | Włączone | Configured (log) | Bloki w logu | Submitted | HUD ms/frame |
|---|---|---|---|---|---|---|
| L0_empty | brak włączonych | 0 | 32 | 32 | 0 | 0.356 |
| L1_single | 1 włączony | 1 | 32 | 32 | 1 | 0.660 |
| L2_multi_fit | 5 włączonych, FIT | 5 | 32 | 32 | 5 | 2.529 |
| L2_gpmf_only | 5 włączonych, bez FIT (`--fit=`) | 5 | 32 | 32 | 1 | 3.318 |
| L3b_nodata | L2 + temp_text source=gpx (brak GPX) | 6 | 32 | 32 | 5 | 2.353 |

Zgodność: liczba bloków w logu = `Configured` we wszystkich runach. `Submitted` zgadza się z liczbą włączonych i dostępnych wskaźników (dla NVIDIA wg `actual_indicators.json`).

Przy `--fit=` tylko jeden wskaźnik przeszedł (pozostałe zależą od FIT). Sprawdzono to w logu, nie weryfikowano, który dokładnie.

## Tests

| Test | Wynik | Uwagi |
|---|---|---|
| Unit: `tests/test_export_hud_report.py` | PASS 13/13 | `pytest -q` |
| Empty HUD (L0) | PASS | Submitted 0, sekcja i podsumowanie obecne |
| Single indicator (L1) | PASS | Submitted 1 |
| Several indicators (L2 + FIT) | PASS | Submitted 5, zgodne z konfiguracją |
| Indicator without data (L3b, temp_text source=gpx) | PASS | SKIPPED z powodem dostępności |
| FIT export | PASS | L2_multi_fit (wyżej) |
| GPMF-only export | PASS | L2_gpmf_only, `--fit=` |
| Queue export | **NOT TESTED** | Harness nie uruchamia kolejki. Ścieżka kolejki używa tych samych funkcji (render_mixin), ale nie była wykonana. |
| NVIDIA→Generic fallback | **NOT APPLICABLE** | W kodzie nie ma automatycznego fallbacku NVIDIA→Generic. Istnieje tylko Generic→CPU x265 (`GenericFallback`, `streaming.py`). Ta ścieżka nie była uruchomiona. |
| Generic D3D11 / CPU x265 | **NOT TESTED** | Brak uruchomienia runtime. Kod podłączony w `streaming.py`. |
| Intel Native | **NOT TESTED** | Brak sprzętu Intel. |
| AMD Native D3D11 | **NOT TESTED** | Brak sprzętu AMD. Blok w `render_mixin.py` nie był uruchomiony. |

Wyjścia wszystkich sześciu uruchomień (L0, L1, L2, L3, L2_gpmf_only, L3b): exit 0 w ostatecznym przebiegu, MP4 3840x2160, 150 klatek wg ffprobe.

Uwaga o pierwszym runie w tle (`bb3n21yup`): powiadomienie podało exit 0, ale plik wyjściowy zawierał `EXIT=1`, a katalog wyjściowy na dysku A: nie istniał. Traktuję ten run jako nieudany i powtórzyłem L2_multi_fit na pierwszym planie (exit 0, log i MP4 zweryfikowane).

Nieudane próby, które zostały naprawione (nie wpływają na wynik):

- `--fit ""` — PowerShell gubi pusty argument (exit 2). Rozwiązane przez `--fit=`.
- Layout zapisany z BOM — harness odrzucił JSON (exit 1). Przepisane bez BOM.
- Pierwszy uruchomiony run z plikiem logu `A:\...` nie zostawił wyników (dysk A: nie istnieje). Ponowiony w scratchpad.
- L3 z `fit_solar_text` (source=gpx) nie dał braku danych: klucz `fit_*` idzie gałęzią FIT w `availability.py` i ignoruje skonfigurowane źródło (patrz RISKS). Zastąpione przez L3b.

## Performance

- Koszt diagnostyki poza pętlą klatek: **~0.11 ms na eksport** (zmierzone `build + format` dla 32 wskaźników, 1000 iteracji). Dotyczy wyłącznie zapisu logu, nie renderowania.
- `HUD rendering time` w podsumowaniu to istniejący pomiar `hud_d2d_ms` (2.5–3.3 ms/frame w krótkich runach), nie nowy narzut.
- **FPS A/B NOT PROVEN.** Nie wykonano porównania baseline vs instrumentowane na tym samym obciążeniu, bo git nie działa i nie da się bezpiecznie cofnąć zmian. Krótkie runy (150 klatek, `wall=0.48s`, `fps=310.8` z `NVIDIA PIPELINE STATS`) nie są porównywalne z bazą 1131 klatek z AGENTS.md. Nie należy ich traktować jako benchmark.

## Regressions / risks

1. **`--log` w harnessie nie działa.** GUI nadpisuje `_export_log_path` ścieżką `<mp4>.log` (`render_mixin.py` ~1059–1074). Realny log to `nvidia_short_export.log` obok MP4. Ten zachowany względem GUI wynik jest poprawny, ale argument `--log` jest mylący. Do poprawy w osobnym zadaniu.
2. **Wskaźniki `fit_*` ignorują skonfigurowane `source`** (`src/indicators/availability.py`, gałąź FIT dla kluczy z prefiksem `fit_`). Efekt: `fit_solar_text` z `source=gpx` jest oznaczony jako `Source: fit` i SUBMITTED, nawet bez FIT. Pre-existing, nie zmieniane (poza zakresem). Do zgłoszenia.
3. **Pairing pliku testowego:** `GX010414.mp4` + `2026-11-01_12-56-20.fit` wzięto z kontekstu wcześniejszej analizy katalogu K:. **Nie sprawdzono** go względem `BENCHMARKS.md`. Test diagnostyczny, nie benchmark, ale AGENTS.md wymaga jawnego potwierdzenia pairingu. Do potwierdzenia przez użytkownika.
4. Sekcja `Rendered: not reported` jest celowa: żaden backend nie potwierdza rysowania per wskaźnik. Nie rozszerzano renderera.
5. Brak walidacji wizualnej (zrzuty, ghosting) — zmiana dotyczy tylko logów, nie piksli. Nie uruchamiano porównania pikseli.
6. Diagnostyka `streaming.py` i `render_mixin.py` nie była uruchomiona dla backendów innych niż NVIDIA, więc błąd w tych blokach nie jest wykluczony.

## Backend isolation

- Zmiany diagnostyczne dotykają NVIDIA (`nvidia_native_exporter.py`) oraz wspólnego kodu eksportu (`streaming.py`, `render_mixin.py`). Wspólny kod: dodane tylko logowanie, bez zmiany ścieżki renderu. Sekcje AMD są strzeżone `encoder in ("amd","amd_native")`.
- Renderery AMD/Intel/NVIDIA nie zmieniane; DLL nie przebudowywane.
- Ryzyko regresji AMD dla zmian w `render_mixin.py` **NOT TESTED** (brak sprzętu AMD). AGENTS.md wymaga krótkiego smoke AMD po zmianie wspólnego kodu, którego nie wykonano.

## Final summary

**PARTIAL.** NVIDIA Native D3D11: PASS na 6 realnych eksportach (empty, single, multi+FIT, GPMF-only, brak danych, plus powtórka L2), zgodność liczby konfiguracji z logiem, MP4 poprawne. Pozostałe backendy: NOT TESTED (kod podłączony, brak sprzętu). Queue: NOT TESTED. NVIDIA→Generic fallback: NOT APPLICABLE (brak w kodzie). FPS A/B: NOT PROVEN. Git: niedostępny.

## Next steps (nie wykonane, do decyzji)

- Uruchomić smoke AMD na sprzęcie AMD i potwierdzić blok `[HUD INDICATORS]` oraz brak zmian w wyniku.
- Potwierdzić pairing GX010414 + FIT względem `BENCHMARKS.md`.
- Naprawić `--log` w harnessie lub usunąć argument.
- Zgłosić ignorowanie `source` dla kluczy `fit_*` jako osobny problem.
