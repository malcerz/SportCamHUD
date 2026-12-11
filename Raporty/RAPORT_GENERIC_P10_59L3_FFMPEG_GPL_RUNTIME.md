# SportCamHUD — P10.59L3 · własny FFmpeg GPL z kompletnym Corresponding Source

Data: 2026-12-11. **Status: wdrożono lokalnie w gałęzi `main` (`b123b4e`), z pełną walidacją ABI, izolacji, funkcji CLI/LIVE MUX, offline rebuild obu wariantów (`modern` i `cli`), paczką walidacji cross-GPU oraz eksportów AMD + CPU. Walidacja sprzętowa NVIDIA RTX / Intel Iris Xe / Quadro P400 + UHD 730: `NOT TESTED` na stanowisku AMD.**

## 1. Zakres prac, architektura wariantów i stan Git

- Punkt startowy po `git fetch origin`: lokalny `main` na `033727e894d5813cc589b32152d93b5663a4f33d`, `origin/main` na `248dee8de090065091b5cf8d92ae19bc2bf95b7b`. Wszystkie dotychczasowe lokalne commity GPL, P10.59UX i P10.59L2 oraz robocze modyfikacje użytkownika (`def_layout.json`, usunięte pliki robocze w tree) zachowano bez `reset --hard` i bez `git clean`.
- Końcowy lokalny commit na `main` (niewypchnięty):
  - `ce288a57a833187562ab454c36f3edc0fda2fc3e` — `P10.59L3: replace gyan.dev FFmpeg with pinned GPL n9.0.1 builds and Corresponding Source lock`
  - `b123b4e8d718b924d19f09e254c9f9641502f364` — `P10.59L3: add meson/ninja names in source lock for offline rebuild`
- **Rozstrzygnięcie wariantów FFmpeg (`tools/build_generic_ffmpeg_nvenc13.py`):**
  - Zamiast duplikować FFmpeg CLI lub utrzymywać osobną kopię z `nv-codec-headers n13.1.15.0`, wspólny statyczny **CLI** (`runtime/common/ffmpeg/{ffmpeg.exe,ffprobe.exe}`, `--variant cli`) zbudowano z przypiętym **`nv-codec-headers n13.0.19.1` (`88fee5c3`)** (NVENC API 13.0). Dzięki temu ten sam zestaw `ffmpeg.exe` / `ffprobe.exe` działa zarówno na Quadro P400 (sterowniki R570–R580), jak i na współczesnych kartach RTX (R610+, wsteczna kompatybilność API NVENC 13.0), a także na AMD, Intel oraz CPU. Porównanie nagłówków `nvEncodeAPI.h` 13.0 vs 13.1 potwierdziło brak opcji CLI używanych przez SportCamHUD wymagających NVENC 13.1.
  - Współdzielony wariant **Modern** (`runtime/generic/bin/{avcodec-63,avformat-63,avutil-61,swresample-7,swscale-10}.dll` oraz `provided_by` dla `runtime/intel/bin/`, `--variant modern`) zbudowano z przypiętym **`nv-codec-headers n13.1.15.0` (`0a6fba9a`)** oraz flagami `--disable-programs --disable-avdevice --disable-avfilter`. Usunięto nieużywane pozostałości po Gyan (`avdevice-63.dll`, `avfilter-12.dll`, `ffmpeg.exe`, `ffprobe.exe` z `runtime/generic/bin/`).
  - Dotychczasowy runtime **Pascal** (`runtime/generic/bin_pascal/*.dll`, `nv-codec-headers n13.0.19.1`) oraz przypięte narzędzia `tools/generic_ffmpeg_nvenc13_pins.json` zachowano bez jakichkolwiek modyfikacji.
  - Dodano dekoder programowy AV1 **`dav1d 1.5.5`** (`BSD-2-Clause`), ponieważ wbudowany `av1dec.c` w FFmpeg `n9.0.1` zwraca `ENOSYS` bez sprzętowego hwaccel; dla OpenCL usunięto problem `OpenCL-ICD-Loader` pod MinGW (`OpenCL.a` -> `libOpenCL.a` + poprawiony `OpenCL.pc` z `-lcfgmgr32 -lole32 -ladvapi32`).

## 2. Konfiguracja kompilacji GPL

- **Toolchain:** `llvm-mingw-20261006-ucrt-x86_64` (`clang 23.1.3`), `nasm 2.16.03`, `cmake 4.4.2`, `meson 1.12.1`, `ninja 1.13.2`, `msys2-base-x86_64-20261120` + `make 4.4.1` + pakiety autotools (`autoconf`, `automake`, `libtool`, `m4`, `perl`, `pkgconf`, `diffutils`).
- **Wspólne flagi `configure` (`tools/generic_ffmpeg_nvenc13_pins.json` + `tools/ffmpeg_gpl_candidate_sources.lock.json`):**
  - `--arch=x86_64 --target-os=mingw32 --cc=x86_64-w64-mingw32-clang --cxx=x86_64-w64-mingw32-clang++ --ar=llvm-ar --ranlib=llvm-ranlib --nm=llvm-nm --strip=llvm-strip --windres=llvm-windres --pkg-config-flags=--static`
  - `--enable-gpl --enable-version3 --disable-doc --disable-debug --disable-autodetect --enable-w32threads`
  - `--enable-ffmpeg --enable-ffprobe --enable-zlib --enable-d3d11va --enable-dxva2 --enable-amf --enable-ffnvcodec --enable-nvenc --enable-nvdec --enable-cuvid --enable-libvpl --enable-libx265 --extra-libs=-lole32 -luuid`
  - `--enable-libx264 --enable-libdav1d --enable-libzimg --enable-opencl --enable-cuda-llvm --disable-cuda-nvcc --disable-cuda-sdk --disable-libnpp --nvccflags=--cuda-gpu-arch=sm_61 -O2 --extra-version=SportCamHUD-P10.59L3`
  - Brak `--enable-nonfree`. Do kompilacji shaderów CUDA użyto `--enable-cuda-llvm` (`clang.exe`, bez NVCC / CUDA SDK / `libnpp`).
