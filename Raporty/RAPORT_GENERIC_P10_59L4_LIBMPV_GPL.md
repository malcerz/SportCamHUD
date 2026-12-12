# SportCamHUD — P10.59L4: własny libmpv GPL z kompletnym Corresponding Source

- **Data:** 2026-12-11
- **Commit bazowy:** `b123b4e8d718b924d19f09e254c9f9641502f364` (`main`, 7 commitów przed `origin/main`, 0 za)
- **Stanowisko testowe:** Windows 11 x64, AMD Radeon (TM) Graphics
- **Status końcowy:** `PASS` (na stanowisku AMD; sprzętowe dekodowanie/eksport NVIDIA i Intel: `NOT TESTED` — brak fizycznych GPU na tym stanowisku)

---

## 1. Stan wejściowy i zabezpieczenie danych

- Wykonano `git fetch origin`; lokalna gałąź `main` pozostała na `b123b4e8d718b924d19f09e254c9f9641502f364` (zachowane wszystkie lokalne commity GPL, UX, L2 i L3).
- Niezatwierdzone zmiany L3a w `tools/build_portable_release.py` oraz `tools/build_sfx_exe.py` zostały zachowane w niezmienionej postaci i zabezpieczone w kopii zapasowej.
- Utworzono niezależny backup poza repozytorium (bundle git, skrypty L3a, layouty, presety, kolejka, ustawienia, runtime oraz referencyjny `libmpv-2.dll` Shinchiro: `119 725 568 B`, SHA-256 `7079ebfba8459573a45279f2cc23feb6b228b47c43821cf0620fa5eff9ae1ca1`).
- Całość budowania, źródeł i artefaktów pośrednich wykonano poza dyskiem `C:` i poza repozytorium (zewnętrzne wolumeny robocze i archiwalne).

---

## 2. Analiza użycia libmpv i tabela wymagań

| Obszar | Rzeczywiste użycie w SportCamHUD | Wymagania kompilacji i ABI |
|---|---|---|
| Inicjalizacja, zdarzenia i zamykanie | `python-mpv` wiąże C API przez `ctypes` podczas importu; GUI tworzy uchwyt, obserwuje `seekable`, wywołuje `terminate()`. | `-Dlibmpv=true -Dcplayer=false`, x64, API 2.x (`2.5`), nazwa `libmpv-2.dll`, 54 eksporty C API. |
| Osadzanie w Qt i Render API | Przekazanie natywnego uchwytu `winId()` przez `wid`; binding importuje również wszystkie 8 funkcji `mpv_render_context_*`. | D3D11 + rezerwowe Win32/WGL (`-Dplain-gl=enabled`, `-Dd3d11=enabled`, `-Dgl-win32=enabled`). |
| Renderowanie GPU / GPU-next | `gpu_api=d3d11,opengl`, `gpu_context=d3d11,win`, opcjonalny `d3d11_adapter`. | `libplacebo 7.387.0` (D3D11 + OpenGL), `shaderc` (`glslang`, `SPIRV-Headers`, `SPIRV-Tools`), `SPIRV-Cross`, `Vulkan-Headers` (wymagane przez moduł libplacebo; bez Vulkan-Loader). |
| Dekodowanie sprzętowe | AMD/Intel: `d3d11va,dxva2,auto`; NVIDIA: `d3d11va,nvdec,cuda,auto`; CPU: `no`. | FFmpeg D3D11VA/DXVA2/NVDEC (`ffnvcodec 13.0`), MPV `d3d-hwaccel`, `d3d9-hwaccel`, `cuda-hwaccel`, `cuda-interop`. |
| Kontenery i dekodery programowe | MP4/MOV, H.264, HEVC 8/10-bit, AV1, AAC. | Dedykowany statyczny FFmpeg `n9.0.1` GPL v3+ (`libavcodec`, `libavformat`, `libavfilter`, `libavutil`, `libswresample`, `libswscale`), `dav1d` (AV1), `zlib`. |
| Audio | Odtwarzanie przez WASAPI, pauza/wznowienie/EOF/prędkość. | WASAPI, natywne wątki Win32, FFmpeg audio decode + `libswresample`. |
| Seek, nawigacja i synchronizacja HUD | `seek absolute+exact`, `frame-step`, `time-pos`, `path`, `eof-reached`, `keep-open`. | Pełne C API poleceń, właściwości i zdarzeń; obrót 0°/180° z metadanych i skalowanie w rendererze MPV. |
| SDR / HDR HLG | `tone-mapping=bt.2390`, `hdr-compute-peak=no`, `gamut-mapping-mode=relative`, `hdr-contrast-recovery=0`. | `libplacebo` BT.2020 HLG → SDR BT.709, zachowanie Full/Limited Range; brak kopiowania pełnych klatek GPU → CPU w normalnym odtwarzaniu. |
| OSD (wymóg kodu MPV) | Wymagana zależność kompilacji MPV. | Statyczne `libass` (DirectWrite) + `FreeType`, `HarfBuzz`, `FriBidi`. |

