# SportCamHUD — Audyt Licencyjny, Patentowy i Zgodności z Microsoft Store (P10.58A)

Data audytu: **2026-12-04** · Wersja bazowa: **1.17.5** (`78ea263`)

Dokument zawiera faktyczną ocenę komponentów wchodzących w skład pakietu MSIX (bez przebudowywania DLL/PYD oraz bez zakładania dopuszczalności publikacji wyłącznie na podstawie dostępności w wersji GitHub).

---

## 1. Zestawienie rzeczywiście dystrybuowanych komponentów

| Komponent | Wersja / pochodzenie | Rzeczywista licencja / konfiguracja | Sposób powiązania | Status w kontekście Microsoft Store |
| --- | --- | --- | --- | --- |
| **Python runtime** | CPython `3.14.7` (`pythoncore-3.14-64`) | PSF License | Osadzony interpreter (`python\python.exe`) | **Zgodny** (dołączyć `python/LICENSE.txt`) |
| **PySide6 & shiboken6** | `6.11.1` | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` | Dynamiczne biblioteki DLL/PYD w `python/Lib/site-packages` | **Zgodny z LGPLv3**, pod warunkiem zachowania dynamicznego linkowania, załączenia licencji Qt oraz informacji o możliwości podmiany bibliotek LGPL |
| **FFmpeg CLI (`ffmpeg.exe`, `ffprobe.exe`)** | SportCamHUD pinned GPL `n9.0.1` (`tools/build_generic_ffmpeg_nvenc13.py --variant cli`, `nv-codec-headers n13.0.19.1`) | **GPLv3** (`--enable-gpl --enable-version3 --enable-static`, m.in. `libx264`, `libx265`, `libdav1d`, `libzimg`, `OpenCL`, `libvpl`, `AMF`) | Uruchamiane jako osobne procesy potomne (`subprocess`) | **WYMAGA UWAGI (GPLv3 + patenty)**: jako osobne pliki EXE wymagają udostępnienia Corresponding Source (spełnione od P10.59L3) i tekstu GPLv3; zawierają kodeki objęte pulami patentowymi (H.264/HEVC/AAC) |
| **FFmpeg Shared DLLs (`avcodec-63.dll`, `avformat-63.dll`, `avutil-61.dll`, `swresample-7.dll`, `swscale-10.dll`)** | SportCamHUD pinned GPL `9.0.1` Modern (`nv-codec-headers n13.1.15.0`) + Pascal (`n13.0.19.1`) | **GPLv3** (`--enable-gpl --enable-version3 --enable-shared`, m.in. `libx264`, `libx265`) | **Dynamicznie linkowane** przez `sc_h_d3d11_generic.dll` oraz `sc_h_intel_native.dll` | **RYZYKO KRYTYCZNE (GPLv3 + Store)**: Corresponding Source spełnione od P10.59L3; dystrybucja w Store wymaga pełnej zgodności z GPLv3 (publiczny kod + archiwa źródeł) lub zastąpienia kompilacją LGPL (`--disable-gpl --disable-nonfree`) |
| **libmpv (`libmpv-2.dll`) + `python-mpv` (`1.0.8`)** | SportCamHUD pinned GPL build (`mpv v0.41.0-920-gdd5d17d32`, statyczny FFmpeg `n9.0.1`, `tools/build_libmpv_gpl.py`) | **GPLv3+** (`libmpv-2.dll`, statyczny GPL FFmpeg z `dav1d`/`zlib`, `libplacebo`, `shaderc`, `libass`); `python-mpv`: `GPLv2+ or LGPLv2.1+` | Ładowane dynamicznie (`ctypes.CDLL`) w procesie Python GUI | **RYZYKO KRYTYCZNE (GPL + Store)**: Corresponding Source spełnione od P10.59L4 (`libmpv-gpl-win64-corresponding-source.zip`); dystrybucja w Store wymaga zgodności całego procesu z GPLv3+ lub zastąpienia buildem LGPL / `QMediaPlayer` |
| **OpenCV (`opencv-python 5.0.0.93`)** | PyPI wheel | `Apache-2.0`; zawiera `opencv_videoio_ffmpeg500_64.dll` (`LGPL version 2.1 or later`) | Moduł Python + osobna LGPL DLL | **Zgodny** przy zachowaniu not LGPLv2.1 i dynamicznego ładowania |
| **Pozostałe pakiety Python** | `numpy 2.5.1`, `Pillow 12.3.0`, `fitparse 1.2.0`, `orjson 3.11.9`, `pyopencl 2026.1.2`, `requests 2.34.2`, `garminconnect 0.3.17`, `psutil 7.2.2`, `tzdata 2026.6` | BSD / MIT / Apache-2.0 / MPL-2.0 | Importowane w `python/Lib/site-packages` | **Zgodne** (noty w `dist-info` i `THIRD_PARTY_NOTICES.txt`) |
| **Parsery telemetrii (`sc_h_gpmf_native.pyd`, `telemetry_parser`)** | Własny build + GoPro `gpmf-parser` / `telemetry-parser` | Apache-2.0 OR MIT | Ładowane jako rozszerzenia `.pyd` | **Zgodne** (pliki `LICENSE*` w pakiecie) |
| **Natywne DLL GPU (`sc_h_amd_native.dll`, `sc_h_intel_native.dll`, `sc_h_nvenc_native.dll`, `sc_h_nvenc_p400.dll`, `sc_h_d3d11_generic.dll`, `sc_h_trackup_rotate.dll`)** | Kompilacje projektu na bazie nagłówków/SDK vendorów | Nagłówki: AMD AMF (MIT), NVIDIA `nv-codec-headers` (MIT), Intel `libvpl` (MIT), `zlib` (zlib); **uwaga:** `sc_h_d3d11_generic.dll` i `sc_h_intel_native.dll` linkują obecnie GPLv3 FFmpeg | `ctypes.CDLL` / `WinDLL` | Wymaga decyzji ws. FFmpeg LGPL vs GPLv3 przed komercyjną publikacją (patrz wyżej); redystrybucja samych nagłówków MIT jest zgodna |
| **MSVC Runtime (`msvcp140.dll`, `vcruntime140.dll`, `vcruntime140_1.dll`)** | Visual Studio `Microsoft.VC14x.CRT` (x64) | Microsoft Visual Studio Redistributable | App-local w `runtime/amd/bin` i `runtime/common/telemetry/gpmf` | **Zgodny** (dozwolona redystrybucja app-local) |

---

## 2. Ocena ograniczeń patentowych (H.264, HEVC, AV1, AAC)

- **AV1:** Royalty-free (Alliance for Open Media) — brak barier patentowych.
- **H.264 (AVC), HEVC (H.265) i AAC:**
  - Licencje open-source (LGPL/GPL/MIT) **nie udzielają licencji patentowych**.
  - Sprzętowe kodowanie i dekodowanie przez sterowniki **NVIDIA NVENC/NVDEC, AMD AMF, Intel QSV** lub systemowe komponenty **Windows Media Foundation** wykorzystuje implementację dostarczoną przez producenta GPU / system operacyjny, natomiast **dołączone programowe kodery/dekodery w `ffmpeg.exe` / `avcodec-63.dll` (`libx264`, `libx265`, AAC) oraz `libmpv-2.dll`** stanowią dystrybucję oprogramowania implementującego standardy objęte pulami patentowymi (Via LA / MPEG LA / Access Advance).
  - Przed komercyjną lub masową publikacją w Microsoft Store wydawca powinien:
    1. Ocenić wymogi licencji patentowych dla dystrybucji programowego dekodowania/kodowania H.264/HEVC/AAC (lub ograniczyć pakiet Store do kompilacji LGPL FFmpeg delegującej H.264/HEVC wyłącznie do sprzętowych enkoderów GPU / Media Foundation, bez `libx264`/`libx265`).

---

## 3. Zgodność trwałego cache map z licencjami dostawców (`src/map_providers.py`)

| Dostawca | Polityka prefetchu / masowego pobierania | Cache dyskowy | Wymóg atrybucji i klucza API | Zgodność w MSIX |
| --- | --- | --- | --- | --- |
| **OpenStreetMap (`osm`)** | `allows_route_prefetch=False` — zakaz masowego prefetchu (zgodne z OSMF Tile Usage Policy) | `allows_offline_cache=True`, domyślnie TTL ≥ 7 dni / nagłówki HTTP | Widoczna atrybucja `© OpenStreetMap contributors`, brak wymaganego klucza | **Zgodne** — w trybie MSIX cache przeniesiono do izolowanego `Store/cache/map_tiles/tilecache.sqlite` z limitem rozmiaru (domyślnie 5 GB) i przyciskiem czyszczenia |
| **CARTO (`light_*`, `dark_*`, `voyager_*`)** | `allows_route_prefetch=False` | Maksymalny czas cache na urządzeniu: **30 dni** (`cache_max_age=30`) | Wymagany własny klucz API użytkownika + atrybucja | **Zgodne** |
| **Esri World Imagery (`satellite`)** | Kontrolowany preload na potrzeby podglądu/eksportu projektu | Cache SQLite zgodny z nagłówkami HTTP (`Cache-Control` / `Expires`) | Wymagany własny klucz API użytkownika (`premium:user:basemaps`) + atrybucja Esri | **Zgodne** |

---

## 4. Link „Postaw mi kawę” (`https://buycoffee.to/malcerz`) vs Microsoft Store Policies (Sekcja 10.8)

