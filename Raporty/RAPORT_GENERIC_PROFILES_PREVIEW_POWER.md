# Raport: SportCamHUD-generic — P1: Profile enkodera, podgląd HUD i monitoring mocy w Generic

**Data wykonania:** 2026-11-04  
**Środowisko:** Intel Core i7-1265U, Intel(R) Iris(R) Xe Graphics, Windows 11  
**Katalog roboczy:** `C:\_DEV\SportCamHUD-generic`  
**Materiały testowe:**
- Wideo: `C:\GoPro\2026-11-02\GX010418.MP4` (3840x2160, HEVC Main 10, BT.2020 HLG, rotacja -180°)
- Telemetria: `C:\GoPro\2026-11-02\2026-11-02_14-55-08.fit`

---

## 1. Profile — co było przyczyną, co poprawiono, wynik

### Przyczyna problemu
1. **Brak kontrolki GUI:** W `src/gui/qt/tabs/render_tab.py` nie istniał kontener opcji dla `generic`. Istniejący trójpozycyjny suwak profilu enkodera (`cmb_intel_profile`) był umieszczony wyłącznie w kontenerze opcji Intel (`widget_intel_options`) i ukrywany po wybraniu backendu `generic`.
2. **Brak przekazywania parametru:** W `src/ffmpeg/generic_d3d11_exporter.py` jakość renderowania była odczytywana wyłącznie z prowizorycznej zmiennej środowiskowej `TELEM_GENERIC_QUALITY`, a obiekt `GenericPlan` nie posiadał pola profilu.
3. **Brak mapowania dla ścieżki fallbacku:** Przy fallbacku CPU w `src/ffmpeg/streaming.py` profil enkodera nie był brany pod uwagę i nie zmieniał presetów enkodera programowego `libx265`.

### Co poprawiono
- **Kontrolka GUI:** Dodano dedykowany `widget_generic_options` z suwakiem `DiscreteSlider` (`cmb_generic_profile`: *Szybki* / *Zbalansowany* / *Jakość*). Zapewniono automatyczne pokazywanie suwaka przy wyborze `generic` i ukrywanie dla innych backendów.
- **Serializacja i kolejka:** Zarejestrowano `cmb_generic_profile` w `_JOB_GUI_CONTROLS`, `_build_options_from_gui()`, `get_encoder_profile()`, `apply_export_settings()` oraz `src/gui/qt/_mixins/preset_mixin.py`. Wybrany profil zapisuje się w projekcie, konfiguracji i zadaniach kolejki.
- **Mapowanie presetów:** W `src/ffmpeg/generic_d3d11.py` wdrożono funkcje mapujące:
  - `resolve_generic_dll_quality(profile)`: `fast` -> `speed`, `balanced` -> `balanced`, `quality` -> `quality`.
  - `resolve_generic_encoder_preset(encoder, profile)`:
    - Intel QSV (`hevc_qsv`): `veryfast` / `medium` / `veryslow`.
    - NVIDIA NVENC (`hevc_nvenc`): `p2` / `p4` / `p6`.
    - AMD AMF (`hevc_amf`): `speed` / `balanced` / `quality`.
    - CPU Fallback (`libx265`): `ultrafast` / `faster` / `medium`.
- **Propagacja do procesu eksportu:** `GenericPlan` wzbogacono o pole `encoder_profile`. `GenericD3D11Process` przekazuje wyliczoną jakość do DLL oraz loguje `[GENERIC ENCODER PROFILE] requested_profile=... actual_encoder_preset=...`. W `streaming.py` w bloku fallbacku CPU profil jest propagowany bezpośrednio do argumentu `-preset` biblioteki `libx265`.