- **Różnice wariantów:**
  - `modern`: `--enable-shared --disable-static --disable-programs --disable-avdevice --disable-avfilter` (`nv-codec-headers n13.1.15.0`)
  - `cli`: `--disable-shared --enable-static` (`nv-codec-headers n13.0.19.1`)

## 3. Pełny wykaz przypiętych źródeł, narzędzi i licencji

| Kategoria | Składnik | Wersja / tag | Rewizja / commit | Licencja | Archiwum / SHA-256 |
| --- | --- | --- | --- | --- | --- |
| Źródło główne | FFmpeg | `n9.0.1` | `bf1b838f2ab88b4f8fd83443325c782ea0e0f7fa` | GPL-3.0-or-later | `ffmpeg-bf1b838f2ab88b4f8fd83443325c782ea0e0f7fa.tar.gz` · `fb1931fd4eb29297ee1c1017a24f800c4d8fbea35b4f2aaeb28308a48a9149b4` |
| Enkoder SW | x264 | `core 164 r3108` | `31e19f92f00c7003fa115047ce50978bc98c3a0d` | GPL-2.0-or-later | `x264-31e19f92f00c7003fa115047ce50978bc98c3a0d.tar.gz` · `d053c9d86988d6bc78237ca5205865c5ddf99c98ef4cd9927eec8f6d388f6dd9` |
| Enkoder SW | x265 (8+10-bit) | `4.1` | `1d117bed4747758b51bd2c124d738527e30392cb` | GPL-2.0-or-later | `x265-1d117bed4747758b51bd2c124d738527e30392cb.tar.gz` · `ddb45be97924ab3d5da78e9c436418a12f812ae856cf3547e29e2bd69edcdf82` |
| Dekoder AV1 | dav1d | `1.5.5` | `6c7bee685677fd997a431302be4fea8ea4017606` | BSD-2-Clause | `dav1d-6c7bee685677fd997a431302be4fea8ea4017606.tar.gz` · `725d0ebe5bd19316aaaeee84a170b0f6f3930fc7cf53fa0c5bbe3c86ba1c2b15` |
| SDK Intel | libvpl | `2.17` | `674d015bcb294bc39fa276e99a652ea045423e82` | MIT | `libvpl-674d015b.tar.gz` · `9d5d3c221b9d41468e04add6855cf5eec6df06dae7be649f84e1f846c98e38fb` |
| SDK AMD | AMD AMF headers | — | `57ee0cfb0e1a08d9041f77435653794c1b012be0` | MIT | `amf-57ee0cfb0e1a08d9041f77435653794c1b012be0.tar.gz` · `4255b6cbf2637c778da77ce77ccbb89e92870b3047af5fd56bb680b043ea60b5` |
| Nagłówki NV (CLI/Pascal) | nv-codec-headers | `n13.0.19.1` | `88fee5c37318c991a8762d423530f91681e32e3a` | MIT | `nv_codec_headers-88fee5c37318c991a8762d423530f91681e32e3a.tar.gz` · `a5f838f82e6208505102c2ce257673288846b18092f1f66368340b1338cd93f4` |
| Nagłówki NV (Modern) | nv-codec-headers | `n13.1.15.0` | `0a6fba9a2820628b8103464f4c8753ee05838baa` | MIT | `modern_headers-0a6fba9a2820628b8103464f4c8753ee05838baa.tar.gz` · `1d2070546de622fd6074a99d4b283e727988b7c3624ef85f97b88962264314d2` |
| Kompresja | zlib | `1.3.1` | — | Zlib | `zlib-1.3.1.tar.gz` · `9a93b2b7dfdac77ceba5a558a580e74667dd6fede4585b91eefb60f03b72df23` |
| Kolor/Skalowanie | zimg | `3.0.5` | `e5b0de6bebbcbc66732ed5afaafef6b2c7dfef87` | WTFPL | `zimg-e5b0de6bebbcbc66732ed5afaafef6b2c7dfef87.tar.gz` · `3ab062eff30067799997bc3e911c0108a5b8cbcd6e0ef14053f17ff0ecd0add8` |
| OpenCL | OpenCL-Headers | `v2024.10.24` | `4ea6df132107e3b4b9407f903204b5522fdffcd6` | Apache-2.0 | `opencl_headers-4ea6df132107e3b4b9407f903204b5522fdffcd6.tar.gz` · `fa754f59be79a59e2870712c21619803259b03008c1d82e5eaaa74a3e36b0b72` |
| OpenCL | OpenCL-ICD-Loader | `v2024.10.24` | `5907ac1114079de4383cecddf1c8640e3f52f92b` | Apache-2.0 | `opencl_loader-5907ac1114079de4383cecddf1c8640e3f52f92b.tar.gz` · `1def7925feee07af69c0babe65a350a5ce0c59e70e781c4a4a1a562810212f13` |
| Kompilator | llvm-mingw UCRT x64 | `20261006` (`clang 23.1.3`) | — | Apache-2.0 WITH LLVM-exception / ZPL-2.1 | `llvm-mingw-20261006-ucrt-x86_64.zip` · `317492c456aa27ee607a5919f1d2d38dcdc1112516a24d0bf4b00d078f52d17a` |
| Źródła toolchaina | `llvm-mingw-build-recipes` / `mingw-w64` / `llvm-project` | — | `e1878a59` / `a3d93999` / `0d261d1c` | Apache-2.0 WITH LLVM-exception / ZPL-2.1 | spakowane w archiwum źródeł (`a3ac2ba6...`, `c0877664...`, `789daf32...`) |
| Narzędzia build | `nasm`, `cmake`, `meson`, `ninja`, `msys2`, `make`, autotools | `2.16.03`, `4.4.2`, `1.12.1`, `1.13.2`, `20261120`, `4.4.1` | `meson: 70598bb7` | BSD-2-Clause / BSD-3-Clause / Apache-2.0 / GPL | przypięte SHA-256 w `tools/ffmpeg_gpl_candidate_sources.lock.json` i spakowane w `SportCamHUD-P10.59L3-ffmpeg-sources.zip` |