---

## 3. Wersje, przypięte źródła i kompilacja

- Skrypt budujący: `tools/build_libmpv_gpl.py`
- Lockfile źródeł: `tools/libmpv_gpl_sources.lock.json` (SHA-256 `2a53c112f0176e429d584bf5f9b6072decd52bf1644583371e61d31988d330a2`, 31 przypiętych archiwów z weryfikacją SHA-256)
- Toolchain: LLVM-MinGW 20261006 UCRT x64, clang 23.1.3, Meson 1.12.1, Ninja 1.13.2, CMake 4.4.2
- Główne przypięte rewizje:
  - `mpv`: `dd5d17d3285a095a0f712fa9d116e22a076492de` (`v0.41.0-920-gdd5d17d32` — zgodna z przypiętym FFmpeg `n9.0.1`)
  - `ffmpeg`: `bf1b838f2ab88b4f8fd83443325c782ea0e0f7fa` (`n9.0.1`, wariant statyczny GPL v3+, bez `--enable-nonfree`, `--disable-autodetect`; bez zmian w binariach FFmpeg CLI, Shared Modern i Pascal)
  - `libplacebo`: `275f7dea27924cdd34ab2e6c20e448b6bc4fab65` (`7.387.0`)
  - `shaderc`: `73743588fe9c39f2f1c780a087d94afac691a189` + `glslang` `d213562e...`, `SPIRV-Tools` `19042c89...`, `SPIRV-Headers` `01e05779...`, `SPIRV-Cross` `7affe74d...`, `Vulkan-Headers` `74d8a6cb...`
  - `libass`: `bbb3c7f1...`, `freetype`: `f4205da1...`, `harfbuzz`: `b42511e0...`, `fribidi`: `68162bab...`
  - `dav1d`: `6c7bee68...`, `zlib`: `1.3.1`, `ffnvcodec`: `88fee5c3...`, `glad`: `73db193f...`, `jinja`: `15206881...`, `markupsafe`: `297fc8e3...`, `fast_float`: `97b54ca9...`
- Wszystkie opcjonalne zależności spoza listy wyłączono (`auto_features=disabled`, `--disable-autodetect`). Nie dołączono `mpv.exe`.

### Artefakty wynikowe

| Artefakt | Rozmiar | SHA-256 |
|---|---:|---|
| Referencja Shinchiro `libmpv-2.dll` (poprzednia) | 119 725 568 B | `7079ebfba8459573a45279f2cc23feb6b228b47c43821cf0620fa5eff9ae1ca1` |
| **Nowy `libmpv-2.dll` (wdrożony)** | **64 693 248 B** (-46,0%) | `1323a467ab5bbc1e80d4f042867821167af2616571b2f4ee802c072fd22659d2` |
| `libmpv-gpl-win64-runtime.zip` | 20 931 871 B | `af2560d4ec90a26755d026c2189f169f6b627ac739bcd8a935d8f729996f59fc` |
| `libmpv-gpl-win64-corresponding-source.zip` | 673 496 014 B | `8cd2866c073ca955570520e26b5541866f8aa3b58a250321becd7a96fc9facaa` |

### Weryfikacja ponownego budowania offline

- Po rozpakowaniu archiwum Corresponding Source wykonano pełną kompilację offline (wszystkie 12 etapów `dav1d` → `mpv` zakończone sukcesem; wcześniej usunięto błąd rozpakowywania symlinków w katalogu `test cases` archiwum Meson pod Windows `tar.exe`).
- Rebuild offline wyprodukował funkcjonalnie równoważny `libmpv-2.dll` (`64 755 712 B`, API `2.5`, identyczne 54 eksporty i 30 systemowych importów PE; różnica 62 KiB wynika z innej długości ścieżki katalogu roboczego podczas kompilacji).

