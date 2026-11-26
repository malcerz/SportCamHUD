# SportCamHUD P10.44 — odzyskanie lokalnych poprawek i parytet HUD

26 listopada 2026. Stanowisko RTX 5070 Ti (sterownik 610.88), Ryzen 9 5950X, Windows 11.

## Decyzja

| Pozycja | Status |
| --- | --- |
| 1. Selektywna integracja poprawek z `refs/backup/p10-43-local-20261126` | **PASS** |
| 2. Walidacja HUD (podgląd/eksport, cięcia) | **PARTIAL** — eksport i cięcia NVIDIA potwierdzone pikselowo; testy golden frame **BLOCKED** (brak plików PNG golden w obu katalogach) |
| 3. Regresja 120 klatek: Generic HEVC, Native HEVC P3, Native AV1 P1 | **PASS** (strumienie wideo bajtowo identyczne z P10.43) |
| 3a. Pięć wcześniejszych błędów testów (P10.43) | **Zdiagnozowane** — wszystkie 5 to błędy harnessu/testów, nie programu; nie naprawiano, nie wyłączano |
| 3b. `second_pass.py` | Ścieżka nieaktywna (brak wywołań) — bez zmian, ryzyko odnotowane |
| 4. Publikacja na `integration/p10-42-unified` | **PASS**, commit `ab7ecb716c22314e761bcc6e6adc890ef7e4c31e` |

Bez scalania do `main`. Katalog `C:\_DEV\SportCamHUD-generic` nie był modyfikowany (HEAD `04f1c77`, ten sam stan 183 wpisów `git status`). Nie usuwano katalogów ani kopii; ref `refs/backup/p10-43-local-20261126` pozostaje. AMD, Intel, P400 — **NOT TESTED** (brak sprzętu; kod tych backendów nie był zmieniany).

## Stan wejściowy

- `C:\_DEV\SportCamHUD-p10-41-rtx`, gałąź `integration/p10-42-unified`, HEAD `02f24bd0…`, zgodny z `origin`. Jedyny nieśledzony plik: lokalny raport P10.41 (nie dodawany).
- Kopia `066203b6` (rodzic `04f1c77`) pobrana z lokalnego repo do `FETCH_HEAD` — bez tworzenia refów i gałęzi w katalogu RTX.
- `04f1c77` jest wspólnym przodkiem; analiza trójstronna B=`04f1c77`, L=kopia, I=`02f24bd`, na poziomie fragmentów zmian (hunków).

## Diagnoza i decyzje dla każdego pliku

### Odzyskane

| Plik | Zmiana | Uzasadnienie |
| --- | --- | --- |
| `src/ffmpeg/nvidia_native_exporter.py` | Plan klatek cięć (`nvidia_cut_plan`): dekodowanie nieciętego źródła, osobny `start_export` na każdy ciągły segment SOURCE, tabela stanów HUD adresowana indeksem SOURCE (`build_state_table`), audio z tego samego planu (`plan_audio_segments`), `HUDFrameRangeMismatch` zamiast cichego złego zakresu, statystyki ważone klatkami, odrzucenie eksportu z brakującymi klatkami segmentu | **Rzeczywisty błąd w integracji:** GUI (`render_mixin.py`) już przekazuje `source_video_timeline` i odwołuje się do `nvidia_cut_plan.py`, moduł i test istnieją, ale eksporter integracji go nie używał. Dowód poniżej: na HEAD eksport z cięciem kończy się kodem 0, lecz wideo po cięciu ma złą treść (r=0,22 przy audio r=1,0 — rozjazd obrazu i dźwięku). |
| `src/ffmpeg/nvidia_native_exporter.py` + `src/indicators/chart_utils.py` | Geometria osi wykresu z `_build_chart_bg(axis_out=…)` zamiast `list(_CHART_AXIS_CACHE.values())[-1]` | **Rzeczywisty błąd:** przy trafieniu w cache odczytywano osie innego wykresu. Odtworzone na HEAD: deskryptor `fit_cadence_text` zmienia się po drugim zbudowaniu w tym samym procesie; po poprawce — brak zależności od stanu procesu. |
| `src/indicators/chart.py` + wykresy referencyjne NVIDIA | Unit X/Y w ułamkach płótna (jak `text.py`), symetryczny margines tekstu, dolny wiersz kafelka kursora (+1), kafelek wartości rysowany na kopii z kursorem (brak wymazywania kursora), tryb `_chart_capture_split` tylko dla przechwytywania; NVIDIA zachowuje margines w warstwie statycznej i rysuje odsuniętą jednostkę w niej | Poprawki parytetu wartości/jednostek i obcinania tekstu (AGENTS §5). Fragmenty L względem I są wyłącznie modyfikacjami tego samego kodu (I to stan pośredni tej samej pracy), więc wynik jest równy wersji z kopii dla `chart.py`. W I wersja NVIDIA przycinała margines, co mogło obcinać obrys tytułu. |
| `AGENTS.md` | Zasady z 2026-11-15 (wersja z kopii, identyczna z drzewem roboczym) | W integracji była stara wersja „TeleM” (sprzeczna z §11). Repozytorium jest prywatne (anonimowo 404); temat ntfy występuje już w śledzonych raportach. |

