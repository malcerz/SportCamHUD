# SportCamHUD — P10.59L1: Odzyskanie Corresponding Source FFmpeg i libmpv oraz plan runtime

- **Data:** 2026-12-10
- **Repozytorium kodu:** `<repo>`, gałąź `main`
- **Commit `origin/main`:** `248dee8de090065091b5cf8d92ae19bc2bf95b7b` *(niezmieniony)*
- **Lokalny commit GPL na `main`:** `424c0c43220f496d683dc1a1c93749e4ed9d35ce` *(zachowany bez zmian, nie wypchnięty)*
- **Relacja `main` vs `origin/main`:** `0 1` (lokalny `main` jest dokładnie 1 commit przed `origin/main`, po wykonaniu `git fetch origin`)
- **Wersja aplikacji (`src/version.py`):** `APP_VERSION = '1.18.0'` *(bez zmian)*
- **Kopia zapasowa (`P10.59L1`):** `<backup_dir>` (`main_gpl_424c0c4.bundle` zweryfikowany przez `git bundle verify`, `HEAD.txt`, `git_status.txt`, `git_worktree.diff`, `def_layout.json`, `appdata_roaming/`)
- **Status ogólny:** **SOURCE RECOVERY INCOMPLETE / REPLACEMENT REQUIRED** — kompletne Corresponding Source dla prekompilowanych binariów `gyan.dev` FFmpeg oraz `shinchiro/mpv-winbuild-cmake` `libmpv-2.dll` (`2026-08-08`) jest **nieodzyskiwalne** z publicznych źródeł. Odzyskano natomiast kompletny łańcuch pochodzenia dla LGPL FFmpeg z `opencv-python` (`opencv_3rdparty`), dokładne archiwa źródeł Qt/PySide6 `6.11.1`, potwierdzono pełną zgodność ABI `bin_pascal` (`FFmpeg n9.0.1`) z `sc_h_d3d11_generic.dll` i `sc_h_intel_native.dll` bez ich przebudowywania oraz opracowano kompletny plan alternatywnego runtime GPL.

---

## 1. Przygotowanie i zabezpieczenie stanu

1. Wykonano `git fetch origin` w `<repo>` — potwierdzono `origin/main = 248dee8de090065091b5cf8d92ae19bc2bf95b7b`, lokalny `main = 424c0c43220f496d683dc1a1c93749e4ed9d35ce` (`0` za, `1` przed `origin/main`).
2. Utworzono niezależny backup `<backup_dir>` (nie naruszając `<backup_dir_p10_59l>`):
   - `main_gpl_424c0c4.bundle` — zweryfikowany poleceniem `git bundle verify` (`424c0c43220f496d683dc1a1c93749e4ed9d35ce refs/heads/main`).
   - `git_status.txt`, `git_worktree.diff`, `HEAD.txt`, `def_layout.json`, `appdata_roaming/`.
3. Zachowano lokalny commit GPL `424c0c4` oraz wszystkie niezatwierdzone zmiany robocze; nie użyto `git reset --hard` ani `git clean`.
4. Zweryfikowano nienaruszalność wszystkich siedmiu pinów bibliotek `SC_H_*` (SHA-256 bez zmian):
   - `runtime/amd/bin/sc_h_amd_native.dll`: `976dbb905445e92d94685bfede09a22fac0ae55148e7382ef2c99676e6267c56`
   - `runtime/common/telemetry/gpmf/sc_h_gpmf_native.pyd`: `b22f539d96a361a4be2f990ca0839074ff7e84362fc8f0dd57f56b668f4f39d1`
   - `runtime/generic/bin/sc_h_trackup_rotate.dll`: `9a521957808d82b0b2824f186fd39814c03bbadfa024c9a409f5a75af2ab6077`
   - `runtime/nvidia/bin/sc_h_nvenc_native.dll`: `13b67e5061f196f18dd332b88235632f4dfc776eb1c751dd14cd401f2b375d2b`
   - `runtime/nvidia/bin/sc_h_nvenc_p400.dll`: `f0ff449ebdcd2884c813a677ce1f2919bd4e8e32f28a65a45a062698db8f1ca0`
   - `runtime/intel/bin/sc_h_intel_native.dll`: `7110b6c854af7a978b7d0aa397453ace9386e333581ea99000a8dbd57574e5aa`
   - `runtime/generic/bin/sc_h_d3d11_generic.dll`: `8bb2a2a8d26eb4de7898b4361688a83e1ba9db8c5482c8be25209b01ee90fc73`

---

## 2. Próba odzyskania Corresponding Source dla FFmpeg (`gyan.dev`)

### 2.1. Badane binaria
1. **FFmpeg CLI (`runtime/common/ffmpeg/ffmpeg.exe`, `ffprobe.exe`):**
   - `ffmpeg.exe` SHA-256: `d95d1567c9865eb935df2da1cc0315004c3ef37e0b983b47af66ab8cf3e1e133` (`223 938 560` B)
   - `ffprobe.exe` SHA-256: `68fdc500201dc0c2635938e7e995a70f75d0070eed402761fdf4559fbebdd8c3` (`223 724 544` B)
   - Wersja z `-version`: `2026-08-17-git-426841da9d-full_build-www.gyan.dev`, kompilator `gcc 16.1.0 (Rev2, Built by MSYS2 project)`, `--enable-gpl --enable-version3 --enable-static --disable-w32threads --disable-autodetect` (+ ~76 bibliotek zewnętrznych i 14 sprzętowych, bez `--enable-nonfree`).
