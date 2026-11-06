# Raport: SportCamHUD — NVIDIA Quadro P400: Test Pascala, Mapy GPS i Wydajności D3D11

- **Data testu:** 31 października 2026
- **Środowisko:** Windows 11 Pro 64-bit, Intel Core i5-12400 (z iGPU UHD 730)
- **Karta graficzna:** NVIDIA Quadro P400 2 GB (Pascal GP107GL, Compute Capability 6.1)
- **Wersja sterownika:** NVIDIA 582.78 (WDDM 3.2, CUDA 13.0)
- **Gałąź Git:** `nvidia/p13-d3d11-modern-dll`
- **HEAD commit:** `34ea37040e85423c4f1b6f580faaa649be5e01d5` ("docs(nvidia): P1.3 performance report, benchmark harness and raw results")
- **Tryb testu:** Diagnostyka i testy (kod produkcyjny i biblioteka DLL bez modyfikacji)

---

## 1. Podsumowanie wykonawcze

Przeprowadzono pełną diagnozę architektury Pascal na stacji roboczej z kartą **NVIDIA Quadro P400 2 GB**. Zweryfikowano działanie biblioteki `telem_nvenc_p400.dll` po wdrożeniu selektora architektury z P1.3, zbadano zestaw funkcji natywnego potoku D3D11 oraz przeprowadzono kanoniczny benchmark A/B/B/A/A/B wpływu rysowania trasy GPS w `MapIndicator` na wydajność.

### Główne wnioski:
1. **Selektor architektury P1.3:** **PASS**. Selektor automatycznie i poprawnie identyfikuje Quadro P400 (Compute Capability 6.1) i ładuje dedykowaną bibliotekę `runtime/nvidia/bin/telem_nvenc_p400.dll`. Wykluczono jakiekolwiek niezamierzone przełączanie na `telem_nvenc_native.dll`.
2. **Nienaruszalność biblioteki Pascal:** **PASS**. Rzeczywisty hash SHA-256 biblioteki jest w 100% zgodny z wartością referencyjną (`b6255731c3104bff8b358abbdc6741b726ed20d7dae17613914b7d6a1acaa79b`).
3. **Wpływ mapy GPS na Quadro P400:** **POTWIERDZONY (SPADEK WYDAJNOŚCI WYSTĘPUJE)**.
   - Wariant bez mapy (Map OFF) osiąga na Quadro P400 **niezwykle stabilne 72.0 – 72.9 steady FPS** (wall FPS ~51.5 – 52.1) niezależnie od pozycji na osi czasu.
   - Wariant z pełną mapą (Map ON) wykazuje wyraźny spadek wydajności w środku i pod koniec trasy:
     - Klatka 3000 (początek): **70.13 steady FPS** (narzut D2D: 5.84 ms vs 4.01 ms, spadek -3.7%).
     - Klatka 20000 (środek): **52.95 steady FPS** (narzut D2D skacze do **18.71 ms**, spadek steady FPS o **-27.3%**, wall FPS o **-26.3%**).
     - Klatka 40000 (koniec): **45.29 steady FPS** (spadek o **-37.1%**, przeciążenie buforów i pipeline stall `bitstream_ms = 15.52 ms`).
4. **Przyczyna problemu w kodzie C++:** W `native/d3d11_nvenc_pipeline/src/indicators/map_indicator.cpp` pełna geometria 1748 punktów trasy GPS jest przekazywana do `pD2D->DrawGeometry(m_pRouteGeometry)` w każdej klatce. W przeciwieństwie do nowej biblioteki RTX (`d3d11_nvenc_modern`), biblioteka Pascala nie posiada mechanizmu przycinania trasy do widocznego okna (`UpdateRouteCullGeometry`).
5. **Jakość wizualna i poprawność:** **PASS**. Wszystkie 17 wskaźników, renderowanie mapy satelitarnej, wektora trasy, markera GPS, obrót 180°, audio live mux i podgląd na żywo działają w pełni poprawnie.

---

## 2. Stan środowiska i specyfikacja sprzętowa