Rozwiązanie konfliktów w eksporterze (3 konflikty): zachowano model własności uchwytu zapisu z `02f24bd` (`StartExport` wewnątrz `try`, `h_write_v.value = None` po przekazaniu do DLL) oraz klasyfikację błędów `EncoderError` NVENC; przy wielu segmentach DLL dostaje duplikaty uchwytu, nasz uchwyt zamykany jest w `finally`, a przy przerwaniu wywoływane jest `telem_nvenc_cancel` (flaga `dll_write_started`). Błąd segmentu sprawdzany po klasyfikacji błędu NVENC. Margines wykresu: wersja z kopii (zachowanie marginesu). Zachowano AV1 P1–P7, provisioning, CUDA (`cuda_visible_window`), anulowanie i Pascal — tych miejsc nie zmieniano.

### Odrzucone (już w integracji lub niepożądane)

| Plik | Powód |
| --- | --- |
| `src/prepared_hud_frames.py` | Jedyny lokalny fragment (`HUDFrameRangeMismatch`, `derive_cut_native_states`) jest już w integracji, która poszła dalej (cykl życia providera: `retain/release/lease/cleanup`). Wersja z kopii jest starsza — nadpisanie usunęłoby te funkcje. |
| `tests/test_nvidia_cut_frame_plan.py` | Integracja ma nowszą wersję (fixture z `prepared_hud_model`, sprzątanie TEMP). Kopia jest starsza. |
| `def_layout.json` (zabezpieczenie layoutu) | Integracja zawiera już zmiany pozycyjne (Y, `value_position`, `needle_tip_width`). Wersja z kopii różni się jedynie wyciekłymi polami runtime `_resolved_source`/`_source_fallback` i dwoma wyłączonymi wpisami `fit_speed_3d_text`/`fit_track_3d_text` — to nie są ustawienia użytkownika. Layout referencyjny pozostaje bez zmian; lokalny plik w `SportCamHUD-generic` nienaruszony. W layoucie referencyjnym żaden wykres nie ma Unit X/Y (tylko `speed_text`, gauge), więc zmiana skali Unit X/Y wykresów nie wpływa na eksport kanoniczny. |

### Odłożone (wymagają odrębnej decyzji)

