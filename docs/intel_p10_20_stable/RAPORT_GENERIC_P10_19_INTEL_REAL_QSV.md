# RAPORT P10.19: walidacja zsynchronizowanego Generic QSV na Surface Laptop 5 (run2)

**Data:** 2026-11-21
**Wynik: PASS** (z jedną uwagą: pakiety pytest z P10.18 nie istnieją na tym komputerze, patrz sekcja 4)
**Kopia robocza:** `C:\_DEV\SportCamHUD_Intel_P10_19_run2`
**Katalog testów:** `C:\_DEV\P10_19_run2_tests` (`smoke120_b`, `main1000`)
Poprzednia próba (`C:\_DEV\SportCamHUD_Intel_P10_19`, BLOCKED z braku powłoki) pozostawiona bez zmian (manifest przed/po identyczny).

## 1. Bramka sprzętowa: PASS

| Pozycja | Wynik |
|---|---|
| Komputer | Microsoft Corporation Surface Laptop 5 (`SurfaceMal`) |
| CPU | 12th Gen Intel(R) Core(TM) i7-1265U |
| GPU | Intel(R) Iris(R) Xe Graphics, `PCI\VEN_8086&DEV_46A8`, vendor 0x8086 |
| Sterownik | Intel 32.0.101.7085 (2026-03-03) |
| hevc_qsv | `[INTEL_CAPABILITY] codec=hevc_qsv usable=True`, `hevc_main10 p010le usable=True` |
| Generic D3D11 | probe `adapter=0 'Intel(R) Iris(R) Xe Graphics' encoder=hevc_qsv ok=True sps_profile=2 depth=10 hw_input=1`, FL 11_1 |

To nie jest maszyna AMD.

## 2. Ochrona działającej wersji

- `C:\_DEV\SportCamHUD` **nie istnieje na tym Surface**. Instalacją Intel jest `C:\_DEV\SportCamHUD-intel`: jej pliki 20/20 mają dokładnie hashe bazowe zapisane w manifeście backupu P10.17 (`SportCamHUD_Intel_P10_18\backup_P10_17_1795271228\manifest.json`), `generic_d3d11_exporter.py` = `633dfd4c…` i `project_mixin.py` = `0bd29f44…`. Ten katalog użyto jako źródło i traktowano jako oryginał.
- Kopia `SportCamHUD_Intel_P10_18` na Surface jest **niekompletna** (brak m.in. `src/ffmpeg/generic_d3d11_exporter.py`, 6589 plików), więc nie użyto jej jako źródła, wzięto z niej tylko patch i narzędzia.
- Manifest SHA-256 źródła przed pracą: `Raporty/SOURCE_INTEL_PRE.json` (6728 plików). Kopia robocopy → `run2`: 6728/6728, manifest `Raporty/RUN2_COPY.json`, **0 różnic**.
- Manifest źródła po wszystkich testach: `Raporty/SOURCE_INTEL_POST.json`, **0 różnic** (oryginał Intel nienaruszony).
- Nie wykonywano git commit/push/reset/clean/stash/rebase/merge. `def_layout.json` nie był zmieniany (harness używa kopii konfiguracji z `P10_5_MultiRect_20261120\rects\config` w katalogu testu).

## 3. Synchronizacja P10.17

| Krok | Wynik |
|---|---|
| Patch | `Raporty/P10_17_INTEL_SYNC.patch`, SHA-256 `a8294b75…326d` (identyczny z kopią P10.18) |
| Pliki patcha | 20 (18 zmienionych + 2 nowe), nie dotyka exportera, project_mixin, DLL ani FFmpeg |
| Wersja bazowa | 20/20 SHA-256 zgodne z oczekiwaną bazą (2 nowe pliki nieobecne, zgodnie z oczekiwaniem) |
| Dry-run (`git apply --check`) | PASS (`Raporty/P10_19_dryrun.log`) |
| Aplikacja | PASS, backup `run2\backup_P10_17_1795275509` (`Raporty/P10_19_apply_verify.log`) |
| Patch stosowany raz | tak, na czystej kopii bazowej |
| Po aplikacji | run2 różni się od źródła dokładnie 20 plikami patcha (`Raporty/RUN2_POST.json`); DLL, FFmpeg, `generic_d3d11_exporter.py`, `project_mixin.py`, `def_layout.json` bajtowo identyczne |

## 4. Testy modułów