2. **FFmpeg Shared 9.0.1 (`runtime/generic/bin/av*.dll`, używane również przez `runtime/intel/bin`):**
   - `avcodec-63.dll` SHA-256: `f958e8ae31ce50b58e228c354411e406cd46c0021a6d250e90cf007fe65740d3` (`97 830 912` B)
   - Wersja: `9.0.1-full_build-www.gyan.dev`, `--enable-gpl --enable-version3 --enable-shared`.

### 2.2. Wyniki weryfikacji źródeł i kanałów dostawcy
- **`GyanD/codexffmpeg` (repozytorium GitHub):** Drzewo `HEAD` zawiera wyłącznie `.github/FUNDING.yml` oraz `README.md`. Brak jakichkolwiek skryptów kompilacji, patchy czy manifestów paczek MSYS2.
- **Wydania `GyanD/codexffmpeg`:**
  - Tag `2026-08-17-git-426841da9d` (opublikowany `2026-08-17T12:38:53Z`): 4 archiwa binarne (`essentials_build` i `full_build` `.7z`/`.zip`), opis: `Source: https://github.com/FFmpeg/FFmpeg/commit/426841da9d`. Brak archiwów źródeł zależności i skryptów.
  - Tag `9.0.1` (opublikowany `2026-08-12T11:06:14Z`): 6 archiwów binarnych (w tym `ffmpeg-9.0.1-full_build-shared.7z`), opis: `Source: https://github.com/FFmpeg/FFmpeg/commit/bf1b838f2a`.
- **Weryfikacja bezpośrednia paczki `ffmpeg-9.0.1-full_build-shared.7z` (`58 670 343` B):** Pobrano archiwum z wydania `9.0.1`, wyodrębniono `avcodec-63.dll` (potwierdzono identyczny SHA-256 `f958e8ae...`) oraz `README.txt` (następnie usunięto tymczasowe archiwum). W `README.txt` dostawca wymienia `FFmpeg bf1b838f2a`, 76 bibliotek zewnętrznych, 14 flag sprzętowych oraz ~68 stringów wersji w sekcji `release-full external libraries' versions`, jednak:
  - wiele wpisów jest niejednoznacznych lub pozbawionych rewizji Git/SHA-256: np. `cairo 1.18.5` (brak tagu/commita), `libgme 0.6.6` (brak tagu/commita), `openAL 1.25.2`, `VAAPI 2.25.0.`, `x264 v0.165.3223` (brak SHA commita), `whisper.cpp 1.9.1`, `rubberband v4.0.0`, a także sufiksy MSYS2-podobne bez manifestu (`bzip2 1.0.8-3`, `gmp 6.3.0-2`, `gnutls 3.8.13-1`, `libiconv 1.19-1`);
  - całkowicie pominięto zależności przechodnie linkowane statycznie (m.in. `nettle`, `libtasn1`, `p11-kit`, `libidn2`, `libunistring`, `pixman`, `expat`, `pcre2`, `graphite2`, `brotli`, runtime `mingw-w64`);
  - brak jakichkolwiek patchy, konfiguracji CMake/Meson/Autotools zależności oraz skryptów budowania.
- **`gyan.dev`:** Strona `/ffmpeg/builds/` zawiera binaria oraz odnośniki do commitów `FFmpeg/FFmpeg`; `/ffmpeg/builds/archives/` zwraca `HTTP 404`, `/ffmpeg/builds/packages/` zwraca `HTTP 403 Forbidden`. Brak manifestów paczek MSYS2 dla historycznych wydań.
- **Zgłoszenia w `GyanD/codexffmpeg` (`#179`, `#211`, `#246`, `#249`, `#254`, `#257`, `#260`, `#264`):**
  - W `#211` GyanD wprost odpowiada: *"My build setup is localized. Use https://github.com/m-ab-s/media-autobuild_suite."*
  - W `#246`, `#249`, `#254`, `#257`, `#260` GyanD zamyka/odsyła prośby o Corresponding Source do prywatnego maila (`builds@gyan.dev`) z oficjalnego adresu aplikacji/organizacji, w `#260` dodając warunek *"If you're not distributing your app through a platform such as MS Store, you shouldn't need this data."* — co nie zwalnia redystrybutora z obowiązku GPLv3 §6(d).

### 2.3. Status FFmpeg (`gyan.dev`)
- **Odzyskane:** dokładne rewizje samego `FFmpeg` (`426841da9d` i `bf1b838f2a`), pełne flagi `-buildconf` / `README.txt` oraz identyfikacja kompilatora (`gcc 16.1.0 Rev2 MSYS2`).
- **Brakujące (bloker):** dokładne rewizje/archiwum źródeł wszystkich ~76+ bibliotek i ich zależności przechodnich, patche, manifest MSYS2 oraz skrypty kompilacji.
- **Ocena:** **NIEODZYSKIWALNE publicznie** (przybliżone wersje z `README.txt` nie stanowią Corresponding Source w rozumieniu GPLv3 §1).

### 2.4. Szkic zapytania do GyanD (NIE wysłany ani NIE opublikowany)

