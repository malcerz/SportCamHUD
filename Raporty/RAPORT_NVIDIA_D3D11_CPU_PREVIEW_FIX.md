# RAPORT — P1.2a: NVIDIA Native D3D11 (SyntaxError) + podgląd HUD w eksporcie CPU

Data: 2026-10-30 · Komputer: RTX 5070 Ti (sterownik 610.88) · Python 3.10.11 (`C:\Python\python.exe`, interpreter używany przez aplikację)
Dane testowe: `K:\GoPro\2026-10-06\GX010345.MP4` (4K, HEVC Main10 HLG, display matrix −180°) + `2026-10-06_06-22-46.fit`
Dowody: `Raporty/NVIDIA_D3D11_CPU_PREVIEW_FIX/` (harness `gpu_short_export.py`, logi, statystyki JSON, PNG; pliki MP4 nie są w repozytorium).

## 1. Stan Git przed zmianami
- Gałąź: `cpu-optimization`, HEAD `bcafc5e`. `origin/cpu-optimization` = `9d73042` (1 commit docs AMD P1.2, bcafc5e jest jego przodkiem — fast-forward możliwy, nie scalano).
- Drzewo robocze: ~1220 wpisów niezacommitowanych (778 usuniętych plików w `Raporty/`, 107 zmodyfikowanych, 338 nieśledzonych), w tym wcześniejsza praca NVIDIA (`src/ffmpeg/nvidia_native_exporter.py` +2209/−631, natywny C++ w `native/` i `src/native/nvidia`, `runtime/intel/bin/telem_intel_native.dll`). **Nic nie zostało cofnięte, zresetowane ani nadpisane.**
- Na życzenie użytkownika (propose_branch) zmiany idą na nowej gałęzi `fix/nvidia-d3d11-cpu-preview` utworzonej z `bcafc5e` przez `git switch -c` (niezacommitowane zmiany pozostały nietknięte; `cpu-optimization` bez zmian).

## 2. NVIDIA Native D3D11
### Przyczyna
`src/ffmpeg/nvidia_native_exporter.py:3033` — w f-stringu otoczonym `"..."` użyto `decode(errors="ignore")`. Python 3.10 nie dopuszcza tego samego rodzaju cudzysłowu wewnątrz wyrażenia f-stringa (dozwolone dopiero od 3.12) → `SyntaxError: f-string: unmatched '('`, eksport kończył się natychmiast. Błąd istniał **tylko w niezacommitowanej** wersji pliku (w `HEAD` tej linii nie ma).

### Poprawka (bez zmiany logiki, bez zmiany wersji Pythona)
`nvidia_native_exporter.py:3033`: `decode(errors="ignore")` → `decode(errors='ignore')`. Drugie wystąpienie `decode(errors="ignore")` (linia 2731) nie jest w f-stringu — poprawne.
Kontrole: `py_compile nvidia_native_exporter.py` = OK; `compileall -q src` (Python 3.10.11) = OK (0 błędów w całym `src`); przeszukanie `src` pod kątem `decode(errors=` — brak analogicznych wystąpień w f-stringach.

### DLL
Używana: `runtime/nvidia/bin/telem_nvenc_p400.dll` (1 783 808 B, 2026-10-29 17:05, SHA256 `b6255731c3104bff…`). To jedyna DLL w `runtime/nvidia/bin` (brak `telem_nvenc_native.dll`); `src/runtime_paths.py::get_nvidia_native_dll_if_any` na GPU innym niż P400 preferuje `telem_nvenc_native.dll`, a przy jej braku świadomie wraca do `telem_nvenc_p400.dll`. Nazwa jest historyczna (raport `RAPORT_NVIDIA_P400_DOUBLE_ROTATION_ROOT_CAUSE.md`), biblioteka jest współdzielona i działa na RTX 5070 Ti (NVENC HEVC Main10, 60/60 klatek). Nie przebudowywano jej; nie zmieniano ścieżki CUDA.

### Test rzeczywisty (60 klatek od klatki 3000, przez przycisk Render w GUI; `final/`)
| Test | Wynik |
|---|---|
| Eksporter + DLL załadowane | tak (`native_dll=…\telem_nvenc_p400.dll`) |
| Start / pierwsze klatki | `[FIRST_BITSTREAM_READY]`, pętla natywna 0→60/60 |
| Native D3D11, podgląd ON | rc=0, 60 klatek, **22,6 FPS** (pipeline), podgląd GPU: polled=5 emitted=5 received=5 displayed=5 |
| Native D3D11, podgląd OFF | rc=0, 60 klatek, **21,8 FPS** |
| Finalizacja | OK: `displaymatrix rotate=180` wstrzyknięty i zweryfikowany; `output_validation: valid, has_audio=true` |
| Wynik MP4 | HEVC Main 10, yuv420p10le, arib-std-b67/bt2020, 60 klatek, display matrix −180°, AAC LC (audio kopiowane na żywo z oryginału) |
| Pełny HUD | wizualnie potwierdzony na klatce wyjściowej (mapa, dystans, prędkościomierz, cadence, HR, kompas, bateria/solar, lean) |
Wcześniejszy przebieg (przed ostatnią poprawką CPU): 25,6 FPS / 16,8 FPS (zmienność przy 60 klatkach i rozruchu).

