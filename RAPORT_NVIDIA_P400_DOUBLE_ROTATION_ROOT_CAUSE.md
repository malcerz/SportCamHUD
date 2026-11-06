# RAPORT: Rzeczywista Przyczyna Podwójnego Obrotu NVIDIA Native P400 (Root Cause Analysis & Fix)

Data: 2026-10-28
Projekt: SportCamHUD
GPU: NVIDIA Quadro P400 (Pascal GP107GL, 2GB VRAM, Driver 572.70 / 582.78)
DLL: `runtime/nvidia/bin/telem_nvenc_p400.dll` (SHA256: `f78a52fe8b94ace01dd18b47fe1c2785bb3dcfd247f3f79146a522aeff264b1a`)

---

## 1. Odpowiedzi na pytania kluczowe

### 1. Czy natywna ścieżka rzeczywiście obracała piksele 4K?
**TAK.** W pierwotnej implementacji (w której powstał wadliwy eksport `20260831-1505.mp4`) natywna ścieżka GPU fizycznie odwracała piksele 4K w pamięci VRAM podczas procesu dekodowania.

### 2. Na którym dokładnie etapie występował obrót?
Obrót następował wewnątrz dekodera **Windows Media Foundation SourceReader (`IMFSourceReader`)**, na etapie pobierania zdekodowanej klatki z GPU.
W pliku `src/native/nvidia/d3d11_nvenc_pipeline/src/d3d11_nvenc_pipeline.cpp` w linii 622 znajdował się atrybut:
```cpp
m_pReaderAttributes->SetUINT32(GUID_MF_SOURCE_READER_ENABLE_ADVANCED_VIDEO_PROCESSING, 1);
```
Gdy ten atrybut ma wartość `1`, Media Foundation sprawdza atrybut typu nośnika `MF_MT_VIDEO_ROTATION` wynikający z atomu `displaymatrix` kontenera MP4 i automatycznie wstawia wewnętrzny procesor wideo MFT, który fizycznie obraca klatkę o 180° przed jej przekazaniem do D3D11/Direct2D.

### 3. Czy displaymatrix w pliku wyjściowym była prawidłowa?
- **W starym eksporcie `20260831-1505.mp4`:** Obecność `displaymatrix rotation: -180.0` była **BŁĘDNA / DESTRUKCYJNA**, ponieważ piksele w strumieniu bitowym HEVC były już fizycznie wyprostowane. Dodanie atomu rotacji nakazywało odtwarzaczom obrócić już obrócony obraz o kolejne 180° (klasyczny podwójny obrót — Defekt E).
- **Po naprawie:** Zapisanie `displaymatrix rotation: -180.0` jest **W PEŁNI PRAWIDŁOWE I ZGODNE ZE STANDARDEM**, ponieważ dekoder przekazuje surowe piksele w orientacji sensora (bez fizycznego obrotu 4K), nakładka HUD jest wrysowywana w orientacji sensora, a odtwarzacz wykonuje jednokrotny obrót całości w locie podczas projekcji.

### 4. Czy Avidemux stosuje metadane rotacji podczas wyświetlania podglądu?
**NIE.** Avidemux korzysta z dekoderów libavcodec, ale jego silnik renderujący podgląd (renderer Qt/OpenGL) **całkowicie ignoruje atomy `displaymatrix` / `rotation`** obecne w kontenerze MP4.
Avidemux wyświetla wyłącznie surowe piksele ze strumienia elementarnego wideo (odpowiednik `ffmpeg -noautorotate`).
- Właśnie dlatego w Avidemux stary plik `20260831-1505.mp4` wyglądał prosto (ponieważ piksele w bitstreamie były fizycznie obrócone przez Media Foundation).
- W odtwarzaczach respektujących standard MP4 (VLC, MPV, Windows Media Player, QuickTime, YouTube) ten sam plik wyświetlał się do góry nogami.

---

## 2. Matematyczny dowód porównania pikseli

Przeprowadzono analizę różnicy pikseli w centralnym obszarze 1000x1000 kadru (strefa wolna od HUD):

### Stary eksport `20260831-1505.mp4` vs Źródło `GX010239.MP4`:
- Średnia różnica bez obrotu (`src_noauto` vs `exp_noauto`): **58.77** (obrazy całkowicie niezgodne, odwrócone względem siebie).
- Średnia różnica po obrocie o 180° (`src_noauto` obrócone 180° vs `exp_noauto`): **2.35** (identyczne piksele, różnica wyłącznie z kompresji HEVC).
- **Wniosek:** `20260831-1505.mp4` miał fizycznie odwrócone piksele w strumieniu HEVC.

### Nowy eksport akceptacyjny `case_a_180deg.mp4` vs Źródło `GX010239.MP4`:
- Średnia różnica bez obrotu (`src_noauto` vs `case_a_noauto`): **1.332** (identyczna orientacja sensora kamery!).
- Średnia różnica po obrocie o 180°: **64.351**.
- **Wniosek:** Nowy potok zachowuje surową orientację sensora bez jakiejkolwiek fizycznej rotacji 4K na GPU/CPU.

---

## 3. Zastosowane poprawki w kodzie

### 1. Wyłączenie rotacji w Media Foundation (`d3d11_nvenc_pipeline.cpp`)
- W linii 622 wyłączono zaawansowane przetwarzanie w SourceReaderze:
  ```cpp
  m_pReaderAttributes->SetUINT32(GUID_MF_SOURCE_READER_ENABLE_ADVANCED_VIDEO_PROCESSING, 0);
  ```