> **Adresat:** `builds@gyan.dev` (oraz ew. odnośnik do `GyanD/codexffmpeg`)  
> **Temat:** Corresponding Source Request (GPLv3 §6) — FFmpeg 9.0.1 full_build-shared & 2026-08-17-git-426841da9d full_build  
>  
> Hello Gyan,  
>  
> We are preparing GPL-3.0-or-later compliant distribution of SportCamHUD (`https://github.com/malcerz/SportCamHUD`), an open-source Windows application that bundles the unmodified binaries from two of your releases:  
> 1. `ffmpeg-2026-08-17-git-426841da9d-full_build` (`ffmpeg.exe` SHA-256 `d95d1567c9865eb935df2da1cc0315004c3ef37e0b983b47af66ab8cf3e1e133`, `ffprobe.exe` SHA-256 `68fdc500201dc0c2635938e7e995a70f75d0070eed402761fdf4559fbebdd8c3`).  
> 2. `ffmpeg-9.0.1-full_build-shared` (`avcodec-63.dll` SHA-256 `f958e8ae31ce50b58e228c354411e406cd46c0021a6d250e90cf007fe65740d3`).  
>  
> We have archived the upstream FFmpeg commits (`426841da9d` and `bf1b838f2a`) and `README.txt`. To satisfy GPLv3 Section 1 & 6 Corresponding Source obligations without relying on approximate versions, could you provide or point us to:  
> 1. Complete source archives or exact commit/tarball hashes for all statically linked direct and transitive dependencies in both builds (including libraries listed without commit hashes in `README.txt` such as `cairo 1.18.5`, `libgme 0.6.6`, `openAL 1.25.2`, `VAAPI 2.25.0`, `x264 v0.165.3223`, `bzip2 1.0.8-3`, `gmp 6.3.0-2`, `gnutls 3.8.13-1`, `libiconv 1.19-1`, and unlisted transitive dependencies such as `nettle`, `libtasn1`, `p11-kit`, `libidn2`, `libunistring`, `pixman`, `expat`, `pcre2`, `graphite2`, `brotli`, and mingw-w64 runtime).  
> 2. Any patches applied to FFmpeg or its dependencies.  
> 3. The build scripts / MSYS2 package manifest and configure parameters used to produce these exact builds.  
>  
> We are not requesting byte-identical reproducibility or private host credentials. Thank you for your time and for maintaining Codex FFmpeg.

---

## 3. Próba odzyskania Corresponding Source dla `libmpv-2.dll` (`shinchiro/mpv-winbuild-cmake`)

### 3.1. Identyfikacja badanego binarium
- Plik: `libmpv-2.dll` (`119 725 568` B, SHA-256: `7079ebfba8459573a45279f2cc23feb6b228b47c43821cf0620fa5eff9ae1ca1`).
- Wersje wbudowane: `mpv v0.41.0-920-gdd5d17d32`, `FFmpeg N-125994-gf944afd04`, czas kompilacji `2026-08-08T02:31:43`.

### 3.2. Wyniki śledztwa w `shinchiro/mpv-winbuild-cmake`, Actions, SourceForge i archiwach
- **Wydanie GitHub `20260808` (oraz `20260809`):** Obie zwracają `HTTP 404 Not Found` (wydania kroczące zostały usunięte).
- **Lokalny plik `mpv-dev.7z` (`30 294 671` B, SHA-256 `8cbb25ea784f01afbb3f904217cab1317430a8bcfd5680fd827a866367f71cc9`):** Zweryfikowano zawartość przy użyciu `7z.exe` — archiwum pochodzi z `2026-06-10 01:30:59`, zawiera wyłącznie starszy `libmpv-2.dll` (`117 532 160` B), `libmpv.dll.a` oraz nagłówki `include/mpv/*.h`; brak źródeł.
- **SourceForge (`mpv-player-windows/files/libmpv/`):** Najbliższe archiwum to `mpv-dev-x86_64-20260809-git-dd5d17d328.7z` (`2026-08-09 00:28:46 UTC`), brak paczki z `2026-08-08`, a paczki `mpv-dev` zawierają wyłącznie binaria i nagłówki (brak źródeł zależności).
- **Dokładny przebieg GitHub Actions dla `2026-08-08`:** Zidentyfikowano uruchomienie **`31233078370`** (`mpv clang`, `2026-08-08T01:37:11Z -> 2026-08-08T02:43:02Z`, commit skryptów `cd1edc11dc6887a50f705717619d879f5a93a488`, job `93040563514` `Building mpv (x86_64)` ukończony `02:43:02Z`):
  - **Artefakt `mpv-x86_64-logs` (`logs.7z`):** W workflow `.github/workflows/mpv_clang.yml` ustawiono `retention-days: 1` — lista artefaktów runu `31233078370` jest pusta (artefakt wygasł po 1 dniu).
  - **Logi joba `93040563514` w API GitHub:** Zapytanie `actions/jobs/93040563514/logs` zwraca **`HTTP 410 Gone`** (wygasła 90-dniowa retencja logów GitHub Actions).
  - **Job `93047358824` (`Gist`):** Skrypt w `mpv_clang.yml` przy każdym uruchomieniu wykonuje `git commit --amend --no-edit` i `git push -f` na tym samym Gist (`90308c6632c9010d03b325c9ca6a4b6f`), nadpisując historię poprzednich logów.
- **Recepty CMake przy `cd1edc11dc6887a50f705717619d879f5a93a488`:** Spośród 129 plików w `packages/`, przepisy (`mpv.cmake`, `ffmpeg.cmake`, `x264.cmake`, `x265.cmake`, `libplacebo.cmake` itd.) klonują repozytoria z ruchomego `HEAD` i wykonują `ninja -C build_$BIT update` oraz odtwarzają niezapinowane cache `src_packages` i `toolchain`.
- **Zgłoszenia `#848`, `#856`, `#858` (oraz `#855`, `#871`, `#873`):** Wszystkie pozostają otwarte bez odpowiedzi ze strony `shinchiro` dostarczającej historyczne manifesty zależności (w `#856` dotyczy identycznego commita `mpv dd5d17d328` z dnia następnego `20260809`; w `#848` społeczność wskazała projekt `freeKC/libmpv-builds` -> `immuch360/libmpv-builds` jako wzorzec budowania z przypiętych źródeł).

