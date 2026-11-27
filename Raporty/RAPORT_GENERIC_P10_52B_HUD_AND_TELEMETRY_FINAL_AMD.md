# P10.52B — HUD i telemetria na AMD: dokończenie (Ryzen 7 7730U, Radeon iGPU)

**STATUS: PASS** (z ograniczeniami w sekcji 8)  
Gałąź `main`: `6bf9dec` → **`68ef4dc`** (2 commity: `5d0ea4c` kod, `68ef4dc` dystrybucja DLL).  
Kontynuacja przerwanego P10.52 (raport częściowy `RAPORT_GENERIC_P10_52_HUD_AND_TELEMETRY_FIX_AMD.md`).

## 1. Stan wejściowy i zabezpieczenie

- Working tree na `6bf9dec` z niezacommitowanymi poprawkami P10.52 (7 plików). Przed kontynuacją zapisano patch
  (`p10_52_working_tree.patch`, SHA-256 `e28f4a0c…`, sprawdzony `git apply --check -R`) w niezależnym backupie
  zadania w `%USERPROFILE%\Backups\`. Bez reset/clean/stash pop; stanowiska nie aktualizowano ponownie.
- Zachowane poprawki P10.52: segmenty baterii, SOLAR, `°C`, sygnatura cache wskaźników, panel gauge.
- Runtime: Python 3.14.7 + tzdata, natywny parser GPMF `befea03c…` (P10.51).

## 2. Lean — `calibration` i `zero_offset` (wszystkie ścieżki)

| Ścieżka | Przed | Po |
|---|---|---|
| Pillow (podgląd, CPU, Generic, AMD, Intel) | P10.52: `roll + calibration − zero_offset` | bez zmian, przez wspólne `lean_effective_offset()` |
| NVIDIA Native (shader `angle = roll + style.calibration`) | `style.calibration = calibration` lub (alias) `zero_offset` → **dodawany** | `style.calibration = lean_effective_offset(cfg)` = `calibration − zero_offset` |

Jedna zasada dla wszystkich backendów, bez przebudowy DLL NVIDIA (zmiana tylko w marshallingu Python).
Zgodność starszych layoutów: layouty GUI mają `calibration` i `zero_offset=0` (wynik bez zmian); layouty
legacy z samym `zero_offset` odzyskują udokumentowane znaczenie („odczyt, który ma pokazywać 0°”, tak jak
docstring modułu i diagnostyka `telemetry_imu`).

**Zmiana asercji testowej** (`test_layout_ownership_and_lean_calibration.py`, 3 linie): ten test definiował
`zero_offset` jako alias dodawany, a `test_lean_imu_contract::test_zero_offset_subtracts` — jako odejmowany.
Kontrakty były sprzeczne (jeden z testów musiał zawodzić). Rozstrzygnięto na rzecz udokumentowanej semantyki
i dodano test `test_lean_offset_unified.py` (24 przypadki: Pillow == lustro shadera NVIDIA, layouty legacy/GUI,
wartości nieparsowalne).

## 3. Kolorystyka AMD Native — potwierdzona przyczyna

**Hipoteza BT.709/BT.2020 w D3D11 VideoProcessor: odrzucona.** W trybie `HLG_PRESERVE` VideoProcessor nie
miesza HUD. HUD nakłada shader `kHlgHudHlsl` (`native/d3d11_amf_pipeline/src/d3d11_vp_pipeline.cpp`), który
traktował RGB HUD jako SDR i wykonywał pełną konwersję BT.2408: BT.1886 → 203 cd/m² → BT.709→BT.2020 →
odwrotny OOTF HLG (Lw 1000) → OETF HLG. Wszystkie pozostałe ścieżki (CPU: FFmpeg `overlay=format=yuv420p10`,
Generic D3D11: macierz BT.2020, NVIDIA: overlay yuva) zapisują RGB HUD bezpośrednio jako wartości kodowe HLG.

Model shadera przewiduje dla bieli Y=767 i dla czerwieni R'G'B'=(181,68,33); zmierzono 761,5 i (179,68,32)
— zgodność potwierdza przyczynę. Sygnał jest kolorymetrycznie „czerwony” tylko po pełnym mapowaniu HLG→SDR;
w każdym podglądzie bez niego (i w porównaniu z Pillow/Generic) czerwień = pomarańcz, a biel = 75%.

Pomiary (klatka 30, piksele wnętrza elementów z alfa 255, dekodowanie BT.2020 full, 8-bit):

| Element | Pillow RGB | Generic | AMD przed (`bbca75fb`) | AMD po (`87ecec85`) |
|---|---|---|---|---|
| Czerwień (wskazówka, trasa, HR) | 255,0,4 | 253,1,5 | **179,68,32** | 253,0,6 |
| Biel | 255,255,255 | 252,253,252 | **189,190,189** | 252,253,252 |
| Żółć | 255,219,85 | 255,220,86 | 183,177,94 | 254,221,87 |
| Pomarańcz | 255,98,14 | 255,99,14 | 183,102,42 | 255,98,13 |
| Zieleń (layout testowy, gradient baterii) | — | 1,184,72 | — | 2,182,74 |
| Błękit (layout testowy) | — | 1,87,167 | — | 0,87,169 |
| Półprzezroczyste (alfa 40–215), \|Y\| względem Generic | — | — | MAE 77,4 kodu (10-bit) | **MAE 8,7** |

- Macierz: BT.2020 NCL (Kr 0,2627, Kb 0,0593) jak w Generic; zakres: zachowany zakres źródła (full);
  alfa: proste (straight) alfa na sygnale zakodowanym, bez zmian; transfer: HUD = wartości kodowe HLG.
- **Obraz filmu bez zmian:** obszar bez HUD, AMD przed vs po — bias Y −0,04, U +0,03, V +0,01 kodu;
  MAE do Generic identyczne (13,34 przed i po) — różnice to szum kompresji.
- **SDR (HLG→SDR tone-map):** stara vs nowa DLL — klatka 30 bit-identyczna (0 różnych pikseli).
- Poprzedni model pozostaje dostępny: `AMD_HLG_HUD_MODE=bt2408` (zweryfikowane: odtwarza 179,68,32 / 761,5).
- Globalnej kolorystyki nie zmieniano; GPU HUD RC1/RC2 nie integrowano.

## 4. Przebudowa i dystrybucja AMD Native DLL

- Źródła HEAD odtwarzały identyfikator wysłanej DLL (`srcb6326040a87e`), więc przebudowa z HEAD + poprawka jest
  spójna. Build: MSVC 2022 BuildTools, CMake Release (cel `telem_amd_native`), poza repozytorium.
- Nowa DLL: SHA-256 `87ecec8505a11acc02c4a4b680919c1bdf5fcb337a109b4c37b1262669625ebd`, 299 008 B,
  build id `telem-amd-native/1.0.0+6bf9decabdc7.src1cfa47f0e26f`; źródła zacommitowane w `5d0ea4c` dają ten sam
  hash źródeł. 88 eksportów i lista importów identyczne jak w `bbca75fb` (ABI 9).
- Wydanie GitHub **`amd-native-1cfa47f0e26f`**, zasób `telem-amd-native-win-x64.zip` (126 283 B, SHA-256
  `938a72ba…`, format jednoplikowy jak `gpmf-native-2b4d693`, `source_commit` 5d0ea4c).
- `runtime/runtime_manifest.json` (SHA, rozmiar, URL, `source_commit`) i `tools/build_portable_release.py`
  zaktualizowane. `provision_runtime.py --check`: OK; czyste drzewo: pakiet z katalogu lokalnego i **pobranie
  z GitHub** → `87ecec85…` (PASS).
- Poprzednia DLL `bbca75fb` zachowana: wydanie `runtime-p10-48`, kopia w backupie zadania oraz lokalnie
  `runtime/amd/bin/telem_amd_native.dll.bak_bbca75fb_before_p10_52b` (nieśledzona).

## 5. Telemetria — źródła per parametr

Sonda na kontrolerze aplikacji (GX020079, wartości przy +20 s; GPX pochodny z kanonicznego FIT — ta sama
aktywność, czas wyrównany jak FIT; GPX niekompletny: druga połowa trasy, bez wysokości; FIT niekompletny:
w pamięci usunięte pola prędkości i wysokości):

| Scenariusz | prędkość | wysokość | dystans | kurs (heading) | temperatura kamery |
|---|---|---|---|---|---|
| tylko GPMF | GPMF | GPMF | GPMF | GPMF (378 próbek) | GPMF |
| FIT + GPMF | FIT | FIT | FIT | FIT | GPMF |
| GPX + GPMF | GPX | GPX | GPX | GPX | GPMF |
| FIT niekompletny + GPMF | **GPMF** (fallback) | FIT | FIT | FIT | GPMF |
| GPX niekompletny + GPMF | GPX | **GPMF** (brak wysokości) | GPX | GPX | GPMF |

Temperatura otoczenia (`atemp`) pochodzi z FIT/GPX i nie jest mieszana z temperaturą kamery (GPMF).

**Znalezione i naprawione błędy:**
1. `resolve_samples_from_sources(..., "auto")` miał kolejność FIT → GPMF → GPX (dystans „auto” zawsze GPMF),
   niezgodną z warstwą dostępności (FIT → GPX → GPMF). Wyrównano; test `test_resolver_auto_priority.py`.
2. **Tylko GPMF — brak wartości dystansu i średnia prędkość 0,0 km/h** (Generic i AMD). Przygotowane kolumny HUD
   (`telemetry_precompute`) liczyły fallback tylko dla `speed_*/dist_*/alt_*`; `fit_distance_text` dostawał pustą
   kolumnę FIT, mimo że dostępność wybierała GPMF (skala z GPMF była, wartości i markera nie). Średnia prędkość
   brała źródło dystansu z surowej konfiguracji (`fit`). Po poprawce: „0.0 KM” z markerem, średnia 16,0 km/h.

Zachowane: DST/strefa czasu, kotwice czasowe rozdziałów GoPro (natywny i Python: `2026-08-05 04:55:50.739`
na pliku kanonicznym), priorytet GPS mapy (`map_gps_priority` PASS; mapa z GPMF w trybie tylko GPMF).

## 6. Walidacja — cztery eksporty 120 klatek (kanoniczny `tools/generic_d3d11_real_export.py`)

Para kanoniczna GX020079.MP4 + GX020079.fit (BENCHMARKS.md), layout projektu użytkownika, Python 3.14.

| Eksport | RC | Klatki | Format | Audio (LIVE MUX) | Backend / enkoder | Fallback | FPS |
|---|---|---|---|---|---|---|---|
| Generic AMD, FIT+GPMF | 0 | 120/120 | HEVC Main10 HLG, displaymatrix −180 | AAC copy 187 | generic_d3d11 / amf_native | none | steady 28,3 |
| Generic AMD, tylko GPMF | 0 | 120/120 | jw. | AAC copy 187 | generic_d3d11 / amf_native | none | steady 33,0 |
| AMD Native, FIT+GPMF | 0 | 120/120 | HEVC Main10 HLG, obrót wypalony | AAC live_mux=yes 188 | amd / AMF (P010) | none | 18,4 |
| AMD Native, tylko GPMF | 0 | 120/120 | jw. | AAC live_mux=yes 188 | amd / AMF | none | 20,9 |

- Pełne dekodowanie: 0 błędów (4/4). Brak plików audio pośrednich. 0 procesów python/ffmpeg po testach
  (2 osierocone procesy potomne mojej sondy diagnostycznej zostały zamknięte).
- VBR: AMD `rc=VBR target 40 / peak 60 Mb/s`, Generic `PEAK_CONSTRAINED_VBR 40/50 Mb/s`; rozkład pakietów
  zmienny (np. AMD min 99 kB / mediana 122 kB / max 1,33 MB).
- Parytet HUD Generic ↔ AMD (klatka 59/60): czerwień, biel, żółć — różnica ≤ 1 kod 8-bit (FIT+GPMF); ≤ 6 kodów
  dla małej próbki żółci w trybie GPMF (kompresja). Kompletność: identyczny zestaw wskaźników w obu backendach;
  w trybie tylko GPMF wskaźniki wyłącznie FIT (HR, kadencja, moc, SOLAR, bateria Garmin, bateria GoPro z FIT)
  są ukryte, a prędkość, wysokość, dystans, mapa, Lean, ISO/EXP i temperatura kamery działają z GPMF.
- Podgląd podczas eksportu: `preview_first.bgra` zapisany we wszystkich 4 przebiegach.
- **Wydajność AMD Native A/B** (120 kl., FIT+GPMF, te same warunki): stara DLL 21,76 fps, nowa 21,73 fps —
  bez regresji (pojedyncza próba).
- **Temperatura `decimals=0`** (kopia layoutu i MP4 w katalogu tymczasowym, pliki użytkownika nietknięte):
  „GP: 38°C” w eksporcie Generic, AMD Native i w podglądzie GUI.

Testy jednostkowe (ukierunkowane, 52 pliki): **617 PASS, 26 SKIP, 5 FAIL** — wszystkie 5 identyczne jak na
`6bf9dec` przed zmianami: `test_chart_schema_has_no_dead_fields`, `etap8q::none_visibility` (goły `None`,
ścieżka niewystępująca w produkcji), 3× `test_solar_bar_title_clean` (oczekują tytułu na górze przy
`label_offset_y=50` w `def_layout.json`). W tym `source_resolver`, `map_gps_priority`, `timezone_dst`,
`gpmf_chapter_time` (65 PASS; testy na nagraniach pominięte, bo szukają `Video/` w repo — tę samą weryfikację
wykonano ręcznie na pliku kanonicznym: PASS). Osobno: `test_prepare_on_load_contract` 1 FAIL — identyczny na HEAD
(ścieżka Intel, przedistniejący).

## 7. Przed / po — podsumowanie

| Problem | Przed | Po |
|---|---|---|
| Czerwień HUD AMD Native | pomarańczowa (179,68,32) | czerwona (253,0,6) = Generic |
| Biel HUD AMD Native | 75% (189) | 100% (252) |
| Lean `zero_offset` | znak różny niż dokumentacja; NVIDIA ≠ reszta | jedna reguła wszędzie |
| Tylko GPMF: dystans | brak wartości/markera | „0.0 KM” + marker |
| Tylko GPMF: średnia prędkość | 0,0 km/h | 16,0 km/h |
| Resolver `auto` | FIT → GPMF → GPX | FIT → GPX → GPMF |
| SDR AMD | — | bit-identyczny |
| FPS AMD Native | 21,76 | 21,73 |

## 8. Ograniczenia i ryzyka

- NVIDIA Native i Intel: zmiana Lean w NVIDIA to wyłącznie marshalling Python — **NOT TESTED** na sprzęcie
  (brak GPU NVIDIA/Intel). Intel korzysta ze wspólnego Pillow.
- Kompas: w layoucie projektu nie ma widżetu kompasu; działanie z GPMF potwierdzone na poziomie danych
  (heading 378 próbek, wartość przy +20 s), nie wizualnie.
- Wysokość GPMF (≈39–41 m) różni się od FIT (≈74 m) o stałe ~33 m — różnica źródeł (GPS vs barometr/MSL),
  nie korygowana; **NOT PROVEN** jako błąd.
- `tools/generic_d3d11_real_export.py --layout` jest po cichu nadpisywany layoutem projektu leżącym obok MP4
  (obejście: kopia MP4 w katalogu tymczasowym). Nie zmieniano harnessu.
- Ghosting brakujących wartości: nie odtworzono (Pillow 0 px; eksporty bez artefaktów).
- Zmiana kolorów HUD AMD w HLG jest widoczna dla użytkowników — zgodna z Pillow/Generic/CPU/NVIDIA; poprzedni
  wygląd dostępny przez `AMD_HLG_HUD_MODE=bt2408`.
- `zero_offset` w starych layoutach zmienia znak (zgodnie z dokumentacją); layouty GUI bez zmian.

## 9. Synchronizator raportów

Synchronizator opisany w `Raporty/README.md` (dwukierunkowy, co 5 min) **nie jest skonfigurowany** na tym
stanowisku: brak zadania harmonogramu, checkout `reports` był 1 commit za `origin/reports`, raporty P10.47–P10.52
nieśledzone. Raport opublikowano ręcznie (commit na `origin/reports` bez zmiany lokalnego checkoutu i bez force
push). Konfiguracja automatu wymaga osobnej zgody (trwała zmiana systemu).

## 10. Zmienione pliki

`native/d3d11_amf_pipeline/src/d3d11_vp_pipeline.cpp`, `src/indicators/{bar,compositor,lean,widget_cache}.py`,
`src/gui/qt/models.py`, `src/gui/qt/widgets/property_editor.py`, `src/ffmpeg/nvidia_native_exporter.py`,
`src/telemetry_precompute.py`, `src/telemetry_resolver.py`, `runtime/runtime_manifest.json`,
`tools/build_portable_release.py`, testy: `test_layout_ownership_and_lean_calibration.py` (3 asercje),
nowe `test_lean_offset_unified.py`, `test_resolver_auto_priority.py`.
`def_layout.json`, layout projektu i pliki MP4/FIT nie zostały zmienione.