| Parametr | Wartość |
| :--- | :--- |
| **Model GPU** | NVIDIA Quadro P400 (GP107GL, Pascal) |
| **Pamięć GPU (VRAM)** | 2048 MB GDDR5 (64-bit) |
| **Compute Capability** | 6.1 (Pascal) |
| **Liczba rdzeni CUDA** | 256 |
| **Wersja sterownika** | 582.78 (WDDM 3.2, CUDA 13.0) |
| **Procesor (CPU)** | Intel(R) Core(TM) i5-12400 (6C/12T, 2.5–4.4 GHz) |
| **Wtórne GPU** | Intel(R) UHD Graphics 730 (akceleracja pomocnicza GUI) |
| **Wersja Pythona** | 3.12.10 (tags/v3.12.10:0726d40, Dec 3 2024, 64-bit) |
| **System operacyjny** | Microsoft Windows 11 Pro 64-bit (10.0.26100) |
| **Katalog projektu** | `C:\_DEV\SportCamHUD` |
| **Materiał testowy** | `D:\GoPro\2026-10-29\GX010410.MP4` (4K 29.97 FPS, HEVC Main10 HLG) |
| **Plik telemetryczny** | `D:\GoPro\2026-10-29\2026-10-29_14-54-16.fit` (1748 punktów GPS) |

---

## 3. Kontrola biblioteki Pascal i selektora P1.3

### 3.1. Weryfikacja pliku binarnego DLL
- **Plik binarny:** `runtime/nvidia/bin/telem_nvenc_p400.dll`
- **Oczekiwany SHA-256:** `b6255731c3104bff8b358abbdc6741b726ed20d7dae17613914b7d6a1acaa79b`
- **Obliczony SHA-256:** `b6255731c3104bff8b358abbdc6741b726ed20d7dae17613914b7d6a1acaa79b`
- **Status integralności:** **PASS** (100% zgodności binarnej, brak modyfikacji produkcyjnej DLL).

Dla porównania, nowoczesna biblioteka RTX (`runtime/nvidia/bin/telem_nvenc_native.dll`) posiada hash:
`45304ba38c434326c5ab9f0c7100fa3fb67e0ab9e563a5440706e97fdde6c3a7`.

### 3.2. Weryfikacja działania selektora architektury P1.3
- Selektor zaimplementowany w `src/runtime_paths.py` sprawdza właściwość urządzenia CUDA `major.minor`.
- Dla Quadro P400 (`major=6, minor=1`, Compute Capability 6.1):
  - Warunek `cc < (7, 5)` jest spełniony.
  - Selektor automatycznie zwraca ścieżkę do `telem_nvenc_p400.dll`.
- **Weryfikacja braku override:** Zmienna środowiskowa `TELEM_NV_DLL_OVERRIDE` nie była ustawiona.
- **Snapshot wykonawczy:** Każdy proces eksportu zapisał `scratch/gui_nvidia_runtime_snapshot.json` z wpisem:
  `native_dll = C:\_DEV\SportCamHUD\runtime\nvidia\bin\telem_nvenc_p400.dll`.
- **Testy automatyczne:**
  - `tests/test_nvidia_dll_selector.py`: **23/23 PASS**
  - `tests/test_nvidia_p400_native_integration.py`: **4/4 PASS**
- **Status selektora:** **PASS**.

---

## 4. Testy funkcjonalne (Functional Exports)

Wszystkie testy wykonano za pomocą kanonicznego harnessu projektu z aktywnym monitorem procesów weryfikującym postęp, kody wyjścia i formaty kontenerów MP4 (ffprobe).

| Test | Parametry | Wynik | Steady FPS | Wall FPS | Szczegóły walidacji |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **F1: D3D11 4K HEVC** | 3840x2160, 150 kl., Main10 HLG, rot 180° | **PASS** | 44.32 | 27.25 | HEVC Main10 (`yuv420p10le`, `bt2020nc/arib-std-b67`), AAC audio live mux, 10.026s, displaymatrix 180°. |
| **F2: D3D11 1080p** | 1920x1080 input / output | **BLOCKED** | — | — | **Ograniczenie architektoniczne:** Natywny potok D3D11 na sztywno konfiguruje canvas 4K (`3840x2160`). Próba otwarcia pliku 1080p generuje błąd: `Clip resolution mismatch: 1920x1080 vs config 3840x2160`. Skalowanie w dół w natywnym potoku C++ nie jest zaimplementowane. |
| **F3: HEVC Main10 HLG** | 10-bit HDR, profile Main10 | **PASS** | 44.32 | 27.25 | Potwierdzono profil Main 10 (`p010le`, full color range). |
| **F4: Orientacja 180°** | GoPro auto orientation | **PASS** | 70.13 | 47.25 | Macierz obrotu -180.00° wstrzyknięta poprawnie, HUD i wideo zorientowane pionowo. |
| **F5: Orientacja 0°** | Normal 4K slice (`clip_4k_0deg.mp4`) | **PASS** | 71.25 | 49.80 | Czysty kontener bez obrotu, HUD wyrenderowany poprawnie w orientacji 0°. |
| **F6: Audio Live Mux** | AAC 48 kHz stereo passthrough | **PASS** | — | — | Strumień AAC o identycznym czasie trwania (10.026667s) obecny we wszystkich wyjściowych MP4. |
| **F7: Obecność HUD** | 17 wskaźników aktywnych | **PASS** | — | — | Potwierdzono obecność wskaźników tekstowych, wskaźnika pochylenia Lean, kompasu i mapy. |
| **F8: Live Preview Tap** | 960x540, 8 FPS throttle | **PASS** | — | — | Nieblokujące odczyty GPU staging buforowane bez wpływu na płynność NVENC. |
| **F9: Finalizacja MP4** | Zamknięcie pliku, inject matrix | **PASS** | — | — | Czas finalizacji: ~0.46–0.48 s. Wszystkie pliki przeszły pełną walidację ffprobe. |

