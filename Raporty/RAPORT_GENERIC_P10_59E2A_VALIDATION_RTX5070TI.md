# SportCamHUD — P10.59E2a: końcowa walidacja Generic D3D11 (`MALCERZPC` / RTX 5070 Ti)

- **Data:** 2026-12-10
- **Stanowisko:** `MALCERZPC` — `AMD Ryzen 9 5950X 16-Core Processor` (16C/32T), `NVIDIA GeForce RTX 5070 Ti` (`vendor=0x10de`, `device=0x2c05`, LUID `00000000:000149c6`, VRAM `16303 MiB`, PCI `00000000:2D:00.0`), Windows 11, Python `3.14.6` x64
- **Wersja sterownika GPU:** NVIDIA `610.88` (WDDM `32.0.16.1088`, 2026-07-22, VBIOS `98.03.58.00.92`)
- **Katalog roboczy:** `<REPO_ROOT>`
- **Gałąź / aktualny commit:** `main` (`3e09054` → fast-forward do `248dee8de090065091b5cf8d92ae19bc2bf95b7b`, zawiera wymagany minimalny commit `e2a313c93c0b99817d9f6908593106ccdabe30d6`, `P10.59E3` oraz `P10.59E4`)
- **Pełny SHA-256 Generic (`sc_h_d3d11_generic.dll`):** `8bb2a2a8d26eb4de7898b4361688a83e1ba9db8c5482c8be25209b01ee90fc73`
- **Status końcowy:** **PASS** *(pełna walidacja Generic D3D11 oraz współistnienia NVIDIA Native na RTX 5070 Ti na bieżącym `main` `248dee8`; 2 błędy w `pytest` wynikają wyłącznie ze stanu środowiska deweloperskiego stanowiska — brak opcjonalnego pakietu dev `pefile` oraz nieusunięty historyczny plik `runtime/intel/bin/telem_intel_native.dll`, nieładowany przez aplikację — zero błędów w kodzie i bibliotekach DLL)*
- **Gotowość do wydania `1.19.0`:** **TAK** *(wszystkie 7 opublikowanych bibliotek `SC_H` zweryfikowane; Generic D3D11 `8bb2a2a8...` zwalidowany bez przebudowywania na RTX 5070 Ti wraz z pełnym współistnieniem NVIDIA Native)*

---

## 1. Zabezpieczenie danych, aktualizacja Git i synchronizacja runtime

