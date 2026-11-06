# RAPORT_GENERIC_D3D11_P1 — stabilizacja, ABI, wydajność HUD, zgodność obrazu

- **Data:** 2026-10-31 (pomiary 19:27–20:25, przed oknem oszczędzania energii 22:30)
- **Gałąź / worktree:** `feature/generic-d3d11` / `C:\_DEV\SportCamHUD-generic-d3d11`
- **Commity P1:** `9564d47` (P1.A), `7a8a3e2` (P1.B–D) na bazie `551345f` (P0)
- **Sprzęt:** Ryzen 7 7730U + AMD Radeon (Vega gfx90c, sterownik 31.0.21925.1001, AMF 1.4.31) + WARP. **Brak Intel UHD 730 i Quadro P400.**
- **Status ogólny: CZĘŚCIOWO** — P1.A build: PASS, samowystarczalność aplikacji: BLOCKED (decyzja użytkownika); P1.B: zmierzone, partial upload niewdrożony; P1.C: PASS (duża poprawa parytetu); P1.D: PASS na AMD (DIAGNOSTIC ONLY dla Main10), Intel/NVIDIA BLOCKED.
- **Dowody:** `Raporty/GENERIC_D3D11_P1/` (JSON/CSV, wycinki logów), pełne logi i MP4: `D:\SCH_GENERIC_P1\`.

---

## 1. Stan Git

| | |
|---|---|
| Kopia użytkownika `C:\_DEV\SportCamHUD` | `nvidia/p400-route-culling` @ `3fa4f15`, 1334 wpisy statusu — **nie zmieniana** |
| Gałąź Generic | `551345f` → `9564d47` → `7a8a3e2` (bez push, bez merge) |
| Nieśledzone w worktree | `build/` (artefakty kompilacji, nieuwzględniane) |
| Zakazane operacje | nie wykonywano `reset --hard`, `clean`, `add -A`, `rebase`, `push` |

## 2. Lista zmian

**P1.A (`9564d47`)**
- Przywrócono 9 modułów, które zacommitowany kod importuje, a które istniały tylko jako nieśledzone pliki: `config_paths`, `project_preparation`, `prepared_hud_frames`, `prepared_native_hud`, `hud_profile`, `map_gps`, `ffmpeg/intel_preview`, `ffmpeg/nvidia_cuda_preview`, `gui/qt/widgets/export_frame_preview`. **Źródło: commit użytkownika `5e0cc0f`** („snapshot: NVIDIA Native P400 after final microtuning”, 2026‑10‑29), bloby bez zmian (`git show`); 8/9 bajtowo identyczne z kopią roboczą, `prepared_native_hud.py` różni się (wersja z commitu). Nie kopiowano niezacommitowanych plików.
- `third_party/ffmpeg-headers/` — 35 nagłówków publicznych, których DLL faktycznie używa (`/showIncludes`), z `PROVENANCE.md` i licencją LGPL; build nie zależy już od `scratch/`.
- `runtime/generic/ffmpeg_runtime_manifest.json` — runtime FFmpeg 9.0.1 przypięty rozmiarem i SHA‑256 (5 DLL).
- `tg_verify_libav_abi` w DLL + kontrola po każdym buildzie, przy każdym otwarciu potoku i probe.
- Probe enkodera w procesie potomnym z timeoutem (`python -m src.ffmpeg.generic_d3d11 probe`), weryfikacja LUID, oznaczenie DIAGNOSTIC ONLY dla override AMF.
- `tools/build_generic_d3d11.py` przebudowany (domyślne nagłówki vendored, staging/weryfikacja runtime, kontrola ABI).

**P1.B–D (`7a8a3e2`)**
- Kompozytor: filtr chroma 4:2:0 dopasowany metodą najmniejszych kwadratów do referencji CPU.
- Skalowanie: dwuprzebiegowy Lanczos‑3 (domyślnie dla wyjścia skalowanego), jako osobna permutacja shadera.
- HUD upload prostokątami: eksperyment (domyślnie wyłączony) + audyt per klatka.
- Narzędzia: anulowanie z harnessu, postęp co 0.5 s, runner A/B przeplatany, próbkowanie zegara CPU w nadzorze.
- `docs/GENERIC_D3D11_BUILD.md` — zależności, build, przełączniki diagnostyczne.

## 3. Odtwarzalność builda i uruchomienia (P1.A)

| test | wynik |
|---|---|
| Świeży eksport commita `9564d47` (`git archive`) do pustego katalogu + zależności udokumentowane (`ffmpeg.exe/ffprobe.exe`, `libmpv-2.dll`, FFmpeg 9.0.1 DLL z weryfikacją SHA‑256) → `python tools/build_generic_d3d11.py --ffmpeg-bin …` | **PASS**: build MSVC 2022, `ABI_OK runtime 63.1.101/63.1.101/61.1.101 (9.0.1) headers 63.20/63.10/61.14` |
| Ten sam czysty katalog: uruchomienie eksportu przez GUI | **FAIL / BLOCKED**: `AttributeError: 'AppController' object has no attribute 'export_readiness_state'` |

Przyczyna blokera (zmierzona): zacommitowane pliki GUI na gałęzi są starsze niż kod, z którym współpracują przywrócone moduły. Kopia robocza użytkownika odpowiada snapshotowi `5e0cc0f`: spośród plików `src/`/`tools/` różniących się między HEAD a `5e0cc0f` — **81 = snapshot, 17 = HEAD, 13 = żadne**. `5e0cc0f` zmienia 195 plików (+27 179 / −3 026), nie leży na żadnej gałęzi i jest snapshotem NVIDIA P400; żadna gałąź (`main`, `origin/main`, `fix/gui-freeze-hud-composite`, `cpu-optimization`, `fix/gui-licenses-control-locks`) nie zawiera samowystarczalnej aplikacji. Scalenie snapshotu = scalenie dużej pracy NVIDIA do gałęzi Generic, czego AGENTS.md zabrania bez wyraźnej zgody → **decyzja użytkownika** (opcje w §15).

Wszystkie testy P1 uruchamiano więc jak w P0 w drzewie testowym `C:\_DEV\SportCamHUD-generic-test` (stan roboczy użytkownika + pliki Generic); drzewo P0 do porównań: `C:\_DEV\SportCamHUD-generic-test-p0` (te same pliki, ale DLL i Python Generic z `551345f`).

Uwaga: build nie jest bajtowo deterministyczny (inne SHA‑256 DLL przy budowie z innej ścieżki — ścieżki/znaczniki czasu w PE); funkcjonalnie identyczny (ta sama kontrola ABI).

## 4. FFmpeg / ABI

- Runtime: gyan.dev 9.0.1 full_build-shared (`avcodec 63.1.101`, `avformat 63.1.101`, `avutil 61.1.101`) — SHA‑256 w manifeście.
- Nagłówki: FFmpeg `e9b3c55f` (63.20/63.10/61.14 — te same majory). Oficjalne nagłówki n9.0.1 wymagałyby pobrania (płytki klon bez tagów, brak pakietu dev na dysku) — **nie pobierano bez zgody**; zastosowano „jawnie zweryfikowany zgodny zestaw”.
- `tg_verify_libav_abi` sprawdza: majory; offsety 14 pól `AVCodecContext` z tablicy AVOption runtime (`b, maxrate, bufsize, g, bf, profile, color_*, threads, extra_hw_frames, pixel_format, video_size`); round trip `AVCodecParameters`; `AVFrame`/`AVPacket`; `AVPixFmtDescriptor`; `AVHWDeviceContext`/`AVHWFramesContext`/D3D11VA na prywatnym urządzeniu (tekstura 64×32 NV12 z RTV). Wynik: **ABI_OK**. Pierwsza wersja testu miała błąd (round trip bez `codec_type=VIDEO`) — poprawiono test, nie próg.

## 5. Status AMF / MF / probe

| | wynik |
|---|---|
| `hevc_amf` Main10 (domyślnie) | **BLOCKED** — bramka FFmpeg (`AMF runtime ≥ 1.4.32`, tu 1.4.31) → poprawny fallback CPU x265 (P0 C1 PASS) |
| `hevc_amf` Main10 z `TELEM_GENERIC_AMF_MAIN10_GATE=override` | działa (SPS profile 2, 10/10 bit), **DIAGNOSTIC ONLY** — oznaczane w logu planu, w `generic_stats.json` (`diagnostic_only`) i w probe; nie jest produkcyjne |
| `hevc_amf` Main (8‑bit) | PASS (probe, SPS 1/8) — brak źródła 8‑bit GoPro do eksportu |
| Bezpieczne rozwiązanie Main10 | aktualizacja sterownika AMD (≥ 23.30 / AMF ≥ 1.4.32) — wymaga zmiany systemu przez użytkownika, nie wykonano; natywna minimalna ścieżka AMF — niezaimplementowana w P1 (rekomendacja P2) |
| `hevc_mf` Main10 (izolowany probe, po AMF) | **zawieszenie potwierdzone**: dziecko zabite po 20 s (`probe child timed out after 20 s (encoder hang); killed`), proces główny nienaruszony |
| `hevc_mf` Main 8‑bit (izolowany) | probe OK (1.2 s) — eksport nietestowany; MF pozostaje domyślnie wyłączony |
| Koszt izolacji | ~0.8–1.1 s na probe (start interpretera + DLL); 1 probe na eksport w typowym przypadku |

## 6. Aktualna macierz GPU (`caps_matrix_p1.json`, probe izolowane)

| adapter | LUID | vendor/device | FL | hevc_amf Main10 / Main | hevc_nvenc | hevc_qsv |
|---|---|---|---|---|---|---|
| AMD Radeon (TM) Graphics | 00000000:0000b271 | 1002/15E7 | 11_1 | FAIL (bramka) / **OK** (1/8) | FAIL (`Cannot load nvcuda.dll`) | FAIL (`MFX session -9`) |
| Microsoft Basic Render (WARP) | 00000000:0000be52 | 1414/008C | 11_1 | FAIL (brak video device) | FAIL | FAIL |

## 7. Porównanie FPS P0 / P1 (AMD, 4K HEVC Main10 HLG, **DIAGNOSTIC ONLY** — override bramki AMF)

Ten sam materiał (`GX010405.MP4` + `2026-10-28_06-42-44.fit`), layout (`def_layout.json` z GUI), 29.97 fps, VBR 40/50 Mb/s, AMF `balanced`, podgląd bez zmian, ta sama ścieżka GUI. Metryka `gui` = nachylenie postępu GUI między 10 % a 90 % klatek; `internal` = metryka P0 (kumulowana od pierwszej klatki). Średnia ± odchylenie (n).

| tryb | P0 (A) | P1 przed poprawką (B) | **P1 końcowy** |
|---|---|---|---|
| 4K / 300, gui | 34.77 ± 1.58 (8) | 33.29 ± 2.17 (5) | **34.54 ± 0.60 (3)** vs P0 w tej samej serii 34.06 ± 1.46 (3) |
| 4K / 300, internal | 33.78 ± 1.30 (8) | 32.66 ± 1.53 (5) | 32.85 ± 0.43 (3) vs 32.90 ± 0.92 (3) |
| 1080p / 300, gui | 64.49 ± 2.78 (3, bilinear) | 63.74 ± 1.84 (3, **Lanczos**) | ta sama ścieżka skalowana |
| 4K / 1800, gui | 27.50 | 27.33 | **27.27** |

- **Regresja wykryta i usunięta:** P1 przed poprawką był wolniejszy we wszystkich 5 parach (także w odwróconej kolejności B→A). Bisekcja (Python P0 + DLL P1 vs DLL P0: 34.46/32.24 vs 35.57/33.79) wskazała DLL; przyczyna — kod Lanczos zawsze kompilowany w głównych shaderach (presja rejestrów). Po kompilacji permutacji (`TG_LANCZOS`) P1 = P0 w granicach szumu (seria zrównoważona B A A B B A).
- Lanczos 1080p kosztuje ≤ ~1 FPS (w szumie: 63.7 ± 1.8 vs 64.5 ± 2.8).
- Wartości z raportu P0 (29.81 / 24.10 / 64.68) nie są porównywalne 1:1: tamte przebiegi zapisywały zrzuty HUD (33 MB/klatkę) i były w innym stanie termicznym; bazą jest P0 mierzony dziś przeplatanie.
- Wynik CPU fallback nie jest wliczany do Generic GPU.

**C. Produkcyjny AMD Native (punkt odniesienia, niezgodny presetem):** 4K/300 **37.37**, 1080p/300 **67.53**, 4K/1800 **37.98** FPS (gui); AMF `QUALITY`, VBR 40/**60** Mb/s, Main10 HLG. Preset i peak różnią się od Generic (`balanced`, 50 Mb/s) — wynik tylko poglądowy. Generic z `TELEM_GENERIC_QUALITY=quality`: 31.89 (1 przebieg). Na długim eksporcie Generic jest ~28 % wolniejszy od AMD Native (27.3 vs 38.0).

## 8. Transfer i czas uploadu HUD (P1.B)

| tryb | MB/klatkę | upload ms/klatkę | uwagi |
|---|---|---|---|
| 4K pełne płótno (domyślnie) | 33.18 | 8.2–9.8 (300 kl.), 5.5–6.0 (1800 kl.) | |
| 4K prostokąty z layoutu (eksperyment) | 14.69 (44.3 % płótna, 19 prostokątów) | 4.72 | **audyt FAIL**: każda z 300 klatek miała ~227 000 pikseli HUD poza prostokątami → brakujące elementy HUD |
| Koszt audytu CPU (alpha poza maską) | — | 11.4 ms/klatkę | tylko diagnostyka |
| 1080p pełne płótno | 8.29 | 1.8–2.3 | |

Wniosek: (1) prostokąty z geometrii layoutu są niebezpieczne — nie wdrożono (domyślnie pełny upload, opcja `TELEM_GENERIC_HUD_RECTS=1` tylko eksperymentalnie); (2) nawet niepoprawny upload 44 % dał 30.73 FPS vs ~30–35 w szumie — potok jest ograniczony przez AMF (`send` 16–22 ms blokuje w tym samym wątku), więc upload nie jest ścieżką krytyczną na tym APU. Bezpieczne źródło brudnych obszarów to `paint_bounds` renderera (używane przez Intel), ale wymaga przeprowadzenia przez wspólną pętlę wyników/writer ścieżki CPU — P2. Porównywanie pełnych klatek na CPU nie było rozważane jako opłacalne (sam odczyt alfy 4K = 11.4 ms).

## 9. Czas enkodera, dekodera, VRAM, CPU/GPU

| | 4K/300 (P1 końcowy) | 4K/1800 (P1) | 1080p/300 (P1) |
|---|---|---|---|
| AMF send / receive [ms/kl.] | 17.7–18.3 / ~0.7 | 22.3 / 1.6 | 10.4–11.2 / — |
| D3D11VA decode [ms/kl.] | 2.0 | 1.5 | 1.3–1.5 |
| submit kompozycji CPU [ms/kl.] | < 0.05 | < 0.05 | < 0.1 (Lanczos 4 przebiegi) |
| otwarcie potoku | 112–114 ms | 112 ms | 139–142 ms |
| VRAM procesu (szczyt) | 750–751 MB | 751 MB | 624 MB |
| RSS drzewa (max) | 1.67–1.73 GB | 2.21 GB | 0.74–1.10 GB |
| zegar CPU efektywny (śr.) | 3.4–3.9 GHz | 3.64 GHz | 3.4–3.8 GHz |

Spadek FPS w długim eksporcie (kumulowany 32.4 → 27.7) występuje przy stabilnym zegarze CPU (~3.6 GHz) i rosnącym czasie `send` AMF; temperatura i zegar iGPU **niedostępne** (brak stref termicznych WMI, brak licznika zegara iGPU) → przyczyna **NOT PROVEN**. AMD Native utrzymuje ~38 FPS przy wyższym obciążeniu VCN (70 %) — różnica wskazuje na sposób kodowania przez `hevc_amf` w libav (kolejka 16 powierzchni, odpytywanie co 1 ms), nie na limit sprzętu. Overlap etapów: dekodowanie, kompozycja i kodowanie AMF są już asynchroniczne na GPU; wątek CPU czeka w `send`, więc dalsze nakładanie CPU nie zwiększa przepustowości bez szybszego enkodera.

Zero‑copy: dekodowanie i kodowanie bez kopii pełnej klatki GPU→RAM→GPU we wszystkich przebiegach (`zero_copy_decode=1`, `zero_copy_encode=1`).

## 10. Golden HUD i parytet YUV (P1.C, przed kodowaniem, te same zrzuty HUD co w P0)

HUD RGBA nadal pochodzi z referencyjnego renderera CPU (bitmapy identyczne bajtowo — P0). Kompozycja, kody 10‑bit, klatki 0/150/299:

| 4K | P0 Y / U / V max | P1 Y / U / V max | P0 U / V MAE (HUD) | P1 U / V MAE (HUD) |
|---|---|---|---|---|
| obszar HUD | 2 / 4 / 5 | **2 / 1–2 / 1–2** | 0.21 / 0.22–0.24 | **0.19 / 0.16–0.17** |
| poza HUD | 0 / 0 / 0 | 0 / 0 / 0 (bit‑exact) | 0 | 0 |

Y w HUD bez zmian (max 2, MAE 0.081–0.088, 8.1–8.8 % pikseli HUD): sprawdzone warianty konwersji alfy (replikacja bitów, round, floor, <<2) i zaokrągleń mieszania — obecny model jest najlepszy (85 % pikseli zgodnych przy losowej alfie, 96 % dla nieprzezroczystych); reszta wynika z wewnętrznej arytmetyki stałoprzecinkowej swscale. Progów nie zmieniano, snapshotów referencyjnych nie aktualizowano.

## 11. Poprawność 1080p (skalowanie 4K → 1080p)

| klatki 0/150 | bilinear (P0) | **Lanczos‑3 (P1, domyślnie)** |
|---|---|---|
| poza HUD Y max / MAE / różne px | 53–70 / 0.41–0.51 / 30–35 % | **1–3 / 0.015–0.018 / 1.5–1.8 %** |
| poza HUD U, V max | 5–14 | **1** |
| HUD Y max / MAE | 10–16 / 0.14–0.16 | **2 / 0.079–0.083** |
| FPS | 64.49 ± 2.78 | 63.74 ± 1.84 (w szumie) |

## 12. Wyniki długiego eksportu

4K / 1800 klatek (60.06 s): P0 27.50, P1 27.33, **P1 końcowy 27.27 FPS** (gui); exit 0, HEVC Main 10, `yuv420p10le`, `arib-std-b67`, 1800 klatek, audio 60.053 s (różnica 6.7 ms < 1 ramka AAC), VRAM 751 MB, RSS 2.2 GB. AMD Native: 37.98 FPS (inny preset).

## 13. Audio, orientacja, finalizacja, anulowanie

- Audio: live mux (`-c:a copy` z oryginalnego MP4, ten sam przebieg, brak plików pośrednich) — we wszystkich 34 pełnych eksportach P1 (D_ab 17, D_ab2 5, D_ab3 4, D_ab4 6, D_ab5 1, B0 1) wideo 10.010 s / audio 10.005 s (300 kl.), 60.060 / 60.053 s (1800 kl.).
- Orientacja: rotacja 180 (wszystkie przebiegi, `display_rotation −180`); **rotacja 0: NOT TESTED** (brak materiału bez rotacji na komputerze).
- HLG: `bt2020/arib-std-b67/bt2020nc`, zakres `pc`, Main 10 — we wszystkich przebiegach Generic i AMD Native.
- Anulowanie (`R_cancel_4k`): żądanie jak przycisk Anuluj przy klatce 150 → wątek renderu zakończony po 0.25 s, poprawny częściowy MP4 (150 klatek / 5.005 s, audio 4.992 s), brak pozostałych procesów, GUI gotowe (`render_worker_alive_at_end=false`) — **PASS**.

## 14. PASS / FAIL / BLOCKED

```text
P1.A build MSVC z czystego eksportu commita      PASS
P1.A kontrola ABI FFmpeg (runtime vs nagłówki)   PASS (ABI_OK)
P1.A aplikacja z czystego checkoutu              BLOCKED (wymaga decyzji: snapshot 5e0cc0f / commit kopii roboczej)
P1.A izolowany probe + timeout                   PASS (realne zawieszenie hevc_mf zabite po 20 s)
AMF Main10 produkcyjnie                          BLOCKED (bramka FFmpeg; fallback CPU PASS)
AMF Main10 z override                            DIAGNOSTIC ONLY
P1.B partial upload HUD                          NIE WDROŻONY (audyt FAIL dla prostokątów layoutu; brak zysku FPS)
P1.C parytet 4K (U/V)                            POPRAWA (max 4–5 → 1–2), Y bez zmian (max 2), poza HUD bit-exact
P1.C 1080p Lanczos                               PASS (Y max 70 → 3, MAE 0.51 → 0.018), FPS w szumie
P1.D 4K/300, 4K/1800, 1080p/300 na AMD           PASS (DIAGNOSTIC ONLY), regresja P1 wykryta i usunięta
P1.D Intel UHD 730 / Quadro P400                 BLOCKED (brak sprzętu)
Audio live mux / finalizacja / HLG               PASS
Rotacja 180 / 0                                  PASS / NOT TESTED
Anulowanie + powrót GUI                          PASS
Regresja AMD Native (3 przebiegi C)              PASS (exit 0, Main10 HLG, audio)
Testy jednostkowe Generic                        PASS (12/12)
```

## 15. Nierozwiązane ograniczenia i rekomendacja P2

1. **Decyzja użytkownika (krytyczne):** jak uczynić aplikację samowystarczalną na gałęzi: (a) zacommitować aktualną kopię roboczą jako bazę i przenieść na nią 3 commity Generic, (b) scalić snapshot `5e0cc0f` z gałęzią Generic, (c) wybrać inną bazę. Do tej decyzji testy GUI wymagają drzewa testowego.
2. AMF Main10 na tym AMD: aktualizacja sterownika (≥ 23.30) albo minimalna natywna ścieżka AMF w DLL Generic (SubmitInput/QueryOutput na tym samym `ID3D11Device`, bez kopiowania AMD Native) — ta sama ścieżka mogłaby zlikwidować różnicę 27 vs 38 FPS.
3. Brudne obszary HUD z `paint_bounds` renderera (wymaga zmiany wspólnej pętli ścieżki CPU, z regresją wszystkich backendów).
4. Testy na Intel UHD 730 (QSV z ramek pochodnych D3D11) i Quadro P400 (NVENC, 2 GB VRAM — Generic 4K używa ~751 MB).
5. Oficjalne nagłówki n9.0.1 (po zgodzie na pobranie) w miejsce zestawu zweryfikowanego.
6. Materiał z rotacją 0° do testu orientacji.
