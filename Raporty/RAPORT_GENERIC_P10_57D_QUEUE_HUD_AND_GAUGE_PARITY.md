# P10.57D — zawieszona nakładka HUD po kolejce i rozbieżność prędkościomierza

Data: 2026-12-04 · Gałąź: `main` · Katalog: `C:\_DEV\SportCamHUD-generic`
Sprzęt testowy: Ryzen 9 5950X + RTX 5070 Ti (jedna aktywna karta)

## Status końcowy: **PARTIAL**

- Usterka 1 (nakładka): **PASS** — przyczyna znaleziona, naprawiona, odtworzona przed i potwierdzona po naprawie w GUI.
- Usterka 2 (prędkościomierz): **PASS** dla NVIDIA Native (AV1/HEVC) na tym sprzęcie.
- Publikacja DLL: **BLOCKED** — commity są na `origin/main`, ale utworzenie wydania GitHub `nvidia-native-gaugeneedle-77e8ce0` zostało zablokowane przez mechanizm uprawnień agenta. Pin w `runtime/runtime_manifest.json` wskazuje to wydanie; dopóki nie zostanie utworzone, czysta instalacja nie pobierze nowej DLL (lokalny runtime ma ją już zainstalowaną). Gotowy pakiet: `K:\SportCamHUD_build\P10_57D\release\telem-nvenc-native-win-x64.zip` (DLL + manifest.json, sha256 DLL `c7ca0ec8…`).

## Stan wejściowy

- HEAD `1e406b2`, `main` za `origin/main` o 2 commity (P10.57C 1.17.4). Fast-forward do `f5cb48e` (zawiera P10.57C).
- Lokalne zmiany: zmodyfikowany `def_layout.json` (prywatny, nietknięty) + nieśledzone raporty. Backup `def_layout.json` + diff: `K:\SportCamHUD_backup\P10_57D_20261204_121607\` (hash zweryfikowany). Backup poprzedniej DLL `050b3d3d` w tym samym katalogu.
- Runtime zgodny z manifestem (`provision_runtime.py --check`: OK).

## 1. Zawieszona nakładka „Przygotowywanie wskaźników… Przygotowanie mapy (etap 6 z 6)”

### Przyczyna

`ProjectMixin._on_files_selected → bg_load` (`src/gui/qt/_mixins/project_mixin.py`). Kolejka wczytuje projekt każdego zadania z `auto_switch_tab=False`. W tej gałęzi `_hud_load_pending=False`, więc kod kończy `hud_frame`, **odłącza** tracker (`self._hud_prep = None`) i publikuje „ready”. Mimo to chwilę później wywoływał `self._hud_prep_watch_map(prep)` na odłączonym trackerze. Jeśli mapa nowego projektu nie była jeszcze gotowa, `prep.start("map")` publikował aktywny snapshot „Przygotowanie mapy (etap N z N)”. Zakończenie mapy (`_hud_prep_on_map_status`) szuka trackera przez `_hud_prep_current()`, które dla gotowego projektu zwraca `None`. Etap mapy nigdy się nie kończył, a podgląd zostawał w `HUD_PREPARING` z timerem 40 ms — także po zakończeniu kolejki (6 etapów = projekt z FIT i kompasem).

Dodatkowe, powiązane defekty usunięte przy okazji:
- `VideoPreview.set_preparing_state` odrzucał jawny reset kontrolera `{"active": False}` (bez `generation`) jako „spóźniony snapshot generacji 0” — `_hud_prep_close()`/`clear_project()` nie mogły więc zdjąć zawieszonej nakładki.
- `late_attach_telemetry` na gotowym projekcie tworzył tracker, którego etapów (compass/map) nie kończył żaden callback (ten sam mechanizm).
- Ścieżka błędu kolejki: `RenderTab._launch_queue_job` przy odrzuconym starcie używał `log_queue_trace` bez importu → `NameError`, pominięte `notify_render_done(success=False)`. Zadanie zostawało „preparing” na zawsze, a etykieta pokazywała „1 renderowanie” po zakończeniu kolejki (zaobserwowane w teście A, defekt obecny od bazowego snapshotu).

### Naprawa

- `project_mixin.py`: odłączony tracker kolejki jest zamykany (`prep.close()`), a `_hud_prep_watch_map` uruchamiany tylko dla bieżącego trackera. `late_attach_telemetry` na gotowym projekcie używa cichego, zamkniętego trackera.
- `video_preview.py`: snapshot bez `generation` z `active=False` jest zawsze stosowany (jawny reset). Filtrowanie starych generacji/seq bez zmian.
- `render_tab.py`: lokalny import `log_queue_trace` w `_launch_queue_job` (jak w sąsiednich metodach).
- Nie dodano żadnego ponownego przygotowania wskaźników po eksporcie. Mapa przygotowuje się jak wcześniej (`ProjectMapPreparation`), zmienia się tylko śledzenie postępu w nakładce.

## 2. Prędkościomierz — podgląd vs eksport NVIDIA Native

### Przepływ parametrów

`def_layout.json` (`speed_text`: `needle_width=2`, `needle_tip_width=1`, `needle_length=0.8`, `show_marker=true`, `marker_size=7`, `marker_color=#FF0000`):
- podgląd edytora / CPU / Generic (produkcyjnie) / AMD Native / Intel Native → `gauge.py::_render_gauge_indicator` (Pillow/cv2). Igła to trapez (tip `needle_tip_width`) z AA cv2 i kropką `show_marker`;
- NVIDIA Native → `nvidia_native_exporter._apply_ref_speed_gauge_style` → `TelemGaugeStyle` → `GaugeIndicator` (D2D, wspólny kod `gauge_indicator.cpp`).

