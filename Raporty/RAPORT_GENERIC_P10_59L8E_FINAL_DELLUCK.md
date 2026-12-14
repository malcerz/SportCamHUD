# RAPORT GENERIC P10.59L8e - HOST-P400 (Quadro P400)

## Wynik: **PASS**
Rekomendacja publikacji: **GO** (zmiana wylacznie w tescie; kod produkcyjny bez zmian).

## Commit
- Baza: f8bd4b40c5677b194d705d83116d35d6c0a7340b
- Nowy lokalny commit: **21d38a88b65b13a9c62d737614b29c1b3b7feb5d** (jedyny plik: `tests/test_nvidia_qp_stats.py`, +8/-2)
- Kod produkcyjny: **niezmieniony**. DLL/PYD, FFmpeg, libmpv, piny, APP_VERSION, instalator - bez zmian. main nie wypchniety.
- git fetch origin wykonany; HEAD = f8bd4b4 przed commitem. origin/main (248dee8) jest 15 commitow za lokalnym main (lokalny main nie opublikowany) - bez cofania kodu, bez reset/clean.
- Lokalne zmiany uzytkownika (def_layout.json, 28 usunietych plikow w drzewie, ~4500 untracked) nietkniete; do commita dodano wylacznie test.

## Weryfikacja srodowiska
- `tools/provision_runtime.py --check`: OK (common, amd, generic, generic_pascal bin_pascal, libmpv).
- Testy pinow/ABI/provisioningu: test_ffmpeg_gpl_pins, test_generic_d3d11_abi_compat, test_nvidia_telemetry_abi, test_runtime_release_provisioning, test_gpu_runtime_capabilities, test_qp_struct_abi_and_zero_state: **38 passed, 1 skipped** (skip: brak backupu DLL ABI v1 w runtime/generic/bin - nie dotyczy P400).

## Analiza kontraktu (przyczyna)
Zalozenie z L8d ("eksport dziala w procesie potomnym") **bylo bledne** dla sciezki testu:
- `use_nvidia_child` w `render_mixin.py` wlacza sie tylko przy `NVIDIA_RENDER_CHILD_PROCESS=1`, ustawianym wylacznie w trybie diagnostycznym `bisect_mode == clean_child_exact_good330` (application.py:179). Domyslnie (produkcja i test) eksport idzie **w procesie** przez `export_nvidia_native_d3d11`. W logu testu brak wpisow `[NVIDIA CHILD]`.
- `_render_pipeline` NIE przekazuje `options["active_process_holder"]` ani `options["compression_stats_out"]` do eksportera; publikuje natywne wyniki do `self.render_process_holder` (AppController). Test czytal nieistniejaca sciezke (wlasny holder/lista) -> `comp_stats is None`. Test byl nieaktualny wzgledem kontraktu, nie eksport.
- Odbiorcy `compression_stats_out`: tylko `nvidia_native_exporter.py:3688` (producent), test i `tools/pascal_qp_perf_ab_probe.py`. Produkcyjny odbiorca struktury: `render_mixin` czyta `render_process_holder["compression_stats"]` (avg_qp) - dziala w procesie. Tryb potomny (diagnostyczny) nie przekazuje struktury, ale nie jest to sciezka produkcyjna, wiec poprawka przekazywania nie byla wymagana (pierwsza proba takiej poprawki zostala wycofana, zaden jej slad nie jest w commicie).
- Znane ograniczenie (poza zakresem): w trybie diagnostycznym child `avg_qp`/`pipeline_stats` nie wracaja do rodzica.

## Poprawka testu
`test_qp_stats_real_4k_export` czyta `stream_metrics`, `pipeline_stats` i `compression_stats` z `ctrl.render_process_holder` (produkcyjny mechanizm), z zachowaniem poprzednich zrodel jako zapasowych. **Wszystkie asercje zachowane** (CSV 120 wierszy, zakres/zmiennosc QP, log, pelna kontrola natywnego `ScHCompressionStats`: frames_analyzed, min/max, percentyle, I/P, histogram, bajty, bitrate, zgodnosc z `stats["avg_qp"]`). Brak sztucznych danych, brak oslabienia wymagan QP.

## Walidacja (rzeczywisty eksport)
Material: <clip>.MP4 + <activity>.fit (zmienne SC_H_TEST_MEDIA_HLG/_FIT tylko dla procesu testu). Wariant FFmpeg: pascal (Quadro P400).
`tests/test_nvidia_qp_stats.py::test_qp_stats_real_4k_export` -> **1 passed (31.9 s)**.
`[NVIDIA COMPRESSION] frames=120 mean_qp=18.02 median=18 p90=19 p95=19 min=16 max=20 I=1 P=119 avg_bitrate=46.51 Mbps total_bytes=23276099`.
Po tescie brak wiszacych procesow python/ffmpeg. Benchmarki nie powtarzane.
Test jednostkowy zmienionego kontraktu: ten sam test (natywna struktura) + test_qp_struct_abi_and_zero_state (passed).
Uwaga: pierwszy bieg przed poprawka testu: 1 failed (ta sama asercja), potwierdza diagnoze.

## Transfer dla AMD (`Raporty\P10_59L8E_AMD\`)
- `SportCamHUD_P10_59L8E_incremental.bundle` (f8bd4b4..21d38a8, verify OK) SHA-256: `7CCD72EC7F91252411E549E0C0D0BE1B31E45510EF36C326BC1FB9B9735DCDA8`
- `SportCamHUD_P10_59L8E_changed_files.zip` (tests/test_nvidia_qp_stats.py) SHA-256: `DE79E474E247A2817635D1284E2CA37D16F1BB349F7CFE1C1F35630B69314483`
- Zmiana dotyczy wylacznie testu (NVIDIA P400); dla AMD brak wplywu na kod produkcyjny.

