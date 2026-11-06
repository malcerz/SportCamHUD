# RAPORT_GENERIC_D3D11_P0 — uniwersalny backend Generic D3D11 (prototyp P0)

- **Data:** 2026-10-31
- **Gałąź:** `feature/generic-d3d11` (osobny worktree `C:\_DEV\SportCamHUD-generic-d3d11`, baza `3fa4f15`)
- **Sprzęt, na którym faktycznie testowano:** AMD Ryzen 7 7730U + **AMD Radeon (TM) Graphics** (Vega gfx90c, VEN 1002 DEV 15E7, sterownik 31.0.21925.1001, AMF runtime 1.4.31) + Microsoft Basic Render Driver (WARP).
- **Status ogólny: CZĘŚCIOWO** — działający prototyp DLL z rzeczywistymi eksportami z HUD na AMD; testy Intel UHD 730 i Quadro P400 **BLOCKED** (tego sprzętu nie ma w tym komputerze).

> **Najważniejsza rozbieżność względem zlecenia.** Zlecenie zakładało komputer i5‑12400 + UHD 730 + Quadro P400. Ten komputer to laptop Ryzen 7 7730U z jednym iGPU AMD (sprawdzone przez `Win32_Processor`, `Win32_VideoController` i enumerację DXGI w nowej DLL). Dlatego warianty A (Intel) i B (P400) są **BLOCKED**, a rzeczywisty test GPU wykonano na AMD — co jednocześnie spełnia warunek „nie deklaruj AMD bez testu na rzeczywistym AMD”.

---

## 1. Architektura biblioteki

Jedna ścieżka kodu dla każdego GPU D3D11 (bez kopii per producent):

```text
A. Dekodowanie      libavformat demux -> libavcodec HEVC/H.264, hwaccel D3D11VA na urządzeniu
                    wybranego adaptera (fallback: dekoder programowy + staging upload)
B. Przygotowanie HUD istniejący renderer CPU (Pillow, workery procesowe, SHM) — ten sam, co
                    w referencyjnej ścieżce CPU (Golden). Bez zmian w kodzie wskaźników.
C. Kompozycja       D3D11 pixel shader: dekodowana tekstura (P010/NV12) + tekstura HUD RGBA
                    -> bezpośrednio do powierzchni enkodera (RTV na płaszczyznach Y i UV)
D. Przekazanie      powierzchnia D3D11 z puli AVHWFramesContext enkodera (zero-copy) lub
                    — tylko dla enkodera bez wejścia D3D11 — pobranie do RAM
E. Wybór enkodera   przed eksportem: DXGI -> rzeczywisty probe (otwarcie + kodowanie 8 klatek
                    + parsowanie SPS: profile_idc i bit depth). Kolejność: natywny producenta
                    (NVENC/QSV/AMF), opcjonalnie Media Foundation, inaczej istniejący CPU x265.
F. Finalizacja      strumień Annex‑B zapisywany przez DLL wprost do stdin procesu live‑mux
                    FFmpeg (-c:v copy, audio kopiowane z oryginalnego MP4 w tym samym przebiegu)
```

Integracja z aplikacją: `encoder="generic"` przechodzi przez `stream_overlay_to_ffmpeg` dokładnie
jak ścieżka CPU (te same workery HUD, płótno, kontrakt rotacji 180°, transport SHM). Jedynie
proces potomny FFmpeg (dekod + overlay + x265) jest zastąpiony adapterem `GenericD3D11Process`
(interfejs zgodny z `Popen`). Jeśli źródło/adapter/enkoder się nie kwalifikuje, przed startem
eksportu logowany jest powód i biegnie istniejąca ścieżka CPU x265 bez zmian.

