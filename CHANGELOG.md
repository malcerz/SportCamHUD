# Changelog

## 1.19.3 (2026-12-27)

### Polski

- Projekty otwierają się szybciej. Edycję można rozpocząć, gdy program nadal przygotowuje eksport. W ustawieniach można włączyć szczegółowy dziennik wczytywania.
- Program zachowuje wyniki obliczeń Lean między sesjami, szybciej przygotowuje kompas i odczytuje dodatkowe dane GPMF w module natywnym.
- Poprawiono synchronizację dźwięku między klipami. Eksport uwzględnia listy edycji MP4, co poprawia dobór klatek i synchronizację HUD także po wycięciach.
- Zoptymalizowano eksport Intel Native i poprawiono oznaczenie zakresu ograniczonego w HDR HLG. Dla źródła HLG wybierz HEVC Main10. Intel Native blokuje konwersję do H.264 bez mapowania tonów.
- Usunięto wyścig w CUDA i zmniejszono obciążenie interfejsu podczas renderowania. Program nie pobiera kafelków map w trakcie renderowania klatek.
- Poprawiono obsługę kolejki, anulowania i ponawiania eksportu. Aktualizator zachowuje też własne profile i projekty zapisane w katalogach profiles i projects.

### English

- Projects open faster. You can start editing while the app prepares the export. Detailed project loading logs are available in Settings.
- Lean calculations persist across sessions. Compass preparation is faster, and the native parser reads additional GPMF data.
- Audio stays in sync across clips. Export now accounts for MP4 edit lists to align frames and HUD timing, including after cuts.
- Intel Native export is faster and preserves limited-range HDR HLG signalling. Choose HEVC Main10 for HLG footage. Intel Native blocks HLG to H.264 conversion without tone mapping.
- Fixed a CUDA race and reduced UI load during rendering. Map tiles are no longer downloaded while rendering frames.
- Improved queue handling, cancellation and retries. The updater also preserves custom profiles and projects in the profiles and projects folders.

## 1.19.2 (2026-12-17)

### Polski

- **Nowy pasek profili HUD:** oddzielono zapisywanie profilu (**Zapisz profil...**) od dodawania profili do paska (**`+`** z wyborem dowolnego pliku `.json` bez limitu liczby kafelków).
- **Trwała lista i kolejność profili (`hud_profiles`):** zapamiętywanie dodanych ścieżek i kolejności między uruchomieniami, usuwanie kafelka (`−`) wyłącznie z listy bez usuwania pliku z dysku, obsługa brakujących lub uszkodzonych plików bez awarii oraz jednorazowe przeniesienie starszych presetów z katalogu `presets/`.
- **Wydajniejsze wczytywanie profilu:** pomijanie zbędnego ponownego prefetchu mapy przy zmianie profilu o identycznych ustawieniach mapy.
- **Migracja MSIX:** bezpieczne przenoszenie listy `hud_profiles` do kontenera Microsoft Store (również po wcześniejszej migracji v2), bez nadpisywania istniejących preferencji Store.

### English

- **Updated HUD profile bar:** separated saving the current layout (**Save profile...**) from pinning profile tiles (**`+`** to add any `.json` file with no tile count limit).
- **Persistent profile list and order (`hud_profiles`):** preserves pinned profile paths and tile ordering across restarts, removes tiles (`−`) from the list without deleting files from disk, handles missing or corrupted files gracefully, and seeds legacy presets once from `presets/`.
- **Faster profile switching:** skips redundant map prefetch when the new profile keeps identical map settings.
- **MSIX migration:** safely migrates `hud_profiles` into the Microsoft Store container (including incremental migration after an earlier v2 migration) without overwriting existing Store preferences.


## 1.19.1

Skalowanie 4K → 480p działa szybciej na testowanych układach AMD gfx90c, Quadro P400 i Intel UHD 730. Wyniki zależą od GPU i materiału. Zoptymalizowaliśmy także standardowy filtr Lanczos i poprawiliśmy migrację danych w ramach przygotowań do obsługi MSIX. W trybie Generic materiał HLG pozostaje HLG.

4K → 480p scaling is faster on the tested AMD gfx90c, Quadro P400 and Intel UHD 730. Gains vary by GPU and footage. This release also optimizes standard Lanczos and improves data migration in preparation for MSIX support. Generic preserves HLG input as HLG.


## 1.19.0 (2026-12-13)

### Polski

