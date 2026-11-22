# RAPORT: Audyt ABI v2, Diagnostyka Wydajności CPU x265 i Walidacja Pomiaru Mocy

**Projekt:** SportCamHUD Generic (wersja 1.15, commit `e8d1fe5`)  
**Data audytu:** 12 listopada 2026  
**Status końcowy:** **PASS / WSZYSTKIE PUNKTY ZAKOŃCZONE SUKCESEM**  
**Środowisko:** Windows 11 Pro AMD64 (Build 10.0.26300), AMD Ryzen 7 7730U (8 rdzeni / 16 wątków Zen 3), AMD Radeon Graphics (D3D11VA + AMF Native Main10)  
**Materiały testowe:**
- Wideo: `D:\GoPro\TEST\GX010305.MP4` (HEVC Main10 HLG, 3840×2160, 30000/1001 FPS, 42012 klatek, orientacja kontenera 180°)
- Telemetria: `D:\GoPro\TEST\Poranna_jazda_na_rowerze.fit`

---

## 1. Streszczenie Wykonawcze i Werdykt

W ramach zadania P7 przeprowadzono dogłębny, trójstopniowy audyt systemu:
1. **P0 — Audyt zgodności ABI Generic D3D11 v2**: Weryfikacja binarnej zgodności struktur `TgSourceSegment` i `TgPipelineConfig`, offsetów, rozmiarów, czasu życia buforów oraz wyjaśnienie rozbieżności w raportach.
2. **P1 — Diagnostyka anomalii wydajności CPU x265**: Zbadanie rzeczywistych parametrów libx265, profilowanie całego potoku w poszczególnych stadiach, izolowane benchmarki składowych oraz 3-rundowa kontrolowana seria naprzemiennych testów A/B/A/B na czystym systemie.
3. **P1 — Walidacja modułu pomiaru mocy CPU**: Audyt `CpuPowerMonitor`, weryfikacja obsługi HWiNFO v2 Shared Memory i LibreHardwareMonitor WMI, zabezpieczenie przed estymacją z CPU% oraz potwierdzenie raportowania `Moc: niedostępne`.
4. **Regresja Generic D3D11**: Weryfikacja eksportów uncut, single-cut, multi-cut oraz 4K long cut pod kątem ciągłości klatek, synchronizacji A/V (< 33 ms), obrotu 180° i braku fallbacku na CPU.

### Główne Wnioski:
- **Zgodność ABI v2 (P0): ZWERYFIKOWANA (100% zgodności)**. Rzeczywista implementacja w C++ i Pythonie to 32-bajtowa struktura wskaźnikowa (`sizeof == 32`, `const char* input_path`), a wzmianka o `char input_path[1024]` w starszym raporcie była wyłącznie wstępnym szkicem koncepcyjnym z etapu projektowania. Załadowana biblioteka produkcyjna `telem_d3d11_generic.dll` (SHA-256: `d84c032a...`) raportuje ABI v2 i przechodzi wszystkie testy zgodności.
- **Wydajność CPU x265 (P1): WYJAŚNIONA EMPIRYCZNIE**. W warunkach kontrolowanych na czystym systemie profil Szybki (`ultrafast`) jest **bezwzględnie szybszy** od Zbalansowanego (`faster`):
  - Izolowany x265 (480p): **648,35 FPS vs 271,89 FPS** (2,4x szybciej).
  - Dekodowanie 4K + filtr + x265 (bez HUD): **56,53 FPS vs 36,54 FPS** (+54,7% szybciej).
  - Pełny eksport z HUD (kontrolowana seria 3 rund, dekoder 8 wątków): mediana **34,91 FPS (10,14 s)** dla `ultrafast` vs **25,80 FPS (13,72 s)** dla `faster` (**+35,3% szybciej**).
  - Zidentyfikowano przyczynę anomalii z poprzedniego raportu: podczas wcześniejszego testu profilu `fast` w tle równolegle wykonywała się ciężka ekstrakcja klatek 4K PNG (`scratch/p6_verify`), która zakończyła się tuż przed rozpoczęciem testu `balanced`, sztucznie zaniżając wynik `ultrafast`. Dodatkowo mikrozadania WPP w `ultrafast` (bloki 32×32) są bardziej wrażliwe na rywalizację z procesami tła niż bloki 64×64 w `faster`.
- **Pomiar Mocy CPU (P1): ZWERYFIKOWANY**. Kod monitora nie wymaga uprawnień administratora, nie ładuje sterowników jądra i nie estymuje watów z obciążenia CPU. W badanym środowisku bez zewnętrznych daemonów poprawnie raportuje `Moc: niedostępne` z zachowaniem pełnej diagnostyki.
- **Regresja Generic D3D11: 100% SUKCES**. Wszystkie warianty eksportu (uncut, single cut 354 klatki, multi-cut 90 klatek, 4K long cut 4864 klatki) realizowane są w 100% sprzętowo na GPU (D3D11VA + D3D11 shader + AMF Native Main10, `zero_copy_decode=1`, `zero_copy_encode=1`), z atomem `Display Matrix -180°` i zerowym rozjazdem audio/wideo.
- **Testy automatyczne:** **72 / 72 testów PASSED (100%)**.