---

## 4. Kontrola ABI, zależności PE i izolacja

- **Eksporty PE:** 54 eksporty C API (w tym wszystkie 8 `mpv_render_context_*`), `mpv_client_api_version() == (2, 5)`, `mpv-version == "mpv v0.41.0-920-gdd5d17d32"`, `ffmpeg-version == "9.0.1"`.
- **Importy PE:** wyłącznie 30 bibliotek systemowych Windows i UCRT (`ADVAPI32`, `AVRT`, `GDI32`, `IMM32`, `KERNEL32`, `OPENGL32`, `SHCORE`, `SHELL32`, `SHLWAPI`, `USER32`, `UxTheme`, `VERSION`, `bcrypt`, `dwmapi`, `ntdll`, `ole32`, `api-ms-win-*`). Zero zewnętrznych ani niezadeklarowanych DLL.
- **Izolacja PATH:** w `src/gui/qt/_mixins/playback_mixin.py` i `src/gui/qt/controller.py` ograniczono sondowanie `python-mpv` wyłącznie do `get_app_root() / "libmpv-2.dll"`, dodano sprawdzenie `samefile(mpv.backend._name)` i przywracanie `PATH` w bloku `finally`. Test z podstawionym katalogiem na początku `PATH` potwierdził ładowanie wyłącznie lokalnego `libmpv-2.dll` i przywrócenie `PATH`.
- **Współistnienie w jednym procesie:** potwierdzone jednoczesne załadowanie `PySide6 6.11.1`, `OpenCV 5.0.0`, nowego `libmpv-2.dll`, 5 bibliotek `FFmpeg Shared Modern` (`runtime/generic/bin/av*.dll`, `sw*.dll`), `sc_h_d3d11_generic.dll` oraz `sc_h_intel_native.dll`.
- **Izolacja Pascal:** osobny test potwierdził ładowanie wszystkich 5 bibliotek `runtime/generic/bin_pascal/*.dll` obok `mpv_api 2.5`, `cv2 5.0.0` i `PySide6 6.11.1`.

---

## 5. Porównanie podglądu przed i po zmianie

### A. Sonda produkcyjna ctypes (6 materiałów, porównanie klatek start / środek / koniec)

| Klip | Format / przestrzeń / obrót | Baseline (init / load / drop) | Kandydat finalny (init / load / drop) | Dekoder / VO / AO | Różnice pikseli (start / środek / koniec) |
|---|---|---|---|---|---|
| 0 — GoPro 4K HLG Main10 | HEVC 3840×2160, BT.2020 HLG Full, 180° | 68,8 ms / 1547,5 ms / drop 8/0 | 21,4 ms / 728,2 ms / drop 1/0 | `d3d11va` / `gpu-next` / `wasapi` | MAE 2,03 / 1,18 / 1,38; max 74 / 78 / 55 |
| 1 — Insta360 4K SDR Full | HEVC 3840×2160, BT.709 Full, 180° | 51,9 ms / 1121,1 ms / drop 2/0 | 19,9 ms / 549,0 ms / drop 0/0 | `d3d11va` / `gpu-next` / `wasapi` | **MAE 0,000 / max 0 / 0 różn. px** |
| 2 — DJI 4K SDR 10-bit | HEVC 3840×2160, BT.709 Limited, 180° | 33,3 ms / 1157,8 ms / drop 5/0 | 21,3 ms / 566,0 ms / drop 0/0 | `d3d11va` / `gpu-next` / `wasapi` | **MAE 0,000 / max 0 / 0 różn. px** |
| 3 — AV1 720p smoke | AV1 1280×720, BT.709 Limited, 0° | 44,2 ms / 1615,2 ms / drop 2/0 | 21,9 ms / 956,5 ms / drop 1/0 | `no` (dav1d) / `gpu-next` / `wasapi` | **MAE 0,000 / max 0 / 0 różn. px** |
| 4 — DJI 4K SDR 8-bit | HEVC 3840×2160, BT.709 Limited, 180° | 45,4 ms / 1034,8 ms / drop 3/0 | 20,5 ms / 547,3 ms / drop 0/0 | `d3d11va` / `gpu-next` / `wasapi` | **MAE 0,000 / max 0 / 0 różn. px** |
| 5 — H.264 MOV smoke | H.264 1280×720, BT.709 Limited, 0° | 45,4 ms / 1145,9 ms / drop 2/0 | 24,4 ms / 507,6 ms / drop 0/0 | `d3d11va` / `gpu-next` / `wasapi` | **MAE 0,000 / max 0 / 0 różn. px** |