### Przyczyna

Wspólny `GaugeIndicator` ma tryb igły zgodny z Pillow (`SetPilNeedleStyle`: końcówka trapezu, poszerzenie AA cv2 0,6 px na stronę, kropka na osi z szarym obrzeżem). Wywołuje go jednak **tylko** DLL Generic (`tg_hud_set_gauge_needle_style`). DLL NVIDIA Native nie miała żadnego eksportu do ustawienia tego trybu, a `TelemGaugeStyle` nie ma pól na kropkę prędkościomierza. Dlatego NVIDIA rysowała ostrą igłę, węższą o ~1,2 px, bez kropki — niezależnie od kodeka (AV1/HEVC). Grubość bazowa, długość, oś obrotu, kolor, skala i przezroczystość były już zgodne (te same wzory `resolve_gauge_needle_width_px`, `needle_r_in/out`).

Zakres: problem dotyczy **tylko NVIDIA Native** (Modern; Pascal `telem_nvenc_p400*.dll` z osobnego drzewa najpewniej tak samo — nietestowane, niezmieniane). AMD/Intel Native i produkcyjny Generic rysują licznik przez `gauge.py`, tak jak podgląd. Kompas NVIDIA ma własną ścieżkę z `marker_r` (bez zmian), a `lean_indicator` własny renderer. Poprawka obejmuje każdy wskaźnik `form=gauge` z `ref_speed` (nie tylko `speed_text`).

### Naprawa

- Natywnie (commit `77e8ce0`, **addytywny eksport**, bez zmian struktur/ABI): `telem_nvenc_set_gauge_needle_style(handle, key, tip_px, marker_r_px, argb)`. Styl jest zapamiętywany per klucz i stosowany przy tworzeniu `GaugeIndicator` w `SetIndicators` — ten sam kontrakt co w Generic.
- Python: binding w `nvidia_config.py` (z `hasattr`), `upload_gauge_needle_styles_to_native()` w eksporterze, wywoływany przed `telem_nvenc_set_indicators` w eksporcie i w podglądzie NVIDIA. Wartości są identyczne jak w Generic (`generic_gpu_hud.gauge_needle_style`, kanwa 2160 px). Stara DLL bez eksportu → jawny komunikat w logu, bez awarii.
- DLL zbudowana kanonicznie: `tools/build_nvidia_native.py` (WinLibs clang 19.1.1, NVENC SDK 13.1), sha256 `c7ca0ec8afe43d63fd29276c314482f935aed47c06420923837f2a2810c6797a`, 4 028 460 B, zainstalowana w `runtime/nvidia/bin` i przypięta w `runtime/runtime_manifest.json` (commit `056ef8b`).

## Testy

### Kolejka GUI (harness kanoniczny `tools/queue_restart_harness.py` przez wrapper `queue_overlay_probe.py`)

Izolowane APPDATA/LOCALAPPDATA, offscreen Qt, prawdziwe `AppController/MainWindow/RenderTab`. Zadania dodane przez `ExportQueue.add_job` (żadne nie wystartowało samo: `['queued','queued']`). Konfiguracja: NVIDIA Native D3D11, AV1, P1 „Szybki”, 60 Mb/s, podgląd HUD włączony, 60 klatek. Mapa: `satellite` (Esri) z trwałego cache, klucz z Credential Manager. Dane: `Video/GX020079.mp4+.fit` (kanoniczne) oraz `K:\GoPro\GX020387.MP4` (bez FIT, **niekanoniczne**).

