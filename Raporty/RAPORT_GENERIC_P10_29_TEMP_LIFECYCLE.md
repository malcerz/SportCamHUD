# RAPORT GENERIC P10.29: NAPRAWA WYCIEKU KATALOGÓW TEMP PO RENDEROWANIU I TESTACH

- **Stanowisko**: GMCTECR7, AMD Ryzen 7 7730U (Radeon Graphics, gfx90c, DeviceId 0x15e7)
- **Repozytorium**: `C:\_DEV\SportCamHUD-generic`
- **Data**: 2026-11-22
- **Status zadania**: **PASS**

---

## 1. PRZYCZYNA WYCIEKU KATALOGÓW TYMCZASOWYCH

W analizie zdiagnozowano 4 główne mechanizmy wycieku katalogów tymczasowych:

1. **Brak zarządzania cyklem życia i odpinania uchwytów plików mmap na Windows (`SportCamHUD_prepared_*`)**:
   - `PreparedHUDFrameProvider.prepare_snapshot()` tworzył unikalny katalog `SportCamHUD_prepared_<losowy_token>` w `TEMP` przeznaczony na kolumnowe tablice NumPy (`np.memmap`).
   - Klasa `PreparedHUDFrameProvider` nie posiadała metod `cleanup()`, `retain()`, ani `release()`. Nigdy nie zwalniała podkatalogów, polegając na domyślnym usuwaniu przez system operacyjny.
   - Na systemie Windows usunięcie katalogu z aktywnym mapowaniem pamięci (`np.memmap`) rzuca błąd `PermissionError: [WinError 32] (Plik jest używany przez inny proces)`. Brak jawnego wywoływania metody `_mmap.close()` na buforach bazowych blokował jakiekolwiek późniejsze usunięcie tych plików.

2. **Brak czyszczenia pamięci podręcznej i osierocone instancje w eksporcie Intel/Generic**:
   - W module `src/ffmpeg/intel_native_exporter.py` globalny słownik `_HUD_DATA_STORE` buforował instancje `PreparedHUDFrameProvider`, lecz brakowało mechanizmu eksmisji (eviction) zwalniającego katalogi tymczasowe starych obiektów.
   - W przypadku błędów lub anulowania podczas generowania HUD procesy potomne lub wyjątki w pętli renderowania pozostawiały częściowo wygenerowane katalogi w `TEMP`.

3. **Ciche nadpisywanie widoku eksportu i brak kaskadowego czyszczenia w GUI (`project_mixin.py` & `controller.py`)**:
   - Wywołanie `_hud_data_readiness()` (oraz `export_readiness_state()`) przy weryfikacji gotowości eksportu bezwarunkowo przypisywało do `self._prepared_hud_export_provider` bazowy provider (pełny, uncut), tracąc referencję do aktywnego widoku z cięciami (`_exp_prov`), bez wywołania `cleanup()`.
   - Widoki pochodne (`export_view`) rejestrowały referencję do providera bazowego, co przy braku kaskadowego czyszczenia uniemożliwiało usunięcie obu katalogów.

4. **Pozostawianie katalogów profilu przez skrypty narzędziowe (`cutprobe_appdata_*`)**:
   - Skrypty testowe i harnessowe `tools/cut_export_probe.py` oraz `tools/cpu_long_cut_gui_probe.py` tworzyły katalog tymczasowy `cutprobe_appdata_*` przy każdym wywołaniu, nawet gdy użytkownik jawnie przekazał parametr `--userdata`, a w blokach `finally:` brakowało czyszczenia tymczasowego AppData i zwalniania zasobów kontrolera.

---

## 2. MODEL WŁASNOŚCI I CYKLU ŻYCIA KATALOGÓW (LIFECYCLE)

Wprowadzono deterministyczny model własności i zwalniania zasobów:

