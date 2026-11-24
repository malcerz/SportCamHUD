# Generic Intel P10.0 — kwalifikacja sprzętowa

**STATUS: BLOCKED.** Produkcyjna sonda QSV oraz sprawdzony podgląd GUI działają, ale nie wykonano wymaganego testu eksportu 120 klatek: w badanej kopii portable nie znaleziono kanonicznego harnessu eksportowego ani potwierdzonej pary MP4/FIT. Wyniki próby enkodera nie są wynikiem eksportu. Nie zmieniano kodu, bibliotek ani profili.

## Identyfikacja

- Badany katalog: `C:\_DEV\SportCamHUD`. Nie jest repozytorium Git; `git rev-parse HEAD` i `git status -sb` zwróciły `fatal: not a git repository`. Nie można przedstawić rzeczywistego lokalnego HEAD ani statusu zmian Git. `build_meta.json`: deklaracje `e8d1fe5`, `dirty_p9_5`; załączona instrukcja podaje pełny `e8d1fe5e476f7b488c6a215fda0cb05cbf6d8802`, bez możliwości zweryfikowania tej deklaracji w tej kopii. Wcześniej widziany stan odrębnej linii Generic deklarował HEAD 04f1c776797e0d27114340f6d0448d6a2f3596a4 i miał inny hash pliku eksportera; nie dowodzi to kolejności commitów. Kopia ma pochodzenie z linii Generic, ale jej zgodności z aktualną linią i kompletności zmian nie potwierdzono.
- Surface Laptop 5: Intel Core i7-1265U, Intel Iris Xe, sterownik **32.0.101.7085**, DXGI adapter 0, LUID `00000000:0000c9fa`, D3D11 FL 11_1. Adapter Microsoft Basic jest programowy.
- `runtime/generic/bin/telem_d3d11_generic.dll`: SHA-256 `12bfc1be5adf322a95d3fab70dc419d2a15224b0623e4c0f482c563d9bfb3eca`; rzeczywiste ABI **2**; kontrola libav **ABI_OK**. Biblioteki libav: avcodec 63.1.101, avformat 63.1.101, avutil 61.1.101, 9.0.1-full_build-www.gyan.dev.
- Python 3.14.7 x64; ffmpeg.exe 2026-08-17-git-426841da9d-full_build-www.gyan.dev.
- SHA-256 `src/ffmpeg/generic_d3d11.py`: `901aa956455f34ff7b67f0692991469c2b303515f41705b2f545b371804eb08a`; `src/ffmpeg/generic_d3d11_exporter.py`: `d1004278d2f5d52a47330ea91a9b42eda24b5e8690e58d90ab344987b2646136`; `src/gui/qt/tabs/render_tab.py`: `1fab99ad8a0d1848687945bfe4f90aacc36ec45a87b1592f0e54e920042c825e`.

## Rzeczywiste GUI

Uruchomienie produkcyjnej aplikacji bez flag eksperymentalnych; proces 3384 zakończył GUI `QApplication returned rc=0`. W sprzęcie GUI pokazuje Intel Iris Xe, podgląd Intel d3d11va/mpv, Intel QSV HEVC/H.264 jako dostępne. Na liście Encoder występują `auto`, `intel`, `cpu`, `generic`; po wybraniu Generic widoczne i wybieralne są Szybki/Zbalansowany/Jakość, domyślnie Zbalansowany. **Pole „Koder wideo” znika po wybraniu Generic**: przed wyborem auto pokazywało H.265 Main10/HDR, ale nie potwierdzono możliwości jawnego wyboru 8-bit/Main10 w samym GUI Generic. Kod Generic wyznacza głębię z właściwości materiału: HLG 10-bit -> Main10, 8-bit -> Main, inne 10-bit -> GenericFallback.

Wczytano lokalny MP4 `C:\GoPro\2026-11-02\GX010418.MP4` wyłącznie do podglądu: 3840x2160, HEVC Main10 HLG, audio AAC, telemetria GPMF. W podglądzie Rendering widoczny obraz, wskaźniki, mapa i kompas; log mpv potwierdza sprzętowe dekodowanie d3d11va. FIT wskazany automatycznie przez GUI nie został zaakceptowany jako potwierdzona para i nie był użyty jako dowód testu. Bez eksportu nie potwierdzono podglądu eksportowego co 15 klatek ani statystyk mocy. Log automatycznego wyszukiwania zawiera `FitRecords object has no attribute gps_track` dla jednego z kandydatów FIT; wpływ wymaga osobnej analizy.

## Sondy produkcyjnej DLL

