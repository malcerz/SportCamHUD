# Raport: Diagnoza błędu kodowania AV1 w backendzie NVIDIA Native D3D11

Data: 2026-11-23  
Środowisko: Windows 11, GPU: NVIDIA GeForce RTX 5070 Ti (architektura Blackwell, sterownik 32.0.16.1088), SportCamHUD v1.15  
Katalogi projektu: `C:\_DEV\SportCamHUD-generic` oraz `C:\_DEV\SportCamHUD-generic_20261113`  
Status zadania: **DIAGNOZA ZAKOŃCZONA — BEZ ZMIAN W KODZIE (ZGODNIE ZE ZLECENIEM)**

---

## 1. Stan wejściowy i objawy problemu

Użytkownik uruchomił proces eksportu w aplikacji SportCamHUD z następującą konfiguracją:
- **Backend docelowy:** NVIDIA Native D3D11 (`Target Backend: NV`, `Encoder: nv`)
- **Kodek wideo:** AV1 (`Codec: AV1`)
- **Profil jakości / Preset:** P1 (`Profile / Preset: P1` — w GUI suwak "Szybki")
- **Rozdzielczość:** 3840×2160 (4K source) @ 29.970 FPS, HDR HLG (10-bit)
- **Plik źródłowy:** wideo 4K MP4 + telemetria FIT

### Komunikat błędu w GUI:
> **Błąd**  
> Proces zapisu wideo zakończył się błędem (kod 4294967274).  
> Lokalizacja: `<output_path>.tmp.mp4`  
> Log: `<output_path>.log`  
> Stan częściowego MP4: `partial_invalid`

### Zapis w pliku dziennika (`*.log`):
```text
Stream mapping:
  Stream #0:0 -> #0:0 (copy)
  Stream #1:1 -> #0:1 (copy)
[mp4 @ 000001d84b82ecc0] dimensions not set
[out#0/mp4 @ 000001d849a83400] Could not write header (incorrect codec parameters ?): Invalid argument
Conversion failed!
=== [EXPORT FAILURE DIAGNOSTICS] ===
stage: live_mux
error_code: FFMPEG_EXIT_4294967274
backend: nv (nvidia_backend=native_d3d11)
source_exception: FFmpeg exited with rc=4294967274. Stderr: ...
```

---

## 2. Szczegółowa diagnoza techniczna (Root Cause Analysis)

Analiza wykazała, że błąd składa się z trzech powiązanych ze sobą warstw: błędu konfiguracji w natywnej bibliotece C++, błędu w synchronizacji flagi zakończenia oraz maskowania przyczyny w warstwie Pythona.

### 2.1. Warstwa 1: Bezpośrednia przyczyna awarii procesu FFmpeg (kod 4294967274)

1. Kod wyjścia `4294967274` to w zapisie 32-bitowym unsigned `0xFFFFFFEA`, czyli signed `-22`. W bibliotekach FFmpeg jest to kod błędu `AVERROR(EINVAL)` (`Invalid argument`).
2. W kodzie źródłowym muxera MP4 w FFmpeg (`libavformat/movenc.c`):
   ```c
   if (!track->par->width || !track->par->height) {
       av_log(s, AV_LOG_ERROR, "dimensions not set\n");
       return AVERROR(EINVAL);
   }
   ```
3. FFmpeg uruchamiany jest z opcją `-f obu -i -`, oczekując surowego strumienia OBU (Open Bitstream Unit) AV1 na standardowym wejściu (potok anonimowy z natywnego procesu). Wymiary klatki (`width`, `height`) są w AV1 parsowane z jednostki **Sequence Header OBU**.
4. Ponieważ strona zapisu potoku została natychmiast zamknięta (zanim wysłano choćby 1 bajt danych wideo), demuxer OBU napotkał natychmiastowy EOF, nie odczytał nagłówka sekwencji, parametry strumienia pozostały zerowe, a muxer MP4 przerwał działanie z błędem `dimensions not set`.

### 2.2. Warstwa 2: Dlaczego natywny potok wideo został natychmiast zamknięty (0 bajtów)

W pliku źródłowym natywnej biblioteki NVIDIA:  
`src/native/nvidia/d3d11_nvenc_pipeline/src/d3d11_nvenc_pipeline.cpp`

Funkcja `FrameLoopThread` (wątek roboczy biblioteki `telem_nvenc_native.dll`) rozpoczyna działanie od zainicjowania sesji NVENC:
```cpp
if (!StartNvencSession()) {
    std::lock_guard<std::mutex> lock(m_progress_mutex);
    m_progress.error_code = -1;
    strcpy_s(m_progress.error_message, "StartNvencSession failed");
    m_is_active = false;
    m_is_finished = true;
    if (hOutputFile != INVALID_HANDLE_VALUE) {
        CloseHandle(hOutputFile); // <-- ZAMKNIĘCIE POTOKU DO FFMPEG
    }
    return;
}
```