Uzasadnienie wyboru HUD (pkt 6 zlecenia): Direct2D z NVIDIA jest powiązany z natywnymi
wskaźnikami C++ backendu NVIDIA (kopiowanie = równoległy system wskaźników); ścieżka Intel
przesyła bitmapy Pillow. Dla P0 wybrano **istniejący renderer CPU**, bo daje zgodność z Golden
HUD z definicji (te same bajty RGBA — sprawdzone, sekcja 9) i działa na każdym GPU. Direct2D
jest tylko sondowany (macierz możliwości) — kandydat na P1/P2.

Mapa GPS (pkt 7): mapa jest rasteryzowana na CPU przez istniejący renderer (cache kafelków
z przygotowania projektu, bez sieci w trakcie eksportu — `map_export_gate` jak dla CPU). Zgodnie
z pkt 7 **nie** dodawano route‑cullingu bez uzasadnienia wydajnościowego; w tej architekturze
koszt mapy leży w workerach HUD, nie w DLL.

## 2. Struktura katalogów i C ABI

```text
src/native/generic/d3d11_generic/telem_d3d11_generic.h    ABI (TG_ABI_VERSION 1)
src/native/generic/d3d11_generic/telem_d3d11_generic.cpp  implementacja (C++17, eksporty C)
tools/build_generic_d3d11.py                              build (MSVC 2022, import‑liby z eksportów DLL)
runtime/generic/bin/telem_d3d11_generic.dll               wynik
runtime/generic/bin/{avcodec-63,avformat-63,avutil-61,swresample-7,swscale-10}.dll
                                                          FFmpeg 9.0.1 shared (kopie; nieśledzone, jak w intel)
src/ffmpeg/generic_d3d11.py                               ctypes, macierz, probe, wybór
src/ffmpeg/generic_d3d11_exporter.py                      plan/fallback, adapter procesu, live mux
tools/generic_d3d11_real_export.py                        harness: ścieżka GUI‑kontrolera (jak przycisk Eksport)
tools/generic_d3d11_supervise.py                          aktywny nadzór procesu (co ~5–10 s)
tools/generic_d3d11_parity.py                             parytet pikseli przed kodowaniem
tests/test_generic_d3d11_selection.py                     10 testów kontraktu wyboru/fallbacku
```

Uwaga: zlecenie podało `native/d3d11_generic/`; zgodnie z AGENTS.md („`src/native` contains SOURCE
ONLY: common/amd/intel/nvidia”) źródło trafiło do `src/native/generic/…`, a binarka do
`runtime/generic/bin` (osobny katalog, brak ładowania DLL innych producentów).

Eksporty C (wszystkie struktury zaczynają się od `struct_size`, pola tylko dopisywane):

| funkcja | rola |
|---|---|
| `tg_get_abi_version`, `tg_get_last_error`, `tg_get_libav_version` | wersjonowanie, diagnostyka |
| `tg_enumerate_adapters(TgAdapterInfo*, n)` | DXGI + D3D11 + formaty + wideo + D2D |
| `tg_probe_encoder(adapter, name, w, h, main10, kbps, TgEncoderProbe*)` | rzeczywiste otwarcie i kodowanie |
| `tg_pipeline_open(TgPipelineConfig*)` | device (indeks/LUID), dekoder, kompozytor, enkoder |
| `tg_pipeline_step(hud, stride, rects, n)` | dekod + upload HUD (pełny lub prostokąty) + kompozycja + kodowanie |
| `tg_pipeline_finish(TgPipelineStats*)`, `tg_pipeline_cancel`, `tg_pipeline_get_stats` | zakończenie, anulowanie, statystyki |
| `tg_debug_composite_still(...)` | odczyt powierzchni po kompozycji, przed kodowaniem (parytet) |

Open/step/finish są serializowane blokadą SRW (anulowanie z innego wątku nie zwalnia potoku
w trakcie kroku). Python sprawdza, że `avcodec-63/avformat-63/avutil-61` zostały załadowane
wyłącznie z `runtime/generic/bin` (inaczej `RUNTIME_SEPARATION` i odmowa).

## 3. Zastosowane API

