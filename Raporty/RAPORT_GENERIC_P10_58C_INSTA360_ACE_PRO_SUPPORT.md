# RAPORT P10.58C — obsługa kamer Insta360 (Ace Pro)

Data: 2026-12-05 · Repozytorium: `C:\_DEV\SportCamHUD-generic`, gałąź `main` · Python 3.14.7

**STATUS: PARTIAL.** Insta360 Ace Pro działa: wykrywanie, metadane, IMU, Lean, ekspozycja, ISO, synchronizacja z FIT, cache i eksport Generic D3D11. Eksport AMD Native ma obraz odwrócony o 180°. To istniejący defekt AMD Native dla źródeł 8-bit SDR z obrotem 180°, odtworzony na klipie DJI bez Insta360. Nie jest objęty tym zadaniem. Pozostałe modele Insta360 są NOT TESTED.

## 1. Stan wejściowy

- `main` = `origin/main` = `e75ed0e` (P10.58A), `git fetch` wykonany, fast-forward nie był potrzebny.
- Working tree zawierał wcześniejsze, cudze zmiany: usunięte pliki `D` i nieśledzone raporty/artefakty. Nie były dotykane, a commit obejmuje wyłącznie 10 nazwanych plików.
- Runtime: moduł `telemetry_parser.cp314-win_amd64.pyd` zgodny z manifestem:
  - commit upstream `d45ebf2afce85fa691838fd32b3da8ae2fcac773`
  - SHA-256 `32e8a0a21489bf325284469c46a8bba1561ad1ff98058ae18bf18b6639f2cbf2`
- Sprzęt testowy: AMD Radeon (TM) Graphics (vendor 0x1002, device 5607), Windows 11.
- Materiał w `F:\Insta`:
  - `VID_20261204_154427_001.mp4` (19,4 GB, 24:34)
  - `LRV_20261204_154427_001.lrv` (podgląd, nieużywany)
  - `Popołudniowa_jazda_na_rowerze.fit`
- Parowanie MP4↔FIT nie zostało zgadnięte z nazwy. Potwierdzają je dwie rzeczy:
  - pokrycie czasu: FIT 14:04:43–15:08:44 UTC obejmuje klip 14:44:27–15:09:02 UTC;
  - niezależna korelacja treści: prędkość kątowa yaw z IMU vs zmiana kursu GPS z FIT, opóźnienie +8,35 s, r = −0,81.

## 2. Analiza danych Insta360 Ace Pro

### 2.1 Źródła i narzędzia

| Narzędzie | Rola | Licencja | Sposób użycia |
|---|---|---|---|
| AdrianEddy/telemetry-parser (`src/insta360`) | układ rekordów, tabela orientacji IMU, obrót obiektywu, reguły czasu | MIT OR Apache-2.0 | dołączony `.pyd` (przypięty build) do kontroli kamery i modelu; reguły przeniesione do NumPy w `src/telemetry_insta360.py` z atrybucją |
| ExifTool | niezależny odczyt (model, firmware, parametry obiektywu, surowe próbki IMU, Exposure) | Perl Artistic / GPL | wyłącznie narzędzie zewnętrzne do analizy, bez kodu w repo |
| ffprobe/ffmpeg (runtime projektu) | strumienie, rotacja, kolory, PTS/DTS, klatki | jak w runtime | analiza i weryfikacja eksportów |
| Gyroflow | interpretacja osi, offsetu IMU↔wideo i pierwszej klatki | GPL-3.0 | tylko lektura źródeł; brak importu i kopiowania kodu |
| ke4ukz/insvtool | — | nie weryfikowano | nieużyty (parser wystarczył) |

- Upstream telemetry-parser HEAD `0c14d5e` (2026-12-02) sprawdzony. Dodaje rekord 53 (SensorTemperature) i nazwę Editor dla rekordu 18.
- Żaden z tych rekordów nie występuje w klipie, a 18 nie jest kwaternionem. Moduł nie był aktualizowany ani przebudowywany.

