# SportCamHUD — P10.58D: naprawa orientacji i kolorów AMD Native SDR

Data: 2026-12-05 · Repozytorium: `main` · Wejście: `d3cc5cb` (P10.58C) · Wynik: `e04d2a4` (kod) + `a808baa` (pin DLL)

**STATUS: PASS dla zakresu zadania (SDR 8-bit Full/Limited, SDR 10-bit, rotacja 180°/0°, regresja HLG Main10); PARTIAL dla źródeł 90°/270° w pełnym eksporcie (osobny, wcześniejszy problem geometrii wyjścia — sekcja 7).**

> Raport publikowany w publicznej gałęzi `reports`: nazwy nagrań, plików FIT, ścieżki lokalne i dane GPS zostały zastąpione opisami.

## 1. Stan wejściowy i przygotowanie

- `git fetch origin`; `main` = `origin/main` = `d3cc5cb` (fast-forward niepotrzebny). Working tree zawierał wcześniejsze, niezwiązane zmiany i pliki nieśledzone — nietknięte; `stash@{0}` nietknięty.
- Niezależny backup przed zmianami (katalog backupu poza repo): `def_layout.json` (odczyt JSON zweryfikowany), konfiguracja aplikacji (Roaming/Local), `runtime/amd/bin`, `runtime_manifest.json`, diff working tree, status, HEAD.
- `tools/provision_runtime.py --check` → OK; Python 3.14.
- Sprzęt: jedna karta AMD Radeon (AMF HEVC/H.264; **brak sprzętowego enkodera AV1**).
- **Błąd potwierdzony na czystym `e75ed0e`** (osobny worktree, ten sam harness): DJI SDR 8-bit rot −180° → obraz odwrócony o 180°, HUD prosto, `yuv420p tv`, `color_space`/`color_primaries` = unknown, brak rotacji w kontenerze, 120 klatek.

## 2. Diagnoza — przyczyny

### 2.1 Orientacja (podwójny obrót)

`OpenSourceReader` żądał P010 z `MF_SOURCE_READER_ENABLE_ADVANCED_VIDEO_PROCESSING`. Dla źródeł **8-bit** Media Foundation wstawia wtedy XVP (konwersja NV12→P010), a XVP **sam stosuje rotację z kontenera** (powierzchnia wyjściowa bind 0x20, array 1). Następnie `D3D11VideoProcessor` obracał drugi raz o `telem_amd_set_source_rotation(180)` → 360° = obraz nieobrócony, podczas gdy HUD był rysowany dla obrazu obróconego.

Dowody (testy bezpośrednie DLL, przed zmianą): klip 8-bit z kontenerem 180° i DLL 180° → orientacja zapisu (zła); ten sam materiał z kontenerem 0° i DLL 180° → obrócony; 10-bit natywne P010 (bez XVP) + VP 180° → poprawnie (dlatego GoPro HLG Main10 działało). Dodatkowo dla 8-bit **bez rotacji** `VideoProcessorBlt` na powierzchni XVP zwracał `E_FAIL` — eksport SDR 8-bit 0° nie działał wcale.

### 2.2 Kolory

- `VideoProcessorBlt` z niezdefiniowanymi nominal range rozciągał sygnał, a fused compositor kompresował full→limited: 8-bit — luma w medianie ≈ src−12, zmieniony kontrast, obcięcie do 16..235; 10-bit — wzmocnienie luma 0,92, chroma 0,966 (przyciemnienie SDR10→8 zgłaszane w P10.54L2/M).
- Full Range był zawsze konwertowany do Limited (Insta360 `yuvj420p pc` → `yuv420p tv`).
- HUD komponowany współczynnikami BT.601: czerwony Y/U/V = 82/90/240 zamiast BT.709 63/102/240 (limited).
- HEVC SDR bez VUI: brak `colour_primaries` i `matrix_coefficients`, zakres zawsze studio.

## 3. Rozwiązanie

Nowa ścieżka **SDR EXACT_COMPUTE** (domyślna dla SDR; HLG bez zmian):