DXGI 1.4 (`IDXGIFactory1`, `IDXGIAdapter3::QueryVideoMemoryInfo`), D3D11.1 (`D3D11CreateDevice`
z `VIDEO_SUPPORT`, FL 10_0–11_1, planarne RTV/SRV `R16/R16G16` i `R8/R8G8`),
`ID3D11VideoDevice` (profile dekodera, `VideoProcessorEnumerator` — tylko sonda), D3DCompiler_47
(kompilacja HLSL w runtime, `vs_4_0/ps_4_0`), Direct2D 1.1 (tylko sonda), libavformat/libavcodec/
libavutil 9.0.1 (D3D11VA, `hevc_amf`, `hevc_nvenc`, `hevc_qsv`, `hevc_mf`), istniejący `ffmpeg.exe`
z `runtime/common/ffmpeg` do live mux. Brak zależności od SDK NVENC/AMF/oneVPL do renderowania.

## 4. Macierz możliwości GPU (zmierzona — `Raporty/GENERIC_D3D11_P0/caps_matrix_default.json`)

| | AMD Radeon (TM) Graphics | Microsoft Basic Render (WARP) |
|---|---|---|
| Vendor / Device | 0x1002 / 0x15E7 | 0x1414 / 0x008C |
| LUID | 00000000:0000b271 | 00000000:0000be52 |
| Sterownik (UMD) | 31.0.21925.1001 | 10.0.26100.9711 |
| D3D11 / FL | tak / 11_1 | tak / 11_1 |
| ID3D11VideoDevice | tak | **nie** |
| P010 / NV12 planarne RTV+SRV (utworzone) | tak / tak | tak / tak |
| Dekoder HEVC Main / Main10 / Main10 4K / H.264 | tak / tak / tak / tak | nie |
| VideoProcessor 4K (P010 in/out) | tak (tak/tak) | nie |
| Direct2D na teksturze D3D11 | tak | tak |
| Pamięć dedykowana / współdzielona | 4.0 GB (UMA) / 13.9 GB | 0 / 13.9 GB |

## 5. Wykryte enkodery (rzeczywiste próby, 3840x2160, 40 Mb/s)

| adapter | enkoder | Main10 | Main (8‑bit) | uwagi |
|---|---|---|---|---|
| AMD | `hevc_amf` | **FAIL** (domyślnie) | **OK** — SPS profile_idc=1, 8/8 bit, wejście D3D11 | Main10 odrzuca FFmpeg: *„10-bit encoder is not supported by AMD GPU drivers versions lower than 23.30”* — bramka wersji w `amfenc.c` (`version >= 1.4.32`), runtime ma 1.4.31 |
| AMD | `hevc_amf` + `TELEM_GENERIC_AMF_MAIN10_GATE=override` | **OK** — profile_idc=2, 10/10 bit, wejście D3D11 | — | jawna opcja diagnostyczna; sprzęt potrafi Main10 (potwierdza ETAP 5Z: bezpośredni AMF 1.4.31, SPS 2/10/10, VUI 9/18/9) |
| AMD | `hevc_mf` | FAIL (P010 nieobsługiwane / brak MFT w świeżym procesie) | FAIL („could not create MFT”) | **zawieszenie**: po zainicjalizowaniu AMF w tym samym procesie `hevc_mf` otworzył Main10 z D3D11 i zablokował się na pierwszej klatce → MF wyłączony domyślnie (`TELEM_GENERIC_ALLOW_MF=1` tylko jawnie) |
| AMD | `hevc_nvenc` | FAIL (`Cannot load nvcuda.dll`) | FAIL | oczekiwane — brak NVIDIA |
| AMD | `hevc_qsv` | FAIL (`Error creating a MFX session: -9`) | FAIL | oczekiwane — brak Intel |
| WARP | wszystkie | FAIL | FAIL | brak urządzenia wideo D3D11 → brak powierzchni enkodera |