| Scenariusz | Wynik | Stan podglądu po kolejce (+5 s) |
|---|---|---|
| PRZED naprawą (oryginalny kod GUI, stara DLL), 2 filmy | 2/2 done | **ZAWIESZONE**: `HUD_PREPARING`, „Przygotowanie mapy” 5/5, timer aktywny, tracker kontrolera odłączony (`None`) — **błąd odtworzony** |
| PO naprawie, 2 filmy | 2/2 done, „Kolejka: 2 zadań, 2 ukończone” | `Gotowe`, nieaktywne, timer zatrzymany — **PASS** |
| A: 4 zadania (NV AV1, NV HEVC, Generic, CPU) + zmiana projektu przez użytkownika | 3 done + Generic odrzucony przy starcie (wyścig zaraz po poprzednim zadaniu) → ujawniony `NameError` (naprawiony) | po każdym zadaniu i po zmianie projektu: `Gotowe`, timer off — PASS |
| C: błąd eksportu (Generic, brakujący FIT, NV AV1) po naprawie `NameError` | Generic done, brak FIT → `error` „Plik FIT zadania nie istnieje…”, NV done; „2 ukończone, 1 z błędem”, brak tracebacków | `Gotowe`, timer off — PASS |
| B: STOP po 4 s, potem ponowienie kolejki (requeue) | zad. 1 `Anulowano`; po ponowieniu 2/2 done | po anulowaniu i po ponowieniu: `Gotowe`, timer off — PASS |

`ffprobe` wszystkich wyjść: 3840×2160, 60 klatek, ścieżka audio AAC obecna (LIVE MUX bez zmian), brak pozostawionych `*.tmp.mp4`. Procesy zakończone (żadnego python/ffmpeg po testach). Kody wyjścia: przed=2 (zawieszona nakładka), po=0, A=0 (raport „jobs_ok=False” przez odrzucony Generic przed naprawą), C=2 (oczekiwany błąd brakującego FIT), B=0.

Uwaga: zaraz po zakończeniu zadania 1 widoczny jest aktywny etap „Wczytywanie telemetrii” — to prawidłowe wczytywanie projektu zadania 2 (generacja 2), nie zawieszenie.

### Prędkościomierz — porównanie obrazów

**a) Przed kodowaniem** (ta sama kanwa 3840×2160, ten sam layout użytkownika z włączonym tylko `speed_text`, te same 3 stany syntetyczne 0 / 23,4 / 47,8 km/h, zakres 0–50, porównanie po nałożeniu na szare tło). Wzorzec: Pillow = renderer podglądu edytora i CPU.

| Renderer (stan 23,4 km/h) | MAE | max_diff | czerwone px w strefie osi |
|---|---|---|---|
| Pillow (podgląd / CPU) | 0 | 0 | 1745 |
| Generic D2D (prototyp GPU HUD) | 6,248 | 223 | 1783 |
| NVIDIA Native PRZED (050b3d3d) | 6,937 | 226 | 998 |
| NVIDIA Native PO (c7ca0ec8) | 6,248 | 223 | 1783 |

NVIDIA PO = Generic D2D co do piksela we wszystkich 3 stanach. Pozostałe MAE ≈6 względem Pillow wynika z tarczy (kreski/AA), nie z igły ani kropki — istniejąca wcześniej różnica, poza zakresem zadania.

**b) Rzeczywiste eksporty** (klatka 30, ten sam MP4+FIT, layout, 60 klatek; wzorzec = eksport CPU):

| Eksport | MAE vs CPU | czerwone px (igła + kropka) |
|---|---|---|
| CPU (renderer referencyjny) | 0 | 2263 |
| NVIDIA AV1 PRZED | 9,89 | 1279 (cienka ostra igła, brak kropki) |
| NVIDIA AV1 PO | 9,34 | 2392 (igła trapezowa + kropka) |
| NVIDIA HEVC PO | 9,01 | 2424 |
| Generic D3D11 (hevc_nvenc, HUD Pillow) | 4,50 | 2279 |

Zestawienia powiększonych fragmentów: `Z:\SportCamHUD-raporty\Raporty\P10_57D_assets\sheet_speedometer_s{0,1,2}.png` (przed kodowaniem, 2×) i `sheet_export_speedometer_f30.png` (eksporty, 2×) oraz pliki metryk JSON.

**c) Regresja DLL** (pełny HUD użytkownika, 16 wskaźników bez mapy, przed kodowaniem): nowa DLL **bez** wywołania stylu = stara DLL bit w bit (max_diff 0, 0 px we wszystkich stanach). Ze stylem różnice tylko w obszarze igły/kropki prędkościomierza (≤2003 px, bbox w obrębie licznika).

### Testy jednostkowe (ukierunkowane, bez pełnego pytest)

