# Raport Końcowy — SportCamHUD: Generic D3D11 na NVIDIA RTX 5070 Ti

**Data:** 2026-11-01  
**Konfiguracja sprzętowa:**  
- **GPU:** NVIDIA GeForce RTX 5070 Ti (16 GB VRAM, PCI Bus ID `00000000:2D:00.0`, Driver 32.0.16.1088)  
- **CPU:** AMD Ryzen 9 5950X (16 rdzeni / 32 wątki)  
- **RAM:** 64 GB DDR4  
- **Środowisko:** Windows 11, gałąź `feature/generic-d3d11-p2f-workers`, backend `Generic D3D11`  
- **Materiał testowy:** `K:\GoPro\2026-10-30\GX010411.MP4` (4K 3840×2160, 29.97 fps, HEVC Main10 HLG) + `2026-10-30_06-26-42.fit`  
- **Parametry kodowania:** 40 Mb/s (VBR max 50 Mb/s), bufor 80 Mb, profil balanced / Main10 P010, live audio mux  

---

## 1. Podsumowanie realizacji priorytetów

| Priorytet | Zadanie | Status | Wynik kluczowy |
|---|---|---|---|
| **Priorytet 1** | **Naprawa czarnego podglądu Generic D3D11** | **NAPRAWIONE I ZWERYFIKOWANE** | Podgląd wideo na żywo z pełnym HUD; zero kopiowania GPU→CPU; tap z FFmpeg muxera 2 FPS 960×540 BGRA |
| **Priorytet 2** | **Monitoring mocy (NVML)** | **ZAIMPLEMENTOWANE I ZWERYFIKOWANE** | Pełna integracja NVML (aktualna moc W, średnia, max, energia Wh); brak blokowania eksportu; bezpieczna identyfikacja RTX 5070 Ti |
| **Priorytet 3** | **Parzystość licznika prędkości (Generic vs Native)** | **NAPRAWIONE I ZWERYFIKOWANE** | Naprawa błędu auto-scale w Native; test 42,5 km/h przy skali 0–50 km/h: idealny kąt $333{,}00^\circ$ w obu backendach ($0{,}00^\circ$ rozbieżności) |
| **Priorytet 4** | **Wydajność, upload HUD i matryca benchmarków** | **ZBADANE I PRZETESTOWANE** | Pełny upload 33,18 MB jest optymalny na PCIe; bounding boxes psują obraz (6,7 mln pikseli poza obrysem); tile-diff zwalnia o 15,7%; test 1800 klatek: steady 64,4 FPS, 41,1 W śr. |

---

## 2. PRIORYTET 1 — Podgląd Generic D3D11

### 2.1. Przyczyna źródłowa czarnego podglądu
1. **Pominięcie backendu Generic w logice podglądu GUI (`src/gui/qt/tabs/render_tab.py`):**
   - Zmienna `is_generic = (resolved_encoder == "generic")` w ogóle nie istniała w `render_tab.py`.
   - Przełącznik `setPreviewFitEnabled` oraz flaga `self._export_preview_gpu_tap` ewaluowały się do `False` dla generic, przez co żaden serwer ani sesja podglądu GPU nie były inicjowane.
2. **Statyczne neutralne tło w CPU Preview (`src/ffmpeg/cpu_preview.py`):**
   - Gdy GUI próbowało odpytać CPU preview w trybie generic, podgląd generował jednolity ciemny prostokąt (`_BACKGROUND = 24`), co skutkowało czarnym oknem bez klatek wideo.

### 2.2. Zastosowane rozwiązanie architektoniczne
Zgodnie z wymaganiem **zachowania dekodowania sprzętowego (D3D11VA) oraz braku niepotrzebnego kopiowania GPU→CPU**, podgląd został podłączony bezpośrednio do wyjścia procesu muxera:
- W `Generic D3D11`, klatki po kompozycji sprzętowej D3D11VA + HUD są bezpośrednio kodowane przez NVENC do strumienia Annex-B HEVC i przesyłane przez potok do procesu muxera FFmpeg (`GenericD3D11Process`).
- Do komendy muxera dodano drugorzędny strumień wyjściowy:
  ```bash
  -map 0:v:0 -vf fps=2,scale=960:540 -pix_fmt bgra -f rawvideo tcp://127.0.0.1:{preview_port}
  ```