- Dodane teksty licencji w repozytorium: `licenses/x264/COPYING`, `licenses/zimg/COPYING`, `licenses/dav1d/COPYING`, `licenses/OpenCL/LICENSE`.
- Zaktualizowano `SOURCE_PROVENANCE_MANIFEST.json`, `THIRD_PARTY_NOTICES.txt`, `docs/CORRESPONDING_SOURCE.md`, `docs/FFMPEG_GPL_CANDIDATE.md`, `docs/GENERIC_D3D11_BUILD.md`, wraz z korektą pochodzenia `opencv_videoio_ffmpeg500_64.dll` (FFmpeg `n7.1`, `opencv/opencv_3rdparty` @ `664c0098dcb47b361f20c1d6a518653c23f5f2b5`, prebuilt `06dc20cad65dc7fcf784f70c95d46750520889a7`, SHA-256 `7aabff029d1fa47cf56ede4dbbe05dc62da3208f07cd16471d4c966a33f9aa31`).

## 4. Rozmiary i SHA-256 nowych binariów oraz zachowanego `bin_pascal`

| Wariant / ścieżka | Plik | Rozmiar [B] | SHA-256 |
| --- | --- | ---: | --- |
| CLI (`runtime/common/ffmpeg/`) | `ffmpeg.exe` | 47 075 840 | `2ff19c0b8dfa994a443520c25027c2cf668957f63ac79f8a9248c2a94f902e7a` |
| CLI (`runtime/common/ffmpeg/`) | `ffprobe.exe` | 46 894 592 | `e9854a5b07519a211710d689f4a7e5a6746d8b89d5d75624ca3addc7537aef8b` |
| Shared Modern (`runtime/generic/bin/` + `intel/bin/`) | `avcodec-63.dll` | 35 147 776 | `3865939b16400097d253aa83d2856eb76eab855cf40f03e8fa3f3eb7853be358` |
| Shared Modern (`runtime/generic/bin/` + `intel/bin/`) | `avformat-63.dll` | 2 649 088 | `7f33dd9bb97061f062fd2459566bca8a1298718e8d00eb262a312581793b88f4` |
| Shared Modern (`runtime/generic/bin/` + `intel/bin/`) | `avutil-61.dll` | 2 033 664 | `2a2bb7a1bb0ece9c950176f9339175341466e97fb4b6fddbf7df1a77b0a29dd1` |
| Shared Modern (`runtime/generic/bin/` + `intel/bin/`) | `swresample-7.dll` | 144 384 | `b44091aa94607a415f479b05ef96826446500d572e4b5830d45bd24e5f22e44d` |
| Shared Modern (`runtime/generic/bin/` + `intel/bin/`) | `swscale-10.dll` | 1 757 696 | `5e426dc9c43489c26cbba7891b0e39c6131bbf6caf30c165d52a5485a6b3a556` |
| Pascal — zachowane bez zmian (`runtime/generic/bin_pascal/`) | `avcodec-63.dll` | 30 998 528 | `8814dd52bff4e8ff8d730bac59e3cf070086c4edd03b23796a6305e7c83f2f75` |
| Pascal — zachowane bez zmian (`runtime/generic/bin_pascal/`) | `avformat-63.dll` | 2 643 456 | `32ac9f429c6a65937c8e5481e101ab3c0ba3a17b5a454e18b385a57bacffe18` |
| Pascal — zachowane bez zmian (`runtime/generic/bin_pascal/`) | `avutil-61.dll` | 1 985 024 | `a9c76b4dfe5b26af5ef6cdd978a7be4742e2532d1246511a32a7f6cadb3c395d` |
| Pascal — zachowane bez zmian (`runtime/generic/bin_pascal/`) | `swresample-7.dll` | 143 872 | `f8b781b64a8fd54ec7d27c379a07ab71dc3cd56ab9f72e2b672819d183b756fa` |
| Pascal — zachowane bez zmian (`runtime/generic/bin_pascal/`) | `swscale-10.dll` | 1 756 160 | `f33c696ef0d3207a082a212b40ae74e6d9a373d785aaea5e804d1c783b7a642b` |

## 5. Porównanie funkcjonalności z FFmpeg Gyan