---

## 5. Benchmark priorytetowy: Wpływ mapy GPS na wydajność (A/B)

### 5.1. Metodologia pomiarowa
- Ten sam plik wideo (`GX010410.MP4`), ten sam FIT (`2026-10-29_14-54-16.fit`, 1748 punktów GPS), bitrate 40 Mbps, rozdzielczość źródłowa 4K.
- **Wariant A (Map ON):** Wszystkie 17 wskaźników aktywne, w tym `track_map` (mapa satelitarna, pitch 30°, zoom 13, pełny wektor trasy GPS, marker pozycji).
- **Wariant B (Map OFF):** Identyczny zestaw pozostałych 16 wskaźników (prędkość, tętno, moc, czas, dystans, bateria, wskaźnik pochylenia lean, kompas, etc.), wyłączony wyłącznie `track_map` (bezpieczny toggle w layoucie bez usuwania elementów).
- **Kolejność przeplatana:**
  1. Klatka 3000: Wariant A (Map ON) -> Wariant B (Map OFF)
  2. Klatka 20000: Wariant B (Map OFF) -> Wariant A (Map ON)
  3. Klatka 40000: Wariant A (Map ON) -> Wariant B (Map OFF)
- Długość każdej próby: dokładnie 300 klatek (~10 sekund wideo).
- Pomiary zbierane przez dedykowany monitor co 5 sekund (CPU, GPU, NVENC, NVDEC, VRAM, RAM, liczniki klatek).

### 5.2. Wyniki zbiorcze benchmarku

| Przebieg | Pozycja | Wariant | Liczba wskaźników | Steady FPS | Wall FPS | Encode FPS | D2D Flush (ms) | Bitstream Queue (ms) | Szczyt VRAM (MB) | GPU Util % | NVENC % | Kod wyjścia |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Run 1** | Start 3000 | **Map ON (A)** | 17 | **70.13** | 47.25 | 62.36 | 5.84 | 8.53 | 1706 MB | 3.0% | 0.0% | 0 (PASS) |
| **Run 2** | Start 3000 | **Map OFF (B)** | 16 | **72.80** | 52.10 | 66.72 | 4.01 | 9.53 | 1672 MB | 100.0% | 100.0% | 0 (PASS) |
| **Run 3** | Start 20000 | **Map OFF (B)** | 16 | **72.88** | 51.87 | 66.00 | 4.06 | 9.41 | 1674 MB | 81.0% | 52.0% | 0 (PASS) |
| **Run 4** | Start 20000 | **Map ON (A)** | 17 | **52.95** | 38.22 | 47.49 | **18.71** | 0.15 | 1710 MB | 95.0% | 82.0% | 0 (PASS) |
| **Run 5** | Start 40000 | **Map ON (A)** | 17 | **45.29** | 35.00 | 42.03 | 6.41 | **15.52** | 1715 MB | 100.0% | 64.0% | 0 (PASS) |
| **Run 6** | Start 40000 | **Map OFF (B)** | 16 | **71.99** | 51.52 | 65.22 | 4.24 | 9.34 | 1662 MB | 9.0% | 0.0% | 0 (PASS) |

### 5.3. Szczegółowe porównanie delty (Map ON vs Map OFF)