### NVIDIA CUDA (bez regresji)
`legacy_cuda`, podgląd ON, 60 klatek: rc=0, HEVC Main10 HLG, 60 klatek, display matrix −180°, audio AAC; PIPELINE_FPS 74,8 (REAL_EXPORT_FPS 5,4 uwzględnia rozruch przy 60 klatkach). Ścieżki CUDA nie zmieniano; współdzielony `_pipe_writer_thread` dostał opcjonalny parametr `preview_tap=None` (CUDA go nie używa), a test CUDA powtórzono po tej zmianie.

## 3. Podgląd HUD w eksporcie CPU
### Przyczyna
`render_tab.py::_start_render` instalował tap podglądu tylko dla AMD / NVIDIA / Intel. Dla CPU log pokazywał `[EXPORT PREVIEW] enabled=False backend=disabled`, a GUI chowało odtwarzacz i pokazywało „Renderowanie…” (`hud_preview_label`), do którego nic nie dostarczało klatek. Pozostawała stara ścieżka `_trigger_async_preview` (osobny render HUD + dekodowanie klatki wideo w wątku GUI-pomocniczym, co 2 s), która:
- jest wstrzymywana, gdy okno nie jest aktywne (`_preview_is_foreground()` = False — w pomiarze 3/3 wywołań),
- robi dodatkowy pełny render HUD i dekodowanie wideo — wbrew wymaganiom.
Callback CPU nie był więc podłączony do potoku; klatki nie docierały do GUI (0 payloadów `sig_export_preview_ready` w 90 klatkach).

### Rozwiązanie (bez przebudowy)
Nowy `src/ffmpeg/cpu_preview.py::CpuPreviewTap` korzysta z **istniejącej klatki RGBA HUD, którą wątek zapisujący (`_pipe_writer_thread`) i tak wysyła do FFmpeg**:
- `streaming.py:527,590-591,662-663,2273-2280` — wątek zapisu woła `preview_tap.offer(memview)` po zapisie do pipe (tylko dla `encoder=="cpu"` i gdy tap istnieje); tap jest konfigurowany geometrią strumienia i flagą rot180.
- `render_mixin.py:1554` — przekazanie `_cpu_preview_tap` do `stream_overlay_to_ffmpeg`.
- `render_tab.py:160,1336-1340,1405-1415,1447-1452,2680-2686,2730-2737` — tworzenie tapu dla CPU, użycie istniejącej bezpiecznej ścieżki „latest-only” `_on_amd_gpu_preview_frame` → sygnał Qt `sig_export_preview_ready` (kolejka Qt, brak blokowania eksportu), przełączanie checkboxa w trakcie renderu (`set_enabled`), sprzątanie przy końcu. Stara ścieżka `_trigger_async_preview` jest dla CPU nieaktywna (`_export_preview_gpu_tap=True`), więc nie ma drugiego renderu HUD.
- Tap: ≤2 klatki/s, skalowanie `INTER_AREA` do 960 px szerokości, brak kopiowania pełnej klatki (praca na widoku SHM), spłaszczenie alfa na neutralnym tle, wynik BGRA 960×540.
- Orientacja: gdy HUD jest wstępnie obrócony pod flagę kontenera 180° (`cpu_rot180_metadata`), tap obraca podgląd o 180°, więc widz widzi HUD prosto — tak jak po odtworzeniu pliku. Przy ręcznym obrocie (flip filtrami) HUD w strumieniu jest prosty — bez dodatkowego obrotu.
- Wyłączony podgląd: tap istnieje, ale `enabled=False`; koszt = jeden odczyt atrybutu na klatkę. Brak tapu (np. inne backendy) = zero kosztu.
- Wygląd HUD nie zmieniony (tło podglądu to neutralny ciemny kolor — wideo dekoduje wyłącznie FFmpeg, więc podgląd CPU pokazuje wyłącznie rzeczywiście eksportowany HUD, bez obrazu z kamery).

### Wynik naprawy
- 180° (źródło GoPro z display matrix −180°): 9/9 i 22/22 klatek podglądu dotarło do GUI (`pix_updates`), HUD prosty, identyczny z HUD w pliku wyjściowym.
- 0° (20-sekundowy fragment źródła z `-display_rotation 0`): HUD prosty i zgodny z klatką wyjściową (`Raporty/NVIDIA_D3D11_CPU_PREVIEW_FIX/run_cpu_rot0/`).
- Skalowanie: `hud_preview_label` w trybie „fit” (1104×621 w oknie testowym).