### 2.2 Kontener MP4 (ffprobe / ExifTool)

| Pole | Wartość |
|---|---|
| Wideo | HEVC Main, 3840×2160, yuvj420p **full range**, BT.709/BT.709/BT.709, 29,97 fps (30000/1001), 44 201 klatek |
| Rotacja wyświetlania | display matrix −180° (mocowanie do góry nogami); metadane Insta `cam_posture` = 180 |
| Audio | AAC LC, 48 kHz, stereo |
| Czas | `creation_time` 2026-12-04 14:44:27 UTC, długość 1474,84 s |
| Ścieżka telemetrii | **brak** — dane są w trailerze na końcu pliku (ExifTool: atom `inst`, 53,6 MB) |

### 2.3 Trailer Insta360

- Stopka 72 B: magic `8db42d694ccc418790edff439fe026bf`, wersja 3, `extra_size` 53 636 436 B.
- Tabela rekordów (id 0) ma wpisy 10 B: id, format, rozmiar, offset.

| id | Rekord | Rozmiar [B] | Zawartość | Użycie |
|---|---|---|---|---|
| 1 | Metadata | 1 182 | protobuf ExtraMetadata | metadane, model, czas |
| 2 | Thumbnail | 688 168 | miniatura H.264 | — |
| 3 | Gyro | 29 524 480 | 1 476 224 × 20 B: u64 ts + 6×u16 (acc xyz, gyro xyz), surowe | **IMU** |
| 4 | Exposure | 707 776 | 44 236 × 16 B: u64 ts + f64 czas migawki [s] | **migawka** |
| 9 | AAAData | 2 121 648 | 44 201 × 48 B (1 na klatkę wideo); ISO z `luma_struct` | **ISO** |
| 10 | Anchors | 35 | znaczniki | — |
| 11 | AAASimulation | 11 227 054 | wewnętrzne dane AAA | — |
| 18 | Editor | 8 832 364 | stan edytora (nie kwaterniony) | — |
| 7 / 13 / 25 / 51 / 53 | GPS / Magnetic / Quaternion / OnlineQuaternion / SensorTemperature | **nie zapisane** | | |

W wypełnieniu trailera (offset 0x482f8aec0) znajduje się **zbłąkany rekord GoPro GPMF** z GPS z 2026-06-16. To stare dane z karty, nienależące do klipu. Dekoder go nie czyta, bo czyta wyłącznie rekordy z tabeli.

### 2.4 Metadane (protobuf, rekord 1) — odczytane rzeczywiste wartości

| Pole (tag) | Wartość | Znaczenie / użycie |
|---|---|---|
| camera_type (2) | Insta360 Ace Pro | model; zweryfikowany |
| fw_version (3) | v1.0.80_build1 | firmware |
| serial_number (1) | obecny | **nie odczytywany do GUI, cache ani raportu** |
| creation_time (7) | 20261204154427 | czas lokalny (CET) = 14:44:27 UTC, zgodny z MP4 |
| total_time (10) | 1474 | długość [s] |
| dimension (19) | 3840×2160 | rozdzielczość wyjściowa |
| frame_rate (20) | 30 | nominalnie (kontener 29,97) |
| window_crop_info (27) | 8064×6048 → 4032×3024 | warunek obrotu obiektywu IMU |
| first_frame_timestamp (24) | 3 633 920 µs | początek czasu IMU (t = 0 = pierwsza klatka) |
| gyro_timestamp (28) / is_has_gyro_timestamp (29) | 1,6 ms / true | korekta czasu IMU |
| rolling_shutter_time (25) | 28,34 ms | rolling shutter (informacyjnie) |
| gps_sources (35) | [] | brak źródła GPS |
| first_gps_timestamp (36) | 1796395467489 ms | 14:44:27,489 UTC, bez rekordów GPS |
| is_flowstate_online (42) / is_dewarp (43) | true / true | stabilizacja w kamerze włączona |
| cam_posture (46) | Rotate180 | zgodne z rotacją kontenera |
| fov_type (47) / gyro_type (51) / gamma_mode (22) / trigger_source (18) / hdr_state (15) | 3 / 1 / standard / 1 / brak | informacyjnie |
| offset_v3 (54) | 21 wartości; [6..8] = −0,446 / 0,029 / 90,248° | obrót IMU→obiektyw (yaw/pitch/roll) |
| is_raw_gyro (62) | true | surowe u16 |
| gyro_cfg_info (65) | acc ±32 g, gyro ±2000 dps | skale |

