# Generic D3D11 — podgląd z tapa GPU po kompozycji HUD (RTX 5070 Ti)

Data: 2026-11-01. Gałąź `feature/generic-d3d11-p2f-workers`, HEAD `a108a75` + niezapisane zmiany (zachowane). Brak nowych worktree. Status: **PASS** dla wariantu B na RTX 5070 Ti; **NOT TESTED** na innych GPU/enkoderach (patrz Ryzyka).

## Zadanie i stan wyjściowy

Poprzedni podgląd Generic: druga gałąź muxera FFmpeg (`-map 0:v:0 -vf fps=2,scale=960:540 -pix_fmt bgra -f rawvideo tcp://…`) programowo dekodowała HEVC na CPU. Pomiar z `RAPORT_GENERIC_D3D11_PREVIEW_NVML_BENCHMARK_20261101.md`: 4 workery 93,93 FPS (OFF) → 64,27 FPS (ON); 6 workerów OFF 105,29 FPS.

## Analiza wariantów

| Wariant | Ocena |
|---|---|
| A. FFmpeg D3D11VA/CUDA + skalowanie GPU + hwdownload | Odrzucony: dalej drugie dekodowanie 4K HEVC (NVDEC, kontekst D3D11 w osobnym procesie), `scale_d3d11` już wcześniej padł na `Failed to configure output pad`, a podgląd oparty o zakodowany strumień nie jest synchroniczny z klatką po kompozycji. |
| **B. Tap po kompozycji, przed NVENC** | **Wybrany i zaimplementowany.** DLL ma już powierzchnię NV12/P010 z HUD (bind `RENDER_TARGET\|SHADER_RESOURCE`), więc mały pass czyta ją bez kopiowania 4K do RAM. |

**Kompilator:** MSVC jest niedostępny — VS 2026 w `H:\Dysk512\VS` zawiera tylko redist (brak `cl.exe`, `vcvars64.bat`, Windows SDK). Dostępny jest clang 19.1.1 (WinLibs, mingw-w64, UCRT) z nagłówkami D3D11/DXGI/D3DCompiler. Oryginalne źródło buduje się nim bez zmian; DLL (libstdc++/winpthread statycznie) zależy tylko od systemu i przypiętych DLL FFmpeg 9.0.1. Zob. ryzyko toolchaina niżej.

## Implementacja

- `src/native/generic/d3d11_generic/telem_d3d11_generic.cpp/.h` (ABI v1 bez zmian, tylko nowe eksporty): `tg_preview_configure`, `tg_preview_set_enabled`, `tg_preview_poll`, `tg_preview_get_stats`.
  - Co N-tą klatkę wyjściową (N = fps/2 → 15), pod blokadą urządzenia, po `draw_passes`: pass 960×540 BGRA czytający planarne SRV powierzchni enkodera (4 próbki bilinearne = filtr pudełkowy 4×4, YUV→RGB BT.2020/709 wg profilu, obrót 180° dla flagi kontenera), `CopyResource` do jednego z 3 slotów staging + zapytanie `D3D11_QUERY_EVENT`.
  - Odczyt asynchroniczny: `GetData(DONOTFLUSH)` + `Map(DO_NOT_WAIT)` na początku kolejnych kroków; gotowa klatka trafia do bufora CPU (najnowsza wygrywa). Pełny pierścień → klatka podglądu jest pomijana, nigdy klatka eksportu. Żadnego oczekiwania na GPU.
  - `tg_preview_poll` bierze tylko osobny SRW-lock bufora, nie blokadę potoku ani D3D.
  - Wyłączony podgląd = zerowy koszt GPU; po 3 błędach SRV tap sam się wyłącza, eksport trwa dalej. Shadery kompozytora nie zostały zmienione.
- `src/ffmpeg/generic_preview.py` (nowy): `GenericNativePreviewTap` — ta sama powierzchnia co dotychczasowy serwer (`on_frame`, `is_enabled`, `set_enabled`, `close`, `stats`), wątek odpytujący DLL, statystyki częstotliwości.
- `generic_d3d11.py` (struktury ctypes, opcjonalne eksporty, `TELEM_GENERIC_DLL_OVERRIDE` do A/B), `generic_d3d11_exporter.py` (`preview_tap`, attach po otwarciu, detach przed `tg_pipeline_finish`, statystyki w `generic_stats.json`), `streaming.py`, `render_tab.py` (domyślnie tap; opisy diagnostyczne i etykieta „source” poprawione), harness `tools/generic_d3d11_real_export.py` (rejestracja czasów klatek podglądu).
- Stara ścieżka z re-dekodowaniem pozostaje wyłącznie jako diagnostyka: `TELEM_GENERIC_PREVIEW_MODE=ffmpeg`.
- `tools/build_generic_d3d11_clang.py` (nowy): odtwarzalna budowa clangiem, weryfikacja manifestu FFmpeg i `tg_verify_libav_abi`.
- DLL produkcyjny w `runtime/generic/bin` zastąpiony buildem clang (kopia poprzedniego MSVC: `telem_d3d11_generic.dll.prev`; dodatkowo wersja z HEAD w gicie).