| Zmiana | Powód |
| --- | --- |
| Semantyka Pillow w eksporterze (`_PILLOW_KEY`, `pillow_form_template`, `_build_pillow_semantic_indicators`, `chart_keys`, zmiany linijki/tekstu pod `_PILLOW_KEY`) | Wyłącznie dla eksperymentalnego Generic GPU HUD (`generic_gpu_hud.py`, nieśledzony). Zakaz integracji bez decyzji. |
| `src/indicators/compositor.py` (`builtin_indicator_values`, `indicator_presentation`, `apply_indicator_auto_range`, `format_indicator_value`) i `src/indicators/time_display.py` (`compose_time_display_block` i pomocnicze) | Refaktoryzacja wydzielająca, której jedynymi odbiorcami są GPU HUD i ścieżka Pillow-semantics. Bez odbiorcy — refaktoryzacja oportunistyczna (AGENTS §11). Fragment `compositor.py` z `pad` jest już w integracji. |
| Instrumentacja AMF/Direct2D, `TG_ENABLE_GPU_HUD`, liczniki cache czcionek, `generic_stage_timing` | Poza listą zadania; diagnostyka/eksperyment. |
| Nieśledzone testy z katalogu głównego `tests/test_chart_value_unit_position.py`, `tests/test_chart_rc1_merge_parity.py` | Użyte tylko do walidacji (kopia w scratch, 14/14 PASS). Nie dodane — poza listą plików; rekomendowane do osobnego dodania. |

## Testy i wyniki

### Testy jednostkowe (ukierunkowane, nie pełny pytest)

- Zestaw wykresów/NVIDIA/cięć/Unit X/Y (`test_nvidia_cut_frame_plan`, `test_chart_*`, `test_etap*chart*`, `test_nvidia_*`, `test_text_unit_offsets`, `test_cut_feature`, AMD/Intel chart): **268 PASS, 6 SKIP, 16 FAIL, 9 ERROR — identyczny zbiór błędów przed i po zmianie** (porównanie przez tymczasową podmianę 3 plików na wersje HEAD, przywrócone i sprawdzone `cmp`). Przyczyny przedistniejące: brak commitu `cbe0dd4` w historii (9× `test_text_unit_offsets`), brak pliku FIT `Video/Jazda_na_rowerze_w_porze_lunchu.fit`, brak klucza `fit_cadence_text` w bieżącym layoucie (`test_etap8m7_*`), rozbieżności w `test_chart_seek_history`/`test_etap5e1_chart_prefix`. Nie są regresją tego zadania.
- Testy wykresów z katalogu głównego (scratch): **14/14 PASS** na wersji odzyskanej.

### Golden frame — **BLOCKED**

`tests/golden_hud/test_golden_hud_parity.py` i `tests/test_golden_parity_etap4.py` wymagają `golden_hud_rgba.png` / `golden_ref_*.png`, których nie ma w żadnym katalogu (`*.png` w `.gitignore`, nigdy niezatwierdzone). `test_cpu_golden_p04` wymaga `Raporty/CPU_P04_GUI_GOLDEN_OVERLAY` (jest tylko w katalogu głównym) i do ponownego przebiegu mediów `D:\GoPro\GX010370.MP4` (niedostępne). Zastępczo (niekanonicznie):

- Render HUD DLL NVIDIA z fixture `tests/golden_hud/fixtures` (te same wywołania co `run_golden_test.py`), HEAD vs po zmianie: **max_diff 0, MAE 0, 0 różnych pikseli**, deskryptory bajtowo równe.
- Test stanu procesu (dwukrotne budowanie deskryptorów w jednym procesie): HEAD — `fit_cadence_text` zależny od stanu; po zmianie — brak.

### Regresja 120 klatek (kanoniczny harness `generic_d3d11_real_export.py` / `SportCamHUD.py native_close.py` przez nadzorcę, zestaw P10.43: `GX020079.mp4` + `GX020079.fit`, `def_layout.json`, 40 Mb/s, ciepły cache map)

| Próba | Kod | Klatki | Obraz | Obrót | Audio LIVE MUX | Dekodowanie | Tap vs MP4 | Strumień wideo vs P10.43 | FPS potoku (P10.43) | Procesy / TEMP | Status |
| --- | ---: | ---: | --- | --- | --- | --- | --- | --- | ---: | --- | --- |
| Generic D3D11 `hevc_nvenc` p4 | 0 | 120/120 | 3840×2160 (SPS 2176, okno 8), Main10 HLG | −180 | `audio=copy`, 187 pakietów identycznych, Δ PTS 0 | rc 0 | MAE 1,2148, r 0,99990 | **identyczny (SHA-256)** | 73,79 (72,31); eksport 32,20 (31,86) | 0 / 0 | **PASS** |
| NVIDIA Native HEVC P3 `{36850110…}` | 0 | 120/120 | 3840×2160, Main10 HLG | −180 | `audio=copy segments=1`, 188 identycznych | rc 0 | MAE 3,1501, r 0,99698 | **identyczny** | 186,4 (196,1) | 0 / 0 | **PASS** |
| NVIDIA Native AV1 P1 `{FC0A8D3E…}` | 0 | 120/120 | 3840×2160, AV1 Main 10-bit HLG | −180 | `audio=copy segments=1`, 188 identycznych | rc 0 | MAE 3,1971, r 0,99691 | **identyczny** | 218,6 (271,8) | 0 / 0 | **PASS** |