1. Dla SDR Source Reader **nie włącza** advanced video processing — dekoder oddaje natywne NV12 (8-bit) lub P010 (10-bit), bez XVP i bez jego rotacji.
2. Jeden compute shader (wątek na quad 2×2) wykonuje: **jedną** rotację 0/90/180/270 (mapowanie całkowitoliczbowe 1:1), przycięcie do widocznej apertury (`MF_MT_MINIMUM_DISPLAY_APERTURE`, np. DJI 3840×2176 → 2160), konwersję 10→8 bit z zaokrągleniem half-up w zakresie źródła (limited: c10/4; full: c10·255/1023, chroma 128+(c10−512)·255/1023). Wartości kodów i zakres źródła są zachowane bit-exact.
3. HUD komponowany w tym samym przebiegu: BT.709 w zakresie źródła (full 255·Y / 128+255·C; limited 16+219·Y / 128+224·C), alfa mieszana na sygnale zakodowanym z zaokrągleniem.
4. Powierzchnie dekodera bez `D3D11_BIND_SHADER_RESOURCE` (AMD: bind 0x600 dla NV12, 0x200 dla P010) są kopiowane **GPU-lokalnie** (`CopySubresourceRegion`) do wielokrotnie używanej tekstury SRV. Brak transferu GPU→CPU i kopii klatek do RAM.
5. AMF: HEVC — VUI BT.709/BT.709/BT.709 i rzeczywisty zakres (`NOMINAL_RANGE` FULL/STUDIO, profile `709`/`FULL_709`); H.264/AV1 — flagi pełnego zakresu wejścia/wyjścia zgodne ze źródłem. VBR i zmienne QP bez zmian.
6. Python: `hdr_color.summarize_sources` przekazuje rzeczywisty zakres SDR (brak tagu = limited, H.273); segmenty SDR o różnych zakresach są **odrzucane** z jawnym komunikatem zamiast błędnego oznaczenia. `amd_native_exporter` loguje `[AMD COLOR] sdr_base=… source_range=… source_bit_depth=… vui=… rotation=…`.
7. Przełącznik wycofania: `AMD_SDR_BASE_MODE=VP_LEGACY` przywraca poprzednią ścieżkę SDR. Ścieżka VP_LEGACY pozostaje też automatycznie dla x265, `baseConvertCompute` i rozdzielczości > 4096.
8. ABI 9 bez zmian; addytywnie `telem_amd_get_sdr_base_mode(handle)` (1 = exact, 0 = legacy) i bit 2 w `telem_amd_get_color_features()` (0x7).

## 4. Zmienione pliki

| Plik | Zmiana |
|---|---|
| `native/d3d11_amf_pipeline/src/d3d11_vp_pipeline.{h,cpp}` | shadery SDR exact (baza + HUD), `ConvertSdrExactBase`, `ComposeHUDSdrExact`, kopia GPU-lokalna, apertura, podgląd GPU z właściwą przestrzenią barw |
| `native/d3d11_amf_pipeline/src/telem_amd_native.cpp` | wyłączenie XVP dla SDR, odczyt apertury, wybór trybu, eksport `telem_amd_get_sdr_base_mode`, log |
| `native/d3d11_amf_pipeline/src/d3d11_amf_encoder.{h,cpp}` | `SetSdrSignal`, VUI/zakres HEVC, zakres H.264/AV1 |
| `src/ffmpeg/hdr_color.py` | zakres SDR w podsumowaniu źródeł, odrzucenie mieszanych zakresów |
| `src/ffmpeg/amd_native_exporter.py` | log `[AMD COLOR]` |
| `tests/test_hdr_export_mode.py` | 4 nowe przypadki (zakres pc/tv/brak, mieszane zakresy) |
| `runtime/runtime_manifest.json` | pin nowej DLL (commit `a808baa`) |

Parser Insta360 i silniki innych producentów — **bez zmian**.

## 5. Testy

### 5.1 Jednostkowe (bez pełnego pytest)

`tests/test_hdr_export_mode.py`, `tests/test_amd_direct_mp4_mux.py`, `tests/test_amd_live_mux_audio_finalization.py` → **68 passed, 1 skipped**.

### 5.2 Syntetyczne pre-encode (DLL bezpośrednio, finalna DLL `b3004eec`)

Zrzut NV12 przed AMF (klatka 10) vs oczekiwane kody z surowego zdekodowanego źródła (rotacja numpy, 10→8 half-up). Syntetyczny HUD: czerwony/zielony/biały/czarny nieprzezroczysty + czerwony α=128. Statystyki poza HUD na pełnej klatce 4K.