**Wyjaśnienie różnicy na klipie 0 (HLG):** wszystkie 5 materiałów SDR (Full/Limited, 8/10-bit, 0°/180°, HEVC/H.264/AV1) są **bitowo identyczne** z referencją Shinchiro (`MAE = 0.000`, `0` różnych pikseli). Na materiale GoPro HLG BT.2020 występuje minimalna, uzasadniona różnica tonemappingu (`MAE 1,18–2,03 / 255`, 99. percentyl `6–18 / 255`, przesunięcie średniej kanałów `-0,74 .. -2,70`) wynikająca z nowszego `libplacebo 7.387.0` (kompilowanego bez LittleCMS 2, nieużywanego przy `tone-mapping=bt.2390` i `gamut-mapping-mode=relative`) wobec starszego snapshotu Shinchiro. Orientacja 180°, zakres Full, kolorymetria BT.2020 → BT.709 oraz dokładność seek są zachowane bez błędów.

### B. Kanoniczny harness GUI (`--test-first-preview`)

| Materiał | Referencja Shinchiro (`first_visible_s`) | Kandydat GPL (`first_visible_s`) | Status |
|---|---:|---:|---|
| GoPro 4K HLG Main10 (COLD) | 24,13 s | 20,39 s | PASS |
| Insta360 4K SDR Full (WARM) | 14,29 s | 11,02 s | PASS |
| DJI 4K SDR Limited 10-bit (WARM) | 194,62 s* | 17,69 s | PASS |
| AV1 720p SDR (WARM) | 10,49 s | 5,61 s | PASS |
| DJI 4K SDR Limited 8-bit (WARM) | 7,36 s | 7,36 s | PASS |

*\*W przebiegu referencyjnym na DJI 10-bit równolegle trwały kompilacje i przygotowanie telemetrii. Wszystkie uruchomienia zakończyły się kodem 0, widocznym podglądem, gotowym HUD i ponownym użyciem modelu HUD przy przełączaniu kart.*

---

## 6. Weryfikacja rzeczywistego GUI (wdrożone repozytorium)

Uruchomiono rzeczywiste GUI SportCamHUD bezpośrednio z `<REPO_ROOT>` z wdrożonym `libmpv-2.dll` (w izolowanym profilu testowym). Wynik: **14/14 PASS**, kod wyjścia `0`:

- `embedded_mpv`: `true`
- `seek_start` / `seek_middle` / `seek_end`: `true` / `true` / `true`
- `frame_step`: `true`
- `play_and_pause`: `true`
- `resize`: `true` (`1600 → 1280×780`, podgląd MPV pozostał aktywny i widoczny)
- `toggle_preview` (`gpu_video` ↔ `hud`): `true`
- `preset_v10` (`presets/cycling_dashboard_v10.json`): `true`
- `move_indicator` i `edit_and_refresh` (`compass`, zmiana pozycji i rozmiaru z odświeżeniem HUD): `true` / `true`
- `lean_icon` (nowa ikona Lean, SHA-256 `106ef883...`): `true`
- `same_telemetry_after_layout` (brak ponownego odczytu telemetrii przy zmianie wyglądu HUD): `true`
- `close_and_reopen` (`clear_project()` + ponowne otwarcie klipu): `true` (`closed=true`, `reopened=true`)
- Brak okien „Wczytywanie” i „Przygotowywanie wskaźników”; czyste zamknięcie procesu (`QApplication returned rc=0`, posprzątane katalogi tymczasowe HUD).

---

## 7. Kontrola eksportu i testy jednostkowe

### Kanoniczny harness eksportu (`tools/generic_d3d11_real_export.py`, 60 klatek GoPro 4K HLG, LIVE MUX)