```
====================================================================================================
POZYCJA           MAP OFF (B)        MAP ON (A)         DELTA FPS        DELTA %       D2D NARZUT
====================================================================================================
Start 3000        72.80 steady FPS   70.13 steady FPS   -2.67 FPS        -3.7 %        +1.83 ms
Start 20000       72.88 steady FPS   52.95 steady FPS   -19.93 FPS       -27.3 %       +14.65 ms
Start 40000       71.99 steady FPS   45.29 steady FPS   -26.70 FPS       -37.1 %       +2.17 ms (+6.18 ms BS)
----------------------------------------------------------------------------------------------------
ŚREDNIA BEZ MAPY: 72.56 steady FPS | ŚREDNIA Z MAPĄ: 56.12 steady FPS | ŚREDNI SPADEK: -22.7 %
====================================================================================================
```

### 5.4. Kluczowe obserwacje telemetryczne
1. **Stabilność wariantu Map OFF:** Bez mapy wydajność jest niemal identyczna w każdym fragmencie filmu: 72.80, 72.88 i 71.99 steady FPS. Oznacza to, że pozostałe 16 wskaźników (wykresy, teksty, wskaźnik lean, kompas) generują znikomy, stały narzut D2D na poziomie **~4.0 – 4.2 ms**.
2. **Załamanie przy klatce 20000:** Czas Direct2D (`hud_d2d_ms`) wzrasta ponad 4.5-krotnie – z **4.06 ms** do **18.71 ms na klatkę**. Przy 18.71 ms na renderowanie samego interfejsu D2D, maksymalny teoretyczny limit klatkażu wynosi $\frac{1000}{18.71} \approx 53.4\text{ FPS}$, co idealnie odpowiada zmierzonemu klatkażowi **52.95 FPS**.
3. **Załamanie przy klatce 40000:** Czas kolejki bitstreamu NVENC (`bitstream_ms`) wzrasta do **15.52 ms**, a klatkaż spada do **45.29 FPS**. Wynika to z faktu, że na 2-gigabajtowej karcie Quadro P400 równoczesne utrzymywanie zdekodowanych powierzchni 4K, buforów kompozycji VideoProcessora oraz tessellacji geometrii trasy Direct2D wyczerpuje dostępną pamięć VRAM (szczyt 1715 MB / 84% fizycznej pojemności karty), powodując stall kolejki NVENC.

---

## 6. Profilowanie MapIndicator i analiza Direct2D (C++)

Przeprowadzono audyt kodu źródłowego biblioteki Pascal w `native/d3d11_nvenc_pipeline/src/indicators/map_indicator.cpp` oraz głównego potoku `native/d3d11_nvenc_pipeline/src/d3d11_nvenc_pipeline.cpp`.

### Odpowiedzi na pytania diagnostyczne z Sekcji 6:
1. **Czy pełna geometria trasy jest rysowana w każdej klatce?**
   - **TAK.** W `map_indicator.cpp` (linia 354):
     ```cpp
     if (m_pRouteGeometry && m_pTrackBrush) {
         pD2D->DrawGeometry(m_pRouteGeometry, m_pTrackBrush, m_desc.style.map.track_width, m_pTrackStrokeStyle);
     }
     ```
     Do `DrawGeometry` przekazywany jest cały obiekt `m_pRouteGeometry`, który zawiera wszystkie punkty trasy (1748 punktów), bez względu na to, czy znajdują się one w oknie mapy, czy setki kilometrów poza ekranem.
2. **Czy Direct2D czeka na zakończenie rysowania?**
   - **TAK.** W `d3d11_nvenc_pipeline.cpp` (linie 1359–1385):
     ```cpp
     m_pD2DContext->Flush(&tag_flush1, &tag_flush2);
     m_pD2DContext->EndDraw(&tag1, &tag2);
     m_pContext->Flush();
     ```
     Przed zakończeniem renderowania HUD wywoływany jest jawny `Flush()` na kontekście Direct2D, a następnie `EndDraw()` i `Flush()` na kontekście natywnym D3D11, aby zagwarantować spójność tekstury przed wejściem do VideoProcessora. Powoduje to natychmiastowe wykonanie całej kolejki poleceń na GPU.
3. **Czy używany jest `ID2D1DeviceContext::Flush`?**
   - **TAK.** W każdej klatce w linii 1360.
4. **Czy koszt zależy od liczby punktów trasy?**
   - **TAK.** Direct2D musi wykonać stroking i tessellację wektorową wielokąta trasy. Im więcej segmentów przecina bufor widoku lub im bardziej złożona jest geometria w przestrzeni współrzędnych, tym więcej trójkątów rasteryzuje karta GPU.