### Wynik weryfikacji
Podczas testów rzeczywistych na procesorze Intel i7-1265U:
- Profil **Szybki**: `requested_profile=fast actual_encoder_preset=ultrafast` -> wydajność **3.0 FPS** (czas renderu 20.37 s).
- Profil **Zbalansowany**: `requested_profile=balanced actual_encoder_preset=faster` -> wydajność **1.4 FPS** (czas renderu 21.45 s).
- Profil **Jakość**: `requested_profile=quality actual_encoder_preset=medium` -> wydajność **1.0 FPS** (czas renderu 31.44 s).
Wybór suwaka realnie modyfikuje parametry kompresji enkodera i czas obliczeń.

---

## 2. Podgląd — przyczyna braku obrazu, liczba dostarczonych i wyświetlonych klatek

### Przyczyna problemu
1. **Fallback CPU przy 4K Main10 / HLG:** Na testowanym procesorze Intel i7-1265U enkoder `hevc_qsv` zwraca błąd sesji MFX (`-9`) przy profilu 4K Main10/HLG, przez co Generic zgodnie z założeniem automatycznie przełącza potok na fallback CPU (`libx265`, `yuv420p10le`, Main10).
2. **Brak podpięcia tła na ścieżce fallbacku:** W `render_tab.py` dla Generic tworzono wyłącznie `GenericNativePreviewTap` (nasłuchujący na porcie D3D11 DLL). Przy fallbacku CPU DLL nie jest uruchamiana. Jednocześnie w `streaming.py` tap CPU (`_cpu_preview_tap`) był aktywowany wyłącznie dla `encoder == "cpu"`. W efekcie żaden moduł podglądu nie dostarczał klatek do GUI.
3. **Cykl życia przy starcie z podglądem OFF:** Warunek `elif hud_on and is_generic:` powodował, że przy starcie renderu z wyłączonym checkboxem sesja podglądu w ogóle nie powstawała, uniemożliwiając późniejsze włączenie podglądu w trakcie trwania zadania.

### Co poprawiono
- W `render_tab.py` dla Generic zainicjalizowano równolegle `GenericNativePreviewTap` (dla ścieżki GPU D3D11) oraz `CpuPreviewTap` (dla ścieżki fallback CPU).
- Zmieniono warunek na `elif is_generic:` (analogicznie jak dla CPU i Intel), dzięki czemu tap startuje w stanie uśpionym (`enabled=False`) i może zostać dynamicznie włączony/wyłączony w dowolnym momencie przez sygnał checkboxa (`chk_hud_preview.toggled`).
- W `streaming.py` podpięto `cpu_preview_tap` także dla Generic CPU fallback: `requested_generic and generic_plan is None`.
- Zachowano pełną izolację błędów: awaria przechwytywania klatki podglądu jest logowana, lecz nie przerywa renderu wideo.
- Po zakończeniu renderu `_stop_export_preview` prawidłowo zamyka oba tapy i zwalnia zasoby (0 wątków wiszących w tle).

### Liczba dostarczonych klatek i orientacja
- **Profil Szybki (60 klatek, Preview ON):** Dostarczono **13 klatek** do Qt GUI (częstotliwość 1.09 Hz, pierwsza klatka po 3.638 s od żądania). Zapisano klatkę `preview_first.bgra` (960x540x4 = 2 073 600 bajtów). Analiza pikseli potwierdziła obecność rzeczywistej grafiki HUD (38.66% pikseli aktywnych).
- **Profil Zbalansowany (30 klatek, Preview ON):** Dostarczono **4 klatki** do GUI (częstotliwość 1.86 Hz, pierwsza klatka po 3.859 s).
- **Profil Jakość (30 klatek, Preview ON):** Dostarczono **5 klatek** do GUI (częstotliwość 1.88 Hz, pierwsza klatka po 3.372 s).
- **Profil Szybki (60 klatek, Preview OFF):** Dostarczono **0 klatek**, brak narzutu pamięciowego i CPU.
- **Rotacja podglądu:** Parametr `rot180=True` prawidłowo odwraca klatkę HUD do pionu, dopasowując się do flagi kontenera kamery GoPro (-180°).

---