Wybór nie traktuje nazwy enkodera w FFmpeg jako dowodu: kwalifikuje dopiero udane kodowanie
i — dla HLG — SPS `profile_idc=2` + 10 bit. Ten sam test SPS jest powtarzany na pierwszym pakiecie
każdego eksportu (cicha zamiana Main10→8‑bit przerywa eksport).

## 6. Obsługiwane formaty

- Wejście: HEVC/H.264 obsługiwane przez libavcodec; sprzętowo wg profili DXVA adaptera, inaczej programowo.
- Wyjście P0: źródło HLG 10‑bit (BT.2020/arib‑std‑b67/bt2020nc) → **HEVC Main10 P010 HLG**, zakres jak źródło (pc/tv); źródło 8‑bit → HEVC Main NV12 BT.709.
- Odmowa (fallback CPU): 10‑bit nie‑HLG, HLG z niespójnym sygnalizowaniem, brak enkodera Main10 dla HLG, wiele klipów, zakresy IN/OUT, rotacja inna niż 0/180.
- VBR: target = bitrate z GUI, peak = 125 %, VBV = 2 s (ta sama reguła co Intel/AMD). Przyjęte przez libavcodec wartości są logowane (`accepted_*`); akceptacja na poziomie sterownika **NOT PROVEN** (FFmpeg jej nie raportuje) — zmierzony bitrate wyjścia: 40.38 / 40.16 Mb/s przy celu 40 Mb/s.
- H.264: **NOT TESTED** (ABI przewiduje tylko HEVC w P0).

## 7. Wyniki prototypu

| wariant | status | dowód |
|---|---|---|
| A. Generic D3D11, wymuszony Intel UHD 730 | **BLOCKED** — brak GPU Intel | enumeracja DXGI |
| B. Generic D3D11, wymuszony Quadro P400 | **BLOCKED** — brak GPU NVIDIA | enumeracja DXGI, `Cannot load nvcuda.dll` |
| A/B zastępczo: Generic D3D11 na rzeczywistym **AMD** (Main10 z jawnym override bramki) | **PASS** (z zastrzeżeniem override) | A1, A2, A3 |
| AMD bez override (domyślna konfiguracja) dla HLG | **PASS jako fallback** (poprawnie wybiera CPU) | C1 |
| C. Fallback CPU bez sprzętowego enkodera | **PASS** | C1 |
| WARP (diagnostyka) | kompozycja **PASS**, eksport → fallback CPU (brak enkodera) | W1 |

Materiał: wybrany z `video_index.json` aplikacji (kanoniczne `Video/GX020079*` z BENCHMARKS.md i
`GX010398` z pamięci projektu nie istnieją na tym komputerze — **para niekanoniczna, zgłoszona
przed użyciem**): `F:\GoPro\2026-10-28\GX010405.MP4` + `F:\GoPro\2026-10-28\2026-10-28_06-42-44.fit`
(4K HEVC Main10 HLG pc, 29.97 fps, display rotation −180, AAC 48 kHz). Układ: `def_layout.json`
(domyślny projekt GUI). Wszystkie eksporty przez ścieżkę kontrolera GUI (`sig_render_requested`).

Wyniki (`Raporty/GENERIC_D3D11_P0/*/supervise.json`, `generic_stats.json`):

| przebieg | wynik | ffprobe |
|---|---|---|
| A1 Generic 4K, 300 kl. | exit 0 | hevc **Main 10**, yuv420p10le, pc, bt2020/arib‑std‑b67/bt2020nc, 300 kl., 10.010 s; AAC 469 pak., 10.005 s; rotation −180; 40.38 Mb/s |
| A2 Generic 1080p, 300 kl. | exit 0 | Main 10 1920x1080 HLG pc, 300 kl.; AAC 10.005 s |
| A3 Generic 4K, 1800 kl. | exit 0 | Main 10 HLG, 1800 kl., 60.060 s; AAC 2815 pak., 60.053 s; 40.16 Mb/s |
| C1 Generic → fallback CPU, 4K 300 kl. | exit 0 | Main 10 HLG pc, 300 kl.; AAC 10.005 s; rotation −180 |
| R2 AMD Native (regresja), 60 kl. | exit 0 | Main 10 HLG, 60 kl.; AAC 2.005 s |

