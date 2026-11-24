# Raport: P1 — walidacja poprawności GPU HUD Direct2D w Generic D3D11 (`TELEM_GENERIC_GPU_HUD=1`)

- **Data:** 2026-11-16
- **Gałąź / commit bazowy:** `main` (`04f1c77`), working tree z niezatwierdzonymi zmianami (zastany stan, nic nie commitowano)
- **Sprzęt:** AMD Ryzen 9 5950X + NVIDIA GeForce RTX 5070 Ti, Windows 11, jedna aktywna karta GPU
- **Status końcowy:** **PARTIAL** — mapowanie klatek, wycięcia A/B, audio, treść telemetrii, mapa, kompas, wykresy, rotacja 180° i brak ghostingu: zgodne; **prędkościomierz ma rzeczywistą różnicę geometrii wskazówki** (blokada), harness kończy się `0xC0000005` przy zamykaniu Qt, cykl życia zbadany tylko na poziomie kodu, AMD/Intel `NOT TESTED`.

GPU HUD pozostaje **domyślnie wyłączony**. Produkcyjna DLL i `def_layout.json` nietknięte.

---

## 1. Stan wejściowy

- `git status`: wiele zastanych modyfikacji i plików nieśledzonych (w tym prototyp `tg_gpu_hud.*`, `generic_gpu_hud.py`). Niczego nie dodawano do indeksu, brak commitów i push.
- Prototyp z raportu `RAPORT_GENERIC_GPU_HUD_PROTOTYPE.md`: wycięcia A/B, porównanie sprzed NVENC, AMD/Intel — `NOT TESTED`.
- Zestaw kanoniczny z `BENCHMARKS.md` (`Video/GX020079.*`) jest na tej maszynie **niedostępny**. Użyto tej samej pary co w raporcie prototypu (`GX010427.MP4` + FIT z tego samego dnia, 4558 klatek, 4K HLG, rotacja 180°) — **zestaw niekanoniczny**.

## 2. Zmienione pliki (tylko diagnostyka, brak zmian w rendererze)

| Plik | Zmiana |
|---|---|
| `src/native/generic/d3d11_generic/telem_d3d11_generic.cpp` | Nowa diagnostyka domyślnie wyłączona: `TELEM_GENERIC_DEBUG_DUMP_DIR` + `TELEM_GENERIC_DEBUG_DUMP_FRAMES="0,59,60"` — odczyt **tekstury HUD** i **powierzchni kompozytu P010/NV12 tuż przed enkoderem** dla wskazanych klatek wynikowych (`dbg_dump`, wywołanie po `draw_passes`, tylko odczyt). Działa w obu trybach HUD. |
| `build/generic_d3d11_clang/telem_d3d11_generic.dll` | Przebudowana prototypowa DLL (SHA-256 `E6DD3E79…41B9`). Poprzednia (`1CE02BEE…BC80`) zachowana w `scratch/gpu_hud_validation/dll_backup/`. |
| `scratch/gpu_hud_validation/` | Skrypty `run_export.ps1`, `analyze.py`, zrzuty, `analysis.json`, wycinki `crops/`. |

Bez zmian: NVIDIA Native, AMD Native, Intel Native, `src/native/nvidia/.../indicators/*`, `generic_gpu_hud.py`, `streaming.py`, `runtime/generic/bin/telem_d3d11_generic.dll` (SHA-256 `12BFC1BE…3ECA` przed i po), `def_layout.json` (SHA-256 `462B3654…8651` przed i po).

Uwaga: istniejący `tg_debug_composite_still` nie obsługuje GPU HUD (wgrywa bufor RGBA przez `UpdateSubresource`, nie wywołuje Direct2D), dlatego dodano zrzut w ścieżce eksportu zamiast kolejnych przebiegów.

## 3. Testy — wykonane dokładnie 2 rzeczywiste eksporty po 120 klatek

Harness: `tools/cut_export_probe.py direct generic … '[[2.0,62.0]]' --max-frames 120` (kanoniczny harness wycięć, ścieżka GUI), izolowane `APPDATA`/`LOCALAPPDATA`/`TELEM_CONFIG_DIR`, w obu przebiegach ta sama prototypowa DLL przez `TELEM_GENERIC_DLL_OVERRIDE`, ten sam layout, materiał, wycięcie, bitrate (VBR 40000/50000 kb/s — domyślny GUI; raport prototypu używał 5 Mb/s).