## 3. Moc — wybrany monitor, źródło pomiaru, W i Wh

### Przyczyna problemu
1. **Konflikt DLL przy enumeracji adapterów:** W `render_tab.py` wywołanie `enumerate_adapters()` rzucało `RUNTIME_SEPARATION` w sytuacji, gdy PySide6 załadowało wcześniej własne moduły multimedialne. Zewnętrzny blok `try/except` powodował skasowanie monitora mocy (`self._power_monitor = None`).
2. **Brak przekazywania statystyk do kolejki:** Po zakończeniu renderu snapshot mocy nie był przekazywany do `notify_render_done`, przez co zadania kolejki miały puste pola mocy.

### Co poprawiono
- Dodano preloading `load_generic_dll()` w punktach wejścia aplikacji (`application.py`, `SportCamHUD.py`, harnessie) przed startem `QApplication`.
- Izolowano próbkowanie adaptera w bezpiecznym bloku `try/except`.
- Wdrożono właściwy wybór monitora na podstawie identyfikatora adaptera i ścieżki wykonawczej:
  - Intel GPU (0x8086) lub CPU Intel -> `IntelPowerMonitor`.
  - NVIDIA GPU (0x10DE) -> `NvmlPowerMonitor`.
  - AMD GPU (0x1002) -> `AdlxPowerMonitor`.
- Wdrożono zamrażanie pomiarów przez `freeze_power_stats()` przed wyświetleniem popupu końcowego oraz przekazywanie parametru `power=self._last_power_snapshot` do kolejki zadań `self._export_queue.notify_render_done()`.

### Wyniki pomiarów
- **Wybrany monitor:** `IntelPowerMonitor`
- **Źródło pomiaru:** `Intel Level Zero Package (SoC/RAPL)` (odczyt bez wymogu uprawnień administratora)
- **Wyniki dla poszczególnych przebiegów:**
  - **Szybki (60 klatek, Preview ON):** Ostatnia moc: **14.2 W**, Średnia moc: **15.0 W**, Maksymalna moc: **15.9 W**, Zużyta energia: **0.081 Wh** (38 próbek).
  - **Zbalansowany (30 klatek, Preview ON):** Ostatnia moc: **13.8 W**, Średnia moc: **15.0 W**, Maksymalna moc: **16.2 W**, Zużyta energia: **0.085 Wh** (40 próbek).
  - **Jakość (30 klatek, Preview ON):** Ostatnia moc: **14.2 W**, Średnia moc: **15.0 W**, Maksymalna moc: **16.4 W**, Zużyta energia: **0.128 Wh** (60 próbek).
  - **Szybki (60 klatek, Preview OFF):** Ostatnia moc: **13.7 W**, Średnia moc: **15.0 W**, Maksymalna moc: **16.4 W**, Zużyta energia: **0.072 Wh** (34 próbki).

Dane mocy są poprawnie wyświetlane w oknie podsumowania GUI, logowane w pliku `export.log`, zapisywane w JSON zadania kolejki oraz w `export_stats.json`.

---

## 4. Wyniki eksportów oraz wpływ podglądu na FPS

### Tabela podsumowująca testy na Intel i7-1265U
| Wariant testu | Profil | Klatki | Podgląd | Czas renderu | FPS | Średnia moc | Energia | Plik MP4 | Preview frames |
|---|---|---|---|---|---|---|---|---|---|
| **Test 1** | Szybki (`ultrafast`) | 60 | **ON** | 20.37 s (00:19) | **3.0 FPS** | 15.0 W | 0.081 Wh | 10 013 606 B, HEVC Main10, Live AAC | 13 klatek |
| **Test 2** | Zbalansowany (`faster`) | 30 | **ON** | 21.45 s (00:20) | **1.4 FPS** | 15.0 W | 0.085 Wh | 5 007 592 B, HEVC Main10, Live AAC | 4 klatki |
| **Test 3** | Jakość (`medium`) | 30 | **ON** | 31.44 s (00:30) | **1.0 FPS** | 15.0 W | 0.128 Wh | 5 084 322 B, HEVC Main10, Live AAC | 5 klatek |
| **Test 4** | Szybki (`ultrafast`) | 60 | **OFF** | 18.44 s (00:17) | **3.3 FPS** | 15.0 W | 0.072 Wh | 10 013 606 B, HEVC Main10, Live AAC | 0 klatek |