## Testy (kanoniczny harness, 1800 klatek, 4K, HEVC Main10 HLG, 40 Mb/s, P4, live mux, pełny HUD)

Para: `K:/GoPro/2026-10-30/GX010411.MP4` + `K:/GoPro/2026-10-30/2026-10-30_06-26-42.fit` (jedyny FIT w folderze, para z poprzedniego raportu; `BENCHMARKS.md` nie zawiera tego materiału — para podana jawnie). Layout domyślny, hash `144c684c…`. 3 powtórzenia, konfiguracje przeplatane; `TELEM_POWER_MONITOR=0`. Dane: `K:/SportCamHUD_bench_20261101_preview/matrix/` (`summary.json`, logi, MP4); skrypt `Raporty/generic_preview_tap_bench_20261101.py`.

Mediana (min–max):

| Konfiguracja | FPS | Eksport s | CPU systemu % | CPU drzewa procesów s | GPU SM % | NVENC % |
|---|---|---|---|---|---|---|
| 1. OFF, 4 w. (DLL MSVC) | 94,80 (89,37–95,00) | 22,55 (22,50–23,77) | 21,1 | 102,8 | 16,7 | 36,8 |
| 2. Stary podgląd, 4 w. | 64,63 (64,24–65,12) | 31,62 (31,37–31,79) | 44,8 | 366,0 | 16,2 | 32,8 |
| **3. Nowy podgląd, 4 w.** | **94,29 (93,09–94,74)** | **22,68 (22,58–22,92)** | 21,3 | 105,5 | 17,0 | 36,7 |
| 3a. OFF, 4 w. (DLL clang) | 94,20 (85,98–95,72) | 22,70 (22,40–24,99) | 21,0 | 103,5 | 16,8 | 35,0 |
| 4a. OFF, 6 w. (DLL MSVC) | 106,30 (96,57–106,36) | 20,65 (20,57–22,51) | 28,1 | 131,8 | 21,1 | 37,5 |
| **4. Nowy podgląd, 6 w.** | **104,26 (96,31–105,31)** | **20,97 (20,79–22,62)** | 29,6 | 135,1 | 20,7 | 36,6 |

- **Odzyskano:** 4 workery 64,63 → 94,29 FPS (+29,7 FPS, +45,9%), eksport 31,62 → 22,68 s (−8,9 s). To ≈98% różnicy między podglądem OFF a starym podglądem. Narzut nowego podglądu względem OFF: −0,5% (4 w.) i −1,9% (6 w.) mediany — w granicach rozrzutu przebiegów (OFF 89–95 FPS), więc „zero narzutu” nie jest udowodnione, ale narzut mieści się w szumie. 6 workerów + nowy podgląd (104,26) praktycznie dorównuje OFF (106,30) i jest o ~61% szybsze od starego podglądu przy 4 w.
- **CPU:** stary podgląd dodawał ~263 CPU-s na 1800 klatek (system 21% → 45%); nowy +2,7 CPU-s (w szumie).
- **Koszt toru podglądu (DLL, 1800 klatek, 120 przechwyceń):** przesłanie pasu GPU+kopii 1,75 ms CPU łącznie (0,015 ms/przechwyt, max 0,039 ms), odczyt/kolekcja 43 ms łącznie (0,024 ms/klatkę), 0 pominiętych, 0 błędów. GPU SM i NVENC: różnice w granicach rozrzutu (SM 16,7 → 17,0%, NVENC 36,8 → 36,7%); VRAM peak ~2130 MB we wszystkich konfiguracjach.
- **Czas do pierwszej zakodowanej klatki od żądania:** ~2,6 s we wszystkich konfiguracjach (bez różnicy). Pierwsza klatka podglądu dociera do GUI po 2,64 s (nowy) vs 3,3 s (stary).
- **Faktyczna częstotliwość odświeżania:** nowy 6,2–7,0 Hz (120 klatek na 1800 = co 15. klatka wyjściowa; „2 FPS” oznacza 2 klatki na sekundę *materiału*, a eksport idzie ~3× szybciej niż czas rzeczywisty), mediana odstępu 0,156 s, maks 0,22 s. Stary: 4,35 Hz (ten sam kadencja, ale wolniejszy eksport), pierwsza klatka 3,3 s.
- **Czas przygotowania (load_s):** bez zmian (~18 s, mapa/HUD; poza zakresem).

### Weryfikacja obrazu i plików