### 3.3. Status `libmpv-2.dll`
- **Odzyskane:** dokładny commit skryptów budowania (`cd1edc11dc6887a50f705717619d879f5a93a488`), commit `mpv` (`dd5d17d328` / `v0.41.0-920-gdd5d17d32`), skrócona rewizja FFmpeg (`f944afd04` / `N-125994`) oraz identyfikacja przebiegu CI (`31233078370`).
- **Brakujące (bloker):** logi CI (`HTTP 410`), artefakt `logs.7z` (`retention-days: 1`), archiwum wydania `20260808` (`HTTP 404`) oraz dokładne rewizje ~60+ statycznie wlinkowanych bibliotek z dnia `2026-08-08` (w tym biblioteki z cache).
- **Ocena:** **NIEODZYSKIWALNE**.

### 3.4. Szkic zapytania do `shinchiro` (NIE wysłany ani NIE opublikowany)

> **Repozytorium / kanał:** `shinchiro/mpv-winbuild-cmake` (GitHub Issue, po decyzji właściciela)  
> **Temat:** Corresponding source / dependency revisions for x86_64 libmpv build 20260808 (`dd5d17d32`, run `31233078370`)  
>  
> Hello,  
>  
> We are auditing GPLv3 Corresponding Source for `libmpv-2.dll` (`119,725,568` bytes, SHA-256 `7079ebfba8459573a45279f2cc23feb6b228b47c43821cf0620fa5eff9ae1ca1`) built on `2026-08-08T02:31:43` (`mpv v0.41.0-920-gdd5d17d32`, `FFmpeg N-125994-gf944afd04`, CI run `31233078370`, recipe commit `cd1edc11dc6887a50f705717619d879f5a93a488`).  
>  
> Release `20260808` has been pruned (HTTP 404), the `mpv-x86_64-logs` artifact expired (`retention-days: 1`), job `93040563514` logs return HTTP 410, and the Gist log is overwritten by newer runs. Because the CMake recipes update floating branches and restore caches, we cannot establish the exact commit revisions of the statically linked libraries from `cd1edc11` alone.  
>  
> Is there any retained archive, dependency commit manifest, or cached log for run `31233078370`? We are not asking for credentials or byte-identical reproducibility. Thank you.

---

## 4. Rzeczywiste użycie FFmpeg i MPV w SportCamHUD oraz plan alternatywnego runtime

### 4.1. Audyt rzeczywistych funkcji używanych przez SportCamHUD (`src/`)
Przeszukanie całego `src/ffmpeg/`, `src/native/` oraz `src/gui/qt/` wykazało dokładny zestaw wymaganych elementów:

1. **FFmpeg CLI (`ffmpeg.exe`, `ffprobe.exe`) — funkcje rzeczywiście używane:**
   - **Dekodery i hwaccel:** H.264, HEVC, AV1; dekodowanie sprzętowe `d3d11va`, `dxva2`, `cuvid`/`nvdec`, `qsv` (`libvpl`) oraz programowe CPU.
   - **Enkodery wideo:** `libx264`, `libx265`, `hevc_nvenc`, `h264_nvenc`, `av1_nvenc` (`ffnvcodec`), `hevc_amf`, `h264_amf`, (`av1_amf`), `hevc_qsv`, `h264_qsv`, `av1_qsv` (`libvpl`).
   - **Audio i kontenery:** `aac` (enkoder i dekoder + stream copy), `mp4` / `mov` (muxer/demuxer, w tym inline GPMF), `nut` (muxer/demuxer dla strumieniowania/podglądu), surowe strumienie elementarne `hevc`, `h264`, `av1`, `ffprobe` (`-of json`, `-of default`).
   - **Filtry i BSF:** `overlay`, `overlay_cuda`, `overlay_qsv`, `overlay_opencl` (ścieżka detekcji/fallbacku AMD OpenCL), `scale`, `scale_cuda`, `scale_qsv`, `vpp_qsv`, `zscale` (`--enable-libzimg`), `tonemap` (HLG→SDR w `command_builder.py` / `intel_color.py`), `format`, `crop`, `split`, `transpose`, `rotate`, `hflip`, `vflip`, `select`, `aselect`, `setpts`, `asetpts`, `atrim`, `concat` (w tym LIVE MUX audio bez plików pośrednich!), `null`, `hwupload`, `hwupload_cuda`, `hwdownload`, `fps`, `lavfi` (`color=`); BSF: `setts` (`live_mux_common.py`), `hevc_mp4toannexb`, `h264_mp4toannexb`, `aac_adtstoasc`, `extract_extradata`.
   - **Protokoły:** `file`, `pipe` (w tym nazwane potoki `\\.\pipe\...` dla LIVE MUX).
   - **Głębia i kolor:** 8-bit SDR (`nv12`, `yuv420p`), 10-bit SDR (`p010le`, `yuv420p10`), HDR HLG (`bt2020nc`, `arib-std-b67`).
   - **Zbędne biblioteki z `gyan.dev full_build` (~65+ pozycji):** `whisper.cpp`, `frei0r`, `rubberband`, `dvdnav`, `dvdread`, `bluray`, `avisynth+`, `aribb24`, `aribcaption`, `sdl2`, `libcaca`, `openal`, `flite`, `libgme`, `libmodplug`, `libopenmpt`, `libcdio`, `vvenc`, `xevd`, `xeve`, `svtjpegxs`, `liboapv`, `xavs2`, `davs2`, `uavs3d`, `chromaprint`, `ladspa`, `libbs2b`, `libmysofa`, `libsoxr`, `libshine`, `twolame`, `opencore-amr*`, `vo-amrwbenc`, `codec2`, `ilbc`, `gsm`, `lc3`, `libzmq`, `librist`, `libsrt`, `libssh`, `gnutls`, `qrencode`, `quirc`, `rav1e`, `svtav1` (jeśli enkodowanie AV1 realizuje GPU NVENC/QSV/AMF, a nie CPU), `lensfun`, `vidstab`, `vmaf` itd. Ich wyłączenie skraca czas kompilacji, eliminuje zbędny ciężar licencyjny i upraszcza Corresponding Source bez utraty żadnej funkcji SportCamHUD.