- `verify_intel_sync.py`: **11/11 suites PASS** na Intelu (import 21 modułów, TileCache, CPU power monitor, PowerStats, StageTiming, blokada cichego CPU fallback, ExportQueue, filtr WARP, map cache, cut HUD, ochrona QSV/AUTO RECTS).
- Pytest z P10.18 (163 testy): katalog `tests/` **nie istnieje** ani w `SportCamHUD-intel`, ani w kopii P10.18 na Surface, więc nie dało się ich uruchomić. Zakres wyboru QSV/workerów, AUTO RECTS, map cache, kolejki i zamknięcia aplikacji potwierdzono zamiast tego w rzeczywistych przebiegach (sekcje 5–7): wybór adaptera i hevc_qsv, workers=2, RECTS auto, kolejka do DRAINED, `[PROBE] shutdown complete`, 0 procesów po teście.
- Rzeczywisty encoder: `encoder_actual=hevc_qsv gpu_or_cpu=GPU fallback_reason=none`, `fallback_used=false`.

## 5. Smoke test 120 klatek: PASS

- Harness kanoniczny: `queue_guarded.py` z P10.7 (wywołanie z `run_ab.ps1`). `--help` sprawdzone: harness nie ma parsera argumentów (`ValueError`, `Raporty/harness_help.txt`); składnię wzięto z docstringu i z faktycznie działającego `run_ab.ps1`, nie z przykładów P10.18 (`cut_export_probe.py` tam podany nie istnieje).
- Kopia harnessu (`Raporty/queue_guarded.py`): zmienione tylko `ROOT` na run2 i stała 1000 na `P10_19_EXPECTED_FRAMES`; strażniki limitu zostały.
- Limity: `PRESTART GENERIC LIMIT PASS env=120 harness=120 original=5649 effective=120`, `[P10.1 HARD LIMIT] max_frames=120`, `[P10.5 LIMIT AND MODE GUARD] env=120 frames=120 rect_count=9`.
- Wynik: `finish: frames=120 packets=120`, ffprobe 120 klatek, job `done`, AAC obecne.
- (Pierwsza próba `smoke120` przerwana przez błąd w moim skrypcie PowerShell (ErrorActionPreference=Stop na stderr), przed kodowaniem; katalog zostawiony, bez procesów potomnych.)

## 6. Test główny 1000 klatek: PASS

Limity przed startem: `PRESTART GENERIC LIMIT PASS env=1000 harness=1000 original=5649 effective=1000`, `[P10.1 HARD LIMIT] max_frames=1000`, `[P10.5 LIMIT AND MODE GUARD] env=1000 frames=1000 rect_count=9`.

| Metryka | P10.19 (run2) |
|---|---|
| Start → DRAINED | **37.22 s** (queue clock 1795275697.672 → DRAINED 1795275734.897) |
| Start → pierwsza klatka | 2.96 s |
| Startup Time | 3.34 s |
| Pipeline FPS (Active) | 33.03 |
| Render FPS (Loop) | 29.28 |
| User Effective FPS | 27.26 |
| steady_fps (1000/1000) | 33.00 |
| Frame Render Time | 30.28 s |
| Pipeline open | 603.1 ms (encoder 505.6 ms) |
| Pierwsza zakodowana klatka | 3294.9 ms po utworzeniu pipeline |
| Finalizacja | 0.34 s (finish 3.5 ms) |
| Workers HUD | 2 (cpu 10C/12T → 3, RAM 3.6 GB wolne → 2) |
| RAM | 15.8 GB, wolne po teście 5.1 GB; VRAM peak 2.12 GB |
| Encoder / adapter | hevc_qsv / Intel(R) Iris(R) Xe Graphics, LUID 00000000:0000c9fa, D3D11VA, zero-copy decode i encode |
| AUTO RECTS | `selected=RECTS reason=auto_intel_hevc_qsv_pillow_validated env=auto`, 9 prostokątów, **26.4%** powierzchni HUD, 0 naruszeń, prewalidacja z cache |
| Moc GPU/SoC (Level Zero RAPL) | śr. 14.9 W, maks. 18.9 W, 0.151 Wh |
| Moc CPU (Core Temp) | śr. 16.3 W, maks. 36.3 W, 0.166 Wh |
| CPU | częstotliwość 2408 MHz (licznik stały), Processor Performance śr. 75.9% (48–127), utility śr. 30.4% |
| GPU | 3D śr. 62.9% (peak 101), VideoDecode 15.9%, VideoProcessing 3.6%, VideoEncode 0 (licznik nie raportuje QSV, tak samo w P10.7) |
| Temperatury | niedostępne (MSAcpi_ThermalZoneTemperature brak danych bez admina) |
| Zasilanie | **bateria** (AC=0, 79%), schemat „Wysoka wydajność” |