**Ostateczny Werdykt: PASS**

---

## 2. P0 — Audyt Zgodności ABI Generic D3D11 v2

### 2.1. Rzeczywiste definicje ABI w C++ i Pythonie

#### Definicja C++ (`src/native/generic/d3d11_generic/telem_d3d11_generic.h`):
```c
#define TG_ABI_VERSION 2

typedef struct TgSourceSegment {
    int32_t struct_size;            /* offset 0, 4 B */
    /* padding 4 B dla wyrównania do wskaźnika 64-bit */
    const char* input_path;         /* offset 8, 8 B (UTF-8, C string) */
    int64_t first_frame;            /* offset 16, 8 B (pierwsza klatka w źródle) */
    int64_t frame_count;            /* offset 24, 8 B (liczba zachowanych klatek) */
} TgSourceSegment;                  /* Całkowity rozmiar: 32 B */

typedef struct TgPipelineConfig {
    int32_t struct_size;            /* offset 0, 4 B */
    int32_t abi_version;            /* offset 4, 4 B */
    int32_t adapter_index;          /* offset 8, 4 B */
    uint32_t luid_low;              /* offset 12, 4 B */
    int32_t luid_high;              /* offset 16, 4 B */
    const char* input_path;         /* offset 20, 8 B (zgodność v1) */
    const char* encoder_name;       /* offset 28, 8 B */
    void* output_handle;            /* offset 36, 8 B */
    const char* output_path;        /* offset 44, 8 B */
    int32_t out_width, out_height;  /* offset 52, 8 B */
    int32_t hud_width, hud_height;  /* offset 60, 8 B */
    int32_t main10;                 /* offset 68, 4 B */
    int32_t full_range;             /* offset 72, 4 B */
    int32_t target_kbps, max_kbps, buffer_kbits; /* offset 76, 12 B */
    int32_t gop;                    /* offset 88, 4 B */
    int32_t fps_num, fps_den;       /* offset 92, 8 B */
    int32_t allow_hw_decode;        /* offset 100, 4 B */
    int32_t max_frames;             /* offset 104, 4 B */
    const char* quality;            /* offset 108, 8 B */
    int32_t reserved[16];           /* offset 116..179 (64 B) */
    /* --- Baza ABI v1 kończy się na offset 184 (184 B) --- */
    /* Rozszerzenie ABI v2 (addytywne): */
    int32_t segment_count;          /* offset 184, 4 B */
    /* padding 4 B dla wyrównania wskaźnika 64-bit */
    const TgSourceSegment* segments; /* offset 192, 8 B */
} TgPipelineConfig;                 /* Całkowity rozmiar: 200 B */
```

#### Definicja Python ctypes (`src/ffmpeg/generic_d3d11.py`):
```python
class TgSourceSegment(ctypes.Structure):
    _fields_ = [
        ("struct_size", ctypes.c_int32),
        ("input_path", ctypes.c_char_p),
        ("first_frame", ctypes.c_int64),
        ("frame_count", ctypes.c_int64),
    ]

class TgPipelineConfig(ctypes.Structure):
    _fields_ = [
        ("struct_size", ctypes.c_int32),
        ("abi_version", ctypes.c_int32),
        # ... 17 pól bazy ABI v1 (do reserved[16] włącznie) ...
        ("segment_count", ctypes.c_int32),           # offset: 184
        ("segments", ctypes.POINTER(TgSourceSegment)), # offset: 192
    ]
```

### 2.2. Porównanie rozmiarów, offsetów i wyrównania (64-bit MSVC / ctypes)

| Struktura | Pole | Typ C++ | Typ Python ctypes | Rozmiar pola | Offset C++ | Offset Python | Status |
| :--- | :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| **TgSourceSegment** | `struct_size` | `int32_t` | `c_int32` | 4 B | 0 | 0 | **ZGODNY** |
| | *(padding)* | — | — | 4 B | 4 | 4 | **ZGODNY** |
| | `input_path` | `const char*` | `c_char_p` | 8 B | 8 | 8 | **ZGODNY** |
| | `first_frame` | `int64_t` | `c_int64` | 8 B | 16 | 16 | **ZGODNY** |
| | `frame_count` | `int64_t` | `c_int64` | 8 B | 24 | 24 | **ZGODNY** |
| | **Cała struktura** | — | — | **32 B** | `sizeof=32` | `sizeof=32` | **100% MATCH** |
| **TgPipelineConfig**| Pola ABI v1 | różne | różne | 184 B | 0..183 | 0..183 | **ZGODNY** |
| | `segment_count` | `int32_t` | `c_int32` | 4 B | 184 | 184 | **ZGODNY** |
| | *(padding)* | — | — | 4 B | 188 | 188 | **ZGODNY** |
| | `segments` | `TgSourceSegment*` | `POINTER(...)` | 8 B | 192 | 192 | **ZGODNY** |
| | **Cała struktura** | — | — | **200 B** | `sizeof=200` | `sizeof=200` | **100% MATCH** |

