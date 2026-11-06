# NOTATKA — przyszła optymalizacja `alt_text` (ruler) i `time_display` (NVIDIA Native)

Status: **NIE ROZPOCZĘTA** (zgodnie z zadaniem P1: najpierw wyjaśnienie regresji). Dotyczy wyłącznie
`src/native/nvidia/d3d11_nvenc_pipeline` (`bar_indicator.cpp`, `time_display_indicator.cpp`).

## Dane (profiler CPU `TELEM_NVIDIA_HUD_PROFILE=1`, 240 klatek, RTX 5070 Ti, `scratch/rtx_hud_p0/matrix_final.log`)

| Wskaźnik | ms CPU / 240 kl. | ms/klatkę | zasoby D2D / 240 kl. | uwagi |
|---|---|---|---|---|
| `alt_text` (ruler, GPMF, wariant L) | 237 (M: 191) | ≈ 0,8–1,0 | 49 | największy pojedynczy koszt po optymalizacji mapy i FX; praca przy każdej klatce, nie tworzenie zasobów |
| `time_display` | 53 (O: 67) | ≈ 0,2–0,3 | 1101–1127 | ≈ 4,7 utworzeń zasobów (układy tekstu DirectWrite) na klatkę mimo stałych etykiet |
| `speed_text` gauge (O) | 35 | ≈ 0,15 | 407 | tylko wariant O (większy gauge) |

## Hipotezy do zweryfikowania (po zmierzeniu — bez zgadywania)

1. `alt_text`: przewijana podziałka rysuje wszystkie kreski i etykiety co klatkę. Kandydat: statyczna bitmapa podziałki (jednokrotnie)
   + przesunięcie `DrawBitmap` zależne od wartości; wymaga zachowania identycznych pikseli (AA przy ułamkowym przesunięciu → ocenić
   pre-encode `max_diff`, `MAE`).
2. `time_display`: cache `IDWriteTextLayout` per (tekst, font, rozmiar); tekst zmienia się raz na sekundę (data/godzina/czas), ale
   `Średnia prędkość` rzadziej niż co klatkę — utworzyć layout tylko przy zmianie ciągu.
3. Rozdzielić czas CPU wywołań D2D od czasu GPU (timestamp queries) przed wyborem celu — NIE ZMIERZONE.

## Warunki akceptacji przyszłego etapu
- `tools/rtx_hud_checkpoint_parity.py run` (3 procesy, exit 0) — `max_diff=0` względem DLL sprzed zmiany dla wariantów B, G, L, M, N, O;
- `tools/rtx_hud_telemetry_stride_check.py` PASS; `tools/rtx_hud_matrix.py` 15/15 PASS; ruler wysokości i zegar bez zmian w MP4.
- Zero zmian wizualnych (podziałki, cienie, etykiety, fonty) — brak „przyspieszania kosztem jakości”.