## 8. FPS i czasy etapów (Generic na AMD; dzień, przed oknem oszczędzania 22:30)

| | A1 4K 300 | A3 4K 1800 | A2 1080p 300 | C1 CPU x265 4K 300 |
|---|---|---|---|---|
| steady FPS | **29.81** | **24.10** (pierwsze ~500 kl. 32.5 → spadek) | **64.68** | ≈8.4 (ostatni postęp GUI) |
| czas renderu (GUI) | 12.71 s | 77.44 s | — | 41.32 s |
| otwarcie potoku DLL (device+dekoder+enkoder) | 108 ms (20/7/8) | 122 ms | 109 ms | — |
| pierwsza zdekodowana / zakodowana klatka od otwarcia | 1611 / 1724 ms | 1754 / 1838 ms | — / 1365 ms | — |
| dekod GPU [ms/kl.] | 3.34 | 1.36 | 1.30 | — |
| upload bazy (copy GPU→GPU) [ms/kl.] | 0.01 | 0.01 | — | — |
| upload HUD (pełne płótno RGBA) [ms/kl.] | 8.64 | 5.67 | 2.25 | — |
| kompozycja (submit CPU) [ms/kl.] | 0.04 | 0.03 | — | — |
| AMF send / receive [ms/kl.] | 19.81 / 0.76 | 24.34 / 1.58 | 10.14 / — | — |
| zapis do pipe [ms/kl.] | 0.95 | 0.67 | — | — |
| krok Python p50 / p95 / max [ms] | 29.3 / 46.9 / 418 | 31.6 / 49.9 / 204 | 14.7 / 24.2 / 165 | — |
| finalizacja enkodera | 2.1 ms | 1.9 ms | — | — |
| transfery pełnej klatki GPU→RAM→GPU | **0** | **0** | **0** | (ścieżka CPU) |
| VRAM procesu (szczyt) | 775 MB | 775 MB | 605 MB | — |
| GPU 3D / VCN (próbki nadzoru w fazie renderu) | 58 % / 81 % (1 próbka) | 34 % / 61 % (śr. 6 próbek) | nie zebrano | 0 / 0 |
| CPU systemu / RSS drzewa procesów (max) | 32 % / 1.7 GB (1 próbka) | 33 % śr. / 2.3 GB | nie zebrano | 66 % / 5.2 GB (1 próbka) |

Wnioski: wąskie gardło Generic na tym APU to enkoder AMF (send 20–24 ms/kl. przy 4K Main10)
i pełny upload HUD (5.7–8.6 ms/kl., 33 MB/kl.). Spadek steady FPS w A3 z ~32.5 do 24.1 przy rosnącym
czasie `send` jest zgodny z dzieleniem mocy/termiki APU między CPU (workery HUD) a GPU —
przyczyna **NOT PROVEN** (brak odczytu zegarów). Generic jest ~3.6× szybszy od CPU x265 na tym samym
obciążeniu (300 kl.: 29.8 vs ≈8.4 FPS). Start eksportu: otwarcie potoku 108–122 ms (< 1 s);
~1.6 s do pierwszej klatki to start workerów HUD (istniejący koszt ścieżki CPU, nie DLL).
Pre‑rendering HUD przed eksportem nie jest używany.

## 9. Porównanie z Golden HUD (parytet przed kodowaniem)

1. **HUD:** zrzuty RGBA klatek 0/150/299 (`TELEM_CPU_DIAG_DUMP_*`) z przebiegu Generic (A1) i CPU (C1)
   są **identyczne bajtowo** (SHA‑256) — pozycje, rozmiary, proporcje, mapa, wykresy są tymi samymi
   pikselami Golden HUD.