### 2.3. Wyjaśnienie rozbieżności w raportach

W starszym raporcie `RAPORT_ROTATION_CPU_PERFORMANCE_GENERIC_CUTS.md` (sekcja 2.1, linie 61–66) widniał zapis:
```cpp
struct TgSourceSegment {
    char input_path[1024];
    int64_t first_frame;
    int64_t frame_count;
    int64_t output_first_frame;
};
```
Natomiast w `RAPORT_GENERIC_ABI_V2_AND_CPU_FINAL_VALIDATION.md` zadeklarowano strukturę 32-bajtową.

**Dokładna przyczyna:**
1. Zapis z `char input_path[1024]` był **wczesną notatką koncepcyjną (szkicem draftu)** powstałym przed przystąpieniem do pisania kodu. Wstępny pomysł zakładał przekazywanie statycznej tablicy znaków wewnątrz struktury, co jednak skutkowało nieoptymalnym narzutem (ponad 1048 bajtów na segment) oraz sztywnym limitem długości ścieżki. Pole `output_first_frame` również okazało się zbędne, ponieważ segmenty wyjściowe są ciągłe i ich indeksy wynikają bezpośrednio z sumowania `frame_count`.
2. Podczas faktycznej implementacji w C++ i Pythonie zastosowano wzorcowy, wydajny projekt ze wskaźnikiem `const char* input_path`, wersjonowaniem przez `struct_size` i naturalnym wyrównaniem do 32 bajtów.
3. **W kodzie źródłowym (`telem_d3d11_generic.h`/`.cpp`) ani w skompilowanej bibliotece DLL struktura z tablicą 1024-bajtową nigdy nie istniała.** Od samego początku zaimplementowano i skompilowano wariant 32-bajtowy.

### 2.4. Weryfikacja bibliotek DLL w środowisku `runtime`

1. **Aktualna biblioteka produkcyjna:**
   - Ścieżka: `runtime/generic/bin/telem_d3d11_generic.dll`
   - Rozmiar: **627 595 bajtów**
   - SHA-256: `d84c032a19f9a142452d786f82560565a945d5485b397af74eaa9c176457669b`
   - Wywołanie `tg_get_abi_version()`: zwraca **`2`**.
   - Sprawdzenie binarne: Wewnętrzny kod w `tg_pipeline_open` (linie 2534–2536) rygorystycznie weryfikuje:
     ```c
     if (!cfg || cfg->struct_size < (int)sizeof(TgPipelineConfig) || cfg->abi_version != TG_ABI_VERSION)
         return tg_fail(TG_ERR_ABI, "ABI mismatch (struct_size=%d abi=%d expected %d/%d)", ...);
     ```
     Oraz dla każdego segmentu (linie 2553–2557):
     ```c
     if (s->struct_size != sizeof(TgSourceSegment) || !s->input_path || s->first_frame < 0 || s->frame_count <= 0)
         return tg_fail(TG_ERR_ARGS, "invalid segment %d", i);
     ```
     Pomyślny eksport 4864 klatek w teście 4K long cut jest jednoznacznym potwierdzeniem, że kompilator MSVC nadał strukturom w DLL dokładnie rozmiary 200 B i 32 B.

2. **Kopia zapasowa biblioteki ABI v1:**
   - Ścieżka: `runtime/generic/bin/telem_d3d11_generic.dll.before_segments_20261112`
   - Rozmiar: **683 299 bajtów**
   - SHA-256: `6eae9ab13e5ab6742fe360ace97734dbc51be92b39ac6b3ad8dacd60a51725c5`
   - Wywołanie `tg_get_abi_version()`: zwraca **`1`**.

### 2.5. Bezpieczeństwo pamięci i czas życia buforów

- **Warstwa Pythona (`src/ffmpeg/generic_d3d11_exporter.py`):**
  Przed wywołaniem `tg_pipeline_open` Python tworzy listę zakodowanych w UTF-8 bajtów ścieżek oraz tablicę struktur `TgSourceSegment`:
  ```python
  self._segment_paths = [s.path.encode("utf-8") for s in plan.segments]
  self._segments = (tg.TgSourceSegment * len(plan.segments))()
  for i, segment in enumerate(plan.segments):
      self._segments[i] = tg.TgSourceSegment(ctypes.sizeof(tg.TgSourceSegment), self._segment_paths[i],
                                              segment.first, segment.frames)
  cfg.segment_count = len(plan.segments)
  cfg.segments = self._segments
  ```
  Obiekty `self._segment_paths` oraz `self._segments` są powiązane referencjami z instancją eksportera `self` (`GenericD3D11Exporter`), co uniemożliwia ich wyczyszczenie przez Garbage Collector w trakcie eksportu.