### Narzut (CPU 4K HEVC Main10, preset „balanced”, CRF, 240 klatek od klatki 1200, 3 pary naprzemiennie)
| Podgląd | Run 1 | Run 2 | Run 3 | Średnia |
|---|---|---|---|---|
| OFF | 18,4 | 18,6 | 18,6 | **18,53 FPS** |
| ON | 18,3 | 18,3 | 18,5 | **18,37 FPS** |
Narzut ≈ **0,9 %** (0,16 FPS, w granicach szumu pomiarowego). Mikropomiar `offer()` dla klatki 4K: średnio 6,3 ms (≤2×/s ≈ 1,3 % jednego wątku). Pierwsza wersja kompozycji (numpy uint16) miała 19,5 ms — zastąpiona operacjami OpenCV.
Wideo (md5 wszystkich klatek) i audio (md5) wyjściowego MP4 są **identyczne** przy podglądzie ON i OFF.

## 4. Regresje
`pytest` (Python 3.10, 130 wybranych testów: CPU P0.3/P0.4 Golden/P0.8/P1.0/indeks, NVIDIA displaymatrix/CUDA preview/chart/4K map/bbox, audio feed MP4, sync telemetrii/SmartSync, lean/rotacja, parytet podglądu eksportu, nowe 5 testów tapu): **129 passed, 10 skipped, 1 failed**.
- Niepowodzenie: `tests/test_nvidia_map_region_bounds.py::test_map_region_is_tall_enough_for_square_map_tile` (312 ≥ 348). Dotyczy geometrii regionów z `command_builder.get_layout_hud_regions` i `def_layout.json` (plik zmodyfikowany niezacommitowanie); `command_builder.py` nie jest zmieniany przeze mnie ani względem HEAD — niezwiązane z tą poprawką, nie naprawiano.
- Pominięte z kolekcji (hard-coded `os.chdir(r"C:\_DEV\SportCamHUD")`, brak katalogu na tym komputerze): `test_nvidia_p400_native_integration.py`, `test_nvidia_qp_stats.py`.
Kontrole rzeczywiste: Main10 HLG zachowane (NVIDIA Native, CUDA, CPU), rotacja −180° zachowana w NVIDIA/CPU, Golden HUD CPU i parytet (testy), synchronizacja telemetrii (HUD w klatce 3030: 06:24:30, czas 01:44 = start FIT 06:22:46 + 104 s), audio AAC kopiowane z oryginału w tym samym procesie FFmpeg (bez rozdzielania, bez cache, bez remuxu — nie zmieniano tej ścieżki). Presetów ani parametrów x265 nie zmieniano.

## 5. Git — commity i push
- Poprawka składni NVIDIA (`nvidia_native_exporter.py:3033`) **nie jest zacommitowana**: plik zawiera ~2800 linii wcześniejszych, niezacommitowanych zmian NVIDIA (i błędna linia istnieje wyłącznie w nich), więc commit pliku wciągnąłby cudzą pracę w toku. Poprawka leży w drzewie roboczym; decyzja o commicie całej wcześniejszej pracy NVIDIA należy do właściciela.
- CPU preview: commit na gałęzi `fix/nvidia-d3d11-cpu-preview` (osobno kod+test, osobno harness+raport) — SHA uzupełnione w sekcji poniżej.
- **Push: NIE wykonano** (zgodnie z wymogiem; do `cpu-optimization` nie pushowano; `origin/cpu-optimization` jest 1 commit docs przed bazą, a nowa gałąź zawiera tylko moje commity). Przed pushem: ustalić, czy poprawka NVIDIA ma trafić do commita razem z wcześniejszą pracą NVIDIA.

## 6. NOT TESTED
- Pełny eksport 31-minutowego nagrania (celowo nie wykonano), pełna długość CPU/NVIDIA.
- Ręczny obrót CPU 90°/270° w podglądzie (HUD pokazywany bez obrotu — założenie z grafu filtrów).
- Podgląd CPU z przełączeniem checkboxa podczas renderu (logika `set_enabled` dodana, nie sprawdzona w żywym GUI; test jednostkowy tylko dla tapu).
- Praca w kolejce eksportu CPU (ta sama funkcja `_start_render`, bez osobnego testu), tryb multi-plikowy.
- Wygląd podglądu na rzeczywistym ekranie użytkownika (testowano okno 1700×950 w harnessie), HDR podglądu.
- NVIDIA Native HEVC (inny niż Main10), 8-bit SDR, AV1; `test_nvidia_p400_native_integration.py` i `test_nvidia_qp_stats.py` (zależne od `C:\_DEV`).
- Przebudowa `telem_nvenc_native.dll` (nie wykonywano; używana istniejąca DLL z 2026-10-29).
- Eksport Native w pełnej wersji GUI z foreground (testy przez przycisk Render w oknie harnessu).

## 7. Commit SHA
- `57c0b7f` — fix(cpu): podgląd HUD w eksporcie CPU (kod + `tests/test_cpu_preview_tap.py`), gałąź `fix/nvidia-d3d11-cpu-preview`.
- Kolejny commit na tej samej gałęzi: harness `gpu_short_export.py`, ten raport i dowody (PNG) — SHA: `git log -2 fix/nvidia-d3d11-cpu-preview`.
- Poprawka NVIDIA (1 linia): niezacommitowana, w drzewie roboczym (patrz sekcja 5).
- Push: nie wykonano.