Backend: Generic `actual_backend=generic_d3d11`, `actual_encoder=hevc_nvenc`, `actual_adapter=NVIDIA GeForce RTX 5070 Ti`, `fallback_reason=none`; Native `nv/nv`, `fallback_reason=none`. Brak plików audio pośrednich. Macierzy AV1 P1–P7 nie powtarzano.

### HUD podczas cięcia (NVIDIA Native, `tools/cut_export_probe.py direct nv`, `cmb_nvidia_backend=native_d3d11`, cięcie `[[2.002, 10.01]]`, 120 klatek)

| Kryterium | Po zmianie (`ab7ecb7`) | HEAD `02f24bd` |
| --- | --- | --- |
| Kod wyjścia / procesy / TEMP | 0 / 0 / pusty | 0 / 0 / pusty |
| Plan | 2 segmenty: OUT 0..59 ← SRC 0..59, OUT 60..119 ← SRC 300..359 (`[NVIDIA CUT SEGMENT]`) | brak planu (jeden `start_export`) |
| Klatki / czasy | 120, wideo = audio = 4,004 s, Δ A/V 0 | 120 |
| `verify_cut_output` wideo | r = 0,995 przy przesunięciu 0 | **r = 0,22** (zła treść po cięciu) |
| `verify_cut_output` audio | r = 1,0, przesunięcie 0 | r = 1,0 |
| Piksele vs nieciętych eksportów tych samych klatek SOURCE (pełne 4K RGB) | klatki 0/30/59 vs SRC 0/30/59 oraz 60/61/90/119 vs SRC 300/301/330/359: **max_diff 0, 0 różnych pikseli**; kontrola negatywna (60 vs SRC 0): MAE 68,4 | — |

Wynik: wideo, HUD i audio po cięciu są poprawne i zsynchronizowane. Audio z oryginalnego MP4 w tym samym procesie mux (`audio=concat_filter segments=2`), bez wydzielania.

### Pięć błędów z P10.43 — klasyfikacja

| Test | Przyczyna | Klasa |
| --- | --- | --- |
| `test_video_helpers::test_intel_and_cpu_pipeline_unchanged` | Oczekuje `vflip,hflip` dla CPU rot180; CPU świadomie używa ścieżki macierzy wyświetlania (`cpu_rot180_metadata`, `command_builder.py`), filtr bez obrotu pikseli | harness (nieaktualne oczekiwanie) |
| `test_video_helpers::test_displaymatrix_valid_mp4_pass` | Syntetyczny `tkhd` ma 72 B; ISO 14496-12 v0 wymaga 84 B (macierz od bajtu 40). Parser poprawnie odrzuca. Ten sam zapis z `tkhd` o rozmiarze wg specyfikacji: zapis i weryfikacja `True` | harness (wadliwa fixture) |
| `test_video_helpers::test_rot180_injection_failure_is_controlled_error` | Mock podmienia tylko zapisywacz; dodana później niezależna weryfikacja ffprobe nie znajduje `out.mp4` i poprawnie zgłasza błąd | harness (mock sprzed weryfikacji) |
| `test_intel_queue_native_fallback_hwdownload::test_intel_fallback_records_root_cause_on_failure` | Oczekuje automatycznego przejścia na FFmpeg po porażce Intel Native; program celowo zgłasza błąd („automatyczna zmiana ścieżki jest wyłączona”) zgodnie z AGENTS §3 | harness (nieaktualna specyfikacja) |
| `test_render_cancel_process_lifecycle::test_cancel_process_uses_bounded_terminate_fallback` (ERROR teardown) | Treść testu PASS; `monkeypatch.setattr(streaming.os, "name", "posix")` zmienia globalny `os.name`, a teardown tworzy `Path` → `cannot instantiate 'PosixPath'` | harness |