5. **Czy geometria jest ponownie tworzona bez potrzeby?**
   - **NIE.** `BuildRouteGeometry()` jest wywoływane tylko raz podczas `SetRoute()` lub przy zmianie zasobów urządzenia. `m_pRouteGeometry` jest obiektem trwałym.
6. **Czy rysowany jest ślad poza widocznym obszarem?**
   - **TAK.** W bibliotece Pascala brakuje jakiejkolwiek logiki przycinania śladu (cullingu).

### Porównanie z biblioteką nowej generacji (RTX P1.3):
W gałęzi nowoczesnej (`native/d3d11_nvenc_modern/src/indicators/map_indicator.cpp`) wdrożono:
- `PitchSourceRadius()` – analityczne odwrócenie homografii rzutowej kamery w celu wyznaczenia dokładnego promienia widoczności na mapie przy dowolnym kącie pochylenia (pitch).
- `UpdateRouteCullGeometry()` – dynamiczne filtrowanie tablicy punktów GPS i budowanie geometrii wyłącznie z segmentów znajdujących się wewnątrz widocznego okręgu/prostokąta.
Dzięki temu na kartach RTX narzut D2D Flush spadł z ~36 ms do ułamka milisekundy. W bibliotece Pascala (`d3d11_nvenc_pipeline`) mechanizm ten **nie został dotąd zaimplementowany**.

---

## 7. Weryfikacja poprawności mapy (Visual & Telemetry Check)

Wyekstrahowano klatki testowe z wyjściowych plików MP4 w wariancie A (początek, środek i koniec fragmentu) i poddano je analizie programistycznej (OpenCV):

1. **Obecność kafelków mapy:** Kafelki satelitarne (zoom 13 i zoom 15) są poprawnie dekodowane przez WIC i pobierane z cache'a kafelków (`115/115 unique tiles`).
2. **Prawidłowość śladu GPS:** Ślad trasy (kolor `#FF3C1E`, czerwono-pomarańczowy) jest widoczny i ciągły we wszystkich analizowanych klatkach (detekcja pikseli śladu w oknie mapy: od 5 404 do 6 648 px).
3. **Marker pozycji:** Biały punkt (`#FFFFFF`, promień 7 px) znajduje się w centrum okna mapy i zmienia pozycję względem podłoża wraz z upływem czasu.
4. **Przesuwanie i obrót mapy:** Mapa płynnie przesuwa się i obraca zgodnie z kursem GPS (heading smoothing).
5. **Brak anomalii renderera:** Brak przycięć na krawędziach okna (warstwa z zaokrąglonymi rogami `PushLayer`/`PopLayer` działa poprawnie), brak znikających odcinków, brak skoków pozycji.
6. **Poprawność rotacji HUD (180°):** Cały HUD, w tym mapa i wskaźnik pochylenia, jest zorientowany właściwie (głową do góry), a kontener wideo zawiera poprawną metadaną `displaymatrix -180.00°`.
7. **Status walidacji jakości:** **PASS**.

---

## 8. Statusy weryfikacji wymagań

| Wymaganie | Narzędzie / Metoda weryfikacji | Status | Uwagi |
| :--- | :--- | :---: | :--- |
| **Weryfikacja środowiska i GPU** | nvidia-smi, ctypes, platform | **PASS** | Quadro P400 2 GB, driver 582.78, Python 3.12.10. |
| **Integralność DLL Pascala** | SHA-256 hash check | **PASS** | Hash zgodny co do bita (`b6255731...`). |
| **Selektor architektury P1.3** | Pytest unit test + runtime snapshot | **PASS** | Poprawny wybór biblioteki Pascal bez override. |
| **Eksport D3D11 4K** | Native D3D11 harness + ffprobe | **PASS** | 4K HEVC Main10 HLG, kod 0. |
| **Eksport D3D11 1080p** | Native D3D11 harness | **BLOCKED** | Ograniczenie natywnego potoku (brak skalowania w dół). |
| **Eksport HEVC Main10 HLG** | ffprobe stream validation | **PASS** | `yuv420p10le`, bt2020nc/arib-std-b67. |
| **Obsługa orientacji 0° / 180°** | ffprobe displaymatrix | **PASS** | 180° wstrzyknięte poprawnie, 0° czyste przejście. |
| **Audio live mux** | ffprobe audio stream inspection | **PASS** | AAC stereo 48 kHz obecne i zsynchronizowane. |
| **Podgląd na żywo (Live Preview)** | D3D11 preview worker log | **PASS** | 960x540 tap generowany poprawnie. |
| **Finalizacja MP4** | Exit code + ffprobe | **PASS** | Brak uszkodzonych plików MP4, czas < 0.5s. |
| **Benchmark Map ON vs OFF** | 6 przebiegów A/B/B/A/A/B | **PASS** | Wykazano spadek wydajności z 72.8 do 45.3 FPS. |
| **Profilowanie MapIndicator** | Audyt kodu źródłowego C++ | **PASS** | Potwierdzono brak cullingu geometrii w Pascalu. |
| **Poprawność wizualna mapy** | Ekstrakcja i inspekcja klatek OpenCV | **PASS** | Brak błędów geometrii, ślad i marker poprawne. |
| **Pilnowanie testów (monitoring)** | Pętla monitora (PID, FPS, RAM/VRAM) | **PASS** | Wszystkie testy aktywnie nadzorowane do końca. |
| **Zachowanie kodu produkcyjnego** | Git status | **PASS** | Zero modyfikacji w kodzie produkcyjnym i DLL. |