```
[Twórca: PreparedHUDFrameProvider]
        │
        ├── Przypisanie _temp_dir
        ├── Inicjalizacja liczby konsumentów (_consumers = set())
        │
        ▼
[Konsumenci: Export Job / Preview / Worker]
        │
        ├── provider.retain(consumer_id)   ──> rejestracja aktywnego użycia
        │
        ├── ... bezpieczny render / odczyt ...
        │
        └── provider.release(consumer_id)  ──> wyrejestrowanie konsumenta
                        │
                        ▼
             Czy _consumers jest pusty?
                ├── NIE ──> katalog zachowany (aktywni konsumenci chronieni)
                └── TAK ──> wywołanie cleanup():
                              1. Zamknięcie uchwytów mmap (_close_cache_mmaps)
                              2. Kaskadowe czyszczenie widoków potomnych (_derived_views)
                              3. Usunięcie katalogu tymczasowego shutil.rmtree
```

### Kluczowe reguły modelu:
1. **Jednoznaczny właściciel**: Każdy `PreparedHUDFrameProvider` jest jedynym właścicielem swojego `_temp_dir`.
2. **Ochrona aktywnych konsumentów**: Dopóki zarejestrowany jest choć jeden konsument (`retain()`), wywołanie `cleanup(force=False)` nie usuwa katalogu, raportując status w diagnostyce.
3. **Kaskadowe zwalnianie widoków**: Zwalnianie widoku pochodnego (`prepare_export_view`) wyrejestrowuje go z providera bazowego; z kolei wymuszone zwalnianie bazy czyści wszystkie jej widoki.
4. **Bezpieczeństwo na Windows**: `_close_cache_mmaps()` iteruje po kolumnach NumPy i buforach `.base`, jawnie zamykając podległe obiekty `mmap.mmap` przed próbą `shutil.rmtree()`.
5. **Idempotentność**: Wielokrotne wywołanie `cleanup()` jest w pełni bezpieczne i nie rzuca wyjątków.
6. **Ochrona cudzych i historycznych katalogów**: Czyszczenie operuje wyłącznie na zweryfikowanej ścieżce `_temp_dir` powiązanej z daną instancją. Zakazano globalnego usuwania przez maski/wildcardy w `TEMP`. Trwałe dane cache telemetrii, mapy i ustawienia użytkownika są nienaruszalne.

---

## 3. ZMIENIONE PLIKI

1. **`src/prepared_hud_frames.py`**:
   - Dodano `_close_array_mmap()` oraz `_close_cache_mmaps()` do bezpiecznego zamykania mapowań pamięci Windows.
   - W klasie `PreparedHUDFrameProvider`: pola `_temp_dir`, `_consumers`, `_source_provider`, `_derived_views`.
   - Zaimplementowano metody `retain(consumer_id)`, `release(consumer_id)`, `is_consumed()`, `cleanup(force=False)` oraz obsługę protokołu context managera (`__enter__` / `__exit__`).
   - W `prepare_export_view()`: powiązanie widoku z bazą (`retain`), kaskadowa lista `_derived_views`, obsługa wyjątków czyszcząca częściowe zasoby.

2. **`src/ffmpeg/intel_native_exporter.py`**:
   - Zmiana `_HUD_DATA_LOCK = threading.RLock()` zapobiegająca zakleszczeniu re-entrant.
   - Dodano `clear_hud_data_store(force=False)` zwalniający usuwane z magazynu instancje `PreparedHUDFrameProvider`.
   - W `prepare_intel_hud_data`: bloki `try...except` zwalniające provider przy niepowodzeniu tworzenia klatek kolumnowych lub snapshotu.

3. **`src/prepared_hud_process.py`**:
   - Dodano czyszczenie tymczasowych katalogów przy błędach procesu potomnego (worker) oraz w procesie nadrzędnym przy błędzie odczytu/unpicklingu.

4. **`src/hud_source_rebind.py`**:
   - Czyszczenie częściowych widoków pochodnych w przypadku błędów rebindu.

