# RAPORT — Generic D3D11 P3.A: integracja enkoderów

**Status: audyt zakończony; w tym etapie NIE dodano nowego kodu enkoderów.** Wniosek: wszystko, co jest „EASY”, już istnieje w Generic (natywny AMF + ścieżki libavcodec NVENC/QSV na tym samym `ID3D11Device`); pozostałe elementy są MODERATE/HARD i zostają jako dedykowane DLL. Testy sprzętowe NVIDIA/Intel: **BLOCKED** (komputer ma wyłącznie AMD Radeon Vega).

## Git
Repo `C:\_DEV\SportCamHUD-generic`, gałąź `feature/generic-d3d11-p2f-workers`, baza `e3d1a56` (P2.G). Oryginał `C:\_DEV\SportCamHUD` (`nvidia/p400-route-culling`, `3fa4f15`) czytany tylko do odczytu, nie skopiowano z niego plików ani bibliotek. Zmiany w tym etapie: wyłącznie ten raport i dane w `Raporty/GENERIC_D3D11_P3A/`. Nic niewypchnięte.

## Zasada jednego GPU (potwierdzona w kodzie i testem)
- Generic: jedno `ID3D11Device` z adaptera wybranego przez DXGI LUID (`tg_pipeline_open`), na nim D3D11VA, kompozycja HUD i enkoder; enkoder wybierany z producenta tego adaptera (`VENDOR_ENCODERS`: 0x10DE→`hevc_nvenc`, 0x1002/0x1022→`hevc_amf`, 0x8086→`hevc_qsv`). Sondowanie enkodera działa w izolowanym procesie na tym samym adapterze.
- Test negatywny (MEASURED, AMD Vega, 1080p/60 kl., harness): wymuszenie `hevc_nvenc` → sonda: „avcodec_open2(hevc_nvenc, p010le) failed: Operation not permitted”; wymuszenie `hevc_qsv` → „QSV derivation from the D3D11 device failed”. W obu przypadkach wybór: `CPU_X265_FALLBACK` z zachowanym Main10 HLG (exit 0, 60 kl., Main 10), **bez** uruchamiania drugiego GPU i bez transferu między GPU. (`Raporty/GENERIC_D3D11_P3A/neg/`)
- Ścieżka wideo wewnątrz DLL: D3D11VA → tekstury D3D11 → kompozycja → enkoder; HUD jako bitmapa CPU→GPU. Brak odczytu pełnych klatek na CPU w ścieżce `amf_native` (zmierzone w P2.A/P2.B). Dla `hevc_nvenc`/`hevc_qsv` (libavcodec z `hw_frames_ctx` D3D11) brak transferu przez RAM wynika z kodu, ale **nie jest potwierdzony pomiarem** (BLOCKED).