2. **Kompozycja:** ta sama klatka HUD nałożona przez DLL (odczyt powierzchni przed AMF) vs
   referencja CPU (`overlay=0:0:format=yuv420p10` na tej samej zdekodowanej klatce). Model kolorów
   wyznaczono pomiarowo (BT.2020 NCL, zakres wyjścia, alfa 8→10 bit przez replikację bitów,
   chroma: 2‑tap poziomo + 8‑tap pionowo, alfa chroma = średnia 2×2). Kody 10‑bit:

| 4K, klatki 0/150/299 | Y max / MAE / różne px | U max / MAE | V max / MAE |
|---|---|---|---|
| poza HUD | **0 / 0 / 0** (bit‑exact) | 0 / 0 | 0 / 0 |
| w obszarze HUD | 2 / 0.081–0.088 / 8.1–8.8 % | 4 / 0.208–0.212 | 5 / 0.215–0.236 |
| cała klatka | 2 / 0.009–0.010 / 0.91–0.99 % | 4 / 0.025 | 5 / 0.025–0.028 |

   WARP + dekoder programowy (klatka 0): poza HUD bit‑exact; HUD Y 2 / 0.085, U 4 / 0.268, V 5 / 0.279.
   Dekoder D3D11VA daje bajtowo to samo co dekoder programowy FFmpeg (0 różnic poza HUD).
3. **1080p (skalowanie bazy):** shader skaluje bazę dwuliniowo (2:1 = box 2×2), ścieżka CPU — lanczos.
   Poza HUD: Y max 53–70, MAE 0.41–0.51; w HUD Y max 10–16, MAE 0.14–0.16. **Parytet NIE spełniony**
   dla wyjścia skalowanego (różnica ostrości bazy, nie HUD) — do P1.
   Parytet dokładny (0 różnic) w obszarze HUD **nie jest osiągnięty** (max 2/4/5 kodów 10‑bit); nie
   wprowadzam progów akceptacji — liczby powyżej.

## 10. Audio i finalizacja

Audio z oryginalnego MP4 jest kopiowane (`-c:a copy`) przez proces live‑mux w tym samym
przebiegu co wideo (DLL pisze Annex‑B bezpośrednio do jego stdin, znaczniki CFR przez `setts`,
`build_live_audio_inputs` jak w Intel/AMD). Brak ekstrakcji audio, plików pośrednich, cache audio,
remuxu po fakcie. Wyniki: A1 wideo 10.010 s / audio 10.005 s, A3 60.060 / 60.053 s (różnica < 1
ramka AAC = 21.3 ms), liczba klatek wideo = żądana (300/300, 1800/1800), MP4 ważny
(`output_validation.state=valid`), `display_rotation` −180 zapisane przez mux, tag `hvc1`, kolory
w kontenerze i VUI zgodne. Finalizacja enkodera ~2 ms.

## 11. Status fallbacku CPU — **PASS**

Domyślna konfiguracja na tym AMD dla źródła HLG: probe `hevc_amf` Main10 FAIL → `hevc_mf` (wtedy
jeszcze w kolejności) FAIL → log `path=CPU_X265_FALLBACK reason=no hardware encoder passed the probe;
required HEVC Main10 (HLG preserve)` → istniejąca ścieżka CPU (`[CPU] Preserving HLG Main10`,
x265 preset faster CRF24 — zachowanie istniejącej ścieżki dla ustawień bez `cpu_*`). Wynik Main10 HLG,
audio, rotacja poprawne. Nowego x265 nie implementowano. Diagnostyczne wymuszenie: `TELEM_GENERIC_FORCE_CPU=1`
lub `TELEM_GENERIC_ENCODER=none`.

## 12. Ograniczenia i blokery

