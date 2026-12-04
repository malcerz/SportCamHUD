# P10.57D2 — dokończenie publikacji DLL NVIDIA Modern i uzupełnienie walidacji

Data: 2026-12-04 · Gałąź: `main` · Katalog: `C:\_DEV\SportCamHUD-generic` · Commit: `056ef8bc154236f089c6fb2c65fc6840a979fe5c`
Sprzęt testowy: NVIDIA GeForce RTX 5070 Ti (jedna aktywna karta GPU)

## Status końcowy: **PARTIAL**

- **Publikacja gotowej DLL (`nvidia-native-gaugeneedle-77e8ce0`)**: **PASS** — wydanie utworzone na GitHub Releases bez flagi `latest` (`1.17.4` pozostaje `Latest`).
- **Weryfikacja dystrybucji i `provision_runtime.py`**: **PASS** — publiczne pobranie bez uwierzytelnienia, zgodność SHA-256 i rozmiaru, izolowane `provision_runtime.py --vendors nvidia` OK, eksport `telem_nvenc_set_gauge_needle_style` potwierdzony.
- **Ukierunkowane testy pytest (Python 3.14.6)**: **PASS** — oba zestawy zakończone z `exit code=0` (`42 passed` oraz `66 passed, 1 skipped`), bez błędu teardownu.
- **Scenariusz A kolejki 4 zadań + brak zawieszonej nakładki HUD**: **PARTIAL / FAIL na przejściu kolejki** — nakładka HUD nie zawiesza się (`stuck_overlay=False`), jednak **wyścig przy przechodzeniu między zadaniami nadal występuje**: w głównym przebiegu `queue_A_4enc` zadania 1–3 (`nv av1`, `nv hevc_main10`, `generic`) zakończyły się `done`, a zadanie 4 (`cpu`) zostało odrzucone błędem `"Render start rejected (busy)"` (kod wyjścia `2`). W przebiegu diagnostycznym ze śledzeniem (`trace_run2`) wszystkie 4 zadania ukończyły się `done` (kod wyjścia `0`), co potwierdza nieterministyczny charakter wyścigu.

---

## Stan wejściowy i zabezpieczenie danych

- `git fetch origin` + `git merge --ff-only origin/main`: `Already up to date.` (`HEAD = 056ef8bc154236f089c6fb2c65fc6840a979fe5c`, równy `origin/main`).
- Lokalne zmiany użytkownika (`def_layout.json` + nieśledzone raporty/narzędzia) pozostawione nietknięte.
- Niezależny backup `def_layout.json` oraz `git diff def_layout.json` zapisany w `K:\SportCamHUD_backup\P10_57D2_20261204_133307\` (SHA-256 `BA4EEB388EE2B1721712A78E3E759102DFDAF2457005C623982EFA328D41019B` zweryfikowany przed i po testach).
- Repozytorium nie było modyfikowane; nie przebudowywano DLL, EXE ani Portable ZIP.

---

## 1. Weryfikacja pakietu i publikacja wydania GitHub

Pakiet źródłowy: `K:\SportCamHUD_build\P10_57D\release\telem-nvenc-native-win-x64.zip` (`985 369` B).

- Zawartość archiwum: `['telem_nvenc_native.dll', 'manifest.json']`.
- `telem_nvenc_native.dll`: rozmiar `4 028 460` B, SHA-256 `c7ca0ec8afe43d63fd29276c314482f935aed47c06420923837f2a2810c6797a`.
- `manifest.json` (wewnątrz ZIP, SHA-256 `9a56b469548e9ea616632aa644b29d78805a06f7f3d0c0bed924fdde59144d70`):
  - `source_commit`: `77e8ce00794aac7782ed73c251525bc55ee92126`
  - `toolchain`: `WinLibs 14.2.0posix-19.1.1-12.0.0-ucrt-r2 x86_64`, `nvenc_sdk`: `13.1`
- Walidacja funkcją `tools.provision_runtime.verify_nvidia_package` względem `runtime/runtime_manifest.json`: **OK**.
- Utworzono wydanie GitHub (`gh release create ... --latest=false`):
  - Tag: `nvidia-native-gaugeneedle-77e8ce0`
  - Target commit: `77e8ce00794aac7782ed73c251525bc55ee92126`
  - Title: `NVIDIA Native Modern DLL P10.57D (c7ca0ec8)`
  - Asset: `telem-nvenc-native-win-x64.zip`
  - URL wydania: `https://github.com/malcerz/SportCamHUD/releases/tag/nvidia-native-gaugeneedle-77e8ce0`
- Potwierdzono `repos/malcerz/SportCamHUD/releases/latest`: najnowszym wydaniem nadal pozostaje `SportCamHUD 1.17.4 (f5cb48e)` (`portable-1.17.4-f5cb48ea40461428f1b230ac634079743cb3fa1e`).

---

## 2. Weryfikacja dystrybucji