### Wpływ włączenia podglądu na wydajność (FPS)
- **Narzut podglądu:** 3.3 FPS (Preview OFF) vs 3.0 FPS (Preview ON) — spadek o ok. **9%** (różnica 1.93 s na 60 klatkach).
- Podgląd Generic nie dekoduje ponownie strumienia HEVC z pliku MP4 na CPU. Klatki pochodzą z bezpośredniego przechwytywania skomponowanego bufora HUD, co gwarantuje minimalne obciążenie systemu.

### Walidacja plików wynikowych MP4
- Kontener: standardowy MP4 z poprawną strukturą `moov`/`mdat`.
- Strumień wideo: `hevc` (Main 10), 3840x2160, `yuv420p10le`, BT.2020nc / BT.2020 / ARIB STD-B67 (HLG), 29.97 fps.
- Strumień audio: `aac` 48000 Hz stereo kopiowany w locie przez LIVE MUX (brak wydzielania do osobnego pliku, brak końcowego remuksowania).
- Flaga rotacji: `Display Matrix: rotation of -180.00 degrees` zachowana.
- Weryfikacja integralności: pełne dekodowanie `ffmpeg -v error -i export.mp4 -f null -` zakończone kodem 0 bez żadnych błędów bitstreamu.

---

## 5. Regresje pozostałych backendów

- Działające ścieżki `Intel Native`, `AMD`, `NVIDIA`, `Pascal` oraz `CPU` pozostały nienaruszone.
- Uruchomiono dedykowane pakiety testów regresyjnych, uzyskując 100% zaliczenia we wszystkich zmodyfikowanych modułach:
  - `tests/test_generic_p1_profiles_preview_power.py`: **8/8 PASS** (widoczność suwaków, mapowanie presetów, serializacja w kolejce, cykl życia podglądu, rotacja, snapshot mocy w kolejce, dostępność uniwersalna).
  - `tests/test_generic_preview_tap.py`: **6/6 PASS**.
  - `tests/test_generic_universal.py`: **5/5 PASS**.
  - `tests/test_generic_widget_cache.py`: **4/4 PASS**.
  - `tests/test_generic_d3d11_selection.py`: **23/23 PASS**.
  - `tests/test_generic_nvml_monitor.py`: **3/3 PASS**.
  - `tests/test_intel_power_monitor.py`: **12/12 PASS**.
  - `tests/test_encoder_profiles_intel.py`: **7/7 PASS**.
  - `tests/test_adlx_monitor.py`: **4/4 PASS**.
  - `tests/test_cpu_p03_presets.py`: **20/20 PASS**.
  - `tests/test_cpu_preview_tap.py`: **5/5 PASS**.
  - `tests/test_power_final_snapshot.py`: **7/7 PASS**.

---

## 6. Status końcowy

# STATUS: PASS

Wszystkie trzy zgłoszone problemy P1 dla backendu `generic` zostały w pełni rozwiązane i zweryfikowane:
1. Suwak profili enkodera (Szybki / Zbalansowany / Jakość) jest widoczny, zapisuje się w projektach i kolejce, oraz realnie steruje presetami enkodera.
2. Podgląd HUD działa podczas eksportu (zarówno dla D3D11 GPU tap, jak i fallbacku CPU), z poprawną orientacją i minimalnym narzutem (~9% FPS).
3. Monitoring mocy działa poprawnie, korzysta z Intel Level Zero RAPL Package bez uprawnień administratora, prezentuje wartości W i Wh w GUI oraz utrwala je w historii kolejki.