1. **Sprzęt:** brak Intel UHD 730 i Quadro P400 → A/B BLOCKED. NVENC/QSV w Generic są zaimplementowane (NVENC: ramki D3D11; QSV: urządzenie i ramki pochodne od D3D11), ale **NOT TESTED**. Nie deklaruję uniwersalnej zgodności.
2. **AMF Main10 przez libavcodec:** zablokowane bramką wersji FFmpeg 9.0.1 (runtime 1.4.31 < 1.4.32). Działa tylko z jawnym `TELEM_GENERIC_AMF_MAIN10_GATE=override` (podnosi zapisaną wersję w `AVAMFDeviceContext` — zależne od układu struktury; SPS weryfikowany przy każdym eksporcie). Rozwiązania docelowe: nowszy sterownik AMD (≥ 23.30 / AMF ≥ 1.4.32) lub decyzja o oficjalnym override.
3. **`hevc_mf`** może się zawiesić (sekcja 5) — domyślnie wyłączony; brak watchdoga probe (probe w podprocesie z timeoutem → P1).
4. **HEAD gałęzi nie jest samowystarczalny:** zacommitowany kod importuje moduły istniejące tylko jako nieśledzone pliki w kopii roboczej (np. `src/config_paths.py`, `src/project_preparation.py`, `src/prepared_hud_frames.py`), a ~90 plików ma niezacommitowane zmiany użytkownika. Testy wykonano w drzewie testowym `C:\_DEV\SportCamHUD-generic-test` = kopia stanu roboczego użytkownika + zmiany Generic (hooki w `backend_capabilities.py` i `detection.py` nałożone na wersje robocze tych plików). Na gałęzi te same hooki są nałożone na wersje z HEAD.
5. **Nagłówki FFmpeg:** build używa nagłówków źródeł `scratch/intel_vbr_deps/ffmpeg` (libavcodec 63.20, master) przy DLL 63.1.101 (9.0.1); używane wyłącznie stabilne pola/funkcje tej samej wersji głównej (link przez .def z eksportów DLL — brakujące symbole wyszłyby przy linkowaniu). Zalecane: oficjalny pakiet dev 9.0.1 w `third_party/` (P1).
6. Skalowanie bazy (1080p) bez parytetu z lanczos; pełny upload HUD 33 MB/kl. przy 4K (prostokąty brudne są w ABI, nieużyte w P0).
7. Wiele klipów, zakresy IN/OUT, H.264, tonemapping HLG→SDR: nieobsługiwane w P0 (→ fallback CPU).
8. Rotacja 0°: **NOT TESTED** — na komputerze brak materiału bez rotacji (wszystkie GoPro i DJI mają −180).
9. Liczniki GPU: wartości systemowe sumowane po silnikach (`3D`, `Video Codec 0` dla VCN AMD).
10. Testy jednostkowe: `tests/test_generic_d3d11_selection.py` 10/10 PASS. `tests/test_hybrid_render_contract.py` zawiesza się na tym samym teście także w niezmienionej kopii użytkownika (problem istniejący, niezwiązany).
11. Nie znaleziono w repozytorium `RAPORT_INTEL_I5_12400_MAP_PERFORMANCE.md` (brak pliku); raporty P400 (P1.6, GO/NO‑GO) dotyczą innego komputera — hashe DLL NVIDIA zgodne z P1.6.

## 13. Izolacja backendów, stan Git

- Nie modyfikowano: `telem_nvenc_p400.dll` (`b6255731…`), `telem_nvenc_p400_cull.dll` (`ca63aa12…`), `telem_nvenc_native.dll` (`45304ba3…`) — hashe identyczne z raportem P1.6; `telem_intel_native.dll` (`b158f173…`), `telem_amd_native.dll` (`bbca75fb…`) — nietknięte.
- Zmiany kodu współdzielonego (52 linie): gałąź `encoder=="generic"` w `streaming.py`, mapa dla generic = konsument CPU w `render_mixin.py`, walidacja `generic` w `backend_capabilities.py`, `generic` w liście rozdzielczości CPU w `detection.py`, opcja diagnostyczna w `render_tab.py` (tylko przy `TELEM_GENERIC_D3D11_DIAGNOSTIC=1`). Regresja AMD Native (R2): **PASS**. Auto‑wybór backendu bez zmian (`generic` nigdy nie jest automatyczny — test).
- Kopia robocza użytkownika `C:\_DEV\SportCamHUD` (gałąź `nvidia/p400-route-culling`, `3fa4f15`, 1334 wpisy statusu) nie została zmieniona. Bez `reset --hard`, `clean`, `add -A`, `push`, merge.
- Nowe pliki DLL: `runtime/generic/bin/telem_d3d11_generic.dll` (`b33dd5cb…`, dodany z `-f`, jak inne DLL backendów); DLL FFmpeg w `runtime/generic/bin` nieśledzone (jak w `runtime/intel/bin`).
- Commity: patrz `git log feature/generic-d3d11` (lista w podsumowaniu zadania).