1. **Publiczne pobranie bez uwierzytelnienia** (`urllib.request` na `https://github.com/malcerz/SportCamHUD/releases/download/nvidia-native-gaugeneedle-77e8ce0/telem-nvenc-native-win-x64.zip` bez nagłówków autoryzacji):
   - Pobrano `985 369` B.
   - Rozpakowano `telem_nvenc_native.dll`: rozmiar `4 028 460` B, SHA-256 `c7ca0ec8afe43d63fd29276c314482f935aed47c06420923837f2a2810c6797a` (zgodność 100%).
2. **Zgodność manifestu w repozytorium**:
   - `py -3.14 tools/provision_runtime.py --check --vendors common,amd,intel,nvidia,generic,app` → `provision: OK`, `exit code=0`.
   - Opcjonalne (`required: false`) `avdevice-63.dll` i `avfilter-12.dll` w `intel` oznaczone `MISSING` zgodnie z manifestem („not shipped”).
3. **Izolowany runtime `provision_runtime.py`** (katalog tymczasowy z kopią `tools/provision_runtime.py` i manifestów z `runtime/`):
   - `--check --no-download --vendors nvidia` przed pobraniem → `MISSING` dla obu DLL NVIDIA, `exit code=1`.
   - `--vendors nvidia` (pobranie z GitHub Releases) → `[nvidia] downloaded runtime/nvidia/bin/telem_nvenc_native.dll`, `[nvidia] downloaded runtime/nvidia/bin/telem_nvenc_p400.dll`, `provision: OK`, `exit code=0`.
   - `--check --vendors nvidia` po pobraniu → `ok` dla obu DLL, `provision: OK`, `exit code=0`.
   - Rozmiar pobranej DLL `4 028 460` B, SHA-256 `c7ca0ec8afe43d63fd29276c314482f935aed47c06420923837f2a2810c6797a`.
   - Test podmiany przestarzałej DLL (`stale-dll-bytes`) w tym samym izolowanym runtime → automatycznie zastąpiona wersją przypiętą z wydania (`exit code=0`).
4. **Dostępność nowego eksportu**:
   - `ctypes.WinDLL` na świeżo pobranej przez `provision_runtime.py` bibliotece `telem_nvenc_native.dll`: symbol `telem_nvenc_set_gauge_needle_style` obecny (`<_FuncPtr>`, `exit code=0`).

---

## 3. Uzupełnienie walidacji (wyłącznie Python 3.14.6)

### 3.1. Ukierunkowane testy pytest

| Zestaw | Wynik | Czas | Exit code |
|---|---|---|---|
| `test_p10_57d_queue_hud_prep_and_gauge.py`, `test_hud_preparation.py`, `test_hud_load_gate.py`, `test_hud_prep_progress.py`, `test_gauge_needle_width_parity.py`, `test_nvidia_telemetry_abi.py`, `test_first_preview_visibility.py` | **42 passed** | 6.30 s | **0** |
| `test_runtime_release_provisioning.py`, `test_vendor_runtime_isolation.py`, `test_generic_pascal_portable.py`, `test_intel_native_distribution.py`, `test_single_pass_gpmf_and_dll_isolation.py` | **66 passed, 1 skipped** (`test_canonical_export_60_frames_intel_qsv`, brak QSV) | 21.53 s | **0** |

Błąd teardownu `conftest.py` (`shutil.rmtree(onexc=...)`) z Pythona 3.10 nie występuje na Pythonie 3.14.6.

### 3.2. Scenariusz A kolejki 4 zadań + stan nakładki HUD

Uruchomiono `Z:\SportCamHUD-raporty\Raporty\P10_57D_assets\queue_overlay_probe.py` pod `py -3.14` (izolowane `APPDATA`/`LOCALAPPDATA`, offscreen Qt, podgląd HUD włączony, 60 klatek, kanoniczna para `Video/GX020079.mp4` + `Video/GX020079.fit`, mapa `satellite`, `--after-load Video/GX020079.mp4`, katalog roboczy `K:\SportCamHUD_tests\P10_57D2\queue_A_4enc`).

| Zadanie w kolejce | Status | FPS | Wyjście (`ffprobe`) |
|---|---|---|---|
| 1. NVIDIA Native AV1 (`nv`, `av1`) | `done` | 191.29 | `out_1_nv_av1.mp4`: `av1`, `3840x2160`, `yuv420p10le`, `arib-std-b67`/`bt2020`, `60` klatek, audio `aac` (`94` ramek), `2.005 s` |
| 2. NVIDIA Native HEVC (`nv`, `hevc_main10`) | `done` | 191.05 | `out_2_nv_hevc_main10.mp4`: `hevc`, `3840x2160`, `yuv420p10le`, `arib-std-b67`/`bt2020`, `60` klatek, audio `aac` (`94` ramek), `2.005 s` |
| 3. Generic D3D11 (`generic`, `hevc_nvenc`) | `done` | 22.49 | `out_3_generic_av1.mp4`: `hevc`, `3840x2160`, `yuv420p10le`, `arib-std-b67`/`bt2020`, `60` klatek, audio `aac` (`93` ramek), `2.002 s` |
| 4. CPU (`cpu`, `av1`) | **`error`** | 0.00 | Brak pliku wyjściowego — `error: "Render start rejected (busy)"` |

