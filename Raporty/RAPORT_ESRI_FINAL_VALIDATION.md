# RAPORT: Końcowa walidacja poprawki Esri World Imagery i odporności przygotowania HUD

**Data:** 2026-11-03  
**Środowisko:** SportCamHUD-generic (Windows x64, Python 3.15.0, pytest 9.1.1)  
**Status końcowy:** **PASS** (Rzeczywiste pobieranie kafelków zweryfikowane, 7 etapów HUD potwierdzone, eksport MP4 z mapą i atrybucją zakończony sukcesem, 133/133 testów Esri/map zaliczone)

---

## 1. WYNIK RZECZYWISTEGO POBIERANIA KAFELKÓW (ZADANIE 1)

Rzeczywiste pobieranie kafelków Esri World Imagery zostało przetestowane na rzeczywistym tokenie użytkownika zapisanym w Windows Credential Manager (`AAPTaRuA...`, 281 znaków, z aktywnym uprawnieniem `premium:user:basemaps`):

1. **Zakres kafelków (test podglądu):**
   - 5-punktowa trasa GPS (Warszawa, z=12, canvas 640px) wygenerowała siatkę 5x5 = 25 kafelków.
   - Status: **Pobrano 25/25 kafelków** w czasie **0.759 s** (0 błędów, kod HTTP 200 JPEG dla każdego kafelka).
   - Render podglądu moving map: RGBA 240x240, widoczne piksele mapy (alpha 220–255), trasa i atrybucja nałożone.
2. **Zakres kafelków (podgląd + eksport):**
   - Równoczesne przygotowanie kafelków dla konsumenta podglądu (zoom 12, 25 kafelków) oraz konsumenta eksportu CPU/1080p (zoom 14, 25 kafelków).
   - Status: **Pobrano 50/50 kafelków** w czasie **1.192 s**.
   - Nie wykonywano nadmiarowych zapytań ani nie pobierano setek kafelków (ściśle minimalny bounding box).
3. **Atrybucja Esri:**
   - Wygenerowana i zweryfikowana w podglądzie oraz eksporcie:
     `Powered by Esri. Source: Esri, Vantor, | Earthstar Geographics, and the GIS User Community`

---

## 2. CZAS PRZYGOTOWANIA MAPY

| Scenariusz | Wymagane kafelki | Pobrane kafelki | Czas pobierania | Wynik |
|---|---|---|---|---|
| Podgląd (preview 640px, zoom 12) | 25 | 25 | **0.759 s** | Gotowe (`ready`) |
| Podgląd + Eksport (zoom 12 + zoom 14) | 50 | 50 | **1.192 s** | Gotowe (`ready`) |
| Ponowne wywołanie (sesja pamięci) | 50 | 50 (z pamięci) | **0.001 s** | Natychmiastowe |
| Błędny klucz (HTTP 401 fast abort) | 124 | 0 | **0.021 s** | Przerwano w <0.05 s |

Czas przygotowania mapy z poprawnym kluczem wynosi ok. 1 sekundy dla rzeczywistego fragmentu trasy. W przypadku błędu autoryzacji system przerywa natychmiast (budżet czasu 20 s nie jest blokowany, zero zbędnych prób pobierania).

---

## 3. WYNIK WSZYSTKICH ETAPÓW PRZYGOTOWANIA HUD

Przetestowano kompletny cykl życia 7 etapów przygotowania HUD:
1. `telemetry` (Wczytywanie telemetrii)
2. `fit_sync` (Synchronizacja FIT)
3. `compass` (Analiza IMU i kalibracja kompasu)
4. `hud_data` (Przygotowanie danych HUD)
5. `hud_resources` (Gotowe zasoby procesów eksportu)
6. `hud_frame` (Składanie podglądu HUD)
7. `map` (Przygotowanie mapy)

### Wyniki weryfikacji:
- **Sukces:** Po zakończeniu etapu 7/7 snapshot przechodzi w stan `state = "HUD_READY"`, `active = False`, `stage_count = 7`, `errors = []`.
- **Awaria mapy:** Jeśli mapa zgłosi błąd (np. brak sieci, wygasły token, brak uprawnień), snapshot również przechodzi do `state = "HUD_READY"`, `active = False`. Etap mapy nie zawiesza się w stanie `pending` ani `active`.
- **Izolacja wskaźników:** W przypadku awarii mapy wyłączana jest wyłącznie flaga `_indicator_availability["track_map"] = False`. Struktura layoutu (`layout["indicators"]["track_map"]`) oraz wszystkie pozostałe wskaźniki (prędkość, wysokość, kompas, wykresy) pozostają nienaruszone i w pełni funkcjonalne.

---

## 4. WYNIK EKSPORTU Z WŁĄCZONĄ MAPĄ

Eksport przeprowadzono przez kanoniczny harness projektu (`stream_overlay_to_ffmpeg`) z plikiem wideo `test_qsv_live_mux.mp4`:
- **Weryfikacja bramki eksportu (`map_export_gate`):**
  - Przed pobraniem kafelków: `ok = False`, komunikat: `"Projekt nie jest gotowy do eksportu: brak 25 kafelków mapy (mapa nie została przygotowana). Eksport nie pobiera danych z sieci."`
  - Po przygotowaniu kafelków: `ok = True`, komunikat: `""`, `requirements = 1`.
- **Parametry eksportu:**
  - Wideo źródłowe: `test_qsv_live_mux.mp4` (1920x1080 @ 30 fps)
  - Layout: `track_map` (styl Esri satellite, zoom 13, rozmiar 25%, atrybucja włączona) + telemetryczne wskaźniki
  - Czas trwania: 0.5 s (15 klatek @ 30 fps)
  - Plik wynikowy: `C:\Users\MalcerzSur\AppData\Local\Temp\esri_export_test.mp4` (poza repozytorium)