ExifTool odczytuje model, firmware i starszy wariant parametrów obiektywu (`… −0,425 0,031 90,288 …`). Pokazuje też surowe próbki IMU w skali ExifTool (raw/1000), np. pierwszą `Time Code 3495.348`, `Accelerometer −0.226 1.082 −0.265`. Pierwsza surowa próbka zgadza się 1:1 z dekoderem (−226, 1082, −265 przed obrotem obiektywu).

### 2.5 Dane zapisane, pochodne i niedostępne

| Dane | Status | Jednostka | Próbkowanie | Zakres czasu | Liczba |
|---|---|---|---|---|---|
| Żyroskop | **bezpośrednie** | deg/s (raw/16,384) → rad/s | 1000 Hz | −0,140 … 1475,825 s | 1 476 224 |
| Akcelerometr | **bezpośrednie** | g (raw/1024) → m/s² | 1000 Hz | jw. | 1 476 224 |
| Czas migawki | **bezpośrednie** | s (1/30,5 … 1/50, mediana 1/33,4) | 29,97 Hz | −0,148 … 1475,78 s | 44 236 |
| ISO | **bezpośrednie** (bity `luma_struct`) | ISO 853 … 1609 (mediana 1525) | 1 na klatkę wideo (zegar ms kamery z jitterem) | 0 … 1474,74 s | 44 201 |
| Model, firmware, czas startu, rotacja | **bezpośrednie** | — | — | — | — |
| Orientacja / Lean | **pochodne** (fuzja gyro+accel) | kwaternion; Lean w ° | 200 Hz fuzja, 50 Hz zapis | jw. | 73 811 |
| GPS, prędkość, wysokość, kurs | **niedostępne** (brak rekordu 7) | — | — | — | 0 |
| Temperatura | **niedostępne** | — | — | — | 0 |
| Magnetometr / kompas kamery | **niedostępne** | — | — | — | 0 |
| Kwaterniony kamery | **niedostępne** (FlowState działa w kamerze, ale nie zapisuje orientacji) | — | — | — | 0 |

Drgania: gyro do 909 dps i accel do 145 m/s² w szczytach (wibracje około 20 Hz). Średni wektor grawitacji w układzie parsera wynosi (−9,72; 0,18; −1,56) m/s², co pasuje do mocowania do góry nogami.

## 3. Integracja (zmienione pliki)

| Plik | Zmiana |
|---|---|
| `src/telemetry_insta360.py` (nowy) | detekcja po magic stopki; indeks z walidacją nagłówka każdego rekordu; dekoder protobuf; dekodery NumPy (IMU, Exposure, AAA ISO, GPS); rotacja z `tkhd`; osie wyświetlanego obrazu; fuzja orientacji; filtr regularnego zegara dla uszkodzonych rekordów |
| `src/telemetry_dji.py` | `detect_camera_telemetry` → `"insta360"`; `parse_dji_source` deleguje; cache `insta360_imu.npz` + `insta360_decoder` w tożsamości (tylko Insta360 — tożsamość DJI bez zmian); LazySampleList dla IMU; `camera_gps_abs` |
| `src/telemetry_imu.py` | `INSTA360_QUATERNION_FRAME`, `PREFERRED_ATTITUDE_FRAMES`; world-up +Z dla ramki Insta360 |
| `src/gui/telemetry_manager.py`, `src/ffmpeg/worker_cache.py`, `src/render_preparation.py` | Lean preferuje orientację z `PREFERRED_ATTITUDE_FRAMES` (DJI ac20x jak dotąd + Insta360); `camera_make` / `camera_model` |
| `src/gui/qt/_mixins/project_mixin.py` | ładowanie Insta360 tym samym workerem w tle co DJI, równolegle z wideo; etykiety „Analiza Insta360 …” |
| `src/gui/qt/mp4_inspector.py` | model i firmware z trailera; „model niezweryfikowany” dla innych modeli |
| `src/telemetry_resolver.py` | dostawca orientacji „Insta360” |
| `tests/test_insta360_telemetry.py` (nowy) | 18 testów na syntetycznych plikach (bez prywatnych nagrań) |

