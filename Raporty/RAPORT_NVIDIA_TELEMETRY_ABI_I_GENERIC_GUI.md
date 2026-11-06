# RAPORT — NVIDIA Native: access violation w `telem_nvenc_set_telemetry` + Generic na NVIDIA w GUI

Data: 2026-11-02. Sprzęt: RTX 5070 Ti (adapter 0, sterownik 32.0.16.1088). Katalog: `C:\_DEV\SportCamHUD-generic`.

## 1. Zadanie

1. `OSError: access violation reading 0x…` przy `dll.telem_nvenc_set_telemetry(handle, c_states, len(states))`
   (`src/ffmpeg/nvidia_native_exporter.py`, HEVC Main10 4K P1, 54928 stanów).
2. Brak możliwości jawnego wyboru Generic D3D11 w GUI na RTX 5070 Ti.

## 2. Stan początkowy

- `git status/branch/rev-parse`: **NIEMOŻLIWE** — `.git` w tym katalogu to plik
  `gitdir: C:/_DEV/SportCamHUD/.git/worktrees/SportCamHUD-generic-p2c`, a ten katalog już nie istnieje
  (`fatal: not a git repository`). Repozytorium nie zostało naprawiane (poza zakresem). Przed edycją
  kopie oryginałów zapisano poza repo (`scratchpad/backup/`). Branch/HEAD: nieustalone.
- Aktywna DLL (`runtime/nvidia/bin/telem_nvenc_native.dll`, sha256 `45304ba3…c3a7`) wg
  `runtime/runtime_manifest.json` pochodzi ze źródeł **`native/d3d11_nvenc_modern`** (nie z
  `src/native/nvidia/d3d11_nvenc_pipeline`).

## 3. Przyczyna access violation (udowodniona)

Struktura `TelemFrameState` w Pythonie (`src/ffmpeg/nvidia_config.py`) miała **648 B**, a w DLL
(`native/d3d11_nvenc_modern/include/telem_nvenc_api.h`) ma **656 B** — nagłówek DLL kończy strukturę
dwoma dodatkowymi polami `float fit_temperature_c; int32_t has_fit_temperature;`, których Python nie miał.

`D3D11NvencPipeline::SetTelemetry` robi `m_telemetry_table.assign(states, states + count)`, czyli czyta
`count * 656` bajtów z bufora o długości `count * 648`:

- nadwyżka = 8 B × 54928 = **439 424 B** za końcem tablicy → przekroczenie strony → AV (adres z logu kończy się
  na granicy strony `…3000`);
- dla małego `count` nadwyżka mieści się w paddingu sterty i nie wybucha, **ale każdy stan po pierwszym jest
  przesunięty** (stride 656 vs 648) — czyli telemetria w HUD była po cichu błędna również w „działających”
  krótkich eksportach.

Dowody (wszystko w izolowanych procesach potomnych, GUI nie było narażone):

| Test | Wynik |
|---|---|
| Sonda ze „strażnikiem” (bufor 1 stanu przy stronie `PAGE_NOACCESS`), k = 648…655 B | **AV**; k = 656 — OK ⇒ DLL oczekuje dokładnie 656 B |
| `g++` `sizeof` wszystkich struktur z nagłówka `modern` vs `ctypes.sizeof` | jedyna rozbieżność: `TelemFrameState` 656 vs 648; pozostałe 16 struktur zgodne |
| Odtworzenie: 54928 × 648 B → `telem_nvenc_set_telemetry` | `OSError: access violation reading 0x000002D6F8E54FF0` (identyczny objaw) |
| Po poprawce: 54928 × 656 B | `set_telemetry = 1`, brak AV |

Sprawdzone i wykluczone: sygnatura `argtypes/restype` (handle = `c_void_p`, OK), żywotność buforów (tablica
trzymana w `c_states`), zakres indeksowania, zgodność DLL ze źródłami `modern` (zgodna po `sizeof`).
Kontekst „regresji”: Pascal-owe `telem_nvenc_p400*.dll` są budowane ze starego drzewa (`native/d3d11_nvenc_pipeline`,
648 B), a nowoczesna `telem_nvenc_native.dll` ze 656 B — Python miał jedną strukturę dla obu.

