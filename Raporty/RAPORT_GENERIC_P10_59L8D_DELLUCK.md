# RAPORT GENERIC P10.59L8d - DELLUCK (Quadro P400)

- HEAD main: f8bd4b40c5677b194d705d83116d35d6c0a7340b (po git fetch origin; prawidlowy, bundle nie jest wymagany). Kod/piny/wersja nie zmieniane.

## Lokalne zmiany (nietkniete)
- Tracked: 1 zmodyfikowany (def_layout.json - layout uzytkownika, +50/-8), 28 usunietych w drzewie (stare RAPORT_*.md, debug/*, .coverage, diag_out.txt, scratch) - zadne to nie sa pliki src/tests/tools/runtime.
- Untracked: ~4500 (m.in. Raporty/*, tools, runtime/generic/redistribution z licencjami - dokumentacja L8b, katalogi danych/python). Nie wplywaja na kod produkcyjny; nic nie usunieto.

## Material testowy
- Wczesniejsze testy P400 uzywaly D:\GoPro\2026-10-29\GX010410.MP4 + 2026-10-29_14-54-16.fit. Zgodnie z poleceniem uzyto D:\GoPro\2026-10-30\GX010411.MP4 + 2026-10-30_06-26-42.fit (jedyny FIT w folderze; para udokumentowana w RAPORT_GENERIC_D3D11_*_20261101). W logu: "MAP GPS SOURCE ... gpmf: no usable GPS route" - brak tras GPS.
- SC_H_TEST_MEDIA_HLG, SC_H_TEST_MEDIA_HLG_FIT ustawione tylko dla procesu testu.

## Test: test_qp_stats_real_4k_export  -> **FAILED** (45 s, proces zakonczony, brak procesow potomnych)
Zaliczone asercje: MP4 istnieje, CSV 120 wierszy, frame_idx, typ I/P/B, QP 1..51, zmiennosc QP, sciezka logu (zarezerwowana), linia [NVIDIA COMPRESSION] ze wszystkimi polami.
Log: frames=120 mean_qp=18.02 median=18 p90=19 p95=19 min=16 max=20 I=1 P=119 avg_bitrate=46.51 Mbps total_bytes=23276099; pipeline 22.4 FPS.
Niezaliczona: tests/test_nvidia_qp_stats.py:289 comp_stats is not None (natywna struktura ScHCompressionStats).
Przyczyna: eksport NVIDIA dziala w procesie potomnym (src/ffmpeg/nvidia_child_process.py wywoluje export_nvidia_native_d3d11 z active_process_holder=None i bez compression_stats_out), wiec lista/holder z testu nie dostaja struktury. Plik nie zmieniany od P10.59B (2026-12-07) - rozbieznosc test/kod, nie regresja L8. Eksport i statystyki QP dzialaja poprawnie; brakuje przekazania struktury do procesu testu.

## Status: **NO-GO** (wymagany test nie spelnia wszystkich asercji). Poprawka (test albo child process) wymaga osobnego zadania - zabronione w L8d.