- Nowy `tests/test_p10_57d_queue_hud_prep_and_gauge.py` (5 testów) + `test_hud_preparation`, `test_hud_load_gate`, `test_hud_prep_progress`, `test_gauge_needle_width_parity`, `test_nvidia_telemetry_abi`, `test_first_preview_visibility`: **42 passed**.
- Testy manifestu/runtime (`test_runtime_release_provisioning`, `test_vendor_runtime_isolation`, `test_generic_pascal_portable`, `test_intel_native_distribution`, `test_single_pass_gpmf_and_dll_isolation`): **66 passed, 1 skipped**.
- Kod wyjścia pytest = 1 przez `tests/conftest.py` (`shutil.rmtree(onexc=…)` wymaga Python 3.12, uruchomiono 3.10) — istniejący wcześniej problem teardownu, nie błąd testów.
- `tests/test_generic_gpu_hud_pillow_semantics.py` nie importuje się (`pillow_form_template` nie istnieje w eksporterze) — istniejące wcześniej, niezwiązane, nieuruchamiane.

## Zmienione pliki

| Commit | Pliki |
|---|---|
| `77e8ce0` | `src/native/nvidia/d3d11_nvenc_pipeline/include/telem_nvenc_api.h`, `src/d3d11_nvenc_pipeline.{h,cpp}`, `src/telem_nvenc_native.cpp` |
| `0f28685` | `src/gui/qt/_mixins/project_mixin.py`, `src/gui/qt/widgets/video_preview.py`, `src/gui/qt/tabs/render_tab.py`, `src/ffmpeg/nvidia_config.py`, `src/ffmpeg/nvidia_native_exporter.py`, `src/ffmpeg/nvidia_native_preview.py`, `tests/test_p10_57d_queue_hud_prep_and_gauge.py` |
| `056ef8b` | `runtime/runtime_manifest.json` (pin DLL `c7ca0ec8`) |

Push: `f5cb48e..056ef8b main -> main`. **Końcowy commit: `056ef8b`.** Nie budowano EXE ani ZIP aplikacji. `def_layout.json` niezmieniony (zmiana lokalna użytkownika pozostaje niezatwierdzona).

Niezmienione zgodnie z ograniczeniami: kodeki, presety, VBR/QP, znaczniki czasu, transport NUT, LIVE MUX, brak wydzielania audio.

## NOT TESTED / ograniczenia

- AMD Native, Intel Native: brak sprzętu — NOT TESTED (analiza kodu: licznik rysowany przez `gauge.py`, problem ich nie dotyczy).
- NVIDIA Pascal (`telem_nvenc_p400*.dll`, osobne drzewo): NOT TESTED, NIE NAPRAWIONE — prawdopodobnie ma tę samą rozbieżność igły.
- Generic GPU HUD (D2D) to prototyp (`TELEM_GENERIC_GPU_HUD=1` + DLL z `build/`); produkcyjny Generic używa HUD Pillow. Prototyp porównano tylko przed kodowaniem.
- Druga para danych (`GX020387.MP4`, bez FIT) jest niekanoniczna. Odtworzony zawieszony etap to 5/5 (projekt bez FIT); zgłoszenie 6/6 dotyczy projektu z FIT i kompasem — ten sam mechanizm.
- Testy GUI w trybie offscreen (bez fizycznego okna); stan nakładki sprawdzany przez stan `VideoPreview`/timera, nie zrzut ekranu.
- Wydanie GitHub z DLL: BLOCKED (patrz status).

## Ryzyko regresji

- Niskie. Zmiany nakładki dotyczą tylko odłączonego trackera (kolejka, późne podłączenie telemetrii) i jawnego resetu. Normalne wczytywanie projektu (`_hud_load_pending=True`) ma niezmienioną ścieżkę.
- DLL: addytywny eksport, struktury bez zmian, render bez wywołania stylu bit w bit jak 050b3d3d. Nowy Python ze starą DLL działa (komunikat w logu).
- Do obserwacji: pozostała różnica tarczy NVIDIA/Generic-D2D vs Pillow (MAE ≈6 przed kodowaniem) — istniała wcześniej, poza zakresem.

## Wydajność

Nie wykonywano benchmarków. Informacyjnie z 60-klatkowych testów NVIDIA: `hud_d2d_ms` ≈3,1–3,3 ms/klatkę, FPS potoku 210–227 (krótki przebieg, nieporównywalny z benchmarkiem).

## Artefakty

- Testy i skrypty: `K:\SportCamHUD_tests\P10_57D\` (do usunięcia po akceptacji)
- Kopie dowodów i skryptów: `Z:\SportCamHUD-raporty\Raporty\P10_57D_assets\`
- Pakiet wydania DLL: `K:\SportCamHUD_build\P10_57D\release\telem-nvenc-native-win-x64.zip`
- Pliki MP4/PNG z testów na K: usunięte po skopiowaniu zestawień do `P10_57D_assets` (pozostały logi, JSON, skrypty).

## NTFY

Wysłano na `MalcerzPOP` (ntfy.sh), id `Ex11U7yoqE7n`, tytuł „SportCamHUD P10.57D: PARTIAL”.