| | A: CPU Pillow (referencja) | B: GPU Direct2D |
|---|---|---|
| Tryb HUD | `CPU_PILLOW_RGBA`, 4 workery, 33 177 600 B/klatkę | `GPU_D2D1`, 0 workerów, 17/17 wskaźników, 49 kafelków |
| Segmenty DLL | `[0,60)` → wynik `[0,60)`; źródło `[1858,…)` → wynik `[60,…)` | identyczne |
| `ffprobe` | HEVC Main 10, 3840×2160, `yuv420p10le`, `arib-std-b67`, 120 klatek, rotacja −180, AAC 4,004 s | identycznie |
| Rozmiar MP4 | 23 750 729 B | 23 824 444 B |
| Wynik eksportu | kompletny, `errors=[]`, `finished=true` | kompletny, `errors=[]`, `finished=true` |
| **Kod wyjścia procesu harnessu** | **`0xC0000005`** | **`0xC0000005`** |
| Procesy potomne po zakończeniu | brak `ffmpeg`/`python` | brak |

**Awaria harnessu (oddzielnie od eksportu):** oba procesy zakończyły się naruszeniem dostępu **po** wypisaniu `DONE` i zapisaniu `result.json`. Dziennik zdarzeń Windows wskazuje moduły `qoffscreen.dll` / `Qt6Gui.dll` / `pyside6.abi3.dll` (zamykanie Qt po `os._exit`), nie `telem_d3d11_generic.dll`. Występuje także przy CPU HUD (A), więc nie jest powiązana z rendererem D2D. Czy występuje z produkcyjną DLL — `NOT PROVEN` (oba przebiegi używały DLL prototypowej). Zgodnie z zasadami kod `0xC0000005` nie jest uznany za sukces harnessu.

Testy jednostkowe: `pytest tests/test_generic_gpu_hud_prototype.py` → **3 passed**, exit 0 (na przebudowanej DLL). Bez pełnego pytest, bez benchmarków.

## 4. Kontrola obrazu przed kompresją

Zrzucono klatki wynikowe 0, 30, 58, 59, 60, 61, 90, 119 (8 klatek × 2 eksporty). Kontrola mechanizmu: tekstura HUD odczytana z D3D11 w trybie A jest **bajt w bajt równa** buforowi Pillow przekazanemu do potoku (8/8 klatek).

### 4.1 Rozkład różnic A–E

Porównanie warstwy HUD (RGBA premultiplied, przed kompozycją) i kompozytu P010 przed NVENC:

| Klatka | Warstwa HUD: piksele >8 | Kompozyt przed NVENC: RGB >8 / MAE | Po NVENC: RGB >8 / MAE | Samo kodowanie (A przed vs po) |
|---:|---:|---:|---:|---:|
| 0 | 4,18% | 3,34% / 1,29 | 3,48% / 2,01 | 0,13% |
| 59 | 4,19% | 3,50% / 1,36 | 3,79% / 2,52 | 0,18% |
| 60 | 4,84% | 4,24% / 1,79 | 4,47% / 2,88 | 0,28% |
| 119 | 4,96% | 4,29% / 1,75 | 5,50% / 3,72 | 1,76% |

Poza obszarem HUD kompozyty A i B przed NVENC są **bit-identyczne** (Y 10-bit: `max_diff=0`, 0 różnych pikseli, wszystkie 8 klatek) — brak błędu koloru/`TG_HUD_PREMUL` w tle.

Udział przyczyn w różnicach warstwy HUD (klatka 60, 401 543 piksele = 100%):

| | Przyczyna | Udział | Dowód |
|---|---|---:|---|
| **A** | Rasteryzacja czcionek i krawędzi wektorowych (DirectWrite/D2D vs Pillow) | ~37% | regiony tekstowe 7,6%, paski/podziałki 17,3%, pasek segmentowy 4,5%, kompas 5,5%, Lean 0,9%, wykresy 1,4%; przesunięcia środka ciężkości 0–3 px (do ~10 px w poziomie dla dłuższych napisów — inne odstępy znaków). Rozdziału „czcionka vs antyaliasing kreski" w obrębie pasków nie da się ściśle wykonać. |
| **B** | Inne skalowanie HUD | **0%** | oba tryby rysują na kanwie **3840×2160** (log: `bytes/frame=33177600`, `GPU HUD Direct2D initialized (3840x2160)`); ramki regionów zgodne do ≤2 px. Teza poprzedniego raportu o Pillow 2560×1440 była **błędna**. |
| **C** | Filtracja mapy | ~51% | region mapy: IoU alfa 1,000, ramka identyczna, przesunięcie 0,0 px, MAE 15,6; różnice na teksturze satelitarnej, piksele „strukturalne" tylko 0,36% regionu (obrys znacznika i trasy). |
| **D** | Kodowanie NVENC (40 Mb/s) | +0,14…+1,21 pp ponad różnicę sprzed kodowania | różnica A/B rośnie z 3,34–4,29% do 3,48–5,50%; samo kodowanie zmienia 0,09–1,76% pikseli. Przy 5 Mb/s z poprzedniego raportu (5,59–10,70%) udział kodowania był odpowiednio większy — nie powtarzano tego przebiegu. |
| **E** | Rzeczywiste błędy geometrii/treści | region prędkościomierza 11,7% (w tym sama wskazówka ~1,1–1,6 tys. px) + pasek segmentowy | patrz 4.2 |