### 3.1 Najważniejsze decyzje

- **Dekoder własny w NumPy zamiast `telemetry()` + `normalized_imu()` parsera.** Wiązanie Pythona parsera buduje obiekt Pythona na każdą próbkę: worker potrzebował 9,5 s i 3,1 GB RSS.
  - Reguły przeniesiono 1:1. Wynik jest bit-zgodny na prawdziwym klipie:
    - IMU: max |Δt| = 2,3·10⁻¹³ s, |Δgyro| i |Δaccel| = 2,8·10⁻¹⁴, liczba próbek równa;
    - Exposure: Δ = 0;
    - ISO: Δ = 0.
  - Parser nadal potwierdza `camera` / `model`. Gdy parser zgłasza błąd, dekoder czyta wyłącznie poprawne rekordy.
- **Czytany jest tylko trailer**, przez seek od końca pliku: stopka 72 B, tabela, rekord metadanych około 1 KB, rekordy IMU, Exposure i AAA. Plik 19,4 GB nie jest ładowany do pamięci.
- **Osie** zweryfikowano na nagraniu na trzy sposoby: grawitacja, korelacja przepływu optycznego z ω, nachylenie drogi z FIT.
  - W układzie parsera +X wskazuje górę kodowanego obrazu, a obiektyw patrzy wzdłuż −Z.
  - Układ kanoniczny (+X prawo, +Y przód, +Z góra) liczony jest względem **wyświetlanego** obrazu, po rotacji MP4. Lean odpowiada więc temu, co widzi widz.
- **Lean**: filtr komplementarny (Mahony) na SO(3), 200 Hz.
  - Parametry: τ = 5 s, bramka |a| = 1 g ± 15 %, bramka obrotu wokół pionu 0,2 rad/s, Ki = Kp/30, statyczny bias z próbek spoczynku.
  - W zakręcie akcelerometr nie ściąga przechyłu do 0°.
  - Prędkość kątowa nigdy nie jest używana jako kąt.
  - Kalibracja Lean (calibration, zero_offset, oś, odwrócenie, wygładzanie) działa bez zmian.
  - Fizyczna kontrola na całej jeździe: Lean vs −atan(v·ω_up/g) daje r ≈ 0,93, nachylenie 0,92, RMS 1,25°. Dotychczasowy filtr 1D w stylu GoPro dawał r = 0,01.
- **Czas**: t = 0 to pierwsza klatka wideo (konwencja telemetry-parser).
  - Konwencja Gyroflow z offsetem około 148 ms nie została przyjęta.
  - Kotwica czasu to `creation_time` MP4. Czas lokalny Insta (CET) jest z nią zgodny.
- **Priorytety źródeł**: FIT → GPX → kamera.
  - Mapa, prędkość, dystans, wysokość i kompas pochodzą z FIT.
  - Ekspozycja, ISO i orientacja z kamery są niezależne od FIT.
  - GPS Insta360 (jeśli nagrany) trafia do `camera_gps_samples`, odseparowany od FIT/GPX, tak jak GPS DJI.
  - Nic nie jest zmyślane: temperatura kamery pokazuje `--°C`.

### 3.2 Zgodność modeli