| Przypadek | Wyjście | Y/U/V max_diff | n_diff | MAE luma vs inne rotacje | HUD α=255 (Y,U,V) | HUD α=128 max_diff |
|---|---|---|---|---|---|---|
| DJI SDR 8-bit Limited, rot 180 | 3840×2160 | 0/0/0 | 0 | 0 vs 48,3 (0°) | 63,102,240 = BT.709 | 0 |
| DJI SDR 8-bit (kontener 0), rot 0 | 3840×2160 | 0/0/0 | 0 | 0 vs 48,3 (180°) | = BT.709 | 0 |
| DJI SDR 8-bit, rot 90 | 2160×3840 | 0/0/0 | 0 | 0 vs 47,9 (270°) | = BT.709 | 0 |
| DJI SDR 8-bit, rot 270 | 2160×3840 | 0/0/0 | 0 | 0 vs 47,9 (90°) | = BT.709 | 0 |
| Insta360 Ace Pro SDR 8-bit **Full**, rot 180 | 3840×2160 | 0/0/0 | 0 | 0 vs 47,4 | 54,99,255 (BT.709 full; 256 obcięte) | 0 |
| DJI SDR **10-bit** Limited (P010 3840×2176, widoczne 2160), rot 180 | 3840×2160 8-bit | 0/0/0 | 0 | 0 vs 30,0 | = BT.709 | 0 |
| GoPro HLG Main10, rot 180 (HLG_PRESERVE) | nowa vs stara DLL | bitstream i zrzuty vp_raw/post_norm/final **bajtowo identyczne** | | | | |

Sub-black i super-white zachowane (np. Full 0..255, Limited 15..255) — brak ukrytego obcinania.

Dla porównania stara DLL (te same testy): 8-bit przesunięcie luma ≈ −12 w medianie i obcięcie 16..235, 10-bit wzmocnienie 0,92, Full→Limited, HUD BT.601; rot 0 dla 8-bit → `E_FAIL`.

### 5.3 Rzeczywiste eksporty (kanoniczny `tools/generic_d3d11_real_export.py`, 120 klatek, HUD aktywny, podgląd GPU włączony, HEVC VBR 40/60 Mb/s)

Orientacja: MAE luma 192×108 obrazu **wyświetlanego** (autorotacja ffmpeg) wyjścia vs źródła, dla 0° i 180°; poziomy: mediana różnicy ze znakiem Y/U/V vs kodów źródła w tej samej orientacji (HUD to mniejszość pikseli).