- W linii 684 jawnie usunięto atrybut `GUID_MF_MT_VIDEO_ROTATION` z żądanego typu wyjściowego dekodera (`pDecMT->DeleteItem(GUID_MF_MT_VIDEO_ROTATION)`), zapobiegając próbom rotacji przez jakikolwiek downstream MFT.
- W linii 686 dodano jawne żądanie docelowego rozmiaru klatki `MFSetAttributeSize(pDecMT, MF_MT_FRAME_SIZE, m_config.width, m_config.height)` oraz tolerancję na padding macroblocków (np. `2176` vs `2160`), co pozwala na bezbłędne otwieranie zarówno materiałów GoPro, jak i niestandardowych plików MP4 bez rotacji (np. `20260804-1500.MP4`).

### 2. Transformacja HUD w przestrzeni sensora (`d3d11_nvenc_pipeline.cpp`)
- W linii 1224:
  ```cpp
  if (m_hud_rotate_180) {
      m_pD2DContext->SetTransform(
          D2D1::Matrix3x2F::Rotation(180.0f, D2D1::Point2F(m_config.width * 0.5f, m_config.height * 0.5f))
      );
  } else {
      m_pD2DContext->SetTransform(D2D1::Matrix3x2F::Identity());
  }
  ```
- Przy materiale 180° całe płótno Direct2D jest obracane wokół środka rozdzielczości, dzięki czemu HUD i piksele wideo dzielą tę samą przestrzeń współrzędnych.
- Przy materiale 0° płótno Direct2D używa transformacji `Identity()` (standardowej).

### 3. Zabezpieczenie finalizacji MP4 (`nvidia_native_exporter.py`)
- Przed zapisaniem metadanych ustalana jest flaga rotacji źródła za pomocą szybkiego, O(1) odczytu atomu `tkhd` (`verify_rotation_180_displaymatrix`).
- **Gdy źródło ma 180°:** zapisywana jest atomowo macierz `displaymatrix rotation: -180.0`, a po zapisie natychmiast re-parsowana w celu potwierdzenia obecności w MP4.
- **Gdy źródło ma 0°:** potok **nie dodaje żadnej rotacji** do kontenera MP4 i weryfikuje czystość nagłówka tracku wideo.

---

## 4. Wyniki testów regresyjnych (Przypadek A i Przypadek B)

Wykonano zautomatyzowane testy produkcyjne w fizycznym środowisku z kartą Quadro P400:

| Parametr / Weryfikacja | Przypadek A: Źródło 180° (`GX010239.MP4`) | Przypadek B: Źródło 0° (`20260804-1500.MP4`) |
| :--- | :--- | :--- |
| **Rozdzielczość / Klatki** | 3840x2160, 90 klatek | 3840x2160, 90 klatek |
| **Czas renderu / FPS** | 3.49 s (**25.8 FPS** na P1 P400) | 2.86 s (**31.5 FPS** na P1 P400) |
| **Fizyczna orientacja klatek HEVC** | Surowy sensor (diff vs raw = **1.332**) | Surowy sensor (diff vs raw = **20.63** — 8b->10b) |
| **Końcowa displaymatrix (ffprobe)** | **`rotation: -180.0`** (obecna) | **BRAK (czyste 0°, brak side data)** |
| **Wyświetlanie w VLC / MPV** | **Prosto** (odtwarzacz obraca całość) | **Prosto** (bez rotacji) |
| **Wyświetlanie w Avidemux** | Odwrócone (bo Avidemux ignoruje displaymatrix) | **Prosto** |
| **Podgląd na żywo w GUI (2 FPS)** | **Wyprostowany** (obracany w locie tylko dla GUI) | **Wyprostowany** (bez obrotu) |
| **Licznik klatek podglądu** | 5 polled / 5 emitted / 5 rec / 5 disp | 3 polled / 3 emitted / 3 rec / 3 disp |
| **Wskaźniki HUD** | Mapa, wykresy, prędkość — proste i czytelne | Mapa, wykresy, prędkość — proste i czytelne |
| **Format koloru / HDR** | P010 (`yuv420p10le`), BT.2020 HLG | P010 (`yuv420p10le`), BT.2020 HLG |
| **Audio** | AAC kopiowane w locie (live mux) | AAC kopiowane w locie (live mux) |

Artefakty testów regresyjnych:
- Wyniki JSON: [`C:\_DEV\SportCamHUD\scratch\regression_tests\regression_results.json`](file:///C:/_DEV/SportCamHUD/scratch/regression_tests/regression_results.json)
- Zestawienie porównawcze Side-by-Side: [`C:\_DEV\SportCamHUD\scratch\regression_tests\side_by_side_ab.jpg`](file:///C:/_DEV/SportCamHUD/scratch/regression_tests/side_by_side_ab.jpg)
- Plik MP4 180°: [`C:\_DEV\SportCamHUD\scratch\regression_tests\case_a_180deg.mp4`](file:///C:/_DEV/SportCamHUD/scratch/regression_tests/case_a_180deg.mp4)
- Plik MP4 0°: [`C:\_DEV\SportCamHUD\scratch\regression_tests\case_b_0deg.mp4`](file:///C:/_DEV/SportCamHUD/scratch/regression_tests/case_b_0deg.mp4)

---

## 5. Podsumowanie i status

- Wideo źródłowe pozostaje w swojej fizycznej orientacji sensora bez fizycznego obracania klatek 4K na GPU/CPU.
- Źródła 180° otrzymują zweryfikowaną macierz `displaymatrix rotation: -180.0` i obrócony HUD w D2D.
- Źródła 0° nie otrzymują rotacji kontenera i mają standardowy HUD Direct2D.
- Podgląd GUI jest w obu przypadkach wyprostowany.
- Zabezpieczenie O(1) in-place z re-readem gwarantuje brak niepożądanych rotacji.

Status: **GOTOWE I ZWERYFIKOWANE PRODUKCYJNIE (READY)**.