| Model | Status |
|---|---|
| Insta360 Ace Pro (fw v1.0.80) | **zweryfikowany** na nagraniu |
| Ace, Ace Pro 2, GO 2/3/3S/Ultra, ONE R/RS, X3/X4/X5 | **NOT TESTED** — te same reguły parsera (tabela orientacji per model), oznaczenie „model niezweryfikowany” w GUI; brak materiału |
| 360° / stitching / reframing | poza zakresem (nie implementowano) |

## 4. Wyniki testów

### 4.1 Jednostkowe i regresje (krótkie, bez pełnego pytest)

| Zestaw | Wynik |
|---|---|
| `tests/test_insta360_telemetry.py` | **18 passed** (detekcja, metadane bez numeru seryjnego, rotacja tkhd 0/90/180/270, dekodery, porównanie z `.pyd` na pliku syntetycznym, uszkodzone trailery, rekord przecięty w środku, brak GPS, osie, fuzja (statyczny przechył, zakręt skoordynowany), znak Lean, cache) |
| DJI, GoPro i Lean (16 plików) + `test_video_orientation_governance` | **174 passed, 2 skipped, 11 failed** — te same 11 testów failuje na czystym `e75ed0e` (osobny worktree): `test_dji_action2_none_fix` ×7 (brak `ensure_telemetry_manager`), `test_gpmf_cache` ×3, `test_lean_ready_completion` ×1. **Istniejące wcześniej, nie powiązane.** |

### 4.2 Materiał rzeczywisty (F:\Insta)

| Test | Wynik |
|---|---|
| Wykrywanie po treści | Insta → `insta360`; DJI Action 6 → `dji_djmd`; GoPro GX020079 → `gopro_gpmf`; 31–52 ms |
| Inspektor MP4 | „Insta360 Ace Pro”, źródło „Insta360 trailer, firmware v1.0.80_build1”, 0,11 s |
| Ładowanie przez GUI (AppController) | gotowe w 6–23 s (mapa Esri: 332 kafelki dociągnięte przy pierwszym uruchomieniu); telemetria kamery z cache 0,5 s, Lean gotowy w tle (244 ms); bez osobnego okna przygotowania |
| Dostępne wskaźniki | EXP 1/33, ISO 1139, Lean, mapa/prędkość/dystans/wysokość/kadencja/HR z FIT; temperatura kamery `--°C` (brak danych) |
| Ponowne otwarcie z cache | HIT 0,40–0,46 s (`insta360_imu.npz`, 20,25 MB) |
| Lean vs obraz (pionowe krawędzie, Hough) | start klipu: średnio −14,8° obraz / −14,8° Lean (HUD −14,9°); jazda 900–960 s: r = 0,85, nachylenie 0,91; jazda 300–360 s: r = 0,42 (mało pionów); kontrola wizualna +14,6° i −11,1° zgodna co do kierunku |
| SmartSync IMU (auto) | **+8,415 s, pewność wysoka**, połowy +8,363 / +8,449 s, peak ratio 6,3, yaw_sign −1, 0,27–0,39 s; zgodne z niezależną analizą +8,35 s |
| Synchronizacja czasowa (auto) | offset 0,000 s z `creation_time` (zegar kamery około 8 s względem FIT — korekta przez SmartSync lub ręcznie) |
| Synchronizacja ręczna | `set_telemetry_sync(+8,415)`: strumienie FIT przesunięte o dokładnie −8,415 s w 31 ms, strumienie kamery bez zmian, powrót do 0 przywraca; ponowny SmartSync z tym priorem → +8,415 s |
| Uszkodzone dane (kopie z prawdziwego trailera) | nienaruszony → pełne dane; uszkodzony nagłówek Gyro → IMU 0, ISO/migawka zachowane, `has_useful_telemetry=False`; cięcie w Editor → Editor `valid=False`, reszta OK; **cięcie w środku Gyro** → przed poprawką 405 695 niemonotonicznych próbek i t do 1,8·10¹³ s, po poprawce tylko nienaruszona druga połowa (685 683 próbek, 790,2–1475,8 s); sama stopka / brak trailera → `Insta360TrailerError` / brak detekcji |
| MP4 bez metadanych Insta360 | GoPro i DJI wykrywane jak dotąd; cache DJI z 2026-11-27 nadal HIT (tożsamość bez zmian); `load_dji_telemetry` DJI Action 6: cache HIT 0,59 s, ramka `dji_ac20x_body_to_world_z_down` |