- MP4: dla wszystkich 18 przebiegów 1800-klatkowych (identyczne parametry) strumień wideo i audio mają identyczne MD5 (`2e716005…` / `230e1926…`) — niezależnie od podglądu, liczby workerów i toolchaina (MSVC vs clang). 300-klatkowa próba: `82536bb9…`/`d5f2ecf6…` również identyczne (MSVC OFF, clang OFF, clang ON, DLL zainstalowany). Zawartość: HEVC Main10, display matrix −180°, AAC LC skopiowane live z oryginału (live mux, bez wydzielania audio).
- Podgląd: `preview_first.png` — prosty obraz, wideo + mapa + wskaźniki (HUD naniesiony). Porównanie klatki 0 z dekodowanym MP4 przeskalowanym `area`: MAE 1,03, p99 5, maks 86 (krawędzie tekstu), 1926 z 518400 pikseli >16. Nie jest to test pre-encode ani próg akceptacji — tylko dowód zgodności treści i orientacji. HLG nie jest mapowany tonalnie (tak samo jak przy poprzednim podglądzie).
- Cancel w klatce 200 + restart w tej samej sesji GUI (120 klatek: HEVC 120 klatek, AAC): `rc=0`, tap uruchomił się w obu eksportach.
- Testy jednostkowe `tests/test_generic_preview_tap.py` (FakeLib, bez GPU): 6 passed (kadencja/rot180, wyłączony tap, błąd configure, stary DLL bez eksportów, wyjątek callbacka, rozmiary struktur).

## Zmiany względem kontraktu

HUD (wygląd, pozycja, rozmiar), licznik/geometria, NVENC, bitrate, Main10, live mux, monitoring NVML — bez zmian. Brak ponownego dekodowania HEVC w domyślnej ścieżce. Nie dotykano backendów AMD/Intel/NVIDIA Native (`runtime/amd|intel|nvidia`).

## Ryzyka i NOT TESTED

- **Toolchain (główne ryzyko):** DLL w `runtime/generic/bin` jest teraz zbudowany clangiem (mingw), a nie MSVC jak poprzedni. Dowody: zbudowany z niezmienionego źródła daje bitowo identyczne wideo i audio (OFF/ON, 300 i 1800 klatek), `tg_verify_libav_abi` OK, brak zależności poza systemem i FFmpeg. Nie wykonano pełnej matrycy regresji (cancel/kill/invalid-input, parity P1) dla samego toolchaina — wykonano tylko cancel+restart. Przy dostępności VS C++ zalecany rebuild `tools/build_generic_d3d11.py` i powtórzenie skrótów MD5; rollback: `telem_d3d11_generic.dll.prev` lub wersja z HEAD.
- Tap nie był testowany na enkoderach `hevc_amf`/`hevc_qsv`/`hevc_mf`/`amf_native` ani na AMD/Intel (kod ścieżki AMF-native jest podłączony, ale NOT TESTED); `hevc_mf` bez SRV spowoduje wyłączenie tapa (log), nie błąd eksportu.
- Wybór GPU (wiele adapterów) nie badany.
- Test na 8-bit/Main (nie-HLG) nie wykonany; rozrzut pomiarów (do ±5%) wynika z przebiegów po 3 powtórzeniach — mediany nie są przedziałami ufności. Rep 1 OFF 4 w. (89,4) i rep 3 OFF clang (86,0) to odstające przebiegi.
- Interaktywne okno GUI (ręcznie) nie było oglądane; harness uruchamia prawdziwy kod GUI, w tym `_on_amd_gpu_preview_frame`.
- Kadencja podglądu zależna od szybkości eksportu (6–7 Hz): nie dodano limitu po stronie GUI.
- Brak regresji innych backendów — **NOT TESTED**.

## Pliki

Zmienione/nowe: `src/native/generic/d3d11_generic/telem_d3d11_generic.cpp`, `…h`, `src/ffmpeg/generic_d3d11.py`, `generic_d3d11_exporter.py`, `generic_preview.py` (nowy), `streaming.py`, `src/gui/qt/tabs/render_tab.py`, `tools/generic_d3d11_real_export.py`, `tools/build_generic_d3d11_clang.py` (nowy), `tests/test_generic_preview_tap.py` (nowy), `Raporty/generic_preview_tap_bench_20261101.py` (nowy), `runtime/generic/bin/telem_d3d11_generic.dll` (+ `.prev`).

## Podsumowanie

**PASS:** brak dekodowania HEVC na CPU, podgląd rzeczywisty z HUD, odzyskano ~98% FPS utraconych przez stary podgląd, eksport bitowo identyczny. **NOT PROVEN:** zerowy narzut (−0,5…−1,9%), bezpieczeństwo zmiany toolchaina poza zakresem testów, inne GPU/enkodery.