## 14. Plan kolejnego etapu (P1)

1. Testy na rzeczywistym Intel UHD 730 (QSV z ramek pochodnych D3D11) i Quadro P400 (NVENC Pascal, 2 GB) — te same narzędzia (`generic_d3d11_real_export.py` + `supervise` + `parity`), `TELEM_GENERIC_ADAPTER=intel|nvidia|<LUID>`.
2. Decyzja dot. AMF Main10 (sterownik ≥ 23.30 vs oficjalny override); probe w podprocesie z timeoutem (MF).
3. Upload HUD tylko brudnymi prostokątami (ABI gotowe) — cel: < 1 ms/kl.
4. Skalowanie bazy zgodne z lanczos (2‑przebiegowy shader) dla 1080p.
5. Multi‑clip i IN/OUT; ewentualnie tonemapping SDR z referencją.
6. Dopiero potem: rozważenie Direct2D/GPU HUD dla wybranych wskaźników.

## 15. Co rzeczywiście działa, a co jest tylko projektem

| element | stan |
|---|---|
| DLL, C ABI v1, build MSVC | **działa** |
| Enumeracja DXGI/D3D11/wideo/D2D + macierz | **działa** (AMD, WARP) |
| Rzeczywisty probe enkoderów z weryfikacją SPS | **działa** |
| D3D11VA decode → shader composite → AMF encode, zero‑copy | **działa na AMD** (Main10 tylko z override; Main 8‑bit probe OK) |
| Live mux audio, MP4, rotacja 180, kolory HLG | **działa** |
| Fallback CPU x265 (istniejąca ścieżka) | **działa** |
| Dekoder programowy + kompozycja na WARP | **działa** (diagnostycznie) |
| NVENC (P400), QSV (UHD 730) | **zaimplementowane, NOT TESTED / BLOCKED** |
| Media Foundation | zaimplementowane, **domyślnie wyłączone** (zawieszenie) |
| Rotacja 0°, H.264, multi‑clip, IN/OUT, SDR tonemap | **NOT TESTED / poza P0** |
| Parytet Golden HUD | HUD identyczny bajtowo; kompozycja: poza HUD bit‑exact, w HUD max 2/4/5 kodów; 1080p bez parytetu bazy |

## Podsumowanie PASS/FAIL

```text
DLL / ABI / build                     PASS
Wykrywanie sprzętu (DXGI)             PASS (AMD + WARP)
Intel UHD 730                         BLOCKED (brak sprzętu)
Quadro P400                           BLOCKED (brak sprzętu)
AMD Generic 4K/1080p Main10 HLG       PASS (wymaga jawnego override bramki FFmpeg AMF)
AMD Generic domyślnie (HLG)           PASS jako poprawny fallback CPU
CPU fallback                          PASS
HEVC Main10 HLG                       PASS (AMD z override; CPU)
Audio live mux / finalizacja MP4      PASS
Golden HUD (HUD)                      PASS (identyczne bajty)
Parytet kompozycji 4K                 NIE bit-exact w HUD (max 2/4/5), poza HUD PASS
Parytet 1080p                         FAIL (skaler bazy)
Rotacja 0 / 180                       NOT TESTED / PASS
Regresja AMD Native                   PASS
```