- Audyt `tools/ffmpeg_gpl_candidate.py` (zapisany także dla finalnego zestawu archiwów w `<external-staging>/candidates\candidate_audit.json`):
  - **Braki względem wymogów SportCamHUD (`missing_required`): `0`** we wszystkich kategoriach (`encoders: 0`, `decoders: 0`, `filters: 0`, `bsfs: 0`, `demuxers: 0`, `devices: 0`, `muxers: 0`, `protocols: 0`, `hwaccels: 0`).
  - Wszystkie wymagane składniki obecne:
    - Hwaccels: `d3d11va`, `dxva2`, `cuda`, `qsv`, `opencl`
    - Enkodery: `libx264`, `libx265`, `h264_nvenc`, `hevc_nvenc`, `av1_nvenc`, `h264_amf`, `hevc_amf`, `av1_amf`, `h264_qsv`, `hevc_qsv`, `av1_qsv`, `aac`
    - Dekodery: `h264`, `hevc`, `av1`, `libdav1d`, `h264_cuvid`, `hevc_cuvid`, `av1_cuvid`, `h264_qsv`, `hevc_qsv`, `av1_qsv`, `aac`, itd.
    - Filtry i BSF: `overlay`, `overlay_cuda`, `overlay_qsv`, `overlay_opencl`, `scale`, `scale_cuda`, `scale_qsv`, `vpp_qsv`, `zscale`, `tonemap`, `format`, `crop`, `split`, `transpose`, `rotate`, `hflip`, `vflip`, `select`, `aselect`, `setpts`, `asetpts`, `atrim`, `concat`, `null`, `hwupload`, `hwupload_cuda`, `hwdownload`, `fps`, `color`; BSF `setts`, `extract_extradata`, `hevc_mp4toannexb`, `h264_mp4toannexb`, `aac_adtstoasc`.
    - Urządzenia / demuxery / muxery / protokoły: `lavfi` (w `devices`), `mov,mp4,m4a,3gp,3g2,mj2`, `nut`, `h264`, `hevc`, `ivf`, `obu`, `mp4`, `aac`, `file`, `pipe`.
  - **Opcje enkoderów (`encoder_options` vs Gyan):** 0 brakujących opcji dla `libx264`, `libx265`, `h264_nvenc`, `hevc_nvenc`, `av1_nvenc`, `h264_amf`, `hevc_amf`, `av1_amf`, `h264_qsv`, `hevc_qsv`, `av1_qsv`. Jedyną różnicą dla `aac` jest dodana w buildzie Gyan z 2026-08 eksperymentalna opcja `aac_nmr_speed` (nieużywana przez SportCamHUD).
  - **Elementy obecne wyłącznie w Gyan (świadomie wyłączone zbędne biblioteki zewnętrzne `full_build`):** `encoders: 51`, `decoders: 21`, `filters: 60`, `bsfs: 3`, `demuxers: 8`, `devices: 3`, `muxers: 3`, `protocols: 16`, `hwaccels: 3`; `only_candidate: 0`.
- **Dodatkowe testy funkcjonalne CLI (`test-candidate`, wszystkie `exit=0`):**
  - `libx264-hlg-to-sdr` (`zscale` + `tonemap=hable`, 60 klatek 960x540 `bt709/tv`) i `libx265-main10` (60 klatek `yuv420p10le`, `bt2020nc/arib-std-b67`, z `aac`) — `encode_exit=0`, `probe_exit=0`, `decode_exit=0`.
  - LIVE MUX z wycięciami A/B (`atrim` + `asetpts` + `concat` + `setts` BSF + `pipe:0` + `aac`, 30 klatek, 1.0 s) bez pośrednich plików audio.
  - `overlay_opencl` wykonany realnie na ICD AMD OpenCL (`rc=0`), pomoc `overlay_cuda`/`scale_cuda`/`overlay_qsv`/`vpp_qsv`/`scale_qsv`/`libdav1d` potwierdzona, zapis/odczyt przez nazwany potok Windows (`\\.\pipe\sch_p1059l3_test_pipe`) i kontener `nut` potwierdzony.

## 6. Wyniki kontroli ABI, importów PE i izolacji bibliotek

- **Importy PE i zależności przechodnie (`candidate_audit.json` + `runtime_dist_check.py --dev-tree --load-intel`):**
  - `pe_problems = []`, brak odwołań do zewnętrznych DLL toolchaina (`libwinpthread`, `libc++`, itp.) w nowych bibliotekach FFmpeg; importują wyłącznie siebie nawzajem i systemowe UCRT/Win32 DLL (`kernel32.dll`, `ole32.dll`, `advapi32.dll`, `ws2_32.dll`, `user32.dll`, `bcrypt.dll`, `api-ms-win-crt-*`).
- **Zgodność ABI (`sc_h_generic_verify_libav_abi` i ładowanie `sc_h_intel_native.dll`):**
  - `generic_exit = 0`: `ABI_OK runtime avcodec 63.1.101 avformat 63.1.101 avutil 61.1.101 (9.0.1-SportCamHUD-P10.59L3) headers 63.20/63.10/61.14`
  - Wersje nagłówków i runtime oraz licencje w DLL: `avutil-61` `[61, 1, 101]`, `swresample-7` `[7, 1, 101]`, `swscale-10` `[10, 1, 101]`, `avcodec-63` `[63, 1, 101]`, `avformat-63` `[63, 1, 101]` (wszystkie `GPL version 3 or later`).
  - `sc_h_intel_native.dll` ładowane bezpośrednio (`intel_loaded: True`, `missing_exports: []`, `native_imports_checked: 32`, `manifest_files_checked: 26`, `runtime_dist_check.py` `exit=0`).