5. **`src/gui/qt/_mixins/render_mixin.py`**:
   - Czyszczenie poprzedniego `self._exp_prov` przy zmianie konfiguracji cięć lub jej resetowaniu.

6. **`src/gui/qt/_mixins/project_mixin.py`**:
   - W `_hud_data_readiness`: zabezpieczenie przed nadpisywaniem aktywnego widoku cięć (`_exp_prov`), bezpieczne wywołanie `cleanup()` na zastępowanym eksporcie providera.

7. **`src/gui/qt/controller.py`**:
   - Czyszczenie zasobów przy `_clear_caches(clear_telemetry=True)`.
   - Dodanie metody `cleanup_temporary_resources()`.

8. **`src/gui/qt/main_window.py`**:
   - W `closeEvent`: deterministyczne wywołanie `controller.cleanup_temporary_resources()`.

9. **`tools/cut_export_probe.py` i `tools/cpu_long_cut_gui_probe.py`**:
   - Pominięcie tworzenia `cutprobe_appdata_*`, gdy przekazano argument `--userdata`.
   - W bloku `finally`: zwolnienie `ctrl.cleanup_temporary_resources()`, `clear_hud_data_store()` oraz usunięcie prywatnego profilu.

10. **`tests/conftest.py`**:
    - W fixture `_per_test_isolation` dodano `clear_hud_data_store(force=True)`.

11. **`tests/test_temp_dir_lifecycle.py`**:
    - Nowy zestaw 10 deterministycznych testów jednostkowych i integracyjnych weryfikujących cykl życia katalogów tymczasowych.

---

## 4. WYNIKI TESTÓW JEDNOSTKOWYCH I REGRESJI

### A. Dedykowany zestaw testów cyklu życia: `tests/test_temp_dir_lifecycle.py`
Polecenie: `py -3.14 -m pytest -v tests/test_temp_dir_lifecycle.py`
Wynik: **10 passed in 1.42s**

- `test_normal_completion_cleans_up_temp_dir`: **PASSED**
- `test_cancellation_cleans_up_temp_dir`: **PASSED**
- `test_exception_during_hud_preparation_cleans_up_temp_dir`: **PASSED**
- `test_child_process_error_cleans_up_temp_dir`: **PASSED**
- `test_parallel_tasks_isolated_cleanup`: **PASSED**
- `test_reexport_and_cut_change_cleans_up_old_view`: **PASSED**
- `test_multiple_cleanup_calls_are_safe_and_idempotent`: **PASSED**
- `test_protection_of_persistent_cache_and_foreign_dirs`: **PASSED**
- `test_active_consumer_retention_defers_cleanup`: **PASSED**
- `test_cutprobe_appdata_isolation_and_cleanup`: **PASSED**

### B. Pełny pakiet regresyjny projektu
Polecenie:
```powershell
py -3.14 -m pytest -v `
  tests/test_export_ranges.py `
  tests/test_cpu_seek_segments.py `
  tests/test_nvidia_cut_frame_plan.py `
  tests/test_generic_d3d11_abi_compat.py `
  tests/test_generic_d3d11_selection.py `
  tests/test_live_av_mux.py `
  tests/test_mp4_audio_feed.py `
  tests/test_streaming_queue_lifecycle.py `
  tests/test_export_queue_lifecycle.py `
  tests/test_temp_dir_lifecycle.py
```
Wynik: **201 passed, 8 skipped in 28.16s** (100% PASS dla wszystkich aktywnych testów).

---

## 5. RZECZYWISTY EKSPORT AMD AMF I KONTROLA KATALOGÓW TEMP