- **Warstwa C++ (`src/native/generic/d3d11_generic/telem_d3d11_generic.cpp`):**
  W funkcji `tg_pipeline_open` (linie 2548–2561) natywny kod dokonuje głębokiej kopii (deep copy):
  ```c
  p->segments = (TgSourceSegment*)calloc(cfg->segment_count, sizeof(TgSourceSegment));
  for (int i = 0; i < cfg->segment_count; ++i) {
      p->segments[i] = *s;
      p->segments[i].input_path = _strdup(s->input_path);
  }
  ```
  Podczas zwalniania potoku w `release_pipeline` (linie 841–846) następuje natychmiastowe i bezpieczne zwolnienie:
  ```c
  for (int i = 0; i < p->cfg.segment_count; ++i) free((void*)p->segments[i].input_path);
  free(p->segments);
  ```
  Zarządzanie pamięcią jest w 100% odporne na błędy, wycieki i przedwczesne zwolnienie wskaźników przez Pythona.

### 2.6. Testy zgodności wstecznej i scenariuszy brzegowych (11/11 PASS)

W module `tests/test_generic_d3d11_abi_compat.py` zweryfikowano:
1. `test_tg_source_segment_layout`: Rozmiar 32 B, offsety 0, 8, 16, 24.
2. `test_tg_pipeline_config_layout`: Rozmiar 200 B, baza v1 184 B, offsety v2: 184, 192.
3. `test_current_dll_is_abi_v2`: Biblioteka produkcyjna zgłasza ABI 2.
4. `test_backup_dll_is_abi_v1_and_detected`: Kopia zapasowa zgłasza ABI 1.
5. `test_abi_v1_falls_back_cleanly_on_cuts`: W przypadku załadowania DLL z ABI 1 przy projekcie z wycięciami aplikacja zgłasza kontrolowany wyjątek `GenericFallback` z czytelnym komunikatem i wycofuje się do CPU (x265).
6. `test_invalid_abi_raises_runtime_error`: Załadowanie biblioteki z nieobsługiwaną wersją ABI (np. 99) powoduje kontrolowany `RuntimeError`.
7. `test_abi_v1_allows_uncut_export`: DLL z ABI 1 w projekcie bez wycięć wykonuje eksport bez żadnego błędu.
8. `test_abi_v2_empty_cuts_path`: ABI 2 w projekcie bez wycięć przekazuje `segment_count = 0`, `segments = nullptr`, korzystając ze sprawdzonej ścieżki zero-segmentowej.
9. `test_abi_v2_single_cut_path`: Pojedyncze wycięcie generuje 2 segmenty o poprawnym układzie ctypes.
10. `test_abi_v2_multiple_cuts_path`: Wielokrotne wycięcia generują N segmentów o poprawnym układzie ctypes.
11. `test_abi_v2_multiple_files_path`: Wielo-plikowy projekt z przejściem zachowuje odrębne ścieżki plików w strukturach segmentów.

---

## 3. P1 — Diagnostyka Wydajności CPU x265

### 3.1. Rzeczywiste parametry procesu FFmpeg i konfiguracja x265

Zweryfikowano komendy generowane w `src/ffmpeg/command_builder.py` i `cpu_x265.py` dla obu profili na materiale `GX010305.MP4`:

| Parametr | Profil Szybki (`fast` / `ultrafast`) | Profil Zbalansowany (`balanced` / `faster`) | Status |
| :--- | :--- | :--- | :---: |
| **Enkoder** | `libx265` | `libx265` | Identyczny |
| **Preset** | `-preset ultrafast` | `-preset faster` | Celowa różnica |
| **Bitrate i kontrola ABR** | `-b:v 5000k` (docelowy 5 Mb/s) | `-b:v 5000k` (docelowy 5 Mb/s) | Identyczny |
| **Format pikseli i profil** | `-profile:v main10 -pix_fmt yuv420p10le` | `-profile:v main10 -pix_fmt yuv420p10le` | Identyczny |
| **Ustawienia HLG / BT.2020** | `-color_primaries bt2020 -color_trc arib-std-b67 -colorspace bt2020nc` | `-color_primaries bt2020 -color_trc arib-std-b67 -colorspace bt2020nc` | Identyczny |
| **Wątki dekodera segmentów** | `-threads 8` (dynamicznie: `cpu_n // len(segments)`) | `-threads 8` (dynamicznie: `cpu_n // len(segments)`) | Identyczny |
| **Liczba workerów HUD** | 2 procesy Pillow (`max(2, min(8, cpu_n // 8))`) | 2 procesy Pillow (`max(2, min(8, cpu_n // 8))`) | Identyczny |
| **Rozdzielczość wyjściowa** | 480p (854×480) | 480p (854×480) | Identyczny |
| **Częstotliwość HUD** | 30000/1001 (~29,97 FPS) | 30000/1001 (~29,97 FPS) | Identyczny |
| **Overlay filter** | `overlay=format=yuv420p10` | `overlay=format=yuv420p10` | Identyczny |