- **Własny FFmpeg GPL (`9.0.1-SportCamHUD-P10.59L3`):** zastąpiono zewnętrzne binaria Gyan własnymi kompilacjami GPLv3+ (`ffmpeg.exe`, `ffprobe.exe`, `runtime/generic/bin/*.dll`, `runtime/generic/bin_pascal/*.dll`) z przypiętym manifestem źródeł (`tools/ffmpeg_gpl_candidate_sources.lock.json`) i wsparciem NVIDIA NVENC API 13.0/13.1.
- **Własny `libmpv-2.dll` GPL (`v0.41.0-920-gdd5d17d32`):** zastąpiono zewnętrzną bibliotekę Shinchiro własną kompilacją GPLv3+ ze statycznym FFmpeg `n9.0.1`, zachowując sprzętowe dekodowanie `d3d11va`, tonemapping HLG `bt.2390` i izolację ładowania lokalnej biblioteki DLL.
- **Migracja bibliotek `SC_H`:** ujednolicono wszystkie siedem natywnych modułów (`sc_h_amd_native.dll`, `sc_h_d3d11_generic.dll`, `sc_h_intel_native.dll`, `sc_h_nvenc_native.dll`, `sc_h_nvenc_p400.dll`, `sc_h_trackup_rotate.dll`, `sc_h_gpmf_native.pyd`) oraz obsługę zmiennych `SC_H_*` z kompatybilnością wsteczną `TELEM_*`.
- **Nowe presety i grupowanie wskaźników:** przeorganizowano panel wskaźników na czytelne grupy (`Dane kamery`, `Dane aktywności`), dodano dolny pasek presetów oraz usunięto nieaktywną kontrolkę „Wygładzanie”.
- **Poprawki kolejki CPU:** naprawiono cykl życia przygotowanych danych HUD (`_HUD_DATA_STORE`, `detach_hud_export_provider`) oraz kolejność aktualizacji UI przed sprawdzeniem gotowości w kolejce, eliminując błędy zamkniętego widoku eksportu i zawieszenia na przejściach `Generic <-> CPU`.
- **Zachowanie prywatnych fontów, layoutów i grafik:** oddzielono dystrybucyjny szablon `def_layout.json` (czcionka `Arial`, ikona `wzor/rower_ico.png`) od aktywnego układu użytkownika w `%LOCALAPPDATA%\SportCamHUD\config\def_layout.json`; instalator SFX i AutoUpdate chronią prywatne fonty (`fonts/`), układy, presety i własne grafiki w `wzor/`.
- **Poprawiony VBR NVIDIA (FFmpeg NVENC):** usunięto wymuszone `-cq 24` w `src/ffmpeg/nvidia_config.py` i `src/ffmpeg/second_pass.py` (gałąź `nv`), przywracając poszanowanie docelowego `-b:v` we wszystkich profilach bitrate (`P1`/`P3`/`P5`/`P7`).
- **Zmniejszenie rozmiaru instalatora:** dzięki odchudzonym własnym kompilacjom `libmpv-2.dll` (64,7 MB zamiast 119,7 MB) i FFmpeg GPL pakiet instalacyjny EXE/ZIP zajmuje wyraźnie mniej miejsca niż w wersji 1.18.0.

### English

- **In-house GPL FFmpeg (`9.0.1-SportCamHUD-P10.59L3`):** replaced external Gyan binaries with pinned in-house GPLv3+ builds (`ffmpeg.exe`, `ffprobe.exe`, `runtime/generic/bin/*.dll`, `runtime/generic/bin_pascal/*.dll`) backed by `tools/ffmpeg_gpl_candidate_sources.lock.json` and NVIDIA NVENC API 13.0/13.1 support.
- **In-house GPL `libmpv-2.dll` (`v0.41.0-920-gdd5d17d32`):** replaced the external Shinchiro build with a trimmed in-house GPLv3+ build statically linked with FFmpeg `n9.0.1`, preserving `d3d11va` hardware decoding, `bt.2390` HLG tone mapping, and strict local DLL loading isolation.
- **`SC_H` native library migration:** unified all seven native libraries (`sc_h_amd_native.dll`, `sc_h_d3d11_generic.dll`, `sc_h_intel_native.dll`, `sc_h_nvenc_native.dll`, `sc_h_nvenc_p400.dll`, `sc_h_trackup_rotate.dll`, `sc_h_gpmf_native.pyd`) and `SC_H_*` environment variables with backward-compatible `TELEM_*` support.
- **New presets and indicator grouping:** reorganized HUD indicators into grouped streams (Camera data / Activity data), added the bottom preset bar, and removed the inactive smoothing control.
- **CPU export queue fixes:** fixed prepared HUD provider lifecycle (`_HUD_DATA_STORE`, `detach_hud_export_provider`) and queue GUI synchronization before readiness checks, eliminating closed-provider errors and stalls across `Generic <-> CPU` queue transitions.
- **Preservation of private fonts, layouts, and graphics:** separated the read-only distribution `def_layout.json` template (`Arial`, `wzor/rower_ico.png`) from the writable user layout under `%LOCALAPPDATA%\SportCamHUD\config\def_layout.json`; SFX installer and AutoUpdate preserve user fonts (`fonts/`), layouts, presets, and custom artwork in `wzor/`.
- **Fixed NVIDIA FFmpeg NVENC VBR:** removed forced `-cq 24` from `src/ffmpeg/nvidia_config.py` and the `nv` branch of `src/ffmpeg/second_pass.py`, restoring `-b:v` target bitrate control across all quality profiles (`P1`/`P3`/`P5`/`P7`).
- **Smaller installer footprint:** trimmed in-house `libmpv-2.dll` (64.7 MB vs 119.7 MB) and GPL FFmpeg builds substantially reduce the Windows portable ZIP and SFX EXE size compared to 1.18.0.