Wykonano rzeczywisty eksport AMD AMF z cięciami na pliku `GX010429.MP4` za pośrednictwem `tools/cut_export_probe.py`:
- Backend: **Generic AMD AMF D3D11** (H.265 / HEVC Main10 HLG, VBR 40 Mbps, 3840x2160 @ 29.97 fps)
- Cięcia: `[{"start": 1.0, "end": 3.0}]` (rekonstrukcja osi czasu z zachowaniem 2 segmentów)
- Ograniczenie klatek: oba niezależne limity ustawione na **120 klatek**
- Dźwięk: **AAC LIVE MUX** (188 pakietów, 4.004 s)
- Plik wynikowy: `C:\_DEV\SportCamHUD-generic\scratch\p1029_cut_result.mp4` (20 012 097 bajtów, stan: **VALID**)

### Kontrola katalogów w `C:\Users\Malcerz\AppData\Local\Temp`:
- Liczba katalogów przed startem eksportu: **1192**
- Liczba katalogów po zakończeniu eksportu i wyjściu procesu: **1192**
- **Różnica osieroconych katalogów**: **0 (ZERO)**

Logi procesu potwierdziły prawidłowe deterministyczne usunięcie:
```
[HUD TEMP] cleaned up C:\Users\Malcerz\AppData\Local\Temp\SportCamHUD_prepared_mie40yhq
[HUD TEMP] cleaned up C:\Users\Malcerz\AppData\Local\Temp\SportCamHUD_prepared_obard4zn
```

### Ochrona katalogów historycznych (z P10.28 i wcześniejszych):
- `SportCamHUD_prepared_54cm7zdm`: **istnieje** (1 922 494 bajty / 1.83 MB) — **nienaruszony**
- `SportCamHUD_prepared_phhi3pid`: **istnieje** (592 602 bajty / 0.57 MB) — **nienaruszony**
- `cutprobe_appdata_oc4bpbct`: **istnieje** — **nienaruszony**

### Weryfikacja procesów potomnych:
- `Get-Process python*, ffmpeg*, mpv*, ffprobe*`:
  - Aktywne procesy FFmpeg: **0**
  - Aktywne procesy MPV: **0**
  - Aktywne procesy FFprobe: **0**
  - Brak jakichkolwiek osieroconych procesów potomnych czy wiszących wątków.

---

## 6. WPŁYW NA ZAMYKANIE I ANULOWANIE

1. **Anulowanie zadania renderowania**:
   - W przypadku przerwania przez użytkownika (`cancel`), handler zwalnia kolejkę, wywołuje `release()` i `cleanup()`. Pliki tymczasowe są bezzwłocznie usuwane z dysku.
2. **Wyjątki i błędy**:
   - Wystąpienie wyjątku w trakcie przygotowania kolumn telemetrycznych, generowania snapshotów, czy w procesie potomnym workera powoduje wejście w blok `except` i natychmiastowe usunięcie niekompletnego katalogu tymczasowego.
3. **Zamykanie aplikacji (GUI `closeEvent`)**:
   - `MainWindow.closeEvent` wywołuje `controller.cleanup_temporary_resources()`, które zwalnia wszystkie bieżące instancje providerów (eksportowy, bazowy, historyczny) oraz czyści magazyn danych Intel/Generic. Żaden katalog sesji nie pozostaje w `TEMP`.

---

## 7. WERDYKT KOŃCOWY

**STATUS: PASS**

Wszystkie wymagania zadania P10.29 zostały w pełni zrealizowane:
- Wyeliminowano wycieki `SportCamHUD_prepared_*` i `cutprobe_appdata_*`.
- Wprowadzono bezpieczny, wielopoziomowy model cyklu życia z zamykaniem mmap i retain/release.
- Przetestowano 10 scenariuszy brzegowych (sukces, anulowanie, wyjątek, proces potomny, równoległość, ochrona cache).
- Zweryfikowano rzeczywisty eksport AMD AMF (120/120 klatek) z zerowym przyrostem katalogów TEMP (1192 przed / 1192 po).
- Zachowano w nienaruszonym stanie dane historyczne, Generic ABI v2, routing GPU, AUTO RECTS oraz profil enkodera.