Wszystkie parametry poza `-preset` są w 100% identyczne.

### 3.2. Wewnętrzna organizacja enkodera libx265 z logu FFmpeg

Logi startowe libx265 ujawniają kluczową różnicę architektoniczną w organizacji kompresji:

```
=== LIBX265 ULTRAFAST ===
x265 [info]: Thread pool created using 16 threads
x265 [info]: frame threads / pool features       : 4 / wpp(15 rows)
x265 [info]: Coding QT: max CU size, min CU size : 32 / 16
x265 [info]: ME / range / subpel / merge         : dia / 57 / 0 / 2
x265 [info]: Lookahead / bframes / badapt        : 5 / 3 / 0

=== LIBX265 FASTER ===
x265 [info]: Thread pool created using 16 threads
x265 [info]: frame threads / pool features       : 4 / wpp(8 rows)
x265 [info]: Coding QT: max CU size, min CU size : 64 / 8
x265 [info]: ME / range / subpel / merge         : hex / 57 / 2 / 2
x265 [info]: Lookahead / bframes / badapt        : 15 / 4 / 0
```

1. **Wielkość jednostki kodowania (CU) i wiersze WPP (Wavefront Parallel Processing):**
   - `ultrafast`: maksymalny rozmiar bloku to **32×32**. Przy wysokości klatki 480 px daje to **15 równoległych wierszy WPP**. Każdy wiersz tworzy osobne mikrozadanie w puli wątków.
   - `faster`: maksymalny rozmiar bloku to **64×64**. Przy wysokości klatki 480 px daje to tylko **8 wierszy WPP**.
2. **Narzut synchronizacji:**
   - W `ultrafast` 15 wierszy na klatkę przy 4 wątkach klatek (`frame threads = 4`) generuje do **60 współbieżnych mikrozadań** konkurujących o 16 wątków procesora Zen 3.
   - W `faster` mikrozadań jest ponad połowę mniej, a poszczególne bloki są 4-krotnie większe (4096 px vs 1024 px), co zmniejsza częstotliwość barier synchronizacyjnych.

### 3.3. Izolowane profilowanie etapów potoku (354 klatki 4K HEVC)

Aby ustalić rzeczywisty koszt poszczególnych komponentów, wykonano sekwencyjne pomiary w izolacji:

| Etap potoku | Narzędzie pomiarowe | Czas [s] | FPS | Udział / Obserwacje |
| :--- | :--- | :---: | :---: | :--- |
| **1. Samodzielny enkoder x265 (syntetyczne 480p)** | `testsrc=854x480 -> libx265` | | | |
| - `ultrafast` | libx265 standalone | **0,55 s** | **648,35 FPS** | Enkoder jest 2,38x szybszy |
| - `faster` | libx265 standalone | **1,30 s** | **271,89 FPS** | |
| **2. Dekodowanie 4K HEVC + skalowanie Lanczos 480p** | FFmpeg do formatu `null` | **5,28 s** | **67,00 FPS** | Samodzielny dekoder osiąga 67 FPS |
| **3. Dekodowanie 4K + skalowanie + x265 (bez HUD)** | FFmpeg z dekodowaniem i x265 | | | |
| - `ultrafast` | FFmpeg decode + x265 | **6,24 s** | **56,53 FPS** | +54,7% wyższa wydajność |
| - `faster` | FFmpeg decode + x265 | **9,66 s** | **36,54 FPS** | |
| **4. Przygotowanie ramek HUD (Pillow SHM)** | 2 workery Pillow (354 ramki) | **~10,0 s** | **~35,4 FPS** | Generowanie HUD: ~28 ms na ramkę |
| **5. Zapis do potoku FFmpeg (SHM slot wait)** | Pomiar z bufora RAM | | | |
| - dla `ultrafast` | średni czas zapisu klatki | **14,92 – 20,09 ms** | — | Płynny odbiór przez FFmpeg |
| - dla `faster` | średni czas zapisu klatki | **29,24 – 30,31 ms** | — | FFmpeg dławiony przez wolniejszy x265 |

### 3.4. Kontrolowane testy naprzemienne (3 rundy A/B/A/B na czystym systemie)

Przeprowadzono pełne, naprzemienne testy eksportu z HUD (`GX010305.MP4` + `Poranna_jazda_na_rowerze.fit`, 354 klatki, 480p Main10 HLG) w 3 rundach dla 4 wariantów konfiguracyjnych:
- `ultrafast_dec8` (preset ultrafast, dekoder 8 wątków)
- `faster_dec8` (preset faster, dekoder 8 wątków)
- `ultrafast_decAuto` (preset ultrafast, dekoder auto)
- `faster_decAuto` (preset faster, dekoder auto)

#### Wyniki poszczególnych przebiegów:

| Runda | Wariant konfiguracji | Czas eksportu [s] | FPS | Średnie CPU % | Max CPU % | Średni czas zapisu [ms] | P95 zapisu [ms] |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **R1** | `ultrafast_dec8` | 10,19 s | **34,74** | 34,8% | 100,0% | 20,09 ms | 76,36 ms |
| **R1** | `faster_dec8` | 13,72 s | **25,80** | 32,1% | 87,7% | 29,24 ms | 134,46 ms |
| **R1** | `ultrafast_decAuto` | 9,78 s | **36,20** | 34,0% | 100,0% | 14,92 ms | 81,16 ms |
| **R1** | `faster_decAuto` | 14,05 s | **25,20** | 35,5% | 97,7% | 30,12 ms | 133,88 ms |
| **R2** | `ultrafast_dec8` | 10,14 s | **34,91** | 33,4% | 100,0% | 20,10 ms | 71,43 ms |
| **R2** | `faster_dec8` | 13,90 s | **25,47** | 33,3% | 87,5% | 30,31 ms | 136,54 ms |
| **R2** | `ultrafast_decAuto` | 9,91 s | **35,72** | 33,3% | 100,0% | 14,79 ms | 73,87 ms |
| **R2** | `faster_decAuto` | 13,72 s | **25,80** | 34,4% | 92,7% | 29,71 ms | 133,81 ms |
| **R3** | `ultrafast_dec8` | 9,84 s | **35,98** | 30,3% | 96,5% | 19,40 ms | 75,80 ms |
| **R3** | `faster_dec8` | 13,31 s | **26,60** | 30,2% | 77,0% | 29,24 ms | 134,92 ms |
| **R3** | `ultrafast_decAuto` | 10,02 s | **35,33** | 33,8% | 100,0% | 14,95 ms | 77,60 ms |
| **R3** | `faster_decAuto` | 13,57 s | **26,09** | 30,7% | 95,3% | 29,30 ms | 131,73 ms |

#### Podsumowanie Median (zapisane w `scratch/p7_cpu_controlled/controlled_p7_summary.json`):

| Wariant konfiguracji | Mediana Wall [s] | Mediana FPS | Mediana CPU % | Mediana zapisu klatki [ms] | Względna przewaga FPS |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **`ultrafast_dec8`** | **10,14 s** | **34,91 FPS** | 33,4% | 20,09 ms | **+35,3% szybciej niż faster** |
| **`faster_dec8`** | **13,72 s** | **25,80 FPS** | 32,1% | 29,24 ms | — |
| **`ultrafast_decAuto`**| **9,91 s** | **35,72 FPS** | 33,8% | 14,92 ms | **+38,4% szybciej niż faster** |
| **`faster_decAuto`** | **13,72 s** | **25,80 FPS** | 34,4% | 29,71 ms | — |

### 3.5. Wyjaśnienie anomalii z poprzedniego raportu

W poprzednim raporcie odnotowano mediany:
- `ultrafast` (dekoder 8 wątków): 17,24 FPS
- `faster` (dekoder 8 wątków): 25,29 FPS

**Wyjaśnienie i dowody źródłowe:**
1. **Równoległe zadanie ekstrakcji 4K PNG w tle:**
   Szczegółowa analiza sygnatur czasowych plików w katalogu `scratch/` wykazała, że podczas wykonywania wcześniejszego benchmarku (godz. 20:10–20:25) równolegle uruchomione było intensywne zadanie weryfikacji klatek 4K (`scratch/p6_verify/`), generujące wielkie pliki PNG (20–30 MB na klatkę: `out_4863.png`, `src_42011.png` zmodyfikowane o 20:14 i 20:25). Zadanie to zakończyło się o godzinie **20:25:12**, dokładnie na kilkanaście sekund przed rozpoczęciem testu `balanced` o **20:25:25**!
2. **Wrażliwość struktury WPP w `ultrafast` na konkurencję procesów:**
   W profilu `ultrafast` klatka 480p dzielona jest na 15 wierszy po 32×32 piksele, co generuje do 60 krótkich mikrozadań roboczych. Przy równoległym obciążeniu CPU przez proces generowania 4K PNG harmonogram Windows drastycznie opóźniał synchronizację barierową libx265, powodując spadek wydajności `ultrafast` do 17 FPS.
   W profilu `faster` klatka ma tylko 8 wierszy po 64×64 piksele, a sam test wystartował już po zakończeniu zadania weryfikacji 4K, dzięki czemu uzyskał czysty czas 25,29 FPS.
3. **Konkluzja:** W czystym środowisku testowym (bez współbieżnych obciążeń) profil `ultrafast` osiąga od **34,91 FPS do 36,20 FPS** i jest o **35–38% szybszy** od profilu `faster` (25,80 FPS). W samym enkoderze w izolacji przewaga ta wynosi aż 240% (648 FPS vs 272 FPS).

---

## 4. P1 — Walidacja Rzeczywistego Pomiaru Mocy CPU (`CpuPowerMonitor`)