- **Stan obecny w kodzie:** Link w pasku stanu (`src/gui/qt/main_window.py`) otwiera w zewnętrznej przeglądarce dobrowolną stronę wsparcia autora (`https://buycoffee.to/malcerz`). W zamian za wsparcie **nie są** odblokowywane żadne funkcje, licencje, treści cyfrowe ani usuwanie reklam (aplikacja ma 100% pełnej funkcjonalności bezpłatnie).
- **Zasady Microsoft Store (Section 10.8 — Financial Transactions):**
  - Zgodnie z sekcją 10.8, wszelki zakup funkcji/dóbr cyfrowych w aplikacji wymaga Store IAP, natomiast dla aplikacji niebędących grami na PC Microsoft dopuszcza alternatywne mechanizmy płatności lub dobrowolne wsparcie, o ile nie obchodzi Store IAP dla dóbr cyfrowych i jasno informuje, że Microsoft nie jest organizatorem ani podmiotem obsługującym wpłatę.
  - **Ryzyko certyfikacyjne:** Recenzenci Microsoft Store potrafią zakwestionować zewnętrzne linki donacyjne (`Buy me a coffee` / `Ko-fi` / `Patreon`) umieszczone bezpośrednio w głównym interfejsie aplikacji w ramach sekcji 10.8.2/10.8.7, jeżeli brakuje jasnej adnotacji lub link jest interpretowany jako zewnętrzne pozyskiwanie płatności.