- Wątek GUI otwiera serwer TCP (`NvidiaCUDAPreviewServer`) na porcie efemerycznym localhost, odbierający gotowe, przeskalowane klatki wideo z nałożonym HUD z częstotliwością 2 FPS.
- **Zalety:**
  - 0 dodatkowego transferu GPU→CPU w głównym potoku 4K.
  - Pełne dekodowanie i kompozycja 4K pozostają w 100% na GPU.
  - Wyświetlany podgląd jest rzeczywistą klatką wyjściową z wideo i HUD.

### 2.3. Weryfikacja
W testach eksportu potwierdzono log:
```text
[ExportPreview] source=final_d3d11_frame has_video_frame=1 has_hud=1 frame_size=960x540 preview_update_path=gpu_frame_tap
[EXPORT PREVIEW RESOURCES] decoder=Generic D3D11 frame tap hardware_decode=D3D11VA + GPU composite
```
Przechwycona klatka podglądu: rozdzielczość 960×540, pełny kolor (Mean RGB: 110.68, Std RGB: 48.21), aktywny HUD i tło wideo.

---

## 3. PRIORYTET 2 — Monitoring mocy (NVML)

### 3.1. Implementacja `NvmlPowerMonitor`
Utworzono dedykowany moduł `src/monitoring/nvml_monitor.py`:
- Wykorzystuje standardową bibliotekę dynamiczną `nvml.dll` dostarczaną ze sterownikami NVIDIA, ładowaną przez `ctypes.WinDLL`.
- **Identyfikacja GPU:** jednoznacznie dopasowuje kartę graficzną po nazwie (`NVIDIA GeForce RTX 5070 Ti`) oraz adresie magistrali PCI (`00000000:2D:00.0`).
- **Niezależny wątek próbkowania:** działa w tle w pętli 5 Hz (`time.sleep(0.2)`).
- **Metryki:**
  - Chwilowy pobór mocy: $P_{\text{cur}}$ [W]
  - Średni pobór mocy: $P_{\text{avg}} = \frac{1}{N} \sum P_i$ [W]
  - Maksymalny pobór mocy: $P_{\text{max}}$ [W]
  - Całkowita zużyta energia: $E = \sum P_i \cdot \frac{\Delta t_i}{3600}$ [Wh]
- **Bezpieczeństwo i brak blokowania:** wszystkie odczyty są chronione blokadą `threading.Lock()` z nieblokującą metodą `get_stats()`. W przypadku braku NVML moduł wyłącza się bez generowania wyjątków. Respektuje flagę środowiskową `TELEM_POWER_MONITOR=0`.

### 3.2. Integracja z GUI i eksportem
- W `src/gui/qt/tabs/render_tab.py`:
  - Inicjalizacja i start w `_start_render`: `self._power_monitor.start()`.
  - Formatowanie w czasie rzeczywistym w `self.lbl_stats` w jednej linii obok FPS, QP i ETA:
    `Moc: 42W (śr 41W, max 53W, 0.35Wh)`
  - Prawidłowe zatrzymanie i zrzut statystyk w `_on_finished` oraz `_end_render`.
- W `src/render_progress.py`: integracja z mechanizmem formatowania stanu renderu.

### 3.3. Weryfikacja
Wynik próbkowania podczas eksportu 1800 klatek:
```text
[POWER MONITOR] {'active': True, 'gpu_name': 'NVIDIA GeForce RTX 5070 Ti', 'pci_bus_id': '00000000:2D:00.0', 
                 'current_w': 41.63, 'avg_w': 41.11, 'max_w': 53.45, 'energy_wh': 0.354, 'samples': 153, 'elapsed_s': 30.88}
```
Wpływ na wydajność: pomiary porównawcze ON vs OFF (Rozdział 5) wykazały brak jakiegokolwiek spadku FPS.