| Eksport | DLL | Kod / klatki | pix_fmt / range | prim / trc / space | rot w kontenerze | MAE 0° / 180° | Mediana ΔY/ΔU/ΔV | Audio (LIVE MUX) |
|---|---|---|---|---|---|---|---|---|
| Insta360 Full, rot −180 (oryginał) | finalna | 0 / 120 | yuvj420p **pc** | bt709/bt709/bt709 | brak (piksele obrócone) | **8,57** / 48,95 | 0/0/0 | AAC 188 pak., 4,011 s |
| Insta360 Full + SmartSync | nowa* | 0 / 120 | yuvj420p pc | bt709 ×3 | brak | 8,57 / 48,98 | — | 188 pak. |
| DJI 8-bit Limited, rot −180 | finalna | 0 / 120 | yuv420p tv | bt709 ×3 | brak | **9,53** / 54,01 | 0/0/0 | 188 pak. |
| DJI 8-bit bez rotacji | nowa* | 0 / 120 | yuv420p tv | bt709 ×3 | brak | **9,57** / 55,06 | 0/0/0 | 188 pak. |
| Insta360 Full bez rotacji | nowa* | 0 / 120 | yuvj420p pc | bt709 ×3 | brak | **7,29** / 51,38 | 0/0/0 | 188 pak. |
| DJI **10-bit** Limited, rot −180 → 8-bit | nowa* | 0 / 120 | yuv420p tv | bt709 ×3 | brak | **7,87** / 37,60 | 0/0/0 (mediana \|Δ\| = 0) | 188 pak. |
| GoPro HLG Main10, rot −180 | finalna | 0 / 120 | yuv420p10le pc, Main 10 | bt2020/arib-std-b67/bt2020nc | brak | **7,82** / 60,51 | bitstream MD5 = stara DLL | 188 pak. |
| DJI 8-bit, kontener 90 / 270 | nowa* | 0 / 120 | yuv420p tv | bt709 ×3 | brak | obraz obrócony poprawnie, ale **rozciągnięty** do 3840×2160 | — | 188 pak. |
| *Przed:* DJI 8-bit rot −180 | stara | 0 / 120 | yuv420p tv | **unknown**/bt709/**unknown** | brak | 56,03 / **18,71** (odwrócony) | — | — |
| *Przed:* Insta360 Full rot −180 | stara | 0 / 120 | yuv420p **tv** (źródło pc) | **unknown**/bt709/**unknown** | brak | 50,73 / **16,36** (odwrócony) | — | — |

\* „nowa” = kompilacja z tego samego kodu przed commitem (różnica wyłącznie w osadzonym build id); kluczowe przypadki powtórzono finalną DLL z identycznym wynikiem.

**Porównanie z Generic D3D11** (te same klipy, MAE obrazu wyświetlanego AMD vs Generic): DJI 8-bit 180° **1,07**, Insta Full 180° **0,86**, DJI 10-bit **0,87**, HLG **1,30** (różnice HUD/kompresji). Generic zachowuje rotację jako tag kontenera i 10-bit Main10 dla DJI 10-bit; AMD obraca piksele i dla SDR 10-bit koduje 8-bit (jak dotąd).

Wspólne dla wszystkich eksportów AMD: `child_exitcode=0`, 120/120 klatek, `actual_backend=amd`, `actual_encoder=amd`, `fallback_reason=none`, pełny dekod `ffmpeg -xerror` bez błędów, DTS monotoniczne, PTS unikalne, PTS≥DTS, start audio i wideo 0,000 s (wideo 4,004 s, audio 4,011 s), `live_mux=yes`, brak plików pośrednich audio, `rc=VBR` z QP sprzętowym (np. DJI avg 23,3, min 14, max 26; zmienność rozmiaru pakietów CV 0,72–0,88), terminalne zamknięcie GUI (`closeEvent complete`), brak pozostawionych procesów.

**Insta360 Ace Pro (HUD):** EXP 1/33, ISO 1139, Lean (IMU, 73 811 próbek kwaternionu) widoczne i proste względem obrazu. **SmartSync IMU: +8,415 s, pewność wysoka** (440 ms), zastosowany przed eksportem AMD — czas aktywności z FIT przesunięty (02:38 → 02:46), EXP/ISO z kamery bez zmian.

### 5.4 Testy kodeków dodatkowych (bezpośrednio)

- **H.264** (Insta Full): `video_full_range_flag=1`, transfer=1, matrix=1 — poprawnie; `colour_primaries=0` — **ograniczenie AMF AVC na tym sterowniku, występuje też w starej DLL** (próba ustawienia właściwości wejściowych nie zmieniła wyniku i została wycofana).
- **AV1:** `CreateComponent(AMFVideoEncoder_AV1)` niedostępny na tym sprzęcie → **NOT TESTED**.

## 6. Publikacja DLL

| | |
|---|---|
| DLL | `telem_amd_native.dll` **SHA-256 `b3004eec457a08643b5b41d8e630bbce1429e2f52bdc215b74e3282fd38f6272`**, 313 344 B |
| Build id | `telem-amd-native/1.0.0+e04d2a405eb2.srcc4abd57f76a3` (MSVC 2022 BuildTools, CMake Release, z zatwierdzonego drzewa) |
| ABI | 9; eksporty: 88 dotychczasowych bez zmian + 1 nowy; zależności DLL identyczne jak w poprzedniej wersji |
| Wydanie | `amd-native-c4abd57f76a3` (cel `e04d2a4`), **nie oznaczone jako latest** (latest = SportCamHUD 1.17.5) |
| Pakiet | `telem-amd-native-win-x64.zip`, 130 782 B, SHA-256 `58541f0f7a3f70c12ee18111a764421c0df8a53ce9d4a699dd93cbcb282e393b`, format jednoplikowy (DLL + `manifest.json`) |
| Weryfikacja | pobranie publiczne bez uwierzytelnienia HTTP 200, SHA-256 DLL zgodny; `provision_runtime.py --vendors amd` w czystym worktree pobrał i zweryfikował DLL; `provision_runtime.py --check` w repo → OK |
| Manifest | `runtime_manifest.json` zaktualizowany dopiero po publikacji (commit `a808baa`) |
| Poprzednia DLL | `87ecec85` pozostaje w wydaniu `amd-native-1cfa47f0e26f` |

Uwaga operacyjna: lokalna stara DLL była załadowana przez obcy, długo działający proces Pythona (niezwiązany z zadaniem, niezatrzymywany). Plik nie był nadpisywany: został przeniesiony do katalogu tymczasowego (kopia także w backupie), a nowa DLL wypakowana z opublikowanego pakietu.

Commity na `main` (push fast-forward): `e04d2a4` (kod, testy), `a808baa` (pin). Nie przebudowywano DLL NVIDIA, Intel, Generic ani parserów telemetrii. Brak EXE/Portable/MSIX.

## 7. Ograniczenia i NOT TESTED

- **Źródła 90°/270° w pełnym eksporcie — PARTIAL.** Piksele są obracane poprawnie (pre-encode bit-exact 2160×3840), ale warstwa Python wybiera wyjście 3840×2160 dla obrazu pionowego, więc obraz jest rozciągnięty. Stara DLL dawała tu łącznie 180° obrotu (XVP + VP), a Generic odmawia 90/270 („not supported in P0”). Problem geometrii wyjścia istniał wcześniej i wymaga osobnego zadania.
- AV1 — NOT TESTED (brak sprzętu). H.264 — tylko test bezpośredni; `colour_primaries=0` jak wcześniej.
- NVIDIA, Intel — kod nie zmieniany, NOT TESTED (brak sprzętu w tej sesji).
- Wycięcia A/B, eksport wieloplikowy SDR i kolejka z nową ścieżką — NOT TESTED w eksporcie (mieszane zakresy pokryte testem jednostkowym).
- Ścieżki pozostające przy VP_LEGACY (x265, `baseConvertCompute`, > 4096 px) zachowują dawne zachowanie kolorów i rotacji.
- HLG: ścieżka VP próbkuje całą powierzchnię dekodera (np. 2176 wierszy przy aperturze 2160). GoPro (powierzchnia 2160) nie jest dotknięte; ścieżki HLG celowo nie zmieniano.
- Brak dostępu do odczytu mocy CPU w tej sesji (Core Temp/HWiNFO nie działały) — nie dotyczy zadania.

## 8. Wydajność (orientacyjnie, nie benchmark)

120 klatek 4K, `effective_fps` z harnessu (zawiera rozruch): DJI 8-bit 180° nowa/stara **21,7 / 21,9**; Insta Full 180° **19,3 / 18,7**; HLG (identyczny bitstream) 17,7 / 18,7 — rozrzut na poziomie szumu krótkich przebiegów. Koszt nowej ścieżki: jedna kopia GPU-lokalna NV12/P010 na klatkę (dekoder AMD nie udostępnia SRV) zamiast przebiegu XVP + VideoProcessorBlt + normalizacji. Wzrost/spadek FPS: **NOT PROVEN**.

## 9. Ryzyko regresji

- Niskie dla HLG (bajtowo identyczne wyjście).
- Średnie dla SDR na innych sterownikach/GPU AMD (zależność od formatów powierzchni dekodera; obsłużone NV12/P010 z i bez SRV). Wycofanie bez przebudowy: `AMD_SDR_BASE_MODE=VP_LEGACY`.
- Zmiana widocznego wyniku dla użytkowników: eksporty SDR AMD mają teraz poprawną orientację, pełny zakres tam, gdzie źródło go ma, i tagi BT.709 — obraz może wyglądać na „jaśniejszy/bardziej kontrastowy” niż dotychczasowe (błędne) eksporty AMD; jest zgodny ze źródłem i z Generic.

## 10. Status końcowy

| Kryterium | Status |
|---|---|
| Błąd potwierdzony na `e75ed0e` | PASS |
| Orientacja SDR 8-bit 180°/0° (obraz + HUD) | PASS |
| Orientacja SDR 10-bit 180° | PASS |
| Rotacje 90/270 — piksele (pre-encode) | PASS |
| Rotacje 90/270 — pełny eksport | PARTIAL (geometria wyjścia, wcześniejszy problem) |
| Kolory Full/Limited, 10→8, HUD BT.709 (bit-exact pre-encode) | PASS |
| Tagi HEVC (range, primaries, transfer, space) | PASS |
| Regresja GoPro HLG Main10 | PASS (bajtowo identyczne) |
| Insta: EXP, ISO, Lean, SmartSync +8,415 s | PASS |
| Pełny dekod, PTS/DTS, audio/LIVE MUX, VBR | PASS |
| Brak dodatkowych transferów GPU→CPU | PASS (kopia GPU-lokalna) |
| AV1 / NVIDIA / Intel | NOT TESTED |
| Publikacja DLL + SHA + manifest | PASS |