Bez eksportu oraz bez zmiany DLL wykonano w osobnych procesach istniejące CLI `python -m src.ffmpeg.generic_d3d11 probe`, 3840x2160, adapter 0, `hevc_qsv`, 40000 kb/s, odpowiednio `--main10 1` i `--main10 0`. Oba procesy exit 0, status 0, `ok=true`, 8 klatek D3D11 wysłanych i 8 pakietów, target 40000, max 50000, buffer 80000 kb/s/kbit. Main10 SPS profile_idc=2, luma/chroma 10, `first_packet_ms=568.0791` (czas wewnątrz sondy); Main 8-bit profile_idc=1, depth 8, `first_packet_ms=495.7821`. QSV medium przyjęty; `look_ahead=0` odrzucony w obu logach, mimo pozytywnego wyniku. Włączane przez istniejący binding w pamięci compatibility hooks `qsv_loader_isolation, d3d11_bind_fix`; nie zmieniano pliku DLL. Sondy nie potwierdzają transferu HLG, audio, PTS/DTS ani finalizacji MP4.

Aktualny kod `src/ffmpeg/generic_d3d11.py:689` wybiera sprzętowy adapter, sprawdza jego możliwości i dla Intel (vendor 0x8086) sonduje `hevc_qsv`; `src/ffmpeg/generic_d3d11_exporter.py:133` buduje plan i loguje wybór. **Ryzyko:** `src/ffmpeg/streaming.py:1258` domyślnie dopuszcza CPU fallback (`TELEM_GENERIC_ALLOW_CPU_FALLBACK` domyślnie `1`) po `GenericFallback`, logując przyczynę. Nie sprawdzono widoczności tego fallbacku w GUI. Do wymaganego testu należy go jawnie zakazać (`TELEM_GENERIC_ALLOW_CPU_FALLBACK=0`), bez zmian w kodzie.

## Eksport 120 klatek i ograniczenia

**NOT TESTED / BLOCKED:** w `C:\_DEV\SportCamHUD` jest `src/gui/qt/harness_golden.py` przeznaczony do zrzutów HUD, ale nie znaleziono tam kanonicznego harnessu eksportu 120 klatek ani dokumentu BENCHMARKS.md. W osobnym `SportCamHUD-generic-test` istnieje harness dla eksperymentalnego GPU HUD: jego udokumentowana procedura wymusza testową DLL i GPU HUD; nie jest bezpiecznym dowodem dla produkcyjnej konfiguracji tej kopii. Dostępne są MP4 i FIT, lecz nie potwierdzono właściwej pary; wcześniejsze wyniki w `wyniki_intel_120` odnoszą się do innego zadania i innego źródła, a nie są wynikiem P10.0. Nie zgadywano pary i nie uruchomiono eksportu ani fallbacku CPU.

Brak wartości czasu od startu eksportu do pierwszej zakodowanej klatki, pipeline/steady/session FPS, liczby klatek eksportu, użycia CPU/GPU i mocy, HLG w wyniku, PTS/DTS, orientacji, audio i finalizacji. Wartości `first_packet_ms` są wyłącznie metrykami 8-klatkowych sond, nie metrykami eksportu. Brak testu preview 960x540 co 15 klatek w trakcie eksportu. Nie uruchomiono długich benchmarków ani operacji Git.

## Dalsze kroki diagnostyczne

1. Wskazać istniejący kanoniczny harness odpowiadający badanej kopii i potwierdzoną parę plików MP4/FIT, a następnie wykonać maksymalnie jeden eksport 120 klatek z wyłączonym CPU fallbackiem.
2. Sprawdzić, czy brak pola kodeka dla Generic jest zamierzony i jak użytkownik ma jawnie wybrać 8-bit/Main10; sprawdzić sygnalizację CPU fallbacku w GUI.
3. Wyjaśnić odrzucenie opcji QSV look_ahead oraz błąd `FitRecords.gps_track` w wyszukiwaniu telemetrii.
4. Potwierdzić pochodzenie i aktualność kopii względem właściwej linii Git.

Logi: `P10_GUI_stdout.log`, `P10_GUI_stderr.log`, `P10_ADAPTER_ABI.log`, `P10_QSV_probe_stdout.log`, `P10_QSV_probe_stderr.log`, `P10_QSV_8bit_stdout.log`, `P10_QSV_8bit_stderr.log`. Logi mogą zawierać prywatne ścieżki lub dane lokalizacyjne. Powiadomienie i odpowiedź serwera są zapisane oddzielnie w Raporty.