- **Decyzja w P10.58A:** Link **został zachowany bez zmian** zgodnie z wymaganiami zadania. Ewentualne ukrycie linku w edycji Microsoft Store (np. za bramką `is_msix_packaged()`) lub przeniesienie do strony zewnętrznej / okna „O programie” z zastrzeżeniem prawnym wymaga decyzji użytkownika przed wysłaniem pakietu do Partner Center.

---

## 5. Podsumowanie ryzyk przed certyfikacją w Microsoft Store

1. **Kompilacja FFmpeg i `libmpv` jako GPLv3/GPLv2+:** Najpoważniejsza kwestia prawna przed publikacją w Store — bez przejścia na build LGPL (`--disable-gpl --disable-nonfree`) lub otwarcia całości na licencji GPLv3 (z publikacją pełnego kodu źródłowego i źródeł FFmpeg/mpv) dystrybucja komercyjna/zamknięta narusza GPL.
2. **Kodeki patentowe (`libx264`, `libx265`, AAC) w buildzie FFmpeg:** Do weryfikacji prawnej przed komercyjną publikacją (zalecane usunięcie programowych enkoderów GPL `x264`/`x265` w buildzie Store na rzecz LGPL + sprzętowego NVENC/AMF/QSV/Media Foundation).
3. **Link „Postaw mi kawę”:** Może wymagać doprecyzowania w notatkach dla certyfikacji (dobrowolna donacja bez żadnych korzyści w aplikacji) lub decyzji użytkownika o ukryciu w wariancie Store.
4. **Zdolność `runFullTrust`:** Wymaga podania uzasadnienia w Partner Center (szablon gotowego uzasadnienia znajduje się w `PARTNER_CENTER_GUIDE.md`).
5. **Dane prywatne i sekrety:** Pakiet MSIX budowany przez `tools/build_msix_release.py` eksportuje kod wyłącznie z commita Git i nie zawiera żadnych tokenów, kluczy API, prywatnych presetów ani plików wideo.

## 6. Aktualizacja P10.59L2–L4a — grafiki, czcionki i Corresponding Source

- Prywatny Digital-7 Mono PL usunięto z bieżącego drzewa Git i mechanizmów pakietowania. Domyślny layout wydawniczy używa systemowego Arial. Aplikacja umożliwia używanie zainstalowanych czcionek i własnych plików TTF/OTF.
- Kanoniczna ikona Lean jest przezroczystą pochodną `Ico/rewer1.png`. Według właściciela oryginał wygenerowano przez AI dla projektu, a `assets/SportCam.ico` i `ikona.jpg` powstały w ChatGPT. Ustalenie dotyczy pochodzenia. Status praw autorskich nie został niezależnie ustalony.
- Bieżące ustalenia dotyczące wycofanej czcionki i dawnej ikony są zamknięte. Font pozostaje w historycznych commitach, tagach i generowanych z nich archiwach źródeł. Dawna ikona oraz dawny `libmpv-2.dll` Shinchiro pozostają dostępne m.in. w historycznej paczce aplikacyjnej `runtime-p10-48`.
- Corresponding Source dla własnych kompilacji FFmpeg (P10.59L3) oraz własnego `libmpv-2.dll` (P10.59L4/L4a) jest kompletne w repozytorium i towarzyszących archiwach źródeł (`SOURCE_PROVENANCE_MANIFEST.json`, `docs/CORRESPONDING_SOURCE.md`). Kwestie patentowe kodeków oraz ewentualna kompilacja LGPL pod Microsoft Store pozostają odrębną decyzją przed certyfikacją w Partner Center.