Metoda `StartNvencSession()` wywołuje `ResolveEncoderProfile(...)`. W ciele tej funkcji (linie 1728–1745) znajduje się **jawna, sztywno zakodowana blokada profilu `AV1_FAST`**:
```cpp
if (codec == TELEM_CODEC_AV1) {
    outCodecGuid = NV_ENC_CODEC_AV1_GUID;
    outProfileGuid = NV_ENC_AV1_PROFILE_MAIN_GUID;
    if (qmode == TELEM_QUALITY_FAST) {
        printf("[RESOLVE ERROR] AV1_FAST profile is unsupported. Only AV1_QUALITY and AV1_MAX are supported.\n");
        return false; // <-- ODRZUCENIE INICJALIZACJI
    } else if (qmode == TELEM_QUALITY_QUALITY) {
        outPresetGuid = NV_ENC_PRESET_P5_GUID;
        outTuningInfo = NV_ENC_TUNING_INFO_HIGH_QUALITY;
        outRequiredRingSize = 32;
    } else if (qmode == TELEM_QUALITY_MAX) {
        outPresetGuid = NV_ENC_PRESET_P7_GUID;
        outTuningInfo = NV_ENC_TUNING_INFO_ULTRA_HIGH_QUALITY;
        outRequiredRingSize = 40;
    } else {
        printf("[RESOLVE ERROR] Unknown AV1 quality mode: %u\n", qmode);
        return false;
    }
}
```

Gdy użytkownik w GUI wybierze profil "Szybki" (preset `P1`):
1. `src/ffmpeg/nvidia_config.py::resolve_nvidia_profile("AV1", "P1")` zwraca profil `AV1_FAST`.
2. W słowniku `LOCKED_PROFILES["AV1_FAST"]` ustawione jest `"quality_mode": 0` (`TELEM_QMODE_FAST`).
3. Natywna biblioteka C++ sprawdza `qmode == TELEM_QUALITY_FAST`, drukuje komunikat:  
   `[RESOLVE ERROR] AV1_FAST profile is unsupported. Only AV1_QUALITY and AV1_MAX are supported.`  
   i zwraca `false`.
4. `StartNvencSession()` kończy się błędem, natychmiast zamykając `hOutputFile` do FFmpeg!

### 2.3. Warstwa 3: Maskowanie prawdziwego błędu w warstwie Pythona

