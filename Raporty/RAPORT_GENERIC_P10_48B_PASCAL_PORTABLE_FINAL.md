# SportCamHUD — P10.48B: końcowy test pakietu portable na Pascalu

- **Data:** 2026-11-27
- **Stanowisko:** Intel Core i5-12400 + **NVIDIA Quadro P400** (Pascal GP107, `cc 6.1`, 2048 MiB VRAM, sterownik `582.78` / `32.0.15.8278`, max NVENC API `13.0`)
- **Repozytorium:** `malcerz/SportCamHUD`
- **Wydanie (GitHub Release):** [`runtime-p10-48`](https://github.com/malcerz/SportCamHUD/releases/tag/runtime-p10-48)
- **Commit docelowy:** `b6595402fd57f7997fdb70b4836ad3aba75a321b` (`build_meta.json`: `{"commit": "b659540"}`)
- **Pakiet portable:** `SportCamHUD-1.15-p10-48-b659540-win64-portable.zip` (`678 444 324 B`)
- **SHA-256 pakietu (zweryfikowany):** `52fa10b2f2a2cb5a24b80316628de139d19398546026069b2144bf4d7349f795` (**zgodny z oczekiwanym**)
- **Izolacja uruchomienia:** wyłącznie wbudowany Python `3.14.6` (`python\python.exe -s -E`) i komponenty rozpakowanego pakietu (`<PORTABLE_ROOT>`); kanoniczny harness (`tools/generic_d3d11_real_export.py`) z checkoutu `SportCamHUD-p10-40-clean` uruchomiony przez izolowany launcher bez dodawania checkoutu do `sys.path` (`foreign_src_count=0`, `foreign_dll_count=0`).
- **Materiał testowy (kanoniczny z `BENCHMARKS.md`):** `GX020079.MP4` (4K HEVC Main 10 HLG, `rotation=-180`, 1131 kl.) + `Morning_Ride.fit` (lokalna kopia FIT dla `GX020079`, zgodna z P10.38–P10.45), layout `def_layout.json` z pakietu portable (`sha256: c35242d7bb020ff29be12cf724baf304b532b3c5ecaf0da1bfeded29ef13e38a`).
- **Rekomendacja końcowa:** **PASS**

---

## 1. Weryfikacja pakietu i faktycznie załadowanych bibliotek

Pakiet `SportCamHUD-1.15-p10-48-b659540-win64-portable.zip` został pobrany bezpośrednio z wydania GitHub `runtime-p10-48` do istniejącego katalogu pakietów i rozpakowany w `SportCamHUD-p10-40-clean\scratch\p10_48b\portable\SportCamHUD`. Żadne istniejące instalacje ani główne katalogi nie zostały zmodyfikowane ani nadpisane.

W trakcie audytu procesu (`psapi.EnumProcessModulesEx` na wbudowanym `python\python.exe -s -E`) wszystkie 33 załadowane moduły aplikacji i biblioteki pochodziły wyłącznie z `<PORTABLE_ROOT>` (`foreign_src_count=0`, `foreign_dll_count=0`):

| Komponent | Ścieżka w pakiecie portable | Rozmiar (B) | SHA-256 (zweryfikowany w procesie) | Status |
|---|---|---:|---|---|
| Python runtime | `python\python314.dll` | `6 778 592` | `fde89cdb5c2d08ae65de7ef4abca1876c93ba3796002f5ac0bf7e4d4f5a94da0` | **PASS** |
| NVIDIA Native Pascal DLL | `runtime\nvidia\bin\telem_nvenc_p400.dll` | `1 745 920` | `9ae958ea1983b430921e23389365dd81f308897d82744056ebaef353f280ace3` | **PASS** |
| Generic D3D11 DLL | `runtime\generic\bin\telem_d3d11_generic.dll` | `104 960` | `12bfc1be5adf322a95d3fab70dc419d2a15224b0623e4c0f482c563d9bfb3eca` | **PASS** |
| Generic FFmpeg NVENC 13.0 (`bin_pascal`) | `runtime\generic\bin_pascal\avcodec-63.dll` | `30 998 528` | `8814dd52bff4e8ff8d730bac59e3cf070086c4edd03b23796a6305e7c83f2f75` | **PASS** |
| Generic FFmpeg NVENC 13.0 (`bin_pascal`) | `runtime\generic\bin_pascal\avformat-63.dll` | `2 643 456` | `32ac9f429c6a65937c8e5481e1e01ab3c0ba3a17b5a454e18b385a57bacffe18` | **PASS** |
| Generic FFmpeg NVENC 13.0 (`bin_pascal`) | `runtime\generic\bin_pascal\avutil-61.dll` | `1 985 024` | `a9c76b4dfe5b26af5ef6cdd978a7be4742e2532d1246511a32a7f6cadb3c395d` | **PASS** |
| Generic FFmpeg NVENC 13.0 (`bin_pascal`) | `runtime\generic\bin_pascal\swresample-7.dll` | `143 872` | `f8b781b64a8fd54ec7d27c379a07ab71dc3cd56ab9f72e2b672819d183b756fa` | **PASS** |
| Generic FFmpeg NVENC 13.0 (`bin_pascal`) | `runtime\generic\bin_pascal\swscale-10.dll` | `1 756 160` | `f33c696ef0d3207a082a212b40ae74e6d9a373d785aaea5e804d1c783b7a642b` | **PASS** |
| Bundled FFmpeg (LIVE MUX) | `runtime\common\ffmpeg\ffmpeg.exe` | `223 938 560` | `d95d1567c9865eb935df2da1cc0315004c3ef37e0b983b47af66ab8cf3e1e133` | **PASS** |
| Bundled FFprobe | `runtime\common\ffmpeg\ffprobe.exe` | `223 724 544` | `68fdc500201dc0c2635938e7e995a70f75d0070eed402761fdf4559fbebdd8c3` | **PASS** |

*(W systemowym `PATH` istnieje niezależny `C:\Tools\ffmpeg.exe`; zarówno `src.runtime_paths.get_nvidia_ffmpeg_exe()`, jak i `get_common_ffmpeg_exe()` oraz log `[GENERIC D3D11 LIVE MUX]` potwierdziły użycie wyłącznie `<PORTABLE_ROOT>\runtime\common\ffmpeg\ffmpeg.exe`.)*

---

## 2. Wyniki testów eksportu (kanoniczny harness, 4K HEVC Main10 HLG, Balanced, 120 kl.)

| Parametr | NVIDIA Native Pascal (`nv` / `native_d3d11`) | Generic P400 (`generic`) |
|---|---|---|
| Status końcowy | **PASS** | **PASS** |
| Faktyczny backend / enkoder / adapter | `nv` / `nv` (`telem_nvenc_p400.dll`) / Quadro P400 | `generic_d3d11` / `hevc_nvenc` (`bin_pascal` NVENC 13.0) / NVIDIA Quadro P400 |
| Fallback CPU | `fallback_reason=none` (**brak**) | `fallback_reason=none` (**brak**) |
| Czas eksportu (harness wall / pipeline) | `10.81 s` (`pipeline wall=6.55 s`, `18.3 FPS` natywnego potoku) | `10.17 s` (`Pipeline Active 20.95 FPS`, `Loop 15.38 FPS`, `User Effective 12.75 FPS`) |
| Rozmiar `export.mp4` | `21 403 937 B` | `21 273 879 B` |
| Wideo (`ffprobe -count_frames`) | `hevc`, `Main 10`, `yuv420p10le`, `3840x2160`, `30000/1001`, `120` kl., `42.50 Mb/s` | `hevc`, `Main 10`, `yuv420p10le`, `3840x2160`, `30000/1001`, `120` kl., `42.24 Mb/s` |
| Kolor / HDR / Orientacja | `bt2020` / `arib-std-b67` (HLG) / `bt2020nc`, `rotation=-180` | `bt2020` / `arib-std-b67` (HLG) / `bt2020nc`, `rotation=-180` |
| Audio (LIVE MUX `-c:a copy`) | `aac LC`, `48000 Hz`, `2 ch`, `188` pkt, `4.0107 s` (Δ `0.0067 s` vs wideo `4.0040 s`) | `aac LC`, `48000 Hz`, `2 ch`, `187` pkt, `3.9893 s` (Δ `0.0147 s` vs wideo `4.0040 s`) |
| Pełne dekodowanie wideo + audio (`ffmpeg -v error -xerror -f null -`) | `RC=0`, stderr pusty | `RC=0`, stderr pusty |
| Podgląd na żywo (`960x540`, `rot180=1`) | `12` klatek dostarczonych (`1.872 upd/s`), poprawny obraz bez zielonej dominanty | `8` klatek dostarczonych (`1.377 upd/s`), `gui_grab` `displayed_pixmap=[1112, 626]`, fullscreen open/close OK |
| Kontrola wizualna HUD (klatka 60 + `preview_first.png`) | Prawidłowa orientacja, kompletny HUD (mapa Esri z trasą, dystans, bateria, kompas, pochylenie, prędkościomierz, moc, wykresy kadencji i tętna, wysokość, temperatura) | Prawidłowa orientacja, kompletny HUD zgodny z natywnym, brak artefaktów i zielonego podglądu |

---

## 3. Macierz weryfikacji kryteriów P10.48B

| Kryterium | Wynik | Dowód |
|---|---|---|
| Pobranie i weryfikacja SHA-256 pakietu | **PASS** | `52fa10b2f2a2cb5a24b80316628de139d19398546026069b2144bf4d7349f795` |
| Właściwa DLL Pascal | **PASS** | Załadowana `runtime\nvidia\bin\telem_nvenc_p400.dll` (`9ae958ea...`) z pakietu portable |
| Automatyczny wybór FFmpeg Generic NVENC 13.0 | **PASS** | Log: `[GENERIC D3D11] FFmpeg runtime: variant=pascal dir=<PORTABLE_ROOT>\runtime\generic\bin_pascal (NVIDIA Pascal GPU (Quadro P400))` |
| LIVE MUX z FFmpeg z pakietu (nie z PATH) | **PASS** | `PATH` zawiera `C:\Tools\ffmpeg.exe`; oba backendy używają `<PORTABLE_ROOT>\runtime\common\ffmpeg\ffmpeg.exe` (`-c:v copy -c:a copy`), bez wydzielania audio do osobnego pliku |
| Prawidłowy HUD i podgląd | **PASS** | Wizualna weryfikacja `export_frame60.png` i `preview_first.png` dla obu prób — pełny HUD, prawidłowa orientacja, brak zielonego ekranu |
| Orientacja, rozdzielczość, HLG, 10-bit | **PASS** | Oba pliki: `3840x2160`, `hevc Main 10`, `yuv420p10le`, `bt2020`/`arib-std-b67`/`bt2020nc`, `rotation=-180`, `120/120` kl. |
| Pełne dekodowanie obrazu i audio | **PASS** | `ffmpeg -v error -xerror -i export.mp4 -f null -` zwrócił `RC=0` bez błędów w obu próbach |
| Brak fallbacku CPU | **PASS** | `fallback_reason=none` w obu próbach; pełne dekodowanie i kodowanie sprzętowe na Quadro P400 |
| Niedostępność CUDA w GUI na nieobsługiwanym sterowniku | **PASS** | Audyt `win._render_tab.cmb_nvidia_backend` na sterowniku `582.78`: jedyna dostępna opcja to `NVIDIA Native D3D11` (`native_d3d11`); backend `legacy_cuda` nie jest oferowany w GUI |
| Brak osieroconych procesów i katalogów TEMP | **PASS (z drobną uwagą)** | Po obu próbach: **0** aktywnych procesów `python*`/`ffmpeg*`/`ffprobe*`/`mpv*`. Dla Native Pascal katalog `SportCamHUD_prepared_gen_7_71sywz` został usunięty w całości; dla Generic P400 wszystkie dane przygotowanego HUD zostały usunięte, pozostał jedynie 1 pusty (0 plików, 0 B) katalog-opakowanie `%TEMP%\SportCamHUD_prepared_gen_u2aybsad`. |

---

## 4. Ograniczenia, zmiany i ryzyko regresji

- **Zmienione pliki w repozytorium kodu:** brak (zgodnie z ograniczeniami P10.48B — obie próby przeszły, kod, DLL i manifesty pozostały nietknięte; nic nie scalono do `main`).
- **Nie testowano w tym zadaniu:** pełnych benchmarków, ścieżek Intel QSV/UHD 730 ani AMD (wyłączone z zakresu P10.48B).
- **Drobna obserwacja (nieblokująca):** po uruchomieniu Generic P400 w `%TEMP%` pozostał pusty (0 B) nadrzędny katalog `SportCamHUD_prepared_gen_*` po usunięciu podkatalogu z plikami HUD. Brak wycieku pamięci, uchwytów ani danych.
- **Rekomendacja:** **PASS** — pakiet portable `SportCamHUD-1.15-p10-48-b659540-win64-portable.zip` (`b659540`) jest gotowy do użycia na NVIDIA Pascal (Quadro P400, sterownik `582.78`).