- **Izolacja współbieżnego procesu i kontrolowane przełączenie / rollback:**
  - W jednym procesie Pythona zweryfikowano jednoczesne ładowanie z zamierzonych ścieżek: `PySide6 6.11.1`, `cv2 5.0.0` (`VideoCapture` załadował `opencv_videoio_ffmpeg500_64.dll`), `libmpv-2.dll`, `sc_h_d3d11_generic.dll` oraz `sc_h_intel_native.dll` bez kolizji symboli lub DLL.
  - Przeprowadzono w izolowanym katalogu testowym pełny cykl `gyan -> candidate -> rollback to gyan` (wszystkie trzy stany przeszły `ABI_OK` i załadowały `sc_h_intel_native.dll`).

## 7. Zgodność siedmiu pinów `SC_H` i weryfikacja źródeł

Żadna z siedmiu bibliotek natywnych nie była przebudowywana; wszystkie sumy SHA-256 pozostają zgodne:

| Biblioteka | Prefix / pełny SHA-256 | Stan źródła vs commit buildu | Rozmiar [B] |
| --- | --- | --- | ---: |
| `runtime/amd/bin/sc_h_amd_native.dll` | `976dbb905445e92d94685bfede09a22fac0ae55148e7382ef2c99676e6267c56` | snapshot `3cea2353` = 0 diff do HEAD | 323 584 |
| `runtime/common/telemetry/gpmf/sc_h_gpmf_native.pyd` | `b22f539d96a361a4be2f990ca0839074ff7e84362fc8f0dd57f56b668f4f39d1` | snapshot `3cea2353` = 0 diff do HEAD | 685 568 |
| `runtime/generic/bin/sc_h_trackup_rotate.dll` | `9a521957808d82b0b2824f186fd39814c03bbadfa024c9a409f5a75af2ab6077` | snapshot `3cea2353` = 0 diff do HEAD | 15 872 |
| `runtime/nvidia/bin/sc_h_nvenc_native.dll` | `13b67e5061f196f18dd332b88235632f4dfc776eb1c751dd14cd401f2b375d2b` | snapshot `248e928f` (późniejsze zmiany map poza binarką) | 4 033 478 |
| `runtime/nvidia/bin/sc_h_nvenc_p400.dll` | `f0ff449ebdcd2884c813a677ce1f2919bd4e8e32f28a65a45a062698db8f1ca0` | snapshot `1fae1d9f` (późniejsze zmiany fontów poza binarką) | 1 780 736 |
| `runtime/intel/bin/sc_h_intel_native.dll` | `7110b6c854af7a978b7d0aa397453ace9386e333581ea99000a8dbd57574e5aa` | snapshot `e659e165` = 0 diff do HEAD | 283 136 |
| `runtime/generic/bin/sc_h_d3d11_generic.dll` | `8bb2a2a8d26eb4de7898b4361688a83e1ba9db8c5482c8be25209b01ee90fc73` | snapshot `e2a313c9` = 0 diff do HEAD | 116 736 |

Skrypt `tools/create_corresponding_source_archives.py` zapisuje w `native_snapshots/*.zip` dokładne migawki źródeł z powyższych commitów budowy.

## 8. Wyniki eksportów walidacyjnych AMD i CPU (vs Gyan baseline)

Testy wykonano kanonicznym harnessie SportCamHUD na zintegrowanym układzie **AMD Radeon (TM) Graphics (`0x1002:0x15e7`)**, po 60 klatek, z aktywnym HUD i nową ikoną Lean, podglądem GPU, VBR 40 Mb/s (dla ścieżek sprzętowych) oraz audio LIVE MUX bez plików pośrednich. Wszystkie próby zakończyły się kodem `exit=0`, `probe_exit=0`, `decode_exit=0`, `fallback_reason="none"`, `worker_alive=False`, ściśle rosnącym DTS (`dts_strict=True`) i unikalnym PTS (`pts_unique=True`):

| Przypadek | Backend / Enkoder | Rozdzielczość i kolor | Gyan baseline | Kandydat GPL | Różnica pikseli klatki 0 (`rgb24` / podgląd) |
| --- | --- | --- | --- | --- | --- |
| `generic-hlg` (GoPro HLG) | `generic_d3d11` / `amf_native` | `3840x2160` `yuv420p10le` `bt2020nc/arib-std-b67/pc` | QP `29.017`, ADLX `30.95 W / 0.0395 Wh` | QP `29.017`, pipe `19.77 FPS`, wall `8.57 s`, ADLX `30.11 W / 0.0382 Wh` | `max_diff=0, MAE=0.0000, diff_px=0` |
| `generic-scale` (1080p HLG) | `generic_d3d11` / `amf_native` | `1920x1080` `yuv420p10le` `bt2020nc/arib-std-b67/pc` | QP `23.483`, ADLX `32.08 W / 0.0273 Wh` | QP `23.483`, pipe `54.38 FPS`, wall `5.39 s`, ADLX `25.62 W / 0.0144 Wh` | `max_diff=0, MAE=0.0000, diff_px=0` |
| `amd-hlg` (GoPro HLG) | `amd` / `amd` | `3840x2160` `yuv420p10le` `bt2020nc/arib-std-b67/pc` | QP `28.567`, eff `15.94 FPS`, ADLX `21.77 W / 0.0337 Wh` | QP `28.567`, eff `18.72 FPS`, wall `6.34 s`, ADLX `24.50 W / 0.0312 Wh` | `max_diff=0, MAE=0.0000, diff_px=0` |
| `generic-insta` (Insta360 SDR) | `generic_d3d11` / `hevc_amf` | `3840x2160` `yuvj420p` `bt709/bt709/pc` | pipe `23.05 FPS`, wall `8.11 s`, ADLX `31.31 W / 0.0352 Wh` | pipe `24.45 FPS`, wall `6.40 s`, ADLX `27.86 W / 0.0277 Wh` | `max_diff=0, MAE=0.0000, diff_px=0` |
| `generic-dji` (DJI SDR 10-bit) | `generic_d3d11` / `amf_native` | `3840x2160` `yuv420p10le` `bt709/bt709/tv` | QP `11.467`, pipe `21.55 FPS`, wall `8.82 s`, ADLX `29.61 W / 0.0375 Wh` | QP `11.467`, pipe `20.90 FPS`, wall `8.24 s`, ADLX `28.32 W / 0.0359 Wh` | `max_diff=0, MAE=0.0000, diff_px=0` |
| `amd-sdr` (DJI SDR) | `amd` / `amd` | `3840x2160` `yuv420p` `bt709/bt709/tv` | QP `14.633`, eff `14.96 FPS`, wall `8.17 s`, ADLX `25.91 W / 0.0440 Wh` | QP `14.633`, eff `15.41 FPS`, wall `7.70 s`, ADLX `22.37 W / 0.0347 Wh` | `max_diff=0, MAE=0.0000, diff_px=0` |
| `cpu-hevc` (`libx265`) | `cpu` / `libx265` | `1920x1080` `yuv420p10le` `bt2020nc/arib-std-b67/pc` | `rc=0, probe=0, dec=0` | pipe `18.23 FPS`, wall `9.61 s` | podgląd `max_diff=0`; eksport `max_diff=36, MAE=1.9053` (clang vs gcc x265) |
| `stop-restart` | `generic_d3d11` | anulowanie w klatce 10 + restart 60 klatek | `exit=0, worker_alive=False` | `exit=0, worker_alive=False, wall=4.55 s` | — |