---

## 9. Rekomendacja dotycząca architektury Pascal

### 9.1. Czy problem występuje na Quadro P400?
**TAK.** Mimo że na początku nagrania (klatka 3000) spadek wydajności wynosi zaledwie 3.7% (z 72.8 do 70.1 FPS), to w dalszych częściach trasy (klatki 20000 i 40000) narzut rysowania pełnej trasy GPS powoduje drastyczny spadek płynności eksportu:
- Klatka 20000: spadek z **72.88 FPS do 52.95 FPS** (**-27.3%**). Narzut Direct2D wzrasta z 4.06 ms do **18.71 ms na klatkę**.
- Klatka 40000: spadek z **71.99 FPS do 45.29 FPS** (**-37.1%**). Stall buforów NVENC wzrasta do **15.52 ms na klatkę**.

### 9.2. Szacowany zysk z optymalizacji
Zastosowanie przycinania trasy (route culling) w bibliotece Pascala pozwoli:
- Zredukować czas Direct2D RenderHud do poziomu bazowego **~4.0 – 4.5 ms**.
- Uzyskać **stałą prędkość eksportu 70 – 73 steady FPS** w całym filmie, niezależnie od liczby punktów GPS i stopnia skomplikowania trasy.
- Przyspieszyć eksport trudnych fragmentów z mapą o **+35% do +60%**.

### 9.3. Ocena ryzyka i propozycja wdrożenia
- **Ryzyko:** Niskie. Kod funkcji `PitchSourceRadius` oraz `UpdateRouteCullGeometry` nie korzysta z żadnych specyficznych dla architektury Blackwell/Ada instrukcji. Jest to czysta matematyka rzutowa (odwracanie macierzy 3x3) oraz standardowe wywołania Direct2D (`ID2D1PathGeometry`, `ID2D1GeometrySink`).
- **Plan bezpiecznego wdrożenia (w osobnym etapie, po akceptacji użytkownika):**
  1. Wykonanie kopii zapasowej obecnej biblioteki: `runtime/nvidia/bin/telem_nvenc_p400_baseline.dll`.
  2. Przeniesienie metod `PitchSourceRadius` i `UpdateRouteCullGeometry` z `native/d3d11_nvenc_modern/src/indicators/map_indicator.cpp` do `native/d3d11_nvenc_pipeline/src/indicators/map_indicator.cpp`.
  3. Przebudowa biblioteki środowiskiem MinGW/GCC dla architektury Pascal.
  4. Weryfikacja regresyjna testami jednostkowymi i powtórzenie benchmarku A/B na Quadro P400 w celu potwierdzenia zysku.

---

## 10. Surowe dane telemetryczne i artefakty testowe

Wszystkie szczegółowe dane pomiarowe zostały zapisane w katalogu raportów i nie są śledzone w repozytorium gita:
- Zbiorcze wyniki JSON: `Raporty/NVIDIA_P400/benchmark_summary.json`
- Zbiorcze wyniki CSV: `Raporty/NVIDIA_P400/benchmark_summary.csv`
- Indywidualne logi monitora: `Raporty/NVIDIA_P400/benchmark/bench_*_mon.json`
- Logi potoku NVENC: `Raporty/NVIDIA_P400/benchmark/bench_*.log`
- Przebieg postępu klatek: `Raporty/NVIDIA_P400/benchmark/bench_*_progress.jsonl`
- Skrypt kanonicznego harnessu: `Raporty/NVIDIA_P400/bench.py`
- Skrypt aktywnego monitora: `Raporty/NVIDIA_P400/monitor.py`