## 4. Zmiany

| Plik | Zmiana |
|---|---|
| `src/ffmpeg/nvidia_config.py` | `TelemFrameState` += `fit_temperature_c`, `has_fit_temperature` (656 B). Nowa `telemetry_array_for_dll()`: dla DLL `telem_nvenc_p400*` przepakowuje tablicę do 648-bajtowego stride'u (Pascal ABI), dla `telem_nvenc_native.dll` zwraca bez zmian. `argtypes` `set_telemetry` → `c_void_p`. |
| `src/ffmpeg/nvidia_native_exporter.py` | `set_telemetry` przez `telemetry_array_for_dll`; sprawdzany jest kod zwrotny (błąd → czytelny `RuntimeError` zamiast cichego pominięcia). |
| `src/ffmpeg/nvidia_native_preview.py` | to samo dla `set_telemetry_state`. |
| `src/prepared_native_hud.py` | wypełnia `fit_temperature_c/has_fit_temperature` z kolumny `fit_temperature_text` (bez niej `has_fit=0` → HUD pokazuje „--”). Wcześniejsze `nvidia_states.bin` (stride 648) są odrzucane przez `native_states_ready` (rozmiar < oczekiwany) i regenerowane. |
| `src/gui/qt/tabs/render_tab.py` | Generic w liście Encoder na NVIDIA po probe NVENC (pkt 6). |
| `tools/nvidia_short_real_export.py` | parametry `--video --fit --encoder --backend --codec --quality --bitrate --preview`; tap podglądu, monitor NVML. Domyślne wartości = dotychczasowe. |
| `tests/test_nvidia_telemetry_abi.py` (nowy) | rozmiar struktury vs nagłówek, pola ogonowe, adapter Pascal. |
| `tests/test_generic_amd_gui_availability.py` | +2 testy NVIDIA (probe OK/FAIL z powodem, adapter nie-NVIDIA). |
| `tests/test_dynamic_export_backends.py`, `tests/test_render_tab.py` | porównania bazowej listy Encoder pomijają wpis „generic” zależny od sprzętowego probe (przed zmianą test przypadku B padał na maszynie bez AMD z tego samego powodu). |

**DLL nie były modyfikowane ani przebudowywane** (poprawka po stronie Pythona; `telem_nvenc_native.dll`,
`telem_nvenc_p400*.dll` bez zmian, więc nie było potrzeby zachowywania poprzednich plików).
NIE zmieniono: AMD, Intel, CUDA, geometrii/wyglądu HUD, monitoringu NVML, live mux audio.

## 5. Eksport NVIDIA Native (harness `tools/nvidia_short_real_export.py`, ścieżka kontrolera GUI)

Dataset (UWAGA: **nie** jest to para z `BENCHMARKS.md` — plików `Video/GX020079…` itd. nie ma na tej maszynie;
użyto pary zapisanej w snapshocie rzeczywistego eksportu użytkownika, `scratch/gui_nvidia_runtime_snapshot.json`):
`K:\GoPro\2026-10-30\GX010412.MP4` + `K:\GoPro\2026-10-30\2026-10-30_14-05-59.fit`
(3840×2160, 30000/1001, 54928 klatek, HLG). Konfiguracja: encoder `nv`, backend `native_d3d11`,
`hevc_main10`, `P1`, 60M, podgląd GPU włączony.

| Pomiar | Wynik |
|---|---|
| Klatki | 300/300, kod wyjścia 0 |
| FPS (`NVIDIA PIPELINE STATS`) | **179.2** (wall 1.67 s; `hud_d2d_ms` 5.02) |
| QP | **avg_qp 17.51** (NVENC); z nagłówków slice’ów: 17.54 (16–19) |
| NVML | avg **34.83 W**, max 66.87 W, **0.0423 Wh**, 17 próbek (źródło „NVIDIA NVML”) |
| Podgląd GPU tap | skonfigurowany 960×540 @2 fps, odebrano 4 klatki 960×540 |
| MP4 | HEVC Main 10, yuv420p10le, 3840×2160, HLG (`arib-std-b67`), 300 klatek (`nb_read_frames`=300), 65.5 Mb/s |
| Audio / live mux | `[NVIDIA LIVE MUX] audio=copy`; brak `ensure_audio_cache`; MD5 zdekodowanego audio (10 s) wyjścia = MD5 źródła (`be941650…`) |
| HUD | wizualnie poprawny (klatka 150), w tym pasek temperatury FIT 26.2 °C |
| `output_validation` | `state=valid`, `has_audio=true` |