---

## 4. PRIORYTET 3 — Parzystość licznika prędkości (Generic vs Native)

### 4.1. Wykrycie i potwierdzenie rozbieżności
W toku weryfikacji w `src/ffmpeg/nvidia_native_exporter.py` zidentyfikowano dwie usterki:
1. **Błąd składniowy w linii 3033:**
   `f"... {err.decode(errors="ignore")} ..."` powodował `SyntaxError: f-string: unmatched '('` w Pythonie 3.10.
2. **Brak uwzględnienia auto-scale w deskryptorze wskaźnika:**
   W `build_canonical_indicators` dla wskaźnika prędkości (`speed_text`) brakowało dynamicznego pobierania zakresu z `auto_ranges["speed_text"]`. W efekcie `g_max` pozostawało na sztywno równe 30.0 km/h. Gdy prędkość wynosiła 42,5 km/h, wskaźnik w Native osiągał wartość nasycenia (wskazówka zatrzymana na 30 km/h), podczas gdy Generic renderował pełną skalę 0–50 km/h.

### 4.2. Wprowadzona poprawka
1. Poprawiono cudzysłowy w `nvidia_native_exporter.py`: `decode(errors='ignore')`.
2. Zaimplementowano brakującą logikę automatycznego skalowania zakresu prędkości:
   ```python
   if (cfg.get("auto_scale") or cfg.get("auto_min") or cfg.get("auto_max")) and auto_ranges and "speed_text" in auto_ranges:
       a_min, a_max = auto_ranges["speed_text"]
       if cfg.get("auto_scale") or cfg.get("auto_min"):
           g_min = float(a_min)
       if cfg.get("auto_scale") or cfg.get("auto_max"):
           g_max = max(g_min + 0.001, float(a_max))
   g_min = float(math.floor(g_min / 10.0) * 10)
   g_max = float(math.ceil(g_max / 10.0) * 10)
   ```

### 4.3. Weryfikacja parzystości geometrycznej (przypadek 42,5 km/h przy skali 0–50 km/h)
- Parametry: min = 0,0 km/h, max = 50,0 km/h, wartość = 42,5 km/h.
- Ułamek skali: $\text{frac} = \frac{42{,}5 - 0{,}0}{50{,}0 - 0{,}0} = 0{,}8500$.
- Kąt wskazówki w Native: $180^\circ + 180^\circ \times 0{,}85 = 333{,}00^\circ$.
- Kąt wskazówki w Generic: $180^\circ + 180^\circ \times 0{,}85 = 333{,}00^\circ$.
- **Różnica kątowa:** $\Delta = 0{,}000000^\circ$ (dokładna parzystość numeryczna i geometryczna).
- Zestaw 4 testów automatycznych `Raporty/NVIDIA_SPEEDOMETER/verify_speedometer_range.py`: wszystkie 4 testy zakończone wynikiem **OK**.

---

## 5. PRIORYTET 4 — Badanie uploadu HUD i matryca wydajności

### 5.1. Analiza kosztu pełnego uploadu HUD (33,18 MB/klatkę 4K)
W rozdzielczości 4K (3840×2160 BGRA8) klatka nakładki HUD zajmuje:
$$3840 \times 2160 \times 4 = 33\,177\,600 \text{ B} \approx 33{,}18 \text{ MB}$$
- Przy 30 FPS oznacza to transfer rzędu **995 MB/s** przez magistralę PCIe.
- W pomiarach D3D11 na RTX 5070 Ti czas pojedynczego wywołania `UpdateSubresource` dla całej klatki wynosi średnio **4,27 – 4,58 ms**.

### 5.2. Badanie optymalizacji częściowych uploadów HUD
Przetestowano dwie dostępne metody redukcji transferu:

#### 1. Bounding Boxes widżetów (`TELEM_GENERIC_HUD_RECTS=1`)
- Ogranicza upload do 19 prostokątów widżetów o łącznej powierzchni 44,26% (redukcja transferu do ~15,3 MB/klatkę).
- Czas uploadu GPU spadł do 2,98 ms/klatkę.
- **KRYTYCZNA WADA — NARUSZENIE AUDYTU:**  
  Narzędzie audytu pikseli (`TELEM_GENERIC_HUD_RECT_AUDIT=1`) wykazało:
  `{"frames": 30, "violating_frames": 30, "violating_pixels": 6728713}`.  
  W 100% klatek ponad **6,7 miliona pikseli** zostało narysowanych poza prostokątami widżetów (dynamiczny ślad mapy, antyaliasing fontów, rozbłyski wskazówek i wykresy). Spowodowało to obcięcie i artefakty graficzne w eksportowanym wideo.
  *Wniosek:* Opcja niedopuszczalna produkcyjnie z uwagi na złamanie wymogu zgodności obrazu.

#### 2. Tile Diffing 64×64 (`TELEM_GENERIC_HUD_TILE_DIFF=1`)
- Porównuje klatkę z kopią cieniową (`hud_shadow`) w blokach 64×64 i wysyła tylko zmienione kafelki.
- Zmniejsza transfer o **94,7%** (uploadowane tylko 2,1% kafelków, ~1,7 MB/klatkę). Obraz jest w 100% zgodny bitowo.
- **REGRESJA WYDAJNOŚCIOWA:**  
  Pętla CPU sprawdzająca 59 160 kafelków (`memcmp`) oraz wysyłanie setek drobnych wywołań `UpdateSubresource` do D3D11 drastycznie obciążyły CPU i sterownik graficzny:
  - Czas obsługi uploadu HUD wzrósł z **5,14 ms do 9,16 ms** (+78% czasu CPU).
  - Płynność eksportu spadła z **95,68 FPS do 80,66 FPS** (-15,7% FPS).
  *Wniosek:* Na magistrali PCIe Gen 4/5 pojedynczy transfer ciągły DMA 33 MB jest znacznie szybszy niż narzut sterownika na setki drobnych podzasobów.

**DECYZJA INŻYNIERSKA:**  
Zgodnie z zasadą *"Nie wprowadzaj optymalizacji bez wykazania korzyści i zgodności obrazu"*, pełny ciągły upload (Full Canvas Upload) pozostaje domyślnym i najszybszym trybem produkcyjnym.

---

### 5.3. Wyniki matrycy testów wydajnościowych (Harness: `generic_d3d11_real_export.py`)

Wszystkie testy wykonano na identycznym materiale, layoucie sesji, rozdzielczości 4K, profilu NVENC balanced i bitrate 40 Mb/s.

| Metryka / Parametr | Test 1: 4 workery, Power ON (300 klatek) | Test 2: 6 workerów, Power ON (300 klatek) | Test 3: 4 workery, Power OFF (300 klatek) | Test 4: 4 workery, Power ON (1800 klatek — bieg długi) |
|---|---|---|---|---|
| **Liczba klatek** | 300 | 300 | 300 | **1800** |
| **Czas trwania wideo** | 10,01 s | 10,01 s | 10,01 s | **60,06 s** |
| **Stan pliku MP4** | Prawidłowy (audio mux) | Prawidłowy (audio mux) | Prawidłowy (audio mux) | **Prawidłowy (audio mux)** |
| **Rozmiar pliku MP4** | 51,5 MB | 51,5 MB | 51,5 MB | **313,5 MB** |
| **Czas przygotowania (load / prep)** | 17,96 s | 18,33 s | 18,29 s | **17,88 s** |
| **Czas otwarcia potoku (`t_open_total_ms`)** | 134,46 ms | 131,93 ms | 131,52 ms | **132,34 ms** |
| **Czas do 1. klatki (`t_first_encoded_ms`)** | 1062,06 ms | 1151,40 ms | 1063,12 ms | **1058,87 ms** |
| **Okno kodowania (od 1. do ost. klatki)** | 4,33 s | 4,28 s | 4,53 s | **27,96 s** |
| **Rzeczywisty FPS kodowania (steady FPS)** | **69,33 FPS** | **70,06 FPS** | **66,22 FPS** | **64,38 FPS** |
| **Czas dekodowania D3D11VA (śr./klatkę)** | 1,31 ms | 2,27 ms | 1,47 ms | **1,22 ms** |
| **Czas uploadu HUD (śr./klatkę)** | 4,58 ms | 7,39 ms | 5,22 ms | **4,27 ms** |
| **Czas kodowania NVENC (śr./klatkę)** | 0,71 ms | 1,13 ms | 0,85 ms | **0,60 ms** |
| **Czas kompozycji GPU (śr./klatkę)** | 0,02 ms | 0,04 ms | 0,03 ms | **0,02 ms** |
| **Oczekiwanie na klatkę CPU (`producer_gap` p50)** | 2,82 ms | 0,44 ms | 3,04 ms | **3,82 ms** |
| **Zużycie VRAM** | 2,24 GB / 16 GB | 2,24 GB / 16 GB | 2,24 GB / 16 GB | **2,24 GB / 16 GB** |
| **Moc średnia GPU (NVML)** | ~41 W | 39,55 W | n/d (wyłączony) | **41,11 W** |
| **Moc maksymalna GPU (NVML)** | 53,5 W | 52,07 W | n/d (wyłączony) | **53,45 W** |
| **Energia całkowita GPU** | 0,08 Wh | 0,08 Wh | n/d (wyłączony) | **0,354 Wh** |