Piksele „strukturalne" (niewyjaśnione tolerancją ±2 px i 24 poziomów) to 0,36–0,39% klatki.

### 4.2 Poszczególne wskaźniki (wycinki `crops/`, klatki 59, 60, 119)

| Wskaźnik | Wynik | Uwagi |
|---|---|---|
| Mapa + atrybucja Esri | **PASS** | te same kafelki, trasa, pozycja znacznika, napis atrybucji; różnica wyłącznie filtracji |
| Kompas | **PASS** (drobna uwaga) | kierunek i wartość zgodne (`--°` przed granicą, `083°` po); tarcza obraca się identycznie; wskazówka w D2D ~9% mniejsza powierzchniowo (2160 vs 2371 px) |
| Wykresy kadencji i tętna | **PASS** | identyczne tło/siatka/osie, kursor w tym samym miejscu, `66 RPM` / `94 BPM` |
| `-- RPM` i Unit X/Y | **PASS** | przed granicą `-- RPM` pełny (nie przycięty), jednostka w tym samym położeniu co w Pillow |
| **Prędkościomierz** | **FAIL (E)** | podziałki, cyfry i wartość (`0.0` → `22.8 KM/H`) zgodne, kąt wskazówki zgodny, ale **kształt wskazówki inny**: Pillow rysuje prostokątną belkę z czerwoną kropką osi, D2D zwężany trójkąt bez kropki, krótszy (ok. 210 vs 260 px) i o połowie powierzchni (1011 vs 2091 px). Przyczyna w współdzielonym `gauge_indicator.cpp` (komentarze „tapered triangular polygon", „Center hub circle omitted") — kod NVIDIA, **nie zmieniano**. |
| Pasek dystansu | **PASS** | `0.2 KM`, skala 0,0–8,1 km, znacznik zgodny |
| Pasek temperatury | **PASS** | `26.1 C`, znacznik zgodny |
| Pasek mocy | **PASS** | `21 W`, skala 0–350 W |
| Pasek wysokości | **PASS** | `33 M` |
| Bateria Garmin (segmenty) | **PARTIAL** | wartość `10.80%` i aktywne segmenty zgodne; **nieaktywne segmenty mają w D2D inną przezroczystość** (suma alfa +12%, 9059 px strukturalnych) |
| Solar | **PASS** | `3%`, znacznik zgodny |
| Lean | **PASS** | `+2.8°` / `-0.5°`, ikona pochylona identycznie |
| EXP/ISO/GP/BAT, czas/data | **PASS** | treść identyczna, ikony obecne; różnice tylko rasteryzacji |
| Przezroczystość | **PASS** z wyjątkiem paska segmentowego | wypełnienia wykresów i cienie zgodne |
| Kolejność warstw | **PASS** | m.in. cyfra „0" nad wskazówką prędkościomierza w obu trybach, znacznik nad trasą i mapą |
| Rotacja 180° | **PASS** | obie warstwy są wstępnie obrócone identycznie; wszystkie 15 regionów pokrywa się (≤2 px) |
| Zmiany między klatkami | **PASS** | 58→59 i 60→61 zmieniają te same obszary; skok 59→60 obejmuje te same wskaźniki |
| Ghosting / pozostawione piksele | **PASS** (8 klatek próbki) | piksele z alfa >32 poza otoczeniem HUD referencji: 108–201 (krawędzie), bez śladów poprzedniej klatki; cel D2D jest czyszczony co klatkę |

## 5. Wycięcia A/B i mapowanie klatek — **PASS**

Wycięcie 2,0–62,0 s; granica między klatką wynikową 59 (źródło 59) a 60 (źródło 1858).