**Cel 54928 stanów:** (a) izolowany proces potomny — 54928 stanów do `telem_nvenc_set_telemetry` → OK
(natywna DLL i Pascal-owa przez adapter, także 1 i 1000); (b) pełny eksport `--frames 54928` uruchomiony na
prawdziwym potoku i **przerwany po ~75 s** (kod 124 = przerwanie przeze mnie): `provider_frames=54928
export_frames=54928`, ≥7975 klatek przy ~191 FPS, brak AV/Traceback. Pełnego 30-min filmu nie kodowano.

## 6. Generic D3D11 na NVIDIA

Ustalenia:
- W tej aplikacji Generic **nie jest** pozycją „Backend NVIDIA” (to lista `native_d3d11` / `legacy_cuda`,
  widoczna tylko dla Encoder = `nv`) ani kodekiem, tylko **osobną pozycją listy Encoder** (`generic`).
  Zgodnie z poleceniem („jak na AMD”, „nie jako kodek”) dodano go tam.
- Przyczyna braku: `RenderTab._populate_encoders` wystawiał `generic` tylko po probe AMD (vendor `0x1002`) albo
  przy `TELEM_GENERIC_D3D11_DIAGNOSTIC=1`; na NVIDIA gałąź nie istniała. DLL/zależności/probe działają
  (`telem_d3d11_generic.dll` ładuje się, probe `hevc_nvenc` Main10 4K i 8-bit OK na adapterze 0).
- Poprawka: gałąź NVIDIA wywołuje `resolve_generic_selection(1280,720,False,15000)` (probe NVENC 8-bit, w procesie
  izolowanym z timeoutem — ten sam mechanizm co AMD), wymaga adaptera `0x10DE` i dopiero wtedy dodaje `generic`.
  Eksport i tak ponownie sondował rzeczywiste wymiary/HDR.
- Gdy niedostępny: wpis „generic — niedostępny” (wyłączony), w tooltipie konkretna przyczyna; log
  `[GENERIC D3D11 GUI] vendor=NVIDIA available=… reason=…`. Zweryfikowano: `no hardware encoder passed the probe`
  oraz `Wybrany adapter Generic (Microsoft Basic Render Driver) nie jest adapterem NVIDIA (ustaw TELEM_GENERIC_ADAPTER=nvidia)`.
- Domyślne ustawienia bez zmian: Encoder = `auto`, Backend NVIDIA = `NVIDIA Native D3D11`.

Lista w GUI (offscreen, ta maszyna): Encoder = `auto, nv, cpu, generic`; Backend NVIDIA (przy `nv`) =
`NVIDIA Native D3D11, NVIDIA CUDA`. Wybranie `generic` ukrywa pole Backend NVIDIA (nie dotyczy Generic).

Eksport Generic (to samo wideo/FIT, 300 klatek, `hevc_main10`, 60M, podgląd GPU):

| Pomiar | Wynik |
|---|---|
| Ścieżka | `[GENERIC D3D11] path=GPU adapter='NVIDIA GeForce RTX 5070 Ti' encoder=hevc_nvenc main10=True`, zero-copy decode+encode (D3D11VA → NVENC) |
| FPS | **≈100.7** (300 klatek w oknie kodowania 2.98 s, `encode_window_epoch`); zgodne z wcześniejszym 94–104 |
| QP | Generic nie raportuje QP (`qp_samples=0`) — NOT AVAILABLE; z nagłówków slice’ów: 17.87 (16–20) |
| NVML | avg **44.53 W**, max 61.76 W, **0.078 Wh**, 29 próbek |
| Podgląd | post-composite GPU tap 960×540, 20 klatek |
| MP4 | HEVC Main 10, 3840×2160, HLG, 300 klatek; audio MD5 = źródło; `output_validation=valid`, `has_audio=true` |
| HUD | CPU Pillow (`hud=CPU_PILLOW_RGBA`, jak dotąd); wizualnie zgodny z Native |