2. **FFmpeg Shared (`runtime/generic/bin/` vs `bin_pascal/`) i ABI dla `sc_h_d3d11_generic.dll` oraz `sc_h_intel_native.dll`:**
   - Zbadano tabele importów PE (IAT) obu natywnych bibliotek względem eksportów istniejącego własnego buildu `runtime/generic/bin_pascal/` (`FFmpeg n9.0.1` `bf1b838f2a` zbudowanego skryptem `tools/build_generic_ffmpeg_nvenc13.py`):
     - **`sc_h_d3d11_generic.dll`:** importuje wyłącznie `avcodec-63.dll` (21 funkcji), `avformat-63.dll` (7 funkcji), `avutil-61.dll` (28 funkcji) — **`missing_in_bin_pascal = []` (0 brakujących symboli)**.
     - **`sc_h_intel_native.dll`:** importuje wyłącznie `avcodec-63.dll` (11 funkcji), `avformat-63.dll` (4 funkcje), `avutil-61.dll` (9 funkcji) — **`missing_in_bin_pascal = []` (0 brakujących symboli)**.
   - Zgodnie z `third_party/ffmpeg-headers/PROVENANCE.md`, obie biblioteki korzystają wyłącznie z publicznego ABI serii `avcodec 63 / avformat 63 / avutil 61` (`FFmpeg 9.0.1`), a `sc_h_d3d11_generic.dll` weryfikuje zgodność ABI i offsetów `AVOption` przy każdym starcie (`tg_verify_libav_abi`).
   - **Wniosek kluczowy:** Własne biblioteki `av*.dll` zbudowane z przypiętego `FFmpeg n9.0.1` (`bf1b838f2a`, jak w `bin_pascal`) **zachowują pełne ABI i pozwalają utrzymać niezmienione piny `sc_h_d3d11_generic.dll` (`8bb2a2a8`) oraz `sc_h_intel_native.dll` (`7110b6c8`) bez ich przebudowywania!**
   - Dodatkowo: w wariancie `bin` (non-Pascal / RTX >= R610, AMD, Intel) wystarczy zbudować `FFmpeg n9.0.1` z `nv-codec-headers n13.1.15.0` (`0a6fba9a2820628b8103464f4c8753ee05838baa`), zachowując osobny `bin_pascal` z `n13.0.19.1` (`88fee5c37318c991a8762d423530f91681e32e3a`).

3. **`libmpv-2.dll` — funkcje rzeczywiście używane (`src/gui/qt/mpv_hwdec.py`):**
   - Osadzanie okna przez `wid=`, `keep_open=yes`.
   - Wymuszony kontekst **`gpu_api=d3d11,opengl`**, **`gpu_context=d3d11,win`**, wybór adaptera **`d3d11_adapter`**.
   - Dekodowanie sprzętowe **`hwdec=d3d11va,nvdec,cuda,dxva2,auto`** oraz tryb CPU `hwdec=no`.
   - Tone-mapping HDR HLG→SDR przez **`libplacebo`**: `tone_mapping=bt.2390`, `hdr_compute_peak=no`, `gamut_mapping_mode=relative`, `hdr_contrast_recovery=0`.
   - **Uwaga o gotowym projekcie `freeKC/libmpv-builds` → `immuch360/libmpv-builds`:** Projekt ten publikuje wzorcowe releasy z plikami `sources.lock`, `BUILDINFO-x86_64.txt` i `libmpv-windows-*-sources.tar.xz`, jednak używa konfiguracji `media_kit` (`-Dgpl=false`, usunięte patche D3D11 Predidita, ograniczona lista filtrów/dekoderów FFmpeg). Dlatego stanowi świetny **wzorzec architektury CI i przypinania commitów (`sources.lock`)**, lecz wymaga własnej weryfikacji lub własnej kompilacji pod kątem pełnego `gpu-context=d3d11`, `nvdec/cuda`, `d3d11va`, `libplacebo` oraz dekoderów H.264/HEVC/AV1 10-bit HLG.

### 4.2. Rekomendowana konfiguracja alternatywnego runtime (do realizacji po decyzji)

