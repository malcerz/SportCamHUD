# RAPORT: NVIDIA CUDA — Diagnostyka i naprawa zielonego obrazu 4K (Preview & Render)

**Data:** 2026-10-27  
**Wersja:** SportCamHUD v1.14  
**GPU:** NVIDIA Quadro P400 (Pascal GP107GL, Driver 582.78, NVENC API 13.0)  
**FFmpeg:** 8.1.2 (runtime/nvidia/ffmpeg/ffmpeg.exe)  
**Materiał testowy:** D:\GoPro\2026-10-26\GX010401.MP4 (3840×2160, 29.97 fps, HEVC Main 10 HLG p010le)

---

## 1. Czy błąd dotyczył tylko preview, czy również eksportu?

**Błąd dotyczył obu ścieżek — zarówno podglądu (preview), jak i eksportu MP4.**

Filtr `base_filter` w `command_builder.py` generował wyjściową powierzchnię `[base]`, która zawierała **wyłącznie zera**:
- Dla ścieżki preview: zera w buforze YUV konwertowane przez `format=bgra` dawały kolor `RGB(0, 94, 0)` – czyli **jednolity zielony ekran**.
- Dla ścieżki enkodera NVENC: zera w YUV w kodowaniu ograniczonym (limited-range) dawały całkowicie czarny obraz wideo.
- HUD (nakładka prędkościomierza, mapy, wykresów) był widoczny i poprawny, ponieważ filtr `overlay_cuda` rysował grafikę YUVA na powierzchni zerowej.

---

## 2. Rzeczywista przyczyna techniczna w silniku FFmpeg / CUDA

Wcześniejsza hipoteza zakładała brak wymiarów w filtrze `scale_cuda`. Szczegółowe testy empiryczne na GPU wykazały jednak, że samo podanie wymiarów (`scale_cuda=3840:2160:format=yuv420p`) **nadal generowało zielony obraz**:

```
scale_cuda=3840:2160:format=yuv420p (default) -> R=0.0, G=94.0, B=0.0 (ZIELONY)
```

### Analiza kodu źródłowego `vf_scale_cuda.c`:
1. Gdy format wejściowy to 10-bit (`p010le`, GoPro HDR/HLG), a wyjściowy to 8-bit (`yuv420p`), filtr `scale_cuda` domyślnie (`use_filters=auto` / `1`) uruchamia ścieżkę filtrów generycznych z próbkowaniem tekstur CUDA (`cudascale_conv_set_init` / `cu_func_out`).
2. Gdy wymiary wyjściowe **są identyczne z wymiarami wejściowymi** (3840×2160 → 3840×2160, brak przeskalowania w dół), generyczny filtr 1-tap nie dokonuje prawidłowej konwersji próbkowania tekstury 10-bit p010le → 8-bit yuv420p i pozostawia pamięć niezainicjalizowaną (wypełnioną zerami).
3. Dla 720p problem nie występował, ponieważ skalowanie w dół wymuszało inny przebieg w pętli wieloprzebiegowej (`nb_passes > 1`).

### Kluczowe odkrycie: parametr `use_filters=0`
Wymuszenie parametru `:use_filters=0`:
```
scale_cuda=3840:2160:format=yuv420p:use_filters=0
```
przełącza `vf_scale_cuda` na sprzętowy fixed-function kernel (`s->cu_func_fixed`), który realizuje konwersję formatu p010le → yuv420p bezpośrednim przesunięciem bitowym w jednym przebiegu GPU.

Wyniki empiryczne:
| Filtr | Format wyjściowy | Średnia R | Średnia G | Średnia B | Rezultat |
|---|---|---|---|---|---|
| `scale_cuda=3840:2160:format=yuv420p` | yuv420p | 0.0 | 94.0 | 0.0 | ❌ ZIELONY |
| `scale_cuda=3840:2160:format=nv12` | nv12 | 0.0 | 96.0 | 0.0 | ❌ ZIELONY |
| `scale_cuda=3840:2160:format=yuv420p:use_filters=0` | yuv420p | **206.0** | **194.0** | **158.3** | ✅ **POPRAWNY OBRAZ** |
| `scale_cuda=3840:2160:format=nv12:use_filters=0` | nv12 | **207.0** | **195.7** | **159.2** | ✅ **POPRAWNY OBRAZ** |

---

## 3. Druga usterka: Wyjątek `_inject_rot180_displaymatrix` przy przerwaniu eksportu

Użytkownik zaobserwował również błąd:
```
RuntimeError: displaymatrix rotate=180 could not be written/verified (unexpected MP4 structure)
```

**Przyczyna:**
Gdy użytkownik anulował eksport (klikając Anuluj/Stop), FFmpeg był ubijany, pozostawiając nieukończony plik MP4 (brak kontenera `moov`, obecny tylko `mdat`). Kod w `streaming.py` po przerwaniu eksportu nie przerywał przetwarzania i próbował wstrzyknąć macierz obrotu do uszkodzonego pliku.

**Poprawka:**
W `src/ffmpeg/streaming.py` dodano sprawdzenie flagi `is_cancelled`:
```python
is_cancelled = cancel_event is not None and cancel_event.is_set()
if rc != 0 and not is_cancelled:
    raise RuntimeError(...)
if is_cancelled:
    return total_piped
```
Gdy eksport zostanie przerwany przez użytkownika, pipeline kończy działanie natychmiast, bez crasha i bez modyfikowania niedokończonego pliku.

---

## 4. Zmienione pliki

1. `src/ffmpeg/command_builder.py`:
   - W sekcji `encoder == "nv"` dla `base_filter` dodano jawne wymiary oraz `:use_filters=0`:
     ```python
     prefix = "[0:v]" if hwaccel == "cuda" else "[0:v]hwupload_cuda,"
     base_filter = f"{prefix}scale_cuda={render_w}:{render_h}:format=yuv420p:use_filters=0[base]"
     ```
2. `src/ffmpeg/streaming.py`:
   - Dodano wczesne wyjście w przypadku anulowania eksportu (`if is_cancelled: return total_piped`), zapobiegając błędowi `displaymatrix` na nieukończonym pliku.
3. `tests/test_nvidia_cuda_preview.py`:
   - Zaktualizowano testy regresyjne sprawdzające obecność `use_filters=0` oraz jawnych wymiarów.

---

## 5. Weryfikacja końcowa

1. **Testy jednostkowe i integracyjne:**
   ```
   pytest tests/test_render_tab.py tests/test_dynamic_export_backends.py tests/test_nvidia_cuda_preview.py
   46 passed in 18.27s (100% PASS)
   ```
2. **Prawdziwy eksport E2E z podglądem na Quadro P400:**
   - Klatka z gniazda preview: `Shape=(540, 960, 4), R=177.6, G=167.3, B=138.4, Center pixel: R=172, G=182, B=208` (pełny, naturalny kolor wideo z kamery).
   - Wygenerowany plik MP4: `Shape=(2176, 3840, 3), R=204.7, G=193.1, B=157.2, Center pixel: R=206, G=196, B=167` (w pełni poprawny obraz wideo).
   - Obraz nie jest już zielony.