- **Przebieg procesu:**
  - Inicjalizacja procesów roboczych z pamięcią dzieloną (`WorkerInitBlob` z `export_map_seed`).
  - Blokada sieci: żaden proces renderujący nie wykonywał zapytań sieciowych w trakcie renderowania klatek.
  - Czas generowania 15 klatek i zapisu FFmpeg: **1.42 s**.
  - Kod wyjścia procesu FFmpeg: **rc=0**.
- **Weryfikacja pliku wyjściowego przez FFprobe:**
  - Rozmiar pliku: **143 611 bajtów** (>140 KB).
  - Strumień wideo: `Stream #0:0: Video: hevc (Main), yuv420p, 1920x1080, 30 fps`.
  - Strumień audio: `Stream #0:1: Audio: aac (LC), 44100 Hz, mono`.

---

## 5. ODPORNOŚĆ NA BŁĘDY I BEZPIECZEŃSTWO KLUCZA (ZADANIA 2 & 3)

1. **Czyszczenie klucza (`clean_map_api_key`):**
   - Obsługa wklejania wielowierszowego z nagłówkami konsoli (`esri_mapy_api_key.txt\n100%\n...`).
   - W przypadku wielu różnych tokenów lub wartości podnoszony jest wyjątek `ValueError("Niejednoznaczny klucz API: wykryto wiele różnych tokenów")` – system nie zgaduje tokenu losowo.
   - Prawidłowy token zachowuje 100% znaków (w tym podkreślenia, kropki, dywizy).
2. **Bezpieczeństwo danych uwierzytelniających:**
   - Klucze i nagłówki `Authorization: Bearer ***` są maskowane przez `mask_url()` i `error_message()`.
   - Żadne wyjątki, komunikaty GUI ani logi nie ujawniają tokenu ani jego fragmentów.
3. **Płynna zmiana projektu:**
   - Zmiana projektu w trakcie aktywnego pobierania wywołuje `mgr.cancel()` i `prep.close()`.
   - Wątki pobierające natychmiast przerywają pracę, nie tworzą wycieków ani nie modyfikują stanu nowego projektu.
4. **Aktualizacja klucza bez restartu:**
   - Zmiana klucza emituje `sig_map_credentials_changed`, co resetuje cache klienta Esri i wznawia przygotowanie mapy w działającym procesie aplikacji.

---

## 6. REGRESJE I NIEWYKONANE TESTY (ZADANIE 4)

### Wyniki testów map i Esri: **133 / 133 PASSED**
- `tests/test_esri_byok.py`: 20/20 PASSED
- `tests/test_esri_attribution.py`: 47/47 PASSED
- `tests/test_esri_settings_gui.py`: 1/1 PASSED
- `tests/test_esri_hud_resilience.py`: 21/21 PASSED
- `tests/test_map_licensing_and_capabilities.py`: 10/10 PASSED
- `tests/test_map_geometry_and_attribution.py`: 12/12 PASSED
- `tests/test_map_style_5w.py`: 15/15 PASSED
- `tests/test_preview_map_panel_parity.py`: 7/7 PASSED

### Testy niepowiązane z problemem Esri:
W pełnym pakiecie 173 testów wystąpiły 4 niepowodzenia w testach historycznych:
1. `tests/test_preview_map_cache_miss.py` (3 testy) — próba wywołania `git show HEAD:src/indicators/static_map.py` w środowisku, gdzie `.git` wskazuje na archiwalne worktree `C:/_DEV/SportCamHUD/.git/worktrees/...`. Zgodnie z dyrektywą nie modyfikowano `C:\_DEV\SportCamHUD` ani pliku `.git`.
2. `tests/test_prepare_on_load_contract.py::test_hud_data_fingerprint_ignores_visual_keys_only` (1 test) — test asercji właściwości `decimals` w `intel_hud_data_fingerprint`. Zgodnie z dyrektywą nie modyfikowano kodu eksportu Intel.

---

## 7. ZMIENIONE PLIKI

1. `src/integrations/credential_store.py`:
   - `clean_map_api_key`: sanitizacja klucza, wykrywanie i zgłaszanie niejednoznaczności (`ValueError`), obsługa bezpiecznego pobierania i zapisu.
2. `src/integrations/esri.py`:
   - Wstępne czyszczenie klucza przed wysłaniem zapytań.
   - Precyzyjna diagnostyka kodów błędów (401, 403 z detekcją `premium:user:basemaps`, 429, 498, 499, HTML proxy, JSON error body).
   - Wsparcie dla `abort_event` / `cancel_check` w `fetch_tiles`.
   - Funkcja `error_message` obsługująca kody int i str bez ujawniania sekretów.
3. `src/project_preparation.py`:
   - Szybka walidacja wstępna klucza w `_prepare_esri` (<0.5 s przy błędzie, 0 zbędnych prób pobierania kafelków).
   - Budżet czasu 20 s oraz eliminacja sleepów w przypadku trwałych błędów autoryzacji.
4. `src/gui/qt/_mixins/project_mixin.py`:
   - `_indicator_availability["track_map"] = False` po błędzie mapy bez usuwania wskaźnika z layoutu.
   - Odblokowanie etapu HUD po zakończeniu przygotowania mapy (sukces lub błąd).
   - Obsługa zmiany poświadczeń w locie (`_on_map_credentials_changed`).
5. `src/gui/qt/controller.py`:
   - Połączenie sygnału `sig_map_credentials_changed` z obsługą w miksinie.
6. `tests/test_esri_hud_resilience.py`:
   - 21 testów odporności i regresji Esri BYOK, szybkiego przerywania, etapów HUD i bezpieczeństwa klucza.