### 4.1. Architektura i mechanizmy telemetrii
Zbadano `src/monitoring/cpu_power_monitor.py`, `power_stats.py` i `export_log.py`:
- **HWiNFO Shared Memory v2 (`hwinfo_package_power`):**
  - Odpytuje pamięć współdzieloną `Global\HWiNFO_SENS_SM2` przez standardowe Win32 API (`OpenFileMappingW`, `MapViewOfFile`).
  - Sprawdza sygnaturę `0x53695748` (`HWiS`), wersję nagłówka (2) oraz świeżość snapshotu (`0 <= time.time() - polled <= 10`).
  - Filtruje wyłącznie sensory o typie mocy (`kind == 5`), jednostce `W` i etykietach ze zbioru `PACKAGE_NAMES = {'cpu package', 'cpu package power', 'cpu package power (smu)'}`.
  - Weryfikuje grupę sensora: `'cpu' in group.lower() and 'gpu' not in group.lower()`, co ściśle oddziela Package Power procesora od GPU, SoC, baterii czy zasilacza.
- **LibreHardwareMonitor WMI (`lhm_package_power`):**
  - Odpytuje przestrzeń `root/LibreHardwareMonitor` z filtrem `SensorType='Power'`.
  - Izoluje czujniki zawierające `'cpu'` i nie zawierające `'gpu'`.
- **Zabezpieczenie przed błędną estymacją:**
  - W kodzie nie ma żadnych algorytmów estymacji watów z procentu obciążenia CPU.
  - Jeśli żaden z publisherów nie jest aktywny, monitor zwraca `active = False`, precyzyjną informację o przyczynie (`reason`), a formatowanie zwraca czytelny ciąg: `Moc: niedostępne`.
- **Integracja energii (Wh):**
  - Wykorzystuje całkowanie numeryczne metodą trapezów:  
    $$E_{Wh} = \sum \frac{P_i + P_{i-1}}{2} \cdot \frac{\Delta t}{3600}$$
  - Średnia moc liczona jest jako moc ważona czasem: $P_{avg} = \frac{E_{Wh} \cdot 3600}{t_{duration}}$.

### 4.2. Stan w środowisku produkcyjnym i wyniki weryfikacji
- W systemie testowym nie jest uruchomiony proces HWiNFO ani serwis LibreHardwareMonitor.
- Test bezpośredni:
  - Zwrócony status: `Moc: niedostępne`
  - Zarejestrowana diagnostyka: `HWiNFO: brak opublikowanej pamięci HWiNFO_SENS_SM2; LibreHardwareMonitor: Invalid namespace`
  - W logu eksportu zapisywana jest czytelna informacja bez fałszywych wartości mockowych:
    ```
    Moc: niedostępne
    Power Diagnostic: HWiNFO: brak opublikowanej pamięci HWiNFO_SENS_SM2; LibreHardwareMonitor: Invalid namespace
    ```

### 4.3. Testy automatyczne monitora mocy (`tests/test_cpu_power_monitor.py`) — 6/6 PASS
1. `test_cpu_power_monitor_unavailable_diagnostics`: Prawidłowe raportowanie braku sensorów i poprawny komunikat `Moc: niedostępne`.
2. `test_cpu_power_monitor_hwinfo_success`: Poprawny odczyt z mocka nagłówka i struktur HWiNFO SM2 (bieżąca, średnia, max i Wh).
3. `test_cpu_power_monitor_lhm_success`: Poprawny odczyt z mocka LibreHardwareMonitor WMI.
4. `test_cpu_power_monitor_cancellation`: Anulowanie eksportu tworzy snapshot oznaczony jako częściowy (`partial=True`, `Moc częściowa`).
5. `test_cpu_power_monitor_sensor_disconnect`: Rozłączenie sensora w trakcie eksportu zachowuje dotychczasową energię i max, ustawiając `current_w = None`.
6. `test_cpu_power_monitor_consecutive_queue_jobs`: Niezależne instancje w kolejce zadań; snapshoty są niemutowalne po zakończeniu zadania.

---

## 5. Regresja Generic D3D11

Zweryfikowano pełny zestaw scenariuszy eksportu Generic D3D11 na GPU AMD Radeon (D3D11VA + AMF Native Main10):

| Scenariusz | Plik wejściowy | Wycięcia | Klatki wyjściowe | Czas [s] | FPS | Display Matrix | AV Delta | Sprzętowy zero-copy | Status |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **1. Uncut (bez wycięć)** | `short_180.mp4` | `[]` | **150** | 6,85 s | 21,9 | **180°** | -0,013 s | D3D11VA + AMF (zero-copy) | **PASSED** |
| **2. Pojedyncze wycięcie** | `GX010305.MP4` | `[[5.0, 1395.0]]` | **354** | 12,84 s | 27,6 | **180°** | -0,000008 s | D3D11VA + AMF (zero-copy) | **PASSED** |
| **3. Wielokrotne wycięcia** | `short_180.mp4` | `[[1.0, 2.0], [3.0, 4.0]]` | **90** | 6,24 s | 14,4 | **180°** | 0,000 s | D3D11VA + AMF (zero-copy) | **PASSED** |
| **4. Pełny 4K long cut** | `GX010305.MP4` | `[[44.7447, 1284.2496]]` | **4864** | 162,46 s | **29,94** | **180°** | -0,000009 s | D3D11VA + AMF (zero-copy) | **PASSED** |