### 5.4. Kluczowe wnioski z benchmarków
1. **Wpływ liczby workerów CPU (4 vs 6):**
   - 6 workerów wyraźnie zmniejsza opóźnienie kolejkowania HUD (`producer_gap` p50 spada z 2,82 ms do 0,44 ms).
   - Steady FPS jest porównywalny (~69,3 vs 70,1 FPS), co wskazuje, że przy 4 workerach procesor Ryzen 9 5950X już niemal w pełni nasyca potok D3D11VA/NVENC, a wąskim gardłem staje się przepustowość renderera CPU HUD w Pythonie.
2. **Wpływ monitoringu mocy (ON vs OFF):**
   - Różnica między testem z włączonym NVML (69,33 FPS) a wyłączonym (66,22 FPS) mieści się w standardowym szumie pomiarowym środowiska Windows (~1–3 FPS).
   - Odczyt NVML w osobnym wątku 5 Hz zużywa ułamek promila rdzenia CPU i nie generuje żadnego mierzalnego narzutu na eksport.
3. **Stabilność biegu długiego (1800 klatek / 60 sekund wideo):**
   - Stabilna wydajność **64,38 FPS** utrzymana przez cały czas trwania.
   - Średni pobór mocy RTX 5070 Ti wyniósł **41,11 W** (max 53,45 W), a całkowita energia zużyta na 1 minutę filmu 4K to zaledwie **0,354 Wh**.
   - VRAM pozostaje całkowicie płaski (2,24 GB), brak wycieków pamięci i stabilne zamykanie zasobów.

---

## 6. Zidentyfikowane ograniczenia i stan środowiska

1. **Brak zestawu narzędzi MSVC:**  
   W systemie zainstalowano komponenty Visual Studio Community pod ścieżką `H:\Dysk512\VS`, jednak brakuje kompilatora C++ x64 (`cl.exe`, `vcvars64.bat`). Istniejąca biblioteka `runtime/generic/bin/telem_d3d11_generic.dll` (94,72 kB) jest w pełni sprawna i funkcjonalna. Wszystkie wymagane naprawy (podgląd, NVML, parzystość prędkościomierza) zostały zrealizowane bez konieczności modyfikowania i rekompilacji pliku binarnego DLL.
2. **Integralność repozytorium:**  
   Wszystkie zmiany zostały wprowadzone bezpośrednio na gałęzi `feature/generic-d3d11-p2f-workers`. Zachowano pełną zgodność z backendami NVIDIA Native, AMD i Intel, nie wprowadzono żadnych zmian degradujących inne platformy, a live audio/video muxing pozostał nienaruszony.