- **Krótka kolejka mieszana + STOP + restart (`<external-staging>/validation\candidate\mixed-queue`, `SC_H_MAX_FRAMES=60`):**
  - `STOP`: zadanie 1 `cancelled` („Anulowano (STOP)”), zadanie 2 pozostało `queued` (`wall=21.0 s`).
  - Pełne uruchomienie po restarcie: oba zadania (`out_1.mp4` Generic + wycięcie `0.40:0.80` -> `12.04 FPS`; `out_2.mp4` AMD DJI -> `24.77 FPS`, `wall=16.9 s`) uzyskały `status="done"`, pełne dekodowanie wideo (60 klatek) i audio (94 ramki AAC) z `rc=0`. (Uruchomienie kolejki przeniesiono na dysk `F:` z powodu ~11 GB wolnego miejsca w katalogu głównym.)
- **Osobne zadanie diagnostyczne (poza zakresem P10.59L3): błąd kolejki CPU w `src/prepared_native_hud.py:37`:**
  - Podczas uruchomienia `run_queue.py` (`generic` + `cpu`) w teście `mixed-queue` przy `[QUEUE RESTORE] sources_reloaded=False` ścieżka `render_tab.py:2321` -> `project_mixin.py:2545` (`export_readiness_state`) -> `project_mixin.py:2155` (`_hud_data_readiness`) -> `prepare_native_states(export_provider)` w `src/prepared_native_hud.py:37` (`gps = provider.cache.static.gps_track or []`) rzucała `AttributeError: 'NoneType' object has no attribute 'static'`, co powodowało timeout watchdoga kolejki po 10,1 s (`Render worker did not start`).
  - Błąd występował już na bazowym runtime Gyan (zastany przed zmianami P10.59L3) i nie był naprawiany w bieżącym zadaniu — odnotowany jako osobne zadanie diagnostyczne dla kolejki CPU po `QUEUE RESTORE`.
- **Kontrole końcowe po finalnym commicie `b123b4e`:**
  - `provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app --check` -> `provision: OK`, `rc=0` (opcjonalne `intel/bin/avdevice-63.dll` i `avfilter-12.dll` oznaczone `required: false`).
  - `runtime_dist_check.py <workspace> --dev-tree --load-intel` -> `runtime_dist_check: OK`, `problems: []`, `rc=0`.
  - `pytest` (7 plików: `test_generic_pascal_portable.py`, `test_ffmpeg_gpl_pins.py`, `test_intel_native_distribution.py`, `test_runtime_release_provisioning.py`, `test_vendor_runtime_isolation.py`, `test_p10_59l_license_compliance.py`, `test_single_pass_gpmf_and_dll_isolation.py`) -> **`81 passed, 1 skipped in 58.17s`** (`SKIPPED [1] test_single_pass_gpmf_and_dll_isolation.py:330: No Intel QSV hardware GPU detected on this machine`).

## 9. Stan kompatybilności Pascal (Quadro P400)

- **Warianty:** `runtime/generic/bin_pascal/*.dll` pozostało nietknięte (te same sumy SHA-256 i ABI, zbudowane z `nv-codec-headers n13.0.19.1`), a wspólne `runtime/common/ffmpeg/{ffmpeg.exe,ffprobe.exe}` zostały zbudowane dokładnie na tym samym przypięciu **`nv-codec-headers n13.0.19.1` (`88fee5c3`)**.
- Wybór `bin_pascal` vs `bin` w `src/ffmpeg/generic_d3d11.py` nadal odbywa się automatycznie bez wymuszania NVENC 13.1 dla CLI.
- **Rzeczywiste uruchomienie na sprzęcie Quadro P400:** `NOT TESTED` (brak GPU NVIDIA na bieżącym stanowisku).

## 10. Archiwa kandydackie i Corresponding Source (weryfikacja offline rebuild)

Zlokalizowane poza repozytorium poza repozytorium:

- **Pakiet źródeł i runtime kandydata (`<external-staging>/candidates`):**
  - `SportCamHUD-P10.59L3-ffmpeg-sources.zip` — `1 258 956 651 B`, SHA-256 `b5f8a7644389578e838e524d6948a568ba39087891811417fa2a22b444fa04fe` (wszystkie przypięte archiwa + źródła toolchaina + manifesty/skrypty + `BUILDINFO-{modern,cli}.json`)
  - `SportCamHUD-P10.59L3-ffmpeg-runtime.zip` — `48 632 503 B`, SHA-256 `bea8aca982828ba1eec67b357ba3e746500646276c28a99a6bcfb49423ec1abc`
- **Paczka wydawnicza runtime-release (`<external-staging>/candidates\runtime-release`):**
  - `sportcamhud-runtime-common-ffmpeg-win-x64.zip` (`runtime-p10-59l3`) — `32 933 091 B`, SHA-256 `5c87b59f3adc4d568c938b79671e6500b6777d77f48df415565e5cb899f25b45`
  - `sportcamhud-runtime-generic-ffmpeg-nvenc131-win-x64.zip` (`runtime-p10-59l3`) — `14 200 573 B`, SHA-256 `7545a07627039b2cc5ee4e91dfe1abc02ee318d0c17d42cddadaaa8d15660e5c`
  - wraz z kompletem niezmienionych archiwów `sc-h-*` i `runtime_release.json`
- **Corresponding Source repozytorium (`<external-staging>/candidates\corresponding-source`):**
  - `SportCamHUD-1.18.0-b123b4e-source.zip` — `95 955 406 B`, `5862` pliki, SHA-256 `735208bd892cc2889973c6d97f4bab24373ef24d6cf30897f1589d8c594844a1`
  - `ffmpeg-n9.0.1-gpl-source-manifest.json`, `bin_pascal-ffmpeg-n9.0.1-nvenc13-source-manifest.json`, `corresponding_source_report.json` oraz `native_snapshots/*.zip` dla 6 commitów `SC_H_*`.
- **Weryfikacja ponownej kompilacji offline obu wariantów (`task-378` Modern i `task-622` CLI):**
  - Po audycie stwierdzono początkowo brak offline'owego testu ponownej kompilacji dla wariantu CLI — uzupełniono go z archiwów ze `SportCamHUD-P10.59L3-ffmpeg-sources.zip`:
    - **Wariant `modern` (`task-378`):** przebudowany w izolowanym drzewie bez dostępu do sieci (`llvm-mingw 20261006`, `zlib`, `libvpl`, `x265`, `x264`, `zimg`, `opencl`, `dav1d`, `ffmpeg-modern`, `exit=0`); wszystkie 5 DLL przeszło `sc_h_generic_verify_libav_abi()` z kodem `0` (`ABI_OK runtime avcodec 63.1.101 avformat 63.1.101 avutil 61.1.101 (9.0.1-SportCamHUD-P10.59L3) headers 63.20/63.10/61.14`).
    - **Wariant `cli` (`task-622` / `task-650`):** przebudowany z przypiętych archiwów `SportCamHUD-P10.59L3-ffmpeg-sources.zip` na dysku NVMe (`ffmpeg.exe` 47 085 056 B, `ffprobe.exe` 46 903 808 B; różnica SHA-256 względem pierwotnego `47 075 840 B` wynika wyłącznie ze ścieżek `--prefix`/`--nvcc` zaszytych w binarce), `ffmpeg -version`, `ffprobe -version`, test kodowania `lavfi` -> `libx264` (`exit=0`) oraz audyt opcji `compare_cli` (`missing_required` puste we wszystkich 9 kategoriach).
  - Tymczasowe katalogi rekompilacji usunięto po weryfikacji; sprawdzono brak pozostałych procesów kompilacji i testów.

## 10a. Zabezpieczenie lokalnych commitów i paczka walidacyjna cross-GPU

Aby umożliwić walidację tych samych binariów i kodu (`b123b4e8d718b924d19f09e254c9f9641502f364`) na stanowiskach RTX 5070 Ti, Surface Iris Xe i DELLUCK Quadro P400/UHD 730 bez wypychania lokalnego `main` na GitHub:

- Zabezpieczono wszystkie 7 lokalnych commitów (`origin/main` `248dee8d` .. `HEAD` `b123b4e`):
  - lokalna gałąź zapasowa `backup/p10-59l3-b123b4e` (`b123b4e8d718b924d19f09e254c9f9641502f364`);
  - pełny samodzielny bundle `SportCamHUD-local-main-b123b4e.bundle` (`88 407 191 B`, SHA-256 `fe10ad9278d3fed335506f6dbcdedc1c9a417ba3071f05ec6c0f377a5a2a9b5e`, `git bundle verify` -> `exit=0`);
  - przyrostowy bundle `SportCamHUD-origin-to-b123b4e.bundle` (`152 798 B`, SHA-256 `c2d1becd0e55b3b3442d2601828226ccfbdf482e9a7da2777dddb8266c02bc87`, `git bundle verify` -> `exit=0`);
  - 7 plików `git format-patch` w `<external-staging>/candidates\cross-gpu-validation\patches\`.
- Przygotowano spójną paczkę transferową `<external-staging>/candidates\SportCamHUD-P10.59L3-cross-gpu-validation.zip` (`137 064 553 B`, SHA-256 `a7e9af3f3989211c60487209838cfdd2763f6d9471dda6685ec12aaff8fb3709`) zawierającą oba bundle, patche, `SportCamHUD-P10.59L3-ffmpeg-runtime.zip`, skrypt `Apply_P10_59L3_Validation.ps1` (obsługujący istniejący checkout oraz `-CloneFresh -ReleaseDir ... -SeedFrom ...`), `README_VALIDATION.md` i `SHA256SUMS.txt`.
- Przeprowadzono smoke-test świeżego klonu z paczki (`Apply_P10_59L3_Validation.ps1 -CloneFresh -ReleaseDir ...\runtime-release -SeedFrom ...`, `task-578`): `git clone` -> `HEAD=b123b4e`, `provision: OK`, `runtime_dist_check: OK` (`problems: []`, `intel_loaded: true`, `exit=0`).

## 11. Instrukcja walidacji tych samych binariów na pozostałych GPU (bez rekompilacji FFmpeg)

Na każdym ze stanowisk należy użyć paczki `SportCamHUD-P10.59L3-cross-gpu-validation.zip` (oraz w razie świeżego klonu bez istniejących binariów `runtime-release\` z `<external-staging>/candidates\runtime-release`), **bez ponownej kompilacji FFmpeg** i bez wypychania `main`:

0. Zastosować kod (`b123b4e`) i identyczne binaria na docelowym stanowisku:
   ```powershell
   .\Apply_P10_59L3_Validation.ps1 -TargetRepo <SCIEZKA_REPO>
   # lub dla czystego katalogu z użyciem lokalnego lustra runtime-release i VC++ CRT/Python DLL:
   .\Apply_P10_59L3_Validation.ps1 -TargetRepo <SCIEZKA_REPO> -CloneFresh -ReleaseDir <SCIEZKA_RUNTIME_RELEASE> -SeedFrom <ISTNIEJACY_SPORTCAMHUD>
   ```

1. Zweryfikować integralność i ABI:
   ```powershell
   py -3.14 tools\provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app --check
   py -3.14 tools\runtime_dist_check.py <SCIEZKA_REPO> --dev-tree --load-intel
   py -3.14 -m pytest tests\test_generic_pascal_portable.py tests\test_ffmpeg_gpl_pins.py tests\test_vendor_runtime_isolation.py tests\test_single_pass_gpmf_and_dll_isolation.py -q
   ```
2. **RTX 5070 Ti (NVIDIA Modern, sterownik R610+):**
   - Eksport 60–120 klatek: Generic D3D11 (HLG 4K, SDR 4K, skala 1080p) oraz NVIDIA Native Modern (HLG i SDR, `av1_nvenc` jeśli używane).
   - Zweryfikować `actual_backend`, `actual_encoder` (`nvenc_modern`/`hevc_nvenc`), `fallback_reason=none`, `runtime/generic/bin/avcodec-63.dll` (wariant Modern 13.1), opcję CUDA (`overlay_cuda` / `scale_cuda` w CLI `ffmpeg.exe`), VBR/QP, LIVE MUX i brak kolizji z `libmpv-2.dll`.
3. **Surface Iris Xe (Intel oneVPL / QSV):**
   - Uruchomić testy QSV (w tym pominięty na AMD test w `test_single_pass_gpmf_and_dll_isolation.py:330`), eksport 60–120 klatek w trybach Intel Native i Generic D3D11 (HLG + SDR), sprawdzając ładowanie `sc_h_intel_native.dll` + DLL FFmpeg z `runtime/generic/bin/`, filtry `scale_qsv`/`vpp_qsv`/`overlay_qsv` w CLI, LIVE MUX oraz brak cichego fallbacku na CPU.
4. **DELLUCK Quadro P400 + Intel UHD 730 (NVIDIA Pascal R570–R580 + iGPU QSV):**
   - Na Quadro P400 zweryfikować wybór `runtime/generic/bin_pascal/*.dll` (API 13.0) w `generic_d3d11`, współpracę `sc_h_nvenc_p400.dll` i **szczególnie** wywołanie `runtime/common/ffmpeg/ffmpeg.exe` z `h264_nvenc`/`hevc_nvenc` (potwierdzenie braku błędu minimalnej wersji sterownika NVENC 13.1!).
   - Na UHD 730 sprawdzić dodatkowo ścieżkę Intel QSV oraz izolację przy przełączaniu adapterów.

## 12. Niewykonane testy i pozostałe blokery wydania GPL

- **`NOT TESTED` (brak sprzętu na stanowisku AMD):**
  - Rzeczywiste eksporty i dekodowanie sprzętowe na NVIDIA RTX 5070 Ti (Modern + `overlay_cuda`/`scale_cuda`/`nvdec`/`nvenc`), Quadro P400 (Pascal `bin_pascal` + CLI NVENC 13.0), Intel Iris Xe oraz UHD 730 (oneVPL / QSV + test QSV w `test_single_pass_gpmf_and_dll_isolation.py:330`).
- **Pozostały bloker wydawniczy (`ready_for_gpl_binary_release: false`):**
  - `libmpv-2.dll` (`7079ebfba8459573a45279f2cc23feb6b228b47c43821cf0620fa5eff9ae1ca1`, 119 725 568 B) nadal ma status `BLOCKED_MISSING_FULL_DEPENDENCY_SOURCES` (zadanie **P10.59L4**) i zgodnie z zakresem zadania nie był ruszany w P10.59L3.
- **Niezmienione poza zakresem P10.59L3:** brak przebudowy 7 bibliotek `SC_H_*`, brak zmian `telemetry_parser` / OpenCV / `APP_VERSION` (`1.18.0`), nie budowano finalnego EXE ani MSIX i nie publikowano wydania `1.19.0`.