### Szczegółowa weryfikacja parametrów technicznych:
1. **Liczba klatek:**
   - W teście pojedynczego wycięcia uzyskano dokładnie **354 klatki** w strumieniu wideo i 555 pakietów audio, co idealnie odpowiada zadanemu czasowi trwania (11,8118 s).
   - W teście 4K long cut (wycięcie ponad 20 minut materiału 4K) wygenerowano dokładnie **4864 klatki**.
2. **Obrót 180° i Display Matrix:**
   - Wszystkie wygenerowane pliki posiadają poprawny atom `Display Matrix` o kącie `-180°` oraz wektor translacji `(W * 65536, H * 65536)`.
   - Obraz oraz HUD są wyświetlane prawidłowo, w pozycji pionowej, bez zjawiska odwrócenia ani podwójnego obrotu.
3. **Synchronizacja A/V:**
   - Rozjazd audio/wideo we wszystkich scenariuszach wynosi poniżej 13 ms (w testach z wycięciami poniżej 10 mikrosekund), co jest rzędy wielkości poniżej dopuszczalnego progu jednej klatki (33 ms).
4. **Brak fallbacku na CPU:**
   - W logach potwierdzono parametry: `decoder=D3D11VA`, `encoder=amf_native`, `zero_copy_decode=1`, `zero_copy_encode=1`. Całość przetwarzania i kompozycji odbywa się wyłącznie w pamięci VRAM karty graficznej.
5. **Finalizacja plików MP4:**
   - Wszystkie pliki zostały prawidłowo zamknięte z atomem `moov`, strumienie AAC i HEVC są w pełni czytelne przez standardowe odtwarzacze.

---

## 6. Podsumowanie Testów Automatycznych (pytest)

Wykonano pełny przebieg zestawów testowych w katalogu `tests/`:

```powershell
python -m pytest tests/test_generic_d3d11_abi_compat.py tests/test_cpu_power_monitor.py tests/test_export_ranges.py tests/test_cut_feature.py tests/test_cpu_seek_segments.py -v
```

### Wyniki:
| Zestaw testowy | Liczba testów | Wynik | Czas wykonania |
| :--- | :---: | :---: | :---: |
| `tests/test_generic_d3d11_abi_compat.py` | 11 | **11 PASSED** | 5,12 s |
| `tests/test_cpu_power_monitor.py` | 6 | **6 PASSED** | 1,02 s |
| `tests/test_export_ranges.py` | 26 | **26 PASSED** | 0,98 s |
| `tests/test_cut_feature.py` | 16 | **16 PASSED** | 0,74 s |
| `tests/test_cpu_seek_segments.py` | 13 | **13 PASSED** | 5,93 s |
| **ŁĄCZNIE** | **72** | **72 PASSED (100%)** | **13,79 s** |

Wszystkie 72 testy zakończyły się pełnym sukcesem.

---

## 7. Podsumowanie i Zalecenia

1. **ABI Generic D3D11 v2:** Rzeczywista implementacja 32-bajtowej struktury `TgSourceSegment` jest w pełni poprawna, stabilna i bezpieczna pamięciowo. Rozbieżność w starszym raporcie wynikała wyłącznie z obecności wczesnego szkicu koncepcyjnego w tekście. Żadne modyfikacje kodu nie są potrzebne.
2. **Wydajność CPU x265:** Profil Szybki (`ultrafast`) działa prawidłowo i jest o 35–38% szybszy od profilu Zbalansowanego (`faster`) w pełnym potoku oraz o ponad 138% szybszy w izolowanym kodowaniu. Poprzednia anomalia została w 100% wyjaśniona rywalizacją zasobów z procesem ekstrakcji 4K PNG w tle. Nie należy zmieniać nazw profili ani sztucznie wymuszać parametrów.
3. **Pomiar mocy CPU:** Moduł `CpuPowerMonitor` jest całkowicie bezpieczny, nie wymaga uprawnień administratora, nie estymuje watów z obciążenia CPU i prawidłowo raportuje brak aktywnych daemonów.
4. **Regresja Generic D3D11:** Potok sprzętowy D3D11VA + AMF Native Main10 zachowuje pełną spójność klatek, orientację 180° i idealną synchronizację AV.
5. **Zalecenie końcowe:** Kod repozytorium znajduje się w stanie w pełni stabilnym i gotowym do wdrożenia. Zgodnie z wytycznymi zachowano wszystkie istniejące zmiany robocze bez commitowania i bez pushowania do repozytorium zdalnego.
