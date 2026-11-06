# RAPORT — RZECZYWISTA WYDAJNOŚĆ EKSPORTU INTEL 4K HEVC

**Data:** 2026-11-03  
**Środowisko:** Windows 11, Python 3.15 64-bit, Intel(R) Iris(R) Xe Graphics (DeviceID 0x46a8, D3D11 / QSV)  
**Katalog roboczy:** `C:\_DEV\SportCamHUD-generic`  
**Status końcowy:** **PASS** (Pełna zgodność z kontraktem, brak degradacji w czasie, zidentyfikowane wąskie gardło)

---

## 1. Cel i zakres badań

Celem badania było ustalenie rzeczywistej charakterystyki wydajnościowej natywnego potoku eksportu GPU **Intel D3D11/QSV** przy kodowaniu wideo **4K UHD (3840×2160) HEVC Main 10** z pełnym HUD (mapa satelitarna Esri, wykresy telemetryczne, wskaźniki, prędkościomierz, kompas hybrydowy) oraz oryginalnym dźwiękiem AAC przekazywanym przez **live mux** bez osobnego wydzielania audio i bez wtórnego remuksowania.

Zbadano zachowanie potoku w dwóch kanonicznych scenariuszach:
1. **Krótki materiał (300 klatek):**
   - Wideo: `C:\GoPro\2026-11-02\GX010418.MP4` (1.23 GB, 4K HEVC 10-bit HLG)
   - Telemetria: `C:\GoPro\2026-11-02\2026-11-02_14-55-08.fit`
2. **Długi materiał (900 klatek):**
   - Wideo: `C:\GoPro\2026-11-02\GX010417.MP4` (10.21 GB, 4K HEVC 10-bit HLG)
   - Telemetria: `C:\GoPro\2026-11-02\2026-11-02_06-31-57.fit`

W obu próbach zastosowano:
- Profil enkodera Intel: `balanced` (TargetUsage=4), VBR 40 Mbps (max 50 Mbps, buffer 10 MB).
- Pełną mapę satelitarną Esri (orientation: `track_up`) z cache kafelków.
- Sprzętowy dekoder D3D11VA HEVC dla materiału źródłowego GoPro.
- Tryb live audio mux (brak pliku pośredniego, brak remuksowania).
- Blokadę sieciową `--offline-after-ready` uniemożliwiającą pobieranie kafelków podczas renderingu.

---

## 2. Wyniki pomiarów bazowych (Baseline)

### 2.1. Zestawienie sumaryczne

| Metryka | Krótki (300 klatek) | Długi (900 klatek) — Sustained | Długi (900 klatek) — Cold Run 1 |
| :--- | :---: | :---: | :---: |
| **Plik wynikowy MP4** | 51.43 MB | 153.92 MB | 153.92 MB |
| **Rozdzielczość / Kodek** | 3840×2160 / HEVC Main 10 | 3840×2160 / HEVC Main 10 | 3840×2160 / HEVC Main 10 |
| **Audio** | AAC stereo (live mux) | AAC stereo (live mux) | AAC stereo (live mux) |
| **Rotacja wideo** | -180.0° (canonical) | -180.0° (canonical) | -180.0° (canonical) |
| **Liczba pełnych remuksowań** | 0 | 0 | 0 |
| **Próby sieciowe w eksporcie** | 0 | 0 | 0 |
| **Czas do HUD_READY** | **3.69 s** | **17.55 s** | 28.02 s |
| **First Frame Latency** | **0.97 s** | **1.24 s** | 1.84 s |
| **Czas pętli renderowania** | **10.67 s** | **38.80 s** | 70.06 s |
| **Czas finalizacji MP4 / drain** | **0.43 s** | **0.29 s** | 0.37 s |
| **Całkowity czas procesu (GUI harness)** | **21.41 s** | **64.67 s** | 110.72 s |
| **Pure Render FPS (pętla)** | **28.12 FPS** | **23.19 FPS** | 12.85 FPS |
| **User Effective FPS (pipeline)** | **26.08 FPS** | **22.68 FPS** | 12.67 FPS |
| **Effective FPS (od kliknięcia start)** | **25.02 FPS** | **22.12 FPS** | 12.42 FPS |