- **Indeks źródłowy vs wynikowy (wideo):** luma kompozytu sprzed NVENC poza HUD porównana z **niezależnym dekodowaniem programowym FFmpeg** klatki źródłowej: `max_diff=0`, `MAE=0` dla wszystkich 8 klatek w A i B (0→0, 59→59, 60→1858, 61→1859, 90→1888, 119→1917). Kontrola negatywna: klatka wynikowa 60 vs źródło 60 → MAE 289,6; vs źródło 1857 → MAE 31,8. Brak pominięć i duplikatów na granicy.
- **Snapshot HUD:** widok po wycięciach ma 2760 rekordów; `frame_index_map[58..61] = 58, 59, 1858, 1859`, zgodny z segmentami DLL; `view[o] == base[map[o]]` dla wszystkich 120 klatek (poza przepisanym `frame_index`/`timestamp`).
- **Telemetria na granicy:** klatka 59 → `15:52:41`, `00:04`, `0.0 km/h`, HR 80; klatka 60 → `15:53:41` (+60 s), `01:04`, `22.8 km/h`, `0.19 km`, HR 94, kurs mapy 82,9°. Te same wartości widoczne w warstwie HUD B.
- **Mapa, kompas, wykresy:** pozycja znacznika, obrót tarczy kompasu i kursor wykresu przeskakują na granicy tak samo jak w referencji.
- **Audio (LIVE MUX):** polecenie mux identyczne w A i B (`retained_segments_live`, dwa wejścia z oryginalnego MP4, bez plików pośrednich); zdekodowane PCM A i B **identyczne** (MD5 równe, 192 192 próbki); korelacja z dźwiękiem źródła: segment 1 → szczyt 0,9998 przy przesunięciu 0 próbek, segment 2 (od 61,995 s) → 1,000 przy 0 próbek; audio 4,004 s = wideo 4,004 s.

Kontrakt mapowania jest poprawny, nie wymagał naprawy.

## 6. Cykl życia i fallback

| Punkt | Wynik | Podstawa |
|---|---|---|
| Inicjalizacja D2D na aktywnym adapterze D3D11 | **PASS** | `D2D1CreateDevice` z `IDXGIDevice` urządzenia potoku; cel = `hud_tex` tego samego urządzenia; potwierdzone w eksporcie B (adapter RTX 5070 Ti) |
| Zwalnianie COM, bitmap, czcionek, map | **PARTIAL** (przegląd kodu) | `tg_gpu_hud_destroy` w `release_pipeline` zwalnia wskaźniki, efekty, bitmapy, cache czcionek/ikon, cel, kontekst, urządzenie. Uwagi: (1) `CoInitializeEx` w wątku otwarcia, `CoUninitialize` w wątku zamknięcia — jeśli to różne wątki, bilans COM jest niepoprawny (`NOT PROVEN`); (2) `LoadLibraryW("d2d1.dll"/"dwrite.dll")` bez `FreeLibrary`; (3) fabryka DirectWrite `SHARED` — zarejestrowane czcionki przeżywają eksport. Pomiaru wycieków nie wykonano. |
| Ponowny eksport w tej samej sesji | **NOT TESTED** | limit 2 eksportów wykorzystany na A i B. W kodzie: kontekst HUD jest per potok, `memset` przy otwarciu. |
| Brak starych stanów po zmianie projektu | **PARTIAL** (przegląd kodu) | telemetria, wskaźniki, kanały i kafelki żyją w `TgGpuHud` niszczonym z potokiem; brak stanu globalnego poza cache geometrii czcionek (czyszczony) i fabryką DirectWrite |
| Brak wsparcia Direct2D | **PARTIAL** (przegląd kodu) | `tg_gpu_hud_create` → `nullptr` → `GPU HUD Direct2D initialization failed` → `RuntimeError` z konstruktora `GenericD3D11Process`; brak ścieżki przełączenia na CPU. DLL bez eksportów `tg_hud_*` → jawny błąd (test jednostkowy PASS). Symulacji awarii D2D w czasie działania nie wykonano. |
| Błąd w trakcie renderu | **PASS** (kod) | nieudany `EndDraw` → `GPU HUD render failed at frame N`, eksport przerwany jawnie |
| Zależność od CUDA/NVENC/NVML w rendererze | **PASS** | importy prototypowej DLL: `d2d1`, `d3d11`, `DWrite`, `dxgi`, `GDI32`, `ole32`, `KERNEL32`, CRT, `avcodec/avformat/avutil`; brak `nv*`, CUDA, NVML. `indicators/*` włączają tylko D2D/DWrite/WIC i POD z `telem_nvenc_api.h`. |