### 4.3 Eksporty (kanoniczny harness `tools/generic_d3d11_real_export.py`, layout `GX020079.layout.json`)

| Eksport | Kod | Klatki | Backend / enkoder / adapter | Obraz | Kolory | Rotacja | Audio (LIVE MUX) | PTS/DTS |
|---|---|---|---|---|---|---|---|---|
| Insta Generic D3D11, 120 kl. | 0 | 120/120 | generic_d3d11 / hevc_amf / AMD Radeon, fallback none | **poprawny**, HUD poprawny | yuvj420p pc BT.709 = źródło | −180 zachowana | AAC 187 pakietów, 3,99 s | monotoniczne |
| Insta AMD Native, 120 kl. | 0 (child exit 0, terminal complete) | 120/120 | amd / amd / AMD Radeon, fallback none | **FAIL — obraz odwrócony o 180°**, HUD prosto | yuv420p **tv**, bez primaries/matrix (źródło pc) | rot = 0, piksele nieobrócone | AAC 188 pakietów, 4,01 s | monotoniczne |
| Kontrola AMD: DJI 8-bit SDR rot 180 (bez Insta, bez FIT) | 0 | 120 | amd | **również odwrócony** | tv (źródło tv) | rot = 0 | — | — |
| Kontrola AMD: GoPro 10-bit HLG rot 180 | 0 | 120 | amd | poprawny (piksele obrócone) | HLG full zachowane | rot = 0 | — | — |
| Regresja GoPro Generic, 60 kl. (GX020079 + FIT) | 0 | 60/60 | generic_d3d11 / amf_native, fallback none | poprawny, Lean z IMU | HLG Main10 | −180 zachowana | AAC 93 pakiety | — |

**Wniosek AMD Native.** Defekt dotyczy źródeł 8-bit SDR z obrotem 180°: DLL dostaje `telem_amd_set_source_rotation(180)`, ale piksele wychodzą nieobrócone, a kontener ma rot = 0. Odtworzony na klipie DJI bez kodu Insta360. Zmienione pliki nie dotykają ścieżki rotacji ani eksportera AMD. Naprawa wymaga zmian w AMD Native/DLL, czyli poza zakresem („nie zmieniaj silników kodowania”). Zalecane osobne zadanie. Nie uruchamiano tej kontroli na czystym `e75ed0e` (NOT PROVEN, że identycznie). Mapowanie full→limited w AMD dla yuvj420p także wymaga osobnej weryfikacji kolorów.

## 5. Wydajność (parsowanie i pamięć)

| Ścieżka | Czas | Pamięć |
|---|---|---|
| Worker, poprzednia wersja (parser `telemetry()` + `normalized_imu()`) | 9,5 s | szczyt RSS **3,1 GB** |
| Worker, dekoder NumPy (zimny cache) | **2,1 s** (indeks 0,7 ms, Parser init 128 ms, dekodowanie 127 ms, konwersja 186 ms, fuzja 738 ms, zapis NPZ 630 ms) | szczyt RSS **390 MiB** |
| Odczyt z cache (load_dji_telemetry) | 0,40–0,46 s | +56 MiB przy pierwszym, +8 MiB przy kolejnym |
| Sam dekoder w procesie | 0,13–0,18 s | +99 MiB |
| Inspektor MP4 (model/firmware) | 0,11 s | pomijalna |
| Eksport Generic 120 kl. (dla porządku, nie benchmark) | pipeline 30,4 fps, real 17,0 fps, wall 8,9 s | — |
| Eksport AMD 120 kl. (dla porządku) | real 23,3 fps, wall 10,4 s | — |