| Backend | `actual_backend` / `actual_encoder` / `actual_adapter` | Kod wyjścia / `ffprobe` | Wynik MP4 | Moc GPU (ADLX) |
|---|---|---|---|---|
| Generic D3D11 | `generic_d3d11` / `amf_native` / `AMD Radeon (TM) Graphics` | `0` / `0` | HEVC 3840×2160, 60 kl. (2,002 s) + AAC 93 pak. (1,984 s) | avg 29,28 W / 0,0662 Wh |
| AMD Native | `amd` / `amd` / `AMD Radeon (TM) Graphics` | `0` / `0` | HEVC 3840×2160, 60 kl. (2,002 s) + AAC 94 pak. (2,005 s) | avg 25,66 W / 0,0778 Wh |

### Ukierunkowane testy jednostkowe (`py -m pytest`)

- Zestaw: `test_mpv_hdr_preview_options.py`, `test_mpv_hwdec.py`, `test_p10_59l_license_compliance.py`, `test_generic_pascal_portable.py`, `test_preview_resize_and_geometry.py`, `test_export_preview_video_restore.py`, `test_first_preview_visibility.py`.
- Wynik: **56 passed, 0 failed** (kod wyjścia `0`, 25,35 s).
- W `tests/test_p10_59l_license_compliance.py` zaktualizowano 2 asercje odzwierciedlające przejście `libmpv-2.dll` ze stanu historycznego `BLOCKED` do `COMPLETE_IN_COMPANION_ARCHIVE` oraz sukces `create_corresponding_source_archives.build_archives(..., audit_only=False)`.

---

## 8. Zmienione i dodane pliki w repozytorium

- `libmpv-2.dll` (zastąpiono buildem własnym GPL `64 693 248 B`, SHA-256 `1323a467...`)
- `tools/build_libmpv_gpl.py` (nowy skrypt budowania, weryfikacji PE/API, pakowania runtime i Corresponding Source, obsługi offline/wznowienia)
- `tools/libmpv_gpl_sources.lock.json` (nowy lockfile 31 przypiętych źródeł i narzędzi)
- `src/gui/qt/_mixins/playback_mixin.py` (izolacja ładowania `libmpv-2.dll` do katalogu aplikacji i przywracanie `PATH`)
- `src/gui/qt/controller.py` (współdzielenie `_MPV_AVAILABLE` z `playback_mixin`)
- `SOURCE_PROVENANCE_MANIFEST.json` (wpis własnego `libmpv-2.dll`, SHA-256, `COMPLETE_IN_COMPANION_ARCHIVE`, archiwum źródeł)
- `THIRD_PARTY_NOTICES.txt` (zaktualizowana nota licencyjna GPL v3+ dla własnego `libmpv-2.dll`)
- `tests/test_p10_59l_license_compliance.py` (aktualizacja asercji pod nowy stan `COMPLETE_IN_COMPANION_ARCHIVE`)
- `Raporty/RAPORT_GENERIC_P10_59L4_LIBMPV_GPL.md` (niniejszy raport)

*(Nie wykonano `git commit` ani `git push`; nie zmodyfikowano plików L3a `tools/build_portable_release.py` i `tools/build_sfx_exe.py` ani konfiguracji użytkownika.)*

---

## 9. Ograniczenia i ryzyka regresji

- **NOT TESTED (brak sprzętu na stanowisku):** rzeczywiste sprzętowe dekodowanie NVDEC/CUDA i eksport NVIDIA oraz sprzętowe dekodowanie/eksport Intel QSV — wymagają weryfikacji na docelowych stanowiskach NVIDIA i Intel (sama obsługa kompilacyjna `ffnvcodec 13.0`, `cuda-hwaccel`, `cuda-interop`, `d3d11va`, `dxva2` oraz ładowanie `sc_h_intel_native.dll` zostały potwierdzone).
- **Brak LittleCMS 2 w libplacebo:** świadomie pominięto ICC/lcms2 jako nieużywane w obecnych opcjach podglądu SportCamHUD; gdyby w przyszłości dodano obsługę profili ICC w podglądzie, należałoby dopiąć `lcms2`.
- **Publikacja wydania:** archiwum `libmpv-gpl-win64-corresponding-source.zip` (673 MB, zapisane na zewnętrznych dyskach) musi towarzyszyć przyszłej publikacji binarnej razem z `SOURCE_PROVENANCE_MANIFEST.json`.