| Komponent | Baza i kompilator | Przypięte źródła i kluczowe flagi | Uwagi ABI / kompatybilności |
|---|---|---|---|
| **FFmpeg Shared (`runtime/generic/bin/`)** | `FFmpeg n9.0.1` (`bf1b838f2a`), `llvm-mingw 20261006` (rozszerzenie `tools/build_generic_ffmpeg_nvenc13.py`) | `nv-codec-headers n13.1.15.0` (`0a6fba9a...`), `libvpl 2.17`, `AMF`, `x265 4.1`, `x264` (pin SHA), `zlib 1.3.1`; `--enable-gpl --enable-version3 --enable-shared --enable-d3d11va --enable-dxva2 --enable-amf --enable-ffnvcodec --enable-nvenc --enable-nvdec --enable-cuvid --enable-libvpl --enable-libx265 --enable-libx264` | Identyczne SONAME (`avcodec-63`, `avformat-63`, `avutil-61`, `swresample-7`, `swscale-10`); **zero zmian w `sc_h_d3d11_generic.dll` i `sc_h_intel_native.dll`**; statyczne libstdc++/libc++/winpthread. |
| **FFmpeg Pascal (`runtime/generic/bin_pascal/`)** | Istniejący build `FFmpeg n9.0.1` (`bf1b838f2a`) | `nv-codec-headers n13.0.19.1` (`88fee5c3...`), `tools/generic_ffmpeg_nvenc13_pins.json` | **Już zgodny** — zachować bez zmian dla Pascal/R580. |
| **FFmpeg CLI (`runtime/common/ffmpeg/ffmpeg.exe`, `ffprobe.exe`)** | `FFmpeg n9.0.1` (`bf1b838f2a`) lub przypięty commit `FFmpeg`, `llvm-mingw 20261006` | `nv-codec-headers n13.0.19.1` (lub rozdzielenie 13.0/13.1 jeśli wymagane na Pascalu w trybie CLI), `x264`, `x265 4.1`, `libvpl 2.17`, `AMF`, `zlib 1.3.1`, **`zimg`** (dla `zscale`+`tonemap`), **`OpenCL-Headers` + `OpenCL-ICD-Loader`** (dla `overlay_opencl`), **`--enable-cuda-llvm`** (dla `overlay_cuda`/`scale_cuda` w clang), `aac`, `mp4`, `nut`, `setts`, `concat` | Zastępuje ~76 bibliotek Gyan kilkoma przypiętymi zależnościami MIT/BSD/Zlib/GPL; pełna obsługa LIVE MUX bez pośrednich plików audio. |
| **`libmpv-2.dll`** | Własny build GPL (fork wzorca `mpv-winbuild-cmake` + lockfile w stylu `sources.lock`) | Przypięte SHA: `mpv`, `FFmpeg`, `libplacebo`, `shaderc`, `spirv-cross`, `spirv-headers`, `spirv-tools`, `glad`, `fast_float`, `xxhash`, `lcms2`, `nv-codec-headers`, `amf-headers`, `libvpl`, `dav1d`, `freetype2`, `fribidi`, `harfbuzz`, `libass`, `zlib`, `angle-headers`, `vulkan-header`, `vulkan` (bez `vapoursynth`, `megasdk`, `libdvd*`, `libbluray`, `libarchive`, `x264`/`x265`, `rubberband`, `openal`) | Eksportowany plik `libmpv-2.dll` + archiwum `sources.tar.xz` i `BUILDINFO`; zachowuje `gpu_api=d3d11,opengl`, `gpu_context=d3d11,win`, `d3d11va/nvdec/cuda`, `libplacebo` (`bt.2390`). |

---

## 5. Weryfikacja zgodności prawnej (GPLv3 §1, §6(d), LGPL, wydania historyczne)

### 5.1. Rozróżnienia kluczowe wg GPLv3 §1 i §6(d)
1. **Kompletne Corresponding Source (GPLv3 §1):** Cały kod źródłowy potrzebny do wygenerowania, zainstalowania i uruchomienia kodu wynikowego oraz modyfikacji dzieła, w tym skrypty kontrolujące kompilację i instalację oraz definicje interfejsów powiązanych bibliotek (z wyłączeniem *System Libraries* takich jak MSVC CRT oraz *General Purpose Tools*). **Nie obejmuje** przybliżonych list wersji bez dokładnych źródeł i skryptów zależności.
2. **Dostępność na serwerze sieciowym (GPLv3 §6(d)):** Gdy kod wynikowy jest dystrybuowany z określonego miejsca, dostęp do Corresponding Source z tego samego lub równoważnego publicznego serwera sieciowego musi być **bezpłatny** i utrzymywany tak długo, jak dystrybuowane są binaria (bez bramek logowania czy ręcznej weryfikacji maila). Wskazywanie na zewnętrzne serwery stron trzecich (`gyan.dev`, `shinchiro`), które usuwają wydania (`404`) lub nie publikują pełnych źródeł zależności, **nie spełnia** obowiązku dystrybutora z §6(d) — to wydawca SportCamHUD odpowiada za utrzymanie i kompletność archiwów.
3. **Odtwarzalność kompilacji vs bitowa identyczność SHA-256:** Licencja GPLv3 wymaga, aby na podstawie udostępnionych źródeł, patchy i skryptów odbiorca mógł zmodyfikować i skompilować działającą wersję binarną. **Bitowa identyczność (identyczny SHA-256) nie jest wymogiem GPLv3** (dopuszcza się różnice wynikające ze znaczników czasu, ścieżek czy LTO), choć deterministyczna kompilacja (np. `SOURCE_DATE_EPOCH`) ułatwia audyt.

### 5.2. Weryfikacja komponentów LGPL
1. **Qt 6.11.1 i PySide6 / shiboken6 6.11.1 (`LGPL-3.0-only`):**
   - Linkowane dynamicznie i niezmodyfikowane (koła PyPI).
   - Zweryfikowano dostępność dokładnych archiwów źródeł na oficjalnym serwerze Qt:
     - `https://download.qt.io/official_releases/qt/6.11/6.11.1/single/qt-everywhere-src-6.11.1.tar.xz` (`971M`, `2026-05-12`)
     - `https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.11.1-src/pyside-setup-everywhere-src-6.11.1.tar.xz` (`17M`, `2026-05-13`)
   - **Zalecenie:** W `licenses/Qt_PySide6.txt` oraz `SOURCE_PROVENANCE_MANIFEST.json` doprecyzować dokładne adresy `6.11.1` (obecnie wskazują katalog nadrzędny `qt/` i `pyside-setup.git`), a przy braku gwarancji wieczności serwerów zewnętrznych rozważyć kopię lustrzaną lub pisemną ofertę LGPLv3 §4(d).