## 7. Testy automatyczne

`tests/test_nvidia_telemetry_abi.py`, `test_generic_amd_gui_availability.py`, `test_generic_d3d11_selection.py`,
`test_generic_nvml_monitor.py`, `test_generic_preview_tap.py`, `test_nvidia_regression_chart_preview.py`,
`test_nvidia_4k_map_readiness.py`, `test_render_tab.py`, `test_dynamic_export_backends.py`,
`test_hud_skip_disabled_columns.py`, `test_preview_final_ready.py`: PASS.
Niepowiązane/wcześniej istniejące niepowodzenia (nie dotykałem kodu, którego dotyczą):
- `test_nvidia_dll_selector.py::test_pascal_dll_binary_is_unchanged` — sha256 `telem_nvenc_p400.dll` ≠ oczekiwany.
- `test_nvidia_p400_native_integration.py`, `test_nvidia_qp_stats.py` — `os.chdir(r"C:\_DEV\SportCamHUD")`
  (nieistniejący stary katalog) → błąd kolekcji.
- `test_telemetry_states_rate_aware.py` (2 testy) — `AttributeError` w `telemetry_states_fast.py:138`
  (`start_dt_utc` = None; linia nietknięta).

## 8. Izolacja backendów / ryzyka

- AMD, Intel: kod nietknięty. Zmiana współdzielona: `TelemFrameState`/`prepare_native_states` (Intel woła
  `prepare_native_states` tylko po to, by zapisać `nvidia_states.bin`; Intel DLL tej struktury nie używa) —
  **smoke AMD/Intel: NOT TESTED** (brak tego sprzętu na maszynie).
- Rozpoznanie ABI Pascal po nazwie pliku DLL (`telem_nvenc_p400*`). Pascal-owa ścieżka przetestowana tylko
  w izolacji `set_telemetry` na DLL `telem_nvenc_p400.dll` (brak GPU Pascal — **eksport P400: NOT TESTED**).
- Nie dodano ogólnego sprawdzenia wersji ABI w DLL (DLL nie eksportuje `sizeof`); ewentualny
  `telem_nvenc_get_abi_size()` wymagałby rekompilacji — do osobnego zadania.
- Kolumna `fit_temperature_text` istnieje tylko gdy wskaźnik jest włączony w layoucie (nie dodano jej do
  `NATIVE_STATE_EXTRA_KEYS`, by nie zwiększać kosztu dla innych layoutów).
- Obserwacja (poza zakresem): kompas w Native pokazuje „--°”, a w Generic/CPU „158°” na klatce 150 (kurtyna
  początkowa nagrania, garaż); `st.has_map_heading` zależy od `map_heading`. Nie badano.
- `.git` uszkodzony (patrz pkt 2). Skrypty z `C:\_DEV\SportCamHUD\...` (build DLL) wskazują nieistniejący katalog.
- Aplikacja zapisuje diagnostykę do `scratch/` przy każdym eksporcie; `gui_nvidia_runtime_snapshot.json`
  użytkownika został przywrócony z kopii po moich uruchomieniach.
- Wyniki, logi i MP4: poza repo (`J:\pip\tmp\claude\…\scratchpad\out_native|out_generic|out_full_start`).

## 9. Podsumowanie

| Kryterium | Status |
|---|---|
| Przyczyna AV zidentyfikowana i odtworzona | PASS |
| Poprawka + test regresyjny | PASS |
| Eksport NVIDIA Native 300 kl. (Main10, P1, podgląd, NVML, live mux, MP4) | PASS |
| Początek eksportu z 54928 stanami | PASS (przerwany po ~8 tys. klatek) |
| Generic widoczny/wybieralny w GUI po probe NVENC, z powodem gdy niedostępny | PASS |
| Eksport Generic (Main10, podgląd GPU, NVML) | PASS |
| QP Generic z natywnych statystyk | NOT AVAILABLE |
| AMD/Intel/Pascal-eksport smoke | NOT TESTED |