1. **Niespójność flagi `is_finished` w C++:**
   W bloku błędu `StartNvencSession()` w C++ ustawiane jest `m_is_finished = true` (prywatna składowa klasy pipeline'u), ale **nie jest ustawiane** pole `m_progress.is_finished = 1` w strukturze `TelemProgressInfo` (struktura zwracana do Pythona przez `telem_nvenc_get_progress`).
2. **Warunek wyjścia z pętli w Pythonie:**
   W `src/ffmpeg/nvidia_native_exporter.py` (linia 3466):
   ```python
   if proc_mux.poll() is not None and not progress.is_finished:
       if proc_mux.returncode != 0:
           print(f"[NATIVE LOOP] FFmpeg muxer died unexpectedly with rc={proc_mux.returncode}!", flush=True)
       break
   ```
   Ponieważ `progress.is_finished` miało wartość `False`, a FFmpeg natychmiast zakończył pracę z kodem `4294967274`, Python wyszedł z pętli i natychmiast przeszedł do:
   ```python
   render_error = classify_mux_error(
       proc_mux.returncode,
       stderr_tail=stderr_tail,
       backend=f"NVIDIA_NATIVE_{profile_name}",
   )
   render_error.stage = "live_mux"
   raise render_error
   ```
3. Python w ogóle nie sprawdził `progress.error_code` (-1) ani `progress.error_message` (`StartNvencSession failed`), raportując awarię jako błąd etapu muxowania live, co całkowicie ukryło przed użytkownikiem fakt, że enkoder w DLL odmówił startu.

---

## 3. Weryfikacja empiryczna na rzeczywistym sprzęcie

W środowisku testowym (NVIDIA GeForce RTX 5070 Ti, sterownik 32.0.16.1088, klip 4K `GX010461.MP4`) przeprowadzono bezpośrednie testy biblioteki `telem_nvenc_native.dll` oraz procesu FFmpeg:

| Konfiguracja testowa | Wynik DLL C++ | Wynik FFmpeg Muxer | Wygenerowane bajty | Status |
| :--- | :--- | :--- | :--- | :--- |
| **AV1 + P1 ("Szybki")** (`quality_mode=0`, `preset=1`) | `[RESOLVE ERROR] AV1_FAST profile is unsupported...` (`err=-1`) | FFmpeg exit code `4294967274` (`dimensions not set`) | **0 B** | **FAIL** (identyczny z błędem użytkownika) |
| **AV1 + P3 ("Zbalansowany")** (`quality_mode=1`, `preset=3`) | `err=0`, ukończono 60 klatek | FFmpeg muxuje bezbłędnie do MP4 (`isomav01iso2mp41`) | **8 350 913 B** | **PASS** |
| **AV1 + P5 ("Jakość")** (`quality_mode=1`, `preset=5`) | `err=0`, ukończono 60 klatek | FFmpeg muxuje bezbłędnie do MP4 (`isomav01iso2mp41`) | **8 350 913 B** | **PASS** |
| **HEVC + P1 ("Szybki")** (`quality_mode=0`, `preset=1`) | `err=0`, ukończono 60 klatek | FFmpeg muxuje bezbłędnie do MP4 (`hvc1`) | **11 255 359 B** | **PASS** |

### Dodatkowa obserwacja:
W testach z presetami P3 i P5 strumienie wyjściowe AV1 były **identyczne co do bajta**, ponieważ w obecnej implementacji C++ linia 1735 sztywno przypisuje `outPresetGuid = NV_ENC_PRESET_P5_GUID` dla każdego trybu `TELEM_QUALITY_QUALITY`, ignorując wartość `preset_p1_to_p7`.

---

## 4. Propozycja naprawy (Plan implementacji)

Naprawa problemu wymaga skoordynowanych zmian w 3 miejscach:

### Krok 1: Odblokowanie presetów AV1 w bibliotece C++ (`d3d11_nvenc_pipeline.cpp`)

W metodzie `ResolveEncoderProfile`:
1. Zastąpić sztuczne blokowanie `TELEM_QUALITY_FAST` obsługą presetów 1..7 analogicznie do HEVC:
   - Dla `preset_num == 1` (`AV1_FAST` / "Szybki"): `NV_ENC_PRESET_P1_GUID`, `NV_ENC_TUNING_INFO_ULTRA_HIGH_PERFORMANCE` lub `HIGH_QUALITY`, jednoprzebiegowe (`NV_ENC_MULTI_PASS_DISABLED`), `enableLookahead = 0`, brak B-frame'ów.
   - Dla `preset_num == 3` (`AV1_BALANCED` / "Zbalansowany"): `NV_ENC_PRESET_P3_GUID`, `NV_ENC_TUNING_INFO_HIGH_QUALITY`, `NV_ENC_TWO_PASS_QUARTER_RESOLUTION`.
   - Dla `preset_num >= 5` (`AV1_QUALITY` / "Jakość"): `NV_ENC_PRESET_P5_GUID` / `P7_GUID`, `NV_ENC_TUNING_INFO_HIGH_QUALITY`, `NV_ENC_TWO_PASS_FULL_RESOLUTION`.
2. W bloku błędu `StartNvencSession()` w `FrameLoopThread` (około linii 2351):
   Ustawić jawnie `m_progress.is_finished = 1;`, aby struktura postępu czytana przez Pythona wiedziała o natychmiastowym zakończeniu wątku.

### Krok 2: Poprawa diagnostyki błędów w Pythonie (`src/ffmpeg/nvidia_native_exporter.py`)

W pętli monitorowania `export_nvidia_native_d3d11` (okolice linii 3466):
Przed klasyfikacją błędu jako `live_mux`, odpytać bibliotekę o `progress.error_code`:
```python
if progress.error_code != 0:
    error_msg = progress.error_message.decode(errors="replace")
    raise RuntimeError(f"NVIDIA Native pipeline initialization failed: code {progress.error_code} ({error_msg})")
```
Zapobiegnie to fałszywym komunikatom obwiniającym proces FFmpeg w sytuacji, gdy to enkoder NVENC odmówił startu.

### Krok 3: Synchronizacja konfiguracji w `src/ffmpeg/nvidia_config.py`

Upewnić się, że `LOCKED_PROFILES["AV1_FAST"]` przekazuje parametry zgodne z nowym profilem C++ (np. jednoprzebiegowy P1, bez lookahead, z odpowiednim `ring_size` minimum 8).

### Krok 4: Przebudowa i walidacja

Przebudować `telem_nvenc_native.dll` przy użyciu standardowego narzędzia projektu (`tools/build_nvidia_native.py` lub środowiska MSVC) i zweryfikować eksport smoke 60 klatek w każdym z trzech presetów GUI: Szybki (P1), Zbalansowany (P3), Jakość (P5).

---

## 5. Podsumowanie i ocena ryzyka

- **Status:** Diagnoza zakończona sukcesem, przyczyna w 100% potwierdzona empirycznie. Żadne pliki źródłowe nie zostały zmodyfikowane.
- **Ryzyko regresji po wdrożeniu poprawki:** Niskie. Ścieżki HEVC i H.264 nie ulegną zmianie. Odblokowanie `AV1_FAST` oraz wsparcie presetów P1–P7 dla AV1 rozszerzy funkcjonalność na nowoczesnych kartach NVIDIA (RTX 40 / RTX 50) bez wpływu na starsze karty (gdzie obecność AV1 jest poprawnie filtrowana przez `query_backend_capabilities`).