2. **OpenCV `opencv-python 5.0.0.93` + `opencv_videoio_ffmpeg500_64.dll` (`Apache-2.0` + `LGPL-2.1-or-later`):**
   - Zweryfikowano bezpośrednio w binarium (`Lavc61.19.100`, `Lavf61.7.100`) oraz w repozytorium `opencv/opencv-python` (tag `93` → submodule `opencv` `40738fb16ceddb5fb3fea747585f7ce6abb0605b` → `3rdparty/ffmpeg/ffmpeg.cmake`) dokładne pochodzenie:
     - `opencv/opencv_3rdparty` commit `06dc20cad65dc7fcf784f70c95d46750520889a7` / gałąź **`ffmpeg/5.x_20260602_src`** (`664c0098dcb47b361f20c1d6a518653c23f5f2b5`).
     - Plik `opencv_videoio_ffmpeg_64.dll` w tej gałęzi ma dokładny rozmiar `30 876 160` B, a skrypt `download_src.sh` przypina dokładnie: `ffmpeg n7.1`, `openh264 v2.5.0`, `libvpx v1.16.0`, `aom v3.14.1` (z kompletnymi skryptami `build_via_docker.sh`, `make_mingw.sh`, `archive_src.sh`).
   - **Korekta do wykonania przy aktualizacji manifestu:** W `SOURCE_PROVENANCE_MANIFEST.json` błędnie wpisano `(FFmpeg 8.1)` — rzeczywista wersja to **FFmpeg `n7.1`** (`Lavc61.19.100`).

### 5.3. Plan uzupełnienia zgodności historycznych wydań (`1.15`–`1.18.0` oraz wydania DLL)
Wydanie nowej wersji `1.19.0` **nie znosi** obowiązków licencyjnych dla nadal udostępnianych publicznie wcześniejszych wydań (`portable-1.18.0-*`, `1.17.x`, `1.16.x`, `1.15`, a także samodzielnych wydań `sc_h_*`). Rekomendowany plan naprawczy (bez usuwania historii Git):
1. **Natychmiastowe uzupełnienie źródeł własnych i licencji w istniejących wydaniach GitHub Releases:**
   - Do wydań `1.15`–`1.18.0` dołączyć paczki `SportCamHUD-<ver>-source.zip` (wygenerowane z dokładnego commita tagu/wydania) oraz `SportCamHUD-<ver>-LICENSE-AND-NOTICES.zip` (`LICENSE`, `licenses/`, `THIRD_PARTY_NOTICES.txt`) + odniesienie/archiwum `opencv_3rdparty` `ffmpeg/5.x_20260602_src` i Qt/PySide6.
   - Do samodzielnych wydań bibliotek `sc_h_*` dołączyć archiwa odpowiadających źródeł z ich dokładnych commitów.
2. **Decyzja właściciela dotycząca historycznych binariów `gyan.dev` / `shinchiro` w `1.15`–`1.18.0`:**
   - Ponieważ kompletnego Corresponding Source dla historycznych `ffmpeg.exe`/`av*.dll` (`gyan.dev`) i `libmpv-2.dll` (`shinchiro 2026-08-08`) nie udało się odzyskać (a wydanie `shinchiro 20260808` jest już trwale usunięte), po publikacji `1.19.0` z kompletnym runtime własnym właściciel powinien **wycofać z aktywnej dystrybucji (usunąć z publicznych assetów lub zarchiwizować w sposób nieudostępniający niezgodnych binariów)** historyczne paczki binarne `1.15`–`1.18.0` zawierające `gyan.dev`/`shinchiro`, o ile dostawcy nie odpowiedzą na oficjalne zapytanie kompletem źródeł (zgodnie z procedurą naprawczą GPLv3 §8).

---

## 6. Audyt zasobów graficznych i fontów oraz zamiennik siedmiosegmentowy

*(Zgodnie z ograniczeniami żadnego pliku nie usunięto ani nie zmodyfikowano).*

| Zasób | Śledzony w Git | Pakowany w dystrybucji | Rzeczywiste użycie w kodzie i metadane | Status prawny i rekomendacja |
|---|---|---|---|---|
| `third_party/Digital-7 Mono PL.ttf` (`36 540` B, SHA-256 `012017d0...`) | **TAK** (`08af30a`) | **NIE** (wyłączony w P10.59L) | Używany jako domyślny font w `def_layout.json:7` (`"font": "Digital-7 Mono PL"`), fallback w `generic_d3d11_exporter.py:478` (`<legacy_local_dir>\\...`), `nvidia/*/font_cache.cpp` (lista kandydatów + ścieżka `<legacy_repo>\third_party\...` w Pascalu), tooltip w `property_editor.py`, testy. | **BLOKER REPOZYTORIUM** (Style-7: *Freeware for personal use*). Usunąć z Git i zastąpić w domyślnym układzie po decyzji właściciela. |
| `wzor/rower_ico.png` (`5 009` B, SHA-256 `5df0fc1f...`) | **NIE** (untracked) | **TAK** (`build_portable_release.py`, `provision_runtime.py`) | Używany jako grafika roweru we wskaźniku pochylenia (`src/indicators/lean.py:52,259`, `def_layout.json:844` `"graphic": "bike"`) oraz w NVIDIA Native (`lean_indicator.cpp` → `GetIcon(..., "rower_ico")`). W metadanych: `Adobe Photoshop 21.2 (Windows)`, `CreateDate=2024-04-25T12:12:42+02:00`. | Wymagane potwierdzenie praw autorskich właściciela (lub zastąpienie własnym SVG/PNG). |
| `assets/SportCam.ico` (`169 510` B, SHA-256 `ff504a90...`) | **TAK** (`e8d1fe5`) | **TAK** (Portable, SFX, MSIX) | Główna ikona okna (`application.py:48,50`) i ikon instalacji (`build_portable_exe.py`, `build_sfx_exe.py`, `build_msix_release.py`, `generate_msix_assets.py`). | Wymagane potwierdzenie autorstwa właściciela. |
| `ikona.jpg` (`386 291` B, SHA-256 `efaaca8e...`) | **TAK** (`e8d1fe5`) | **NIE** | Jedynie 4. awaryjny fallback w `src/gui/qt/application.py:51` (`_app_root / "ikona.jpg"`). Nagłówek zawiera sygnaturę Facebook Media (`FBMD0a000a60...`) oraz `Photoshop 3.0`. | Wysokie ryzyko pochodzenia zewnętrznego (FBMD); rekomendowane usunięcie z repozytorium za zgodą właściciela (ikona główna jest już pokryta przez `assets/SportCam.ico`). |