1. **Kopia zapasowa danych użytkownika i lokalnych zmian:** `<BACKUP_ROOT>` (`def_layout.json`, `presets/`, `%APPDATA%\SportCamHUD\app_preferences.json`, `%APPDATA%\SportCamHUD\export_queue.json`, `%LOCALAPPDATA%\SportCamHUD\`).
2. **Aktualizacja `main` (fast-forward):** `git fetch origin` + `git merge --ff-only origin/main` (`3e09054c219132ca0a075d642a2c88d38f10a49d` → `248dee8de090065091b5cf8d92ae19bc2bf95b7b`). Nie użyto `git reset --hard` ani `git clean`, nie zmieniano kodu ani manifestu, nie przebudowywano żadnej DLL.
3. **Provisioning runtime:**
   - `py -3.14 tools/provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app` → `provision: OK` (`rc=0`).
   - `py -3.14 tools/provision_runtime.py --check --vendors common,amd,intel,nvidia,generic,generic_pascal,app` → `provision: OK` (`rc=0`; opcjonalne `intel/bin/avdevice-63.dll` i `intel/bin/avfilter-12.dll` oznaczone `MISSING`; 10 historycznych plików `telem_*` w `runtime/` zaraportowane jako `ARCHIVABLE` z `--archive-legacy`, nieładowane przez aplikację).
4. **Nienaruszalność danych użytkownika po testach (SHA-256 identyczne z kopią zapasową):**
   - `def_layout.json`: `BA4EEB388EE2B1721712A78E3E759102DFDAF2457005C623982EFA328D41019B` (**UNCHANGED**)
   - `%APPDATA%\SportCamHUD\app_preferences.json`: `861935B23A40BAA128FD87013E35348DCD49F15982EBE04485A3BD497796BA49` (**UNCHANGED**)
   - `%APPDATA%\SportCamHUD\export_queue.json`: `19208EA191932EA623D40F6062BFC7CB0B8EFE911F5ACF3B807C64705BAC2C2B` (**UNCHANGED**)

---

## 2. Kontrola runtime — wszystkie 7 bibliotek `SC_H` i ścieżki ładowania

| Biblioteka | Ścieżka w `runtime/` | Rozmiar | Pełny SHA-256 | Oczekiwany prefiks | Status |
|---|---|---|---|---|---|
| `sc_h_amd_native.dll` | `runtime/amd/bin/sc_h_amd_native.dll` | `323584 B` | `976dbb905445e92d94685bfede09a22fac0ae55148e7382ef2c99676e6267c56` | `976dbb90` | **PASS** |
| `sc_h_gpmf_native.pyd` | `runtime/common/telemetry/gpmf/sc_h_gpmf_native.pyd` | `685568 B` | `b22f539d96a361a4be2f990ca0839074ff7e84362fc8f0dd57f56b668f4f39d1` | `b22f539d` | **PASS** |
| `sc_h_trackup_rotate.dll` | `runtime/generic/bin/sc_h_trackup_rotate.dll` | `15872 B` | `9a521957808d82b0b2824f186fd39814c03bbadfa024c9a409f5a75af2ab6077` | `9a521957` | **PASS** |
| `sc_h_nvenc_native.dll` | `runtime/nvidia/bin/sc_h_nvenc_native.dll` | `4033478 B` | `13b67e5061f196f18dd332b88235632f4dfc776eb1c751dd14cd401f2b375d2b` | `13b67e50` | **PASS** |
| `sc_h_nvenc_p400.dll` | `runtime/nvidia/bin/sc_h_nvenc_p400.dll` | `1780736 B` | `f0ff449ebdcd2884c813a677ce1f2919bd4e8e32f28a65a45a062698db8f1ca0` | `f0ff449e` | **PASS** |
| `sc_h_intel_native.dll` | `runtime/intel/bin/sc_h_intel_native.dll` | `283136 B` | `7110b6c854af7a978b7d0aa397453ace9386e333581ea99000a8dbd57574e5aa` | `7110b6c8` | **PASS** |
| `sc_h_d3d11_generic.dll` | `runtime/generic/bin/sc_h_d3d11_generic.dll` | `116736 B` | `8bb2a2a8d26eb4de7898b4361688a83e1ba9db8c5482c8be25209b01ee90fc73` | `8bb2a2a8` (pełny) | **PASS** |

### Kontrola `sc_h_d3d11_generic.dll` i rzeczywiście załadowanych modułów

- **ABI:** `sc_h_generic_get_abi_version() == 2` (**PASS**).
- **Rozmiar konfiguracji:** `ctypes.sizeof(ScHGenericPipelineConfig) == 200 B` (**PASS**).
- **Eksporty PE:** dokładnie **17** eksportów `sc_h_generic_*`, `0` starych symboli `tg_*` / `telem_*`, `0` eksperymentalnych eksportów `sc_h_generic_hud_*` (**PASS**).
- **Weryfikacja ABI FFmpeg (`sc_h_generic_verify_libav_abi`):** `rc=0` — `ABI_OK runtime avcodec 63.1.101 avformat 63.1.101 avutil 61.1.101 (9.0.1-full_build-www.gyan.dev) headers 63.20/63.10/61.14` (**PASS**).
- **Color capabilities (`sc_h_generic_get_color_caps()`):** zwraca `0x0F` (`SC_H_GENERIC_COLOR_CAP_SDR8_BT709 [0x1] | HLG10_BT2020 [0x2] | SDR10_BT709 [0x4] | SIGNAL_FIELD [0x8]`). Uwaga: raport E2 (linia 80) oraz treść zadania wymieniają `0x1F` — jest to rozbieżność dokumentacyjna w raporcie E2 (kod C++ w `sc_h_d3d11_generic.cpp:521-524` definiuje 4 bity = `0x0F`).
- **Domyślny renderer HUD:** `CPU_PILLOW_RGBA` (potwierdzone w `generic_stats.json` i logach wszystkich eksportów; `gpu_hud_ok=0`, brak aktywacji eksperymentalnego Generic GPU HUD).
- **Rzeczywiście załadowane ścieżki DLL (`psutil.Process.memory_maps()` oraz logi eksportu):**
  - Generic D3D11: `<REPO_ROOT>\runtime\generic\bin\sc_h_d3d11_generic.dll`
  - Współdzielone FFmpeg Generic: `<REPO_ROOT>\runtime\generic\bin\{avcodec-63.dll, avformat-63.dll, avutil-61.dll, swresample-7.dll}`
  - NVIDIA Native: `<REPO_ROOT>\runtime\nvidia\bin\sc_h_nvenc_native.dll` (`sha256=13b67e50...`)
  - **Brak załadowanych `telem_*.dll`:** `0` załadowanych legacy bibliotek w procesie.

---

## 3. Wyniki eksportów sprzętowych na RTX 5070 Ti (120 klatek, VBR 40 Mb/s, HUD ON, podgląd GPU ON)

Wszystkie trzy eksporty uruchomiono kanonicznym harnessem `tools/generic_d3d11_real_export.py` do katalogu `<OUT_ROOT>\`.

| Parametr | 1. Generic D3D11 — GoPro HLG Main10, 4K | 2. Generic D3D11 — Insta360 SDR Full, 1080p | 3. NVIDIA Native — GoPro HLG Main10, 4K (współistnienie) |
|---|---|---|---|
| Materiał źródłowy | `<GOPRO_HLG_4K>` + `<GOPRO_FIT>` | `<INSTA360_SDR_FULL>` + `<INSTA360_FIT>` | `<GOPRO_HLG_4K>` + `<GOPRO_FIT>` |
| Backend / GPU / Enkoder | `generic_d3d11` / `NVIDIA GeForce RTX 5070 Ti` / `hevc_nvenc` | `generic_d3d11` / `NVIDIA GeForce RTX 5070 Ti` / `hevc_nvenc` | `nv` / `NVIDIA GeForce RTX 5070 Ti` / `nv` (`hevc_main10`, `sc_h_nvenc_native.dll`) |
| Fallback / Dekoder / Zero-copy | `none` / `D3D11VA` / `zc_dec=1, zc_enc=1, base_upload=0` | `none` / `D3D11VA` / `zc_dec=1, zc_enc=1, base_upload=0` (4K→1080p) | `none` / `D3D11VA` / natywny shader D3D11 + NVENC |
| Renderer HUD | `CPU_PILLOW_RGBA` (`hud_mode=full`, 17/34 aktywnych) | `CPU_PILLOW_RGBA` (`hud_mode=full`, 17/34 aktywnych) | NVIDIA Native D3D11/D2D1 (17/34 aktywnych) |
| Kolor / Zakres / Format (`ffprobe`) | `hevc Main 10`, `3840x2160`, `yuv420p10le`, `pc/bt2020nc/arib-std-b67/bt2020` (`color_signal=2`) | `hevc Main`, `1920x1080`, `yuvj420p`, `pc/bt709/bt709/bt709` (`color_signal=1`) | `hevc Main 10`, `3840x2160`, `yuv420p10le`, `pc/bt2020nc/arib-std-b67/bt2020` (`vui=9/18/9`) |
| Orientacja (`displaymatrix`) | `rotation=-180` (zweryfikowano, poprawna pionowa na `frame60.png`) | `rotation=-180` (zweryfikowano, poprawna pionowa na `frame60.png`) | `rotation=-180` (zweryfikowano, poprawna pionowa na `frame60.png`) |
| VBR / Bitrate rzeczywisty | `40000 / max 50000 / vbv 80000 kbps` → `43.68 Mbps` | `40000 / max 50000 / vbv 80000 kbps` → `41.59 Mbps` | VBR 40M Quality → `44.95 Mbps` |
| QP | `None` (n/a dla `hevc_nvenc` libav w Generic) | `None` (n/a dla `hevc_nvenc` libav w Generic) | `mean_qp=21.08` (`min=15, max=24, I=20.0, P=17.7, B=22.24`) |
| Podgląd GPU | `delivered=8` (`offered=8, captured=8, ready=8, errors=0`, `960x540`) | `delivered=8` (`offered=8, captured=8, ready=8, errors=0`, `960x540`) | `displayed=3` (`polled=3, emitted=3, received=3`, `960x540`) |
| LIVE MUX / Audio / A-V sync | `LIVE MUX exit=0`, `aac 48kHz stereo`, `dur_v=4.004s / dur_a=3.989s` (`Δ=0.0147s`) | `LIVE MUX exit=0`, `aac 48kHz stereo`, `dur_v=4.004s / dur_a=3.989s` (`Δ=0.0147s`) | `NVIDIA LIVE MUX audio=copy`, `aac 48kHz stereo`, `dur_v=4.004s / dur_a=4.011s` (`Δ=0.0067s`) |
| PTS/DTS i pełne dekodowanie | Video (120) i Audio (187) DTS monotoniczne; `ffmpeg -f null -` `rc=0`, `0` błędów | Video (120) i Audio (187) DTS monotoniczne; `ffmpeg -f null -` `rc=0`, `0` błędów | Video (120) i Audio (188) DTS monotoniczne; `ffmpeg -f null -` `rc=0`, `0` błędów |
| Pośrednie pliki audio | **BRAK** (`[]`, brak referencji w logu) | **BRAK** (`[]`, brak referencji w logu) | **BRAK** (`[]`, brak referencji w logu) |
| FPS (aktywny potok / eksport / sesja) | `94.16 / 35.21 / 23.21 FPS` (`wall=5.17 s`) | `223.97 / 53.48 / 29.61 FPS` (`wall=4.05 s`) | `92.25 / 92.25 / 40.76 FPS` (`wall=2.94 s`) |
| Moc i energia GPU (NVIDIA NVML) | `avg=45.52 W`, `max=58.45 W`, `0.0633 Wh` (`26` próbek) | `avg=43.43 W`, `max=46.77 W`, `0.0491 Wh` (`20` próbek) | `avg=44.48 W`, `max=71.28 W`, `0.0440 Wh` (`15` próbek) |
| Moc i energia CPU (Core Temp) | `avg=117.54 W`, `max=133.41 W`, `0.1669 Wh` (`11` próbek) | `avg=104.79 W`, `max=114.10 W`, `0.1034 Wh` (`8` próbek) | `avg=109.06 W`, `max=115.81 W`, `0.0775 Wh` (`6` próbek) |
| Inspekcja wizualna `frame60.png` | **PASS** — poprawne kolory HLG, mapa, prędkościomierz z czerwoną kropką i obrysem, wykresy HR/Cadence, Lean, EXP/ISO | **PASS** — poprawne kolory SDR Full, mapa, prędkościomierz, wykresy, wszystkie wskaźniki czytelne | **PASS** — pełna zgodność wizualna z Generic HLG 4K |

---

## 4. Geometria prędkościomierza (`marker_size=7`, `CPU_PILLOW_RGBA`)

Zweryfikowano funkcję `resolve_gauge_marker_outline_px(min_dim)` (`src/indicators/gauge.py:325`) oraz bezpośredni pomiar wyrenderowanej tekstury RGBA (`compose_overlay` na `def_layout.json`, `show_marker=True` vs `show_marker=False`):

| Rozdzielczość | Oczekiwane (wypełnienie / obrys) | `resolve_gauge_marker_radius_px(7, h)` | `resolve_gauge_marker_outline_px(h)` | Pomiar RGBA wypełnienia | Pomiar RGBA obrysu (L/R/T/B) | `show_marker=False` (czerwone px) | Szerokość wskazówki (baza, koniec) | Status |
|---|---|---|---|---|---|---|---|---|
| `540p` (`960×540`) | `12 px` / `1 px` | `7 px` | `1 px` | `12×12 px` | `1 / 1 / 1 / 1 px` | `0 px` | `(3.00, 2.00)` | **PASS** |
| `720p` (`1280×720`) | `16 px` / `1 px` | `9 px` | `1 px` | `16×16 px` | `1 / 1 / 1 / 1 px` | `0 px` | `(4.40, 3.07)` | **PASS** |
| `1080p` (`1920×1080`) | `24 px` / `2 px` | `14 px` | `2 px` | `24×24 px` | `2 / 2 / 2 / 2 px` | `0 px` | `(7.20, 5.20)` | **PASS** |
| `4K` (`3840×2160`) | `48 px` / `4 px` | `28 px` | `4 px` | `48×48 px` | `4 / 4 / 4 / 4 px` | `0 px` | `(15.60, 11.60)` | **PASS** |

**Rozstrzygnięcie niespójności z raportu E2:** **TAK — raport E2 (`RAPORT_GENERIC_P10_59E2_GENERIC_D3D11_RENAME.md`, sekcja 5) błędnie podał stały obrys `1 px` we wszystkich rozdzielczościach.** Rzeczywisty produkcyjny renderer `CPU_PILLOW_RGBA` oraz `resolve_gauge_marker_outline_px()` generują obrys proporcjonalny (`1 / 1 / 2 / 4 px` dla `540p / 720p / 1080p / 4K`), w 100% zgodny z oczekiwaną specyfikacją.

---

## 5. Testy automatyczne i test kolejki Generic (STOP + ponowienie)

### Zestaw `pytest` (8 modułów: 6 wymaganych + 2 sprzętowe RTX / E4)

Uruchomione moduły:
- `tests/test_p10_59e2_generic_d3d11_rename_and_env.py`
- `tests/test_generic_d3d11_abi_compat.py`
- `tests/test_generic_d3d11_selection.py`
- `tests/test_generic_preview_tap.py`
- `tests/test_runtime_release_provisioning.py`
- `tests/test_vendor_runtime_isolation.py`
- `tests/test_p10_59e4_generic_avg_qp.py`
- `tests/test_generic_nvenc_and_cpu_power_fix.py`

**Wynik:** **`110 passed, 1 skipped, 2 failed`** w `27.42 s`:
- **1 skipped:** `test_generic_d3d11_abi_compat.py::test_backup_dll_is_abi_v1_and_detected` (brak starej kopii ABI v1 w `runtime/generic/bin/` — oczekiwane).
- **2 failed (wyłącznie stan środowiska deweloperskiego na stanowisku, brak błędów w kodzie/DLL):**
  1. `test_p10_59e2_generic_d3d11_rename_and_env.py::test_sc_h_generic_dll_has_exact_17_sc_h_exports_and_abi_v2`: brak pakietu dev `pefile` w Pythonie 3.14 (`ModuleNotFoundError: No module named 'pefile'`). Kontrakt 17 eksportów `sc_h_generic_*` i ABI v2 został zweryfikowany niezależnie własnym parserem PE w sekcji 2.
  2. `test_vendor_runtime_isolation.py::test_intel_runtime_isolated`: w katalogu roboczym `runtime/intel/bin/` nadal leży nieusunięty historyczny plik `telem_intel_native.dll` (`sha256=7cc71ac2b9f0`, nieładowany przez aplikację).

### Test kolejki Generic — STOP i ponowienie (`tools/queue_restart_harness.py`)

- **Zadanie:** `<GOPRO_HLG_4K>` + FIT, `--encoder generic --frames 240 --bitrate 40M --preview`, katalog `<OUT_ROOT>\queue_stop_retry`.
- **STOP (`--cancel-after 3.5`):** `status="cancelled"`, `error="Anulowano"`, `partials_locked=[]`, `output_exists=false`, `wall_s=6.5`, `window_closed=true`.
- **Ponowienie (`--requeue`):** `status="done"`, `error=""`, `fps=51.11`, `output_exists=true`, `partials_locked=[]`, `wall_s=11.7`, `window_closed=true`, `REQUEUE_EXIT=0`.
- **Procesy potomne po zakończeniu:** `0` osieroconych procesów (`Win32_Process` puste dla `ffmpeg` / `ffprobe` / `python` SportCamHUD).

---

## 6. Wykryte problemy i rekomendacje

1. **Błąd dokumentacyjny w raporcie E2 — obrys kropki prędkościomierza:** raport E2 podał stałe `1 px` zamiast rzeczywistego `1 / 1 / 2 / 4 px`. Kod i renderer są w 100% poprawne — brak wymaganej poprawki w kodzie.
2. **Błąd dokumentacyjny w raporcie E2 — `color_caps` `0x1F` vs `0x0F`:** `sc_h_generic_get_color_caps()` zwraca `0x0F` (4 zdefiniowane bity: `0x1 | 0x2 | 0x4 | 0x8`), a nie `0x1F`. Kod działa poprawnie dla SDR8, SDR10 i HLG10; w dokumentacji/checklistach należy posługiwać się wartością `0x0F`.
3. **Środowisko deweloperskie stanowiska `MALCERZPC`:**
   - Do pełnego zaliczenia testów PE (`pefile`) na stanowisku dev: zainstalować opcjonalną zależność dev (`py -3.14 -m pip install pefile`).
   - Do pełnego zaliczenia `test_intel_runtime_isolated` i czystości drzewa `runtime/`: uruchomić jednorazowo `py -3.14 tools/provision_runtime.py --archive-legacy` (archiwizuje 10 historycznych plików `telem_*` poza `runtime/` bez usuwania).

---

## 7. Podsumowanie końcowe

- **Status:** **PASS**
- **Gotowość do wydania `1.19.0`:** **TAK** (Generic D3D11 `sc_h_d3d11_generic.dll` `8bb2a2a8...` oraz współistnienie z NVIDIA Native `sc_h_nvenc_native.dll` `13b67e50...` w pełni potwierdzone na `NVIDIA GeForce RTX 5070 Ti` bez przebudowywania bibliotek i bez naruszenia danych użytkownika).