Zmiana układu nie powoduje ponownego parsowania: Lean przelicza się z kwaternionów w cache, a parametry layoutu nie wchodzą do tożsamości cache.

## 6. Ograniczenia

1. AMD Native: obraz 8-bit SDR z obrotem 180° jest odwrócony (defekt istniejący, osobne zadanie). Kolory full→limited bez tagów matrix/primaries do weryfikacji.
2. Przesunięcie IMU↔wideo z dokładnością poniżej klatki: NOT PROVEN, bo FlowState w kamerze stabilizuje obraz. Przyjęto t = 0 = pierwsza klatka (parser).
3. GPS Insta360: NOT TESTED (brak materiału z GPS). Dekoder i filtr (fix 'A', zakresy, 0/0, czas 2000–2100) są tylko pod testem syntetycznym. GPS kamery nie zasila mapy ani prędkości, zgodnie z polityką DJI.
4. Rotacje 90/270°: tylko test syntetyczny tkhd + reguła osi, bez nagrania.
5. Modele inne niż Ace Pro: NOT TESTED.
6. Yaw z fuzji jest względny (brak magnetometru). Kompas pochodzi z FIT.
7. Czas ISO opiera się na milisekundowym zegarze AAA kamery z jitterem rzędu ±10 ms. Nieistotne dla wskaźnika tekstowego.
8. Preflight miejsca na dysku szacuje rozmiar dla całego klipu (10,3 GB), mimo limitu 120 klatek. Eksporty testowe zapisano więc na F:. Zachowanie istniejące, niezmieniane.
9. Folder tymczasowy `F:\_SportCamHUD_P10_58C_tmp` (250 MB: eksporty testowe i kopie kontrolne) **nie został usunięty**, bo usunięcie zablokowała kontrola bezpieczeństwa. Do ręcznego usunięcia.

## 7. Ryzyko regresji

- DJI: niskie. Tożsamość cache bez zmian (potwierdzone HIT starego cache). Detekcja Insta360 działa tylko gdy `_classify_streams` nic nie rozpoznał.
- GoPro: niskie. Ścieżka GPMF nie jest zmieniona, a eksport regresyjny Generic przeszedł.
- Lean: predykat ramki rozszerzony z jednej wartości na zbiór. Zachowanie DJI jest identyczne.
- Koszt: każde wywołanie `_cache_path` / `_identity` czyta dodatkowo 72 B stopki.

## 8. Commit

- `d3cc5cb` — „P10.58C: Insta360 camera telemetry (Ace Pro verified)”, push `e75ed0e..d3cc5cb` na `origin/main`.
- 10 plików: 8 zmienionych w `src/` oraz nowe `src/telemetry_insta360.py` i `tests/test_insta360_telemetry.py`.
- Bez nagrań, FIT, GPS, numerów seryjnych i prywatnych ścieżek.
- Nie zmieniano: enkoderów, VBR/QP, LIVE MUX (brak plików pośrednich audio), AutoUpdate, MSIX, `def_layout.json`. Nie budowano EXE/ZIP/MSIX.

## 9. Status końcowy

| Kryterium | Status |
|---|---|
| Wykrywanie po treści, model, firmware, czas | PASS |
| IMU, ekspozycja, ISO (zgodność z parserem) | PASS |
| Lean (kierunek i synchronizacja z obrazem) | PASS (Ace Pro, rotacja 180) |
| Synchronizacja FIT auto (SmartSync) i ręczna | PASS |
| Cache, ponowne otwarcie, wydajność, pamięć | PASS |
| Uszkodzone i niepełne dane, MP4 bez Insta360 | PASS |
| Eksport Generic D3D11 120 kl. | PASS |
| Eksport AMD Native 120 kl. | **FAIL** (defekt istniejący AMD 8-bit SDR rot 180, poza zakresem) |
| GPS Insta360, rotacje 90/270, inne modele | NOT TESTED |
| **Całość** | **PARTIAL** |