## 7. Jakość i zgodność: PASS

- 1000/1000 klatek (`frames_encoded=1000 packets=1000`, ffprobe nb_frames=1000).
- HEVC Main 10, yuv420p10le, BT.2020, transfer arib-std-b67 (HLG), 3840×2160.
- VBR: `bitrate=40000000 max=50000000 buffer=80000000`, przyjęte przez enkoder 40000/50000 kbps; wynikowy bitrate wideo 41.3 Mb/s.
- AAC LIVE MUX: `[GENERIC D3D11 LIVE MUX] audio=copy`, jeden przebieg (wideo z pipe, audio z GX010418.MP4), bez osobnego wyciągania audio; AAC 48 kHz stereo, 1564 ramek, av_delta −1.3 ms.
- Orientacja: displaymatrix 180 wstrzyknięty i zweryfikowany; podgląd stoi prosto.
- Podgląd HUD: GPU tap 960×540, 146 próbek, 122 niepuste; `export_preview.png` pokazuje kompas, mapę, prędkościomierz, wykres dystansu, przechył i dane tekstowe.
- Końcowy MP4: `C:\_DEV\P10_19_run2_tests\main1000\export.mp4`, 173 314 151 B, output_validation `valid`.
- **Plik jest bajtowo identyczny z P10.7 auto** (SHA-256 `29C7726D513A85DF4E853EB9061AC132C2DF073DFBB31ABA74B20DE03F5E3D6E` w obu), więc obraz i audio są identyczne z wersją sprzed synchronizacji.
- Procesy osierocone: 0 (ffmpeg/ffprobe/python po obu testach), `[PROBE] shutdown complete`.

## 8. Porównanie z P10.5–P10.7 (ten sam materiał, 1000 klatek, RECTS 9/26.4%)

| | P10.5 | P10.6 | P10.7 auto (A) | P10.7 auto (B) | **P10.19** |
|---|---|---|---|---|---|
| Start → DRAINED [s] | 34.67 | 46.14 | 47.31 | 45.04 | **37.22** |
| steady FPS | 33.91 | 24.85 | 25.35 | 25.51 | **33.00** |
| t_open_total [ms] | 471 | 803 | 530 | 488 | 603 |
| t_first_encoded [ms] | 2256 | 2924 | 3741 | 2822 | 3246 |
| Workers | 2 | 2 | 2 | 2 | 2 |
| Moc SoC śr. [W] | 28.8 | 16.0 | 12.0 | 12.0 | 14.9 |
| Zasilanie | ? | ? | AC | AC | bateria |

Ocena:
- Synchronizacja **nie pogorszyła wydajności QSV** (steady 33.0 FPS, na poziomie P10.5 i wyżej niż P10.6/P10.7) ani **liczby workerów** (2, ta sama reguła RAM).
- Uruchamianie: pipeline open +115 ms i pierwsza zakodowana klatka +424 ms względem P10.7 B, ale w zakresie rozrzutu P10.5–P10.7 (2256–3741 ms). Brak dowodu, że to efekt patcha (patch nie zmienia exportera ani DLL).
- Różnica FPS i mocy względem P10.6/P10.7 zbiega się z inną mocą pakietu (14.9 W vs 12.0 W) i innymi warunkami (bateria, stan termiczny). Nie przypisuję jej patchowi.

## 9. Ochrona kodu

Nie zmieniono: `generic_d3d11_exporter.py`, `project_mixin.py`, natywnych DLL, FFmpeg, NVIDIA Pascal RC1, Generic AMD, Direct2D RC2, AMF P1/P2 (potwierdzone manifestem: jedyne różnice run2 vs źródło to 20 plików patcha). Brak commit/push. Nic nie skopiowano do oryginalnego katalogu Intel.

## 10. Artefakty w `Raporty`

`SOURCE_INTEL_PRE.json`, `SOURCE_INTEL_POST.json`, `RUN2_COPY.json`, `RUN2_POST.json`, `P10_17_INTEL_SYNC.patch`, `P10_19_dryrun.log`, `P10_19_apply_verify.log`, `run_p10_19.ps1`, `queue_guarded.py`, `preflight_generic.py`, `harness_help.txt`, `P10_19_NTFY_CONFIRMATION.txt`.

## Wynik końcowy: **PASS**