---

## 3. Profilowanie okienkowe FPS (Okna po 100 klatek)

Pomiary chwilowego FPS rejestrowane w dyskretnych oknach co 100 wyrenderowanych klatek:

### Krótki materiał (300 klatek):
- **Klatki 0 → 100:** `22.75 FPS` (dt = 4.395 s; uwzględnia 0.97s rozruchu sprzętowego)
- **Klatki 100 → 200:** `32.28 FPS` (dt = 3.098 s)
- **Klatki 200 → 300:** `29.87 FPS` (dt = 3.348 s)

### Długi materiał (900 klatek, Sustained Run):
- **Klatki 0 → 100:** `16.54 FPS` (dt = 6.044 s; uwzględnia 1.24s rozruchu sprzętowego)
- **Klatki 100 → 200:** `23.63 FPS` (dt = 4.232 s)
- **Klatki 200 → 300:** `23.88 FPS` (dt = 4.187 s)
- **Klatki 300 → 400:** `24.08 FPS` (dt = 4.152 s)
- **Klatki 400 → 500:** `24.62 FPS` (dt = 4.062 s)
- **Klatki 500 → 600:** `24.99 FPS` (dt = 4.002 s)
- **Klatki 600 → 700:** `24.10 FPS` (dt = 4.149 s)
- **Klatki 700 → 800:** `23.62 FPS` (dt = 4.234 s)
- **Klatki 800 → 900:** `24.38 FPS` (dt = 4.101 s)

```
Wykres FPS w kolejnych oknach 100 klatek (Długi materiał 900 klatek):

FPS
35 |
30 |
25 |         23.6   23.9   24.1   24.6   25.0   24.1   23.6   24.4
20 |         ┌───┐  ┌───┐  ┌───┐  ┌───┐  ┌───┐  ┌───┐  ┌───┐  ┌───┐
15 |  16.5   │   │  │   │  │   │  │   │  │   │  │   │  │   │  │   │
10 |  ┌───┐  │   │  │   │  │   │  │   │  │   │  │   │  │   │  │   │
 5 |  │   │  │   │  │   │  │   │  │   │  │   │  │   │  │   │  │   │
 0 └──┴───┴──┴───┴──┴───┴──┴───┴──┴───┴──┴───┴──┴───┴──┴───┴──┴───┴──
     0-100  100-200 200-300 300-400 400-500 500-600 600-700 700-800 800-900
```

> [!NOTE]
> Po fazie początkowej (klatki 0–100, gdzie narzut rozruchu enkodera i alokacji D3D11 wynosi 1.24 s), tempo kodowania jest **idealnie stabilne i wynosi 23.6–25.0 FPS**. Na dystansie 800 klatek nie występuje żadna degradacja termiczna, pamięciowa ani spadek wydajności.

---

## 4. Szczegółowe rozbicie kosztów etapów (Stage Breakdown)

Zmierzone czasy jednostkowe poszczególnych komponentów natywnego potoku C / D3D11:

| Etap potoku | Krótki (300 kl.) [ms/klatkę] | Długi (900 kl.) [ms/klatkę] | Wnioski |
| :--- | :---: | :---: | :--- |
| **Demuxer (MP4 container read)** | 0.191 ms | 0.232 ms | Znikomy koszt (< 0.3 ms). Dysk NVMe i parser MP4 bez opóźnień. |
| **Dekoder HW D3D11VA HEVC** | 3.658 ms | 3.413 ms | Sprzętowy dekoder Intel przetwarza 4K HEVC z przepustowością **~280 FPS**. Brak wąskiego gardła. |
| **Oczekiwanie na HUD (Consumer wait)** | 2.748 ms | 1.280 ms | Procesy robocze HUD (IPC shared memory) wyprzedzają koder; głodzenie = 0%. |
| **Upload HUD do tekstury GPU** | 4.010 ms | 3.538 ms | Tryb `MULTIRECT_UPLOAD` przesyła tylko brudne prostokąty (~6.0 MB/klatkę). |
| **D3D11 VideoProcessor Blt** | 1.083 ms | 1.656 ms | Kompozycja GPU (wideo źródłowe + nakładka HUD) w czasie < 1.7 ms. |
| **Kopiowanie GPU DMA** | 0.251 ms | 0.284 ms | Szybkie kopiowanie zasobów w pamięci VRAM (< 0.3 ms). |
| **Kopie CPU $\leftrightarrow$ GPU (Wideo)** | **0** | **0** | Zero niepotrzebnych transferów CPU/GPU w ścieżce wideo! |
| **Zgłoszenie do kodera (Encode submit)** | 0.083 ms | 0.119 ms | Asynchroniczne wywołanie `MFXVideoENCODE_EncodeFrameAsync`. |
| **Synchronizacja enkodera (Encode sync)** | **31.747 ms** | **41.484 ms** | **GŁÓWNE WĄSKIE GARDŁO.** Czas oczekiwania na zwolnienie slotu w kolejce sprzętowej QSV. |
| *w tym: Encoder Slot Wait* | *24.622 ms* | *33.853 ms* | *Oczekiwanie na zwolnienie najstarszej powierzchni roboczej przez enkoder.* |
| **Zapis strumienia (Bitstream write)** | 0.080 ms | 0.108 ms | Pobranie zakodowanego pakietu NAL z pamięci i zapis do kontenera. |
| **Finalizacja MP4 / opróżnienie bufora** | 427.9 ms (łącznie) | 285.5 ms (łącznie) | Zamknięcie kontenera, zapis moov atom, brak remuksowania. |
| **Live mux audio** | 0.000 ms (dodatkowo) | 0.000 ms (dodatkowo) | Pakiety AAC przeplatane na bieżąco w czasie rzeczywistym. |

---

## 5. Zużycie zasobów systemowych

| Zasób | Krótki (300 klatek) | Długi (900 klatek) |
| :--- | :---: | :---: |
| **CPU (Średnie / Szczyt)** | 25.89% / 60.80% | 33.65% / 87.40% |
| **RAM (Średnie / Szczyt)** | 12.14 GB / 14.21 GB | 12.86 GB / 14.83 GB (stabilne, brak wycieków) |
| **Odczyt dysku (Średni / Szczyt)** | 4.24 MB/s / 63.57 MB/s | 9.76 MB/s / 448.29 MB/s |
| **Zapis dysku (Średni / Szczyt)** | 3.34 MB/s / 49.47 MB/s | 7.61 MB/s / 523.27 MB/s |
| **Moc SoC Intel (RAPL / Level Zero)** | Średnia: **26.01 W** (max 44.5 W) | Średnia: **14.18 W** (max 20.3 W) |

---

## 6. Odpowiedzi na pytania diagnostyczne (Zadanie 3)

### 1. Czy FPS rośnie po fazie rozruchu?
**TAK.**
- Na krótkim materiale: okno 0–100 wynosi **22.75 FPS**, a kolejne okna osiągają **32.28 FPS** i **29.87 FPS** (wzrost o **~35–40%**).
- Na długim materiale: okno 0–100 wynosi **16.54 FPS**, a kolejne okna natychmiast stabilizują się na poziomie **23.62–24.99 FPS** (wzrost o **~45%**).
- Przyczyną niższego FPS w pierwszym oknie jest jednorazowy koszt rozruchu potoku sprzętowego (**First Frame Latency: 0.97–1.24 s**), na który składają się: inicjalizacja urządzenia D3D11, alokacja 28 powierzchni dekodera i 8 powierzchni enkodera, kompilacja shaderów oraz wstępne zapełnienie asynchronicznego bufora IPC.