Żadnego testu nie wyłączono ani nie zmieniono.

### `second_pass.py`

`apply_overlay_video` buduje `scale_cuda → overlay_cuda` bez okna widocznego (`cuda_visible_window`), więc teoretycznie podlega temu samemu błędowi 2176 linii. Funkcje są tylko reeksportowane (`src/ffmpeg/__init__.py`, `src/ffmpeg_pipeline.py`); w aplikacji, narzędziach i testach brak wywołań. Ścieżka nieaktywna — bez zmian (zmiana nie byłaby testowalna). Przy ewentualnej reaktywacji należy dodać to samo okno po `overlay_cuda`.

## Zmienione pliki (`ab7ecb7`)

- `src/ffmpeg/nvidia_native_exporter.py` (282 linie zmian)
- `src/indicators/chart.py` (96)
- `src/indicators/chart_utils.py` (9)
- `AGENTS.md` (698; zastąpienie starej wersji „TeleM”)

Nie zmieniano: DLL, manifestów runtime, `def_layout.json`, backendów AMD/Intel/CPU, danych wejściowych. Dowody (ignorowane przez Git): `C:\_DEV\SportCamHUD-p10-41-rtx\dist\p10-44` (`Generic120`, `NativeHEVCP3`, `NativeAV1P1`, `NativeStart300`, `NativeCut120`, `NativeCut120_HEAD`, `analysis.json`, `compare_cut.json`, skrypty `run_validation*.py`, `run_cut.py`, `compare_cut.py`, `analyze.py`).

## Wydajność

Strumienie wideo trzech prób są bajtowo identyczne z P10.43, więc kodowany obraz się nie zmienił. FPS potoku Native w próbach 120 klatek (0,5–0,6 s pracy potoku) jest zdominowany przez rozruch; różnice 186 vs 196 i 219 vs 272 FPS to pojedyncze pomiary — **NOT PROVEN** ani jako regresja, ani jako zysk. Ścieżka bez cięć wykonuje ten sam pojedynczy `start_export` co wcześniej. Generic: 73,8 vs 72,3 FPS potoku (szum).

## Ograniczenia i ryzyko regresji

- Bez cięć `plan_native_export` liczy `export_frames = min(max_frames, source − start_frame)` (wcześniej bez odjęcia `start_frame`) i zgłasza `HUDFrameRangeMismatch`, gdy model HUD jest krótszy niż żądany zakres — wcześniej taki eksport przechodził z ostatnim stanem HUD na końcu. Zmiana zachowania na poprawne, ale może ujawnić niezgodne zakresy.
- Wiele segmentów przy cięciach: pojedyncza próba z 2 segmentami; nie testowano anulowania w trakcie drugiego segmentu ani kolejki z cięciami NVIDIA Native.
- `_render_value_text_tile` w trybie split dostaje `static_key=None` — wyłączony cache kafelka wartości (koszt CPU niewielki, niezmierzony).
- Unit X/Y wykresów: zmiana skali z szerokości wykresu na płótno zmieni położenie jednostki w layoutach użytkownika, które mają te pola dla wykresów (w referencyjnym — brak).
- Golden frame BLOCKED; podgląd GUI nie był osobno testowany (tap podglądu Generic i Native identyczny z P10.43).
- AMD/Intel/P400: NOT TESTED.

## Status końcowy

**PASS** dla integracji, regresji 120 klatek i HUD przy cięciu NVIDIA; **BLOCKED** dla testów golden frame (brak plików referencyjnych). Gałąź: `integration/p10-42-unified` @ `ab7ecb716c22314e761bcc6e6adc890ef7e4c31e`.

## ntfy

Powiadomienie na temat `MalcerzPOP` wysłane (HTTP 200) ze statusem, SHA `ab7ecb716c22` i ścieżką raportu.