## Macierz backendów
| backend | źródło / interfejs | wymagane zmiany do integracji z Generic | klasa | zaimplementowano | testy | ograniczenia | rekomendacja |
|---|---|---|---|---|---|---|---|
| **AMD (Generic `amf_native`)** | własny natywny AMF 1.4 w `telem_d3d11_generic.dll`, `ID3D11Device` Generic, P010 Main10 | brak | — | TAK (P2.A) | pełny eksport 39 769 kl. (P2.G), 36 fps 4K | wymaga AMF ≥ runtime 1.4.31 dla Main10 bez obejścia; zmierzone tylko Vega | zostaje bez zmian |
| **AMD Native** `telem_amd_native.dll` | własny pipeline D3D11 + AMF, własny kompozytor | duplikat funkcji Generic | HARD (przeniesienie bez zysku) | NIE | kontrola 37.7 fps (P2.G) | oddzielny kompozytor GPU (mapa/wykresy na GPU) | zostaje dedykowany; nie przenosić |
| **NVIDIA RTX przez Generic `hevc_nvenc`** | libavcodec 9.0.1 (`hevc_nvenc` obecny w `avcodec-63.dll`), pula powierzchni D3D11, wybór wg producenta adaptera | brak nowego kodu; do zweryfikowania na sprzęcie | EASY (kod już jest) | częściowo: ścieżka istnieje (opt-in, sonda), nie zmierzona | negatyw na AMD PASS; RTX: **BLOCKED** | nie potwierdzono: P010/Main10 na D3D11 frames, FPS, jakość QP; wymaga sterownika z wymaganą wersją API NVENC (FFmpeg komunikuje „Driver does not support the required nvenc API version”) | zostawić opt-in; test na RTX 5070 Ti zanim cokolwiek zmieni się na domyślne |
| **NVIDIA RTX Native** `telem_nvenc_native.dll` | bezpośrednie `nvEncodeAPI`, `NV_ENC_DEVICE_TYPE_DIRECTX`, rejestracja tekstur D3D11 (NV12 / YUV420_10BIT), nagłówki SDK 13.1; własny kompozytor i wskaźniki GPU (3152 linie pipeline + wskaźniki D2D) | wydzielenie samego enkodera ze skompilowanej całości | MODERATE/HARD | NIE | — | enkoder spleciony z kompozytorem; nieskomitowane zmiany w oryginale (≈1334 pliki w statusie) | zostaje dedykowana DLL |
| **NVIDIA Pascal P400** `telem_nvenc_p400.dll`, `_cull.dll` | osobne DLL (starszy zestaw API/struktur NVENC, limit 2 GB, culling trasy) | negocjacja `NvEncodeAPIGetMaxSupportedVersion`, struktury ABI, `NvEncGetEncodeCaps`, limit VRAM, Main10 na Pascalu | HARD | NIE | — | sama zmiana numeru wersji API nie wystarcza (zmiany struktur); Pascal ma ograniczenia VRAM/formatu | zostają dedykowane DLL; nie usuwać |
| **Intel Generic `hevc_qsv`** | libavcodec (`hevc_qsv`, libvpl w `avcodec-63.dll`), QSV wyprowadzane z urządzenia D3D11 (`qsv_device`), powierzchnie z `BIND_DECODER` | brak nowego kodu; do weryfikacji na sprzęcie | EASY–MODERATE (zależne od generacji GPU i sterownika) | częściowo (ścieżka jest, opt-in) | negatyw na AMD PASS; Intel: **BLOCKED** | UHD 730 (Xe-LP) wspiera HEVC Main10 w QSV (INFERRED z dokumentacji, niesprawdzone); wymaga oneVPL; nie ma testu FPS/VBR | zostawić opt-in; test na UHD 730 |
| **Intel Native** `telem_intel_native.dll` | bezpośrednio oneVPL (`mfxLoader`, `SetHandle` D3D11, `GetSurfaceForEncode`), 4257 linii C z własnym kompozytorem | wydzielenie enkodera | MODERATE/HARD | NIE | — | własna synchronizacja (`mfx_device_busy`, `more_surface`), rozbudowany pipeline | zostaje dedykowana DLL |

## Formaty / Main10 HLG / synchronizacja (z kodu)
- Generic: wejście Main10 HLG wymaga, by sonda przeszła dla `Main10` (inaczej fallback CPU, **bez cichej degradacji do 8 bit**); P010 powierzchnie; VBR 40/50 Mb/s w obu ścieżkach (`generic_vbr`).
- NVENC Native: format bufora `NV_ENC_BUFFER_FORMAT_YUV420_10BIT` dla 10 bit, `NV_ENC_BUFFER_FORMAT_NV12` dla 8 bit; `openParams.apiVersion = NVENCAPI_VERSION` (SDK 13.1 w nagłówkach) — wersja kompilowana, nie negocjowana; to powód osobnych DLL dla Pascala.
- QSV Native: oneVPL (nie starsze Media SDK), `mfxVideoParam` Init, synchronizacja `SyncOperation`.

## Czego NIE zmierzono
FPS/RAM/VRAM/czas startu na RTX 5070 Ti, Quadro P400, UHD 730; Main10 HLG przez NVENC/QSV w Generic; anulowanie i restart na tych GPU; zgodność HUD na tych GPU; porównanie z dedykowanymi DLL. Wszystkie: **BLOCKED**. Nowe ścieżki pozostają opt-in (`TELEM_GENERIC_D3D11_DIAGNOSTIC`).

## Rekomendacja następnego etapu
1. Test na RTX 5070 Ti: Generic `hevc_nvenc` 4K/300 i 1800 (Main10 HLG, VBR 40/50), FPS vs NVIDIA Native przy tych samych parametrach; kontrola jednego GPU i braku odczytu klatek.
2. Test na UHD 730: Generic `hevc_qsv` jak wyżej, vs Intel Native.
3. Quadro P400: sprawdzić tylko wynik sondy Generic (zgodność sterownika, Main10); nie zmieniać `telem_nvenc_p400*.dll`.
4. Dopiero po tych wynikach decyzja o ewentualnym wspólnym interfejsie enkodera (probe/initialize/submit/receive/drain/cancel/close); w Generic taki podział już de facto istnieje po stronie DLL (`tg_pipeline_open/step/finish`), więc nowa abstrakcja nie jest teraz uzasadniona.
