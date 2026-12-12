# RAPORT GENERIC P10.59L7 — walidacja końcowa DELLUCK

Commit: 57e6f969a643113292497802f55710b5a908ead3 (lokalny main, nie wypchnięty). APP_VERSION bez zmian (1.18.0). Nie przebudowywano DLL/PYD, nie zmieniano FFmpeg/libmpv/pinów. Zakres: wyłącznie DELLUCK (sekcje 1 i 2); sekcje 3 (RTX A/B/A) i 4 (AMD/RTX/Surface) nie należą do tego stanowiska. Testów kolejki L6 nie powtarzano.

## 1. Paczka do transferu na AMD
Katalog: `<REPO_ROOT>\dist\P10_59L7_transfer_to_amd\`
- `P10_59L6_incremental_code_only.zip` — 270819 B, SHA-256 e026282c8756d5a935ff52e9a48075e39f608d9304cca62f839557c50be6e034 (+ .sha256)
- `SportCamHUD-origin-to-57e6f969.bundle` — 196807 B, SHA-256 b531232cb444ede9059c9874ccdd7429bc4e816c64769d1bbed9bfb3c9c669f3 (+ .sha256); `git bundle verify` OK (origin/main..HEAD).

## 2. Provisioning i piny
- provision_runtime --check: OK (avdevice-63 i avfilter-12 opcjonalne, brak).
- runtime_dist_check --dev-tree --load-intel: OK, 27 plików manifestu, 32 importy natywne, brak problemów.
- Rozmiary i pełne SHA-256 zgodne z manifestem, bez zmian: ffmpeg.exe 2ff19c0b…2e7f, ffprobe.exe e9854a5b…ef8b, generic/avcodec-63 3865939b…e358, bin_pascal/avcodec-63 8814dd52…2f75, libmpv-2 1323a467…59d2, sc_h_amd_native 976dbb90…6c56, sc_h_gpmf_native b22f539d…39d1, sc_h_trackup_rotate 9a521957…6ab, sc_h_nvenc_native 13b67e50…d2d, sc_h_nvenc_p400 f0ff449e…1ca0, sc_h_intel_native 7110b6c8…e5aa, sc_h_d3d11_generic 8bb2a2a8…fc73, telemetry_parser 32e8a0a2…cbf2.

## 3. Walidacja sprzętowa
Szczegóły w RAPORT_GENERIC_P10_59L5_VALIDATION_P400_UHD730.md. Wszystkie 5 eksportów (120 klatek, VBR 40 Mb/s, HUD, podgląd GPU) zakończyło się rc=0; CLI h264_nvenc/hevc_nvenc z NVENC 13.0 działa; bin_pascal i przełączanie adapterów potwierdzone; libmpv (hwdec, HLG/SDR, seek, audio) OK; A/B Pascala bez regresji.

## 4. Testy
- 26 passed, 1 failed (QP/Pascal/izolacja DLL) — niepowodzenie: test_qp_stats_real_4k_export, linia 264, zła nazwa pliku logu oczekiwana przez test (`_out.log` vs `.log`); funkcjonalnie eksport OK.
- 73 passed (pozostałe zestawy: GPL piny, izolacja, licencje, rename e2, UX).
- 14 passed (mpv).

## 5. Problemy i gotowość
- Test test_nvidia_qp_stats.py:264 wymaga poprawki ścieżki logu (trywialna, do zrobienia przed wydaniem).
- **DELLUCK: GOTOWY do 1.19.0 w zakresie runtime i potoku eksportu** (z uwagą na powyższy test).
- Ogólne blokery wydania: wyniki RTX A/B/A (CQ/VBR), walidacja L7 na AMD/RTX/Surface, poprawka testu, polityka ikon Lean.