### 2. Czy długi eksport zwalnia w czasie?
**NIE (w warunkach przygotowanego projektu i cache).**
- Przy gotowych kafelkach i ustabilizowanej synchronizacji FPS w oknach 100–900 klatek jest płaski: `23.63 -> 23.88 -> 24.08 -> 24.62 -> 24.99 -> 24.10 -> 23.62 -> 24.38 FPS`.
- Zaobserwowany na pierwszym „zimnym” uruchomieniu spadek w klatkach 200–400 (do 3.6 FPS) wynikał z:
  1. Pobierania 28 brakujących kafelków mapy Esri w tle przed wejściem w tryb offline,
  2. Równoczesnego zapisu i przebudowy struktury SQLite w locie,
  3. Gwałtownego skoku aktywności systemowej I/O (szczyt zapisu dysku 696 MB/s, 100% obciążenia CPU spowodowane skanowaniem procesu przez antywirus/indeksator podczas równoległego zapisu bazy i odczytu 10 GB wideo).
- Po umieszczeniu kafelków w cache i ustabilizowaniu I/O, zjawisko w 100% ustępuje.

### 3. Gdzie leży wąskie gardło: dekoder, HUD, QSV, synchronizacja, pamięć czy dysk?
- **Dekoder:** NIE. Sprzętowy dekoder D3D11VA HEVC potrzebuje zaledwie 3.4 ms na klatkę (przepustowość ~280 FPS).
- **HUD:** NIE. `avg_hud_wait_ms` wynosi 1.28–2.75 ms. Procesy robocze renderują elementy HUD w wyprzedzeniu.
- **Pamięć i Dysk:** NIE. RAM stabilny (~12.8 GB), strumień zapisu to ~5–8 MB/s, brak wycieków pamięci.
- **WĄSKIM GARDŁEM JEST SPRZĘTOWY ENKODER INTEL QSV (`encode_sync_ms_per_frame` = 31.7–41.5 ms):**
  W układzie Intel Iris Xe (SoC 15–28W) blok kodera HEVC Main10 przy rozdzielczości 4K i profilu `balanced` (TargetUsage=4) osiąga fizyczny limit sprzętowy rzędu **24–32 FPS**. Pipeline spędza ponad 80% czasu w stanie `encoder_slot_wait` (33.8 ms), czekając na zwolnienie slotu w pierścieniu asynchronicznym MediaSDK/oneVPL.

### 4. Czy mapa generuje koszt podczas każdej klatki?
**NIE wpływa negatywnie na czas klatki kodera.**
Kafelki mapy są pobierane z cache SQLite/pamięci i obracane (`track_up`) w procesach pomocniczych HUD workerów. Ponieważ czas generowania klatki HUD przez dedykowane procesy robocze jest krótszy niż czas kodowania QSV na GPU, czas oczekiwania na klatkę HUD wynosi zaledwie 1.28 ms.

### 5. Czy występują niepotrzebne kopiowania CPU/GPU?
**NIE.**
- `decode_to_vp_cpu_copies`: 0
- `decode_to_vp_gpu_copies`: 0
- `vp_to_encoder_cpu_copies`: 0
- `vp_to_encoder_gpu_copies`: 300 / 900 (kopiowanie VRAM-to-VRAM `CopyResource` na GPU ze względu na fallback widoku wyjściowego VideoProcessora, trwające zaledwie 0.28 ms).

---

## 7. Wprowadzone usprawnienia i zabezpieczenia (Zadanie 4)