### Proponowany zgodny licencyjnie zamiennik fontu siedmiosegmentowego
- **Rekomendacja:** Rodzina **`DSEG` (`keshikan/DSEG`, wersja `v0.46`)** na licencji **`SIL Open Font License 1.1` (`OFL-1.1`)**:
  - Do wyświetlania liczb i czasu (np. prędkość, kadencja, HR, moc): **`DSEG7Classic-Regular.ttf`** lub **`DSEG7Modern-Regular.ttf`**.
  - Do napisów mieszanych z literami łacińskimi (np. jednostki `km/h`, `RPM`, `W`): **`DSEG14Classic-Regular.ttf`** / **`DSEG14Modern-Regular.ttf`** (współgra z istniejącym mechanizmem `src/indicators/font_fallback.py` dla polskich znaków diakrytycznych z fontu systemowego).
  - Pełne źródła (`.sfd` + `Makefile` + `DSEG-LICENSE.txt`) dostępne są w `https://github.com/keshikan/DSEG` (wydanie `v0.46`, `fonts-DSEG_v046.zip`).
- **Uwaga prawno-techniczna przy wdrożeniu:**
  1. Font na licencji `SIL OFL 1.1` powinien być dystrybuowany jako **oddzielny plik `.ttf`** (agregat z zachowaniem `DSEG-LICENSE.txt` w `licenses/`), bez zmiany licencji samego fontu na GPL.
  2. W `DSEG7` v0.46 znak kropki (`.`, `U+002E`) ma zerową szerokość (nakładka w stylu wyświetlacza LCD), dlatego przed zmianą domyślnego fontu w `def_layout.json` konieczny będzie krótki test wizualny w Pillow oraz DirectWrite.

---

## 7. Zakres niezbędnej ponownej walidacji po wymianie runtime

1. **Testy jednostkowe i bramki dystrybucyjne:** `pytest` dla licencji, `runtime_dist_check.py`, `create_corresponding_source_archives.py` (bramka bez `BLOCKED_*`), `provision_runtime.py --check`.
2. **Weryfikacja ABI bez przebudowywania `SC_H_*`:** Test `tg_verify_libav_abi` i ładowanie `sc_h_d3d11_generic.dll` + `sc_h_intel_native.dll` przeciw nowym `av*.dll` w `runtime/generic/bin/` (RTX/AMD/Intel) oraz utrzymanie `bin_pascal` (Pascal P400 / R580).
3. **Krótkie testy eksportu (60–120 klatek) per backend na sprzęcie:**
   - **Generic D3D11 + CPU:** `libx264`, `libx265`, `hevc_nvenc`/`hevc_amf`/`hevc_qsv`, SDR8/SDR10/HLG, wycięcia A/B, LIVE MUX audio (`setts` + `concat`).
   - **NVIDIA Native (Modern + Pascal):** `hevc_nvenc`, `av1_nvenc`, LIVE MUX + `nut` preview.
   - **AMD Native:** `hevc_amf`, ewentualny fallback `overlay_opencl`, LIVE MUX.
   - **Intel Native:** `hevc_qsv`, `h264_qsv`, `av1_qsv`, `zscale`+`tonemap` (HLG→SDR), LIVE MUX.
4. **Podgląd `libmpv-2.dll`:** Weryfikacja na Windows 11 z `gpu_context=d3d11`, `hwdec=d3d11va`/`nvdec`, `d3d11_adapter` oraz `libplacebo` (`tone_mapping=bt.2390`) na materiałach H.264, HEVC 10-bit HLG i AV1.

---

## 8. Rzeczywiste blokery wydania `1.19.0` (podsumowanie)

1. **Bloker 1 — FFmpeg CLI + `runtime/generic/bin/av*.dll` (`gyan.dev`):** Brak publicznego Corresponding Source dla ~76 bibliotek i zależności przechodnich → **wymagana zamiana na własny przypięty build GPL** (rozszerzenie `tools/build_generic_ffmpeg_nvenc13.py`).
2. **Bloker 2 — `libmpv-2.dll` (`shinchiro 2026-08-08`):** Wydanie `404`, logi CI `410`, artefakt wygasł po 1 dniu, ruchomy `HEAD` → **wymagana zamiana na własny przypięty build GPL** z archiwum źródeł i manifestem commitów.
3. **Bloker 3 — Font `third_party/Digital-7 Mono PL.ttf` w repozytorium Git:** Licencja niekomercyjna niezgodna z repozytorium `GPL-3.0-or-later` → **usunięcie z Git i zastąpienie przez `DSEG` (`SIL OFL 1.1`)** za decyzją właściciela.
4. **Bloker 4 — Potwierdzenie praw do grafik (`wzor/rower_ico.png`, `assets/SportCam.ico`, `ikona.jpg`) + decyzja o historycznych paczkach `1.15`–`1.18.0`:** Szczególnie usunięcie lub potwierdzenie `ikona.jpg` (`FBMD`) i potwierdzenie autorstwa `rower_ico.png` / `SportCam.ico`.