- Etykieta końcowa kolejki: `Kolejka: 4 zadań, 3 ukończone, 1 z błędem`, `wall_s=21.5`, kod wyjścia `2`.
- Brak osieroconych plików `*.tmp.mp4` i procesów `python`/`ffmpeg`.
- Stan nakładki HUD po każdym zadaniu, po 5 s od zakończenia kolejki (`queue_end_settle_5s`) oraz po ponownym otwarciu filmu przez użytkownika (`after_load`, `t_load_s=4.8 s`):
  `preview_preparing_active=False`, `preparing_timer_active=False`, `preparing_overlay_visible_flag=False`, `preview_stage="Gotowe"`, `ctrl_hud_prep=None`, `project_ready=True`. Nakładka HUD nie zawiesza się (**PASS**).

### 3.3. Przyczyna nadal występującego wyścigu między zadaniami

W głównym przebiegu `queue_A_4enc.log` zarejestrowano powtórne wystąpienie tego samego wyścigu (tym razem między zadaniem 2, 3 i 4), a dodatkowy przebieg ze śledzeniem w pamięci (`trace_run2`, wszystkie 4 zadania `done`, kod wyjścia `0`) potwierdził dokładny mechanizm:

1. **Podwójne/potrójne wywołanie `ExportQueue.notify_render_done` z dwóch wątków oraz okno TOCTOU w `src/gui/export_queue.py:713-786`**:
   - Na końcu eksportu `TeleM-RenderWorker` w `src/gui/qt/_mixins/render_mixin.py:913-916` kolejno: (a) wywołuje `emit_terminal_state("completed", ...)` (sygnał Qt na `MainThread` → `RenderTab._end_render()` (`render_tab.py:6740,7683`) → `notify_render_done`), (b) emituje `sig_render_finished` (`MainThread` → `RenderTab._on_finished()` (`render_tab.py:7373`) → `notify_render_done`), (c) sam bezpośrednio wywołuje `_notify_queue()` → `notify_render_done` z wątku `TeleM-RenderWorker`.
   - W `ExportQueue.notify_render_done` (`src/gui/export_queue.py:713-719`) sprawdzenie `already_done = job.render_status in ("done", "error", "cancelled", "qp_analysis")` oraz wyzerowanie `self._active_render_id = None` (linia 719) odbywają się pod `self._lock`, **ale aktualizacja `job.render_status = "done"` następuje dopiero w linii 785, już poza `self._lock`**. Ponadto linia 719 zeruje `self._active_render_id` bez warunku `self._active_render_id == job_id` (w przeciwieństwie do linii 870 w `_qp_analysis_worker`).
   - Skutek obserwowany w `queue_A_4enc.log`: po zadaniu 2 (`6ca8b706`) `TeleM-RenderWorker` zalogował `RENDER DONE` o `13:36:52.955`, `TeleM-ExportQueue` podniósł zadanie 3 (`6f4a9f61` Generic) o `13:36:52.971` (`render_started_at = 1796387812.9602`), po czym `MainThread` również przeszedł bramkę `already_done` (wszedł przed ustawieniem `"done"`) i zalogował `RENDER DONE` dla `6ca8b706` o `13:36:52.973`, a `TeleM-ExportQueue` podniósł zadanie 4 (`74750c95` CPU) o `13:36:53.014` (`43 ms` po zadaniu 3) mimo trwającego rozruchu zadania 3. Oba zadania trafiły na `MainThread`; zadanie 3 rozpoczęło render (`self._rendering = True`), a zadanie 4 zostało odrzucone w `RenderTab._start_render` (`render_tab.py:3025`) komunikatem `"Render start rejected (busy)"`.

2. **Wyścig sygnału startu następnego zadania względem `RenderTab._end_render()` (`self._rendering = False`)**:
   - W `trace_run2` `TeleM-RenderWorker` wywołał `notify_render_done` zanim `MainThread` zdążył wykonać `_end_render()`: `TeleM-ExportQueue` podniósł kolejne zadanie i wyemitował `sig_queue_dispatch_render` o `...30.444`, podczas gdy `MainThread` wszedł do `_end_render()` dopiero o `...30.482` (`38 ms` później). Jeśli `MainThread` obsłuży `sig_queue_dispatch_render` przed `_end_render()` (szczególnie gdy projekt jest już wczytany i dispatch idzie bezpośrednio do `_launch_queue_job`), `_start_render()` zobaczy `self._rendering == True` i odrzuci nowe zadanie jako `busy`.

---

## NOT TESTED / ograniczenia

- Nie wykonywano testów na sprzęcie AMD/Intel ani Pascal (`telem_nvenc_p400*.dll`) — poza zakresem P10.57D2.
- Nie powtarzano testów eksportowych jakości/porównań licznika, nie uruchamiano pełnego `pytest` ani benchmarków, nie budowano EXE/Portable ZIP zgodnie z ograniczeniami zadania.
- Artefakty testowe z tej weryfikacji znajdują się wyłącznie w `K:\SportCamHUD_tests\P10_57D2\` (nie w repozytorium).