W toku analizy zidentyfikowano i wyeliminowano lokalny błąd wyścigu asynchronicznej synchronizacji telemetrii:
1. **Ochrona przed wyścigiem `_sync_worker` (SmartSync):**
   - **Problem:** W długich projektach wątek `_sync_worker` kończył kalkulację SmartSync po wstępnej ocenie gotowości, co modyfikowało `telemetry_sync_offset_s` w trakcie uruchamiania renderingu i powodowało błąd `HUDNotReady: inna synchronizacja telemetrii`.
   - **Poprawka:** Dodano weryfikację `_sync_worker.is_alive()` do funkcji `_background_preparation_done()` w [application.py](file:///C:/_DEV/SportCamHUD-generic/src/gui/qt/application.py). Koder Intel startuje dopiero wtedy, gdy SmartSync całkowicie zakończy wyliczanie przesunięcia.
2. **Telemetria etapów potoku natywnego:**
   - W [intel_native_exporter.py](file:///C:/_DEV/SportCamHUD-generic/src/ffmpeg/intel_native_exporter.py) wzbogacono słownik `_last_intel_export_stats` o bezpośrednie liczniki czasu etapów C (`demux_ms_per_frame`, `decode_ms_per_frame`, `hud_upload_ms_per_frame`, `encode_sync_ms_per_frame`, `encoder_slot_wait_ms_per_frame`, `first_frame_latency_s`).
   - W [application.py](file:///C:/_DEV/SportCamHUD-generic/src/gui/qt/application.py) dodano śledzenie okienkowego FPS co 100 klatek w strukturze `window_fps_100`.

---

## 8. Plan dalszej optymalizacji (ze szacowanym potencjałem)

W oparciu o ustalone wąskie gardła, potencjalne kierunki optymalizacji to:

1. **Preset jakości enkodera QSV (TargetUsage):**
   - Aktualnie: `balanced` (TargetUsage=4).
   - Opcja: Dodanie profilu `fast` (TargetUsage=5 lub 7).
   - **Szacowany potencjał:** Skrócenie czasu `encode_sync` o 25–40%, co pozwoliłoby podnieść FPS z ~24 FPS do ~32–38 FPS na procesorach Iris Xe przy minimalnym spadku kompresji.
2. **Głębokość kolejki asynchronicznej (`TELEM_INTEL_MFX_ASYNC_DEPTH`):**
   - Aktualnie: `async_depth = 4`, `max_pending = 8`.
   - **Szacowany potencjał:** Zwiększenie do `async_depth = 8`, `max_pending = 12` w celu lepszego zamaskowania fluktuacji czasu kodowania pojedynczych klatek I/P/B (szacowany zysk ~1–2 FPS).
3. **Eliminacja GPU DMA CopyResource (Direct VP Output View):**
   - Aktualnie: `CreateVideoProcessorOutputView` zwraca błąd hr=0x80070057 z powodu flagi bind dla tekstury enkodera, wymuszając `CopyResource` (0.28 ms / klatkę).
   - **Szacowany potencjał:** Bezpośrednie renderowanie z VP do tekstury współdzielonej ze sterownikiem QSV pozwoli zaoszczędzić ~0.28 ms na klatkę (zysk ~0.2 FPS i mniejsze zużycie przepustowości PCIe/VRAM).

---

## 9. Walidacja poprawności i regresja (Zadanie 5)

Wszystkie wygenerowane pliki MP4 zostały poddane pełnej walidacji technicznej:
- [x] FFmpeg exit code: 0
- [x] Wynik JSON: `success = True`
- [x] Strumień wideo: `hevc`, `3840x2160`, poprawna liczba klatek (300 i 900)
- [x] Rotacja wideo: `-180.0°` (zgodna z oryginałem GoPro)
- [x] Strumień audio: `aac` stereo, `live_mux = True`, `remux_count = 0`
- [x] Brak pobierania kafelków w trakcie kodowania (`network_attempts = 0`)
- [x] Poprawność pierwszej i ostatniej klatki potwierdzona ekstrakcją PNG (> 15 MB każda)
- [x] Integralność produkcyjnej bazy SQLite: `PRAGMA integrity_check = ok`, liczba kafelków bez zmian (94/94)
- [x] **Testy regresji:** **244 / 244 testów PASS** (100%)
- [x] **Testy bezpieczeństwa Socket/SSL:** **12 / 12 testów PASS** (100%)

---

## 10. Podsumowanie

| Scenariusz | Pure Render FPS | User Effective FPS | Total Wall FPS | Stabilność | Status |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Krótki 4K (300 klatek)** | **28.12 FPS** | **26.08 FPS** | **25.02 FPS** | Płaska (~30–32 FPS po rozruchu) | **PASS** |
| **Długi 4K (900 klatek)** | **23.19 FPS** | **22.68 FPS** | **22.12 FPS** | Płaska (~23.6–25.0 FPS po rozruchu) | **PASS** |
| **Regresja projektu** | **244 / 244 PASS** | - | - | 100% zgodności | **PASS** |