## 7. AMD / Intel — `NOT TESTED`

Na poziomie kodu i ABI prototyp jest niezależny od producenta (tylko Direct2D 1.1/DirectWrite/WIC na urządzeniu D3D11 z `BGRA_SUPPORT`, format `B8G8R8A8_UNORM`). Sprzętu AMD/Intel brak — bez deklaracji PASS.

Procedura późniejszej walidacji (na każdej karcie osobno):
1. Zbudować prototyp: `python tools/build_generic_d3d11_clang.py` (nie używać `--install`).
2. `pytest tests/test_generic_gpu_hud_prototype.py`.
3. Dwa eksporty po 120 klatek jak w `scratch/gpu_hud_validation/run_export.ps1` (A bez flagi, B z `TELEM_GENERIC_GPU_HUD=1`), z `TELEM_GENERIC_DEBUG_DUMP_DIR/FRAMES`; sprawdzić w logu adapter, enkoder (`amf_native` / QSV) i `GPU HUD Direct2D initialized`.
4. `python scratch/gpu_hud_validation/analyze.py` — kryteria: luma poza HUD `max_diff=0` między A i B oraz względem źródła, 17/17 wskaźników, brak nowych regionów „strukturalnych" ponad wynik z RTX.
5. Osobno sprawdzić ścieżkę `amf_native` (kompozycja z powierzchni dekodera, `TELEM_GENERIC_DECODE_SRV`) — na RTX nie była wykonywana.

## 8. Blokady przed produkcyjnym włączeniem GPU HUD

1. **Wskazówka prędkościomierza** (kształt, długość, brak kropki osi) niezgodna z Pillow — wymaga decyzji i poprawki we współdzielonym `gauge_indicator.cpp` (dotyka NVIDIA Native, osobne zadanie).
2. **Przezroczystość nieaktywnych segmentów** paska baterii Garmin.
3. **Ponowny eksport w tej samej sesji, anulowanie i zmiana projektu** z GPU HUD — brak testu w działaniu.
4. **Bilans COM między wątkami** i brak `FreeLibrary` — do wyjaśnienia/naprawy.
5. **Zachowanie przy braku Direct2D** — brak testu z wymuszoną awarią.
6. **AMD i Intel** — brak testu na sprzęcie, w tym ścieżka `amf_native`.
7. **Harness `cut_export_probe.py` kończy się `0xC0000005`** przy zamykaniu Qt — do naprawy, inaczej kod wyjścia nie rozróżnia awarii renderera.
8. **Zestaw kanoniczny** niedostępny; walidacja na jednym klipie, jednym layoucie, 120 klatkach. Nie sprawdzono innych rozdzielczości wyjścia, kanwy HUD ≠ 3840×2160, rotacji 0°, mapy Track-Up w ruchu przez dłuższy czas, wielu plików.
9. Produkcyjna DLL (MSVC) nie zawiera prototypu — wymaga osobnej budowy i kontroli manifestu/ABI.

## 9. Ryzyko regresji

Niskie dla konfiguracji domyślnej: jedyna zmiana kodu to diagnostyka aktywna wyłącznie przy ustawionych obu zmiennych `TELEM_GENERIC_DEBUG_DUMP_*`; produkcyjna DLL nie była przebudowywana. Zrzut wykonuje dodatkowe kopie tekstur tylko dla wskazanych klatek.

## 10. Podsumowanie

| Obszar | Status |
|---|---|
| Mapowanie klatek źródło/wynik, wycięcia A/B | PASS |
| Audio LIVE MUX przy wycięciu | PASS |
| Treść telemetrii, mapa, kompas, wykresy, RPM/Unit, paski, Solar, Lean | PASS |
| Rotacja 180°, kolejność warstw, brak ghostingu | PASS (próbka 8 klatek) |
| Prędkościomierz | FAIL (geometria wskazówki) |
| Pasek segmentowy baterii | PARTIAL |
| Cykl życia / fallback | PARTIAL (przegląd kodu), ponowny eksport NOT TESTED |
| AMD / Intel | NOT TESTED |
| Harness (kod wyjścia) | FAIL (`0xC0000005` w Qt po zakończeniu eksportu) |
| **Całość** | **PARTIAL** |

Przetestowano 240 klatek rzeczywistego eksportu (2 × 120), z czego 16 zrzutów powierzchni sprzed NVENC.

**ntfy:** wysłano na temat `MalcerzPOP` (HTTP 200) — status PARTIAL, 240 klatek, ścieżka raportu; bez danych prywatnych.
