# RAPORT P8 — integracja Core Temp i końcowa walidacja poprawek (CPU 180°, podgląd Generic)

**Data:** 2026-11-13
**Repozytorium:** `C:\_DEV\SportCamHUD-generic`, branch `main`, HEAD `e8d1fe5` (bez commit/push; zastane zmiany robocze zachowane)
**Maszyna:** AMD Ryzen 7 7730U (Cezanne), AMD Radeon Graphics, Windows 11 26300, Core Temp 1.21 (uruchomiony przez użytkownika)
**Proces testowy:** zwykły użytkownik (`IsUserAnAdmin() = False`) — sesja nie miała i nie żądała uprawnień administratora
**Dowody:** `Raporty/CORETEMP_FINAL_GUI_VALIDATION/` (JSON-y wyników, zrzuty, skrypty sond)

Lokalizacja raportu: zgodnie z bezwzględną zasadą z `AGENTS.md` §14 raport jest tylko w `Raporty/` (nie w katalogu głównym).

---

## 1. Podsumowanie

| Obszar | Wynik |
|---|---|
| Odczyt mocy z `CoreTempMappingObjectEx` (rzeczywisty Core Temp) | **PASS** |
| Zgodność z wartością w oknie Core Temp | **PASS** (25/25 próbek) |
| GUI bez uprawnień administratora: brak jakichkolwiek informacji o mocy CPU | **PASS** (rzeczywisty eksport GUI) |
| GUI jako administrator: moc bieżąca/średnia/max/Wh | **PASS dla bramki symulowanej**, rzeczywiste uruchomienie z podniesionymi uprawnieniami **NOT TESTED** |
| Ukrycie pola przy braku odczytu (bez „Moc: niedostępne”) | **PASS** (GUI realne bez admina + testy jednostkowe) |
| Zamknięcie i ponowne uruchomienie Core Temp w trakcie eksportu | **NOT TESTED na żywo** (tylko mock) |
| Orientacja CPU 180° na `D:\GoPro\GX010370.MP4`, bez wycięć i z wycięciami | **PASS** — kod P0 bez zmian |
| Odtwarzanie w odtwarzaczu | **PASS** w Qt Multimedia (QMediaPlayer); MPC-HC/VLC/WMP **NOT TESTED** (dostęp do MPC-HC odrzucony) |
| Generic: 120+ aktualizacji GPU preview bez migotania, bez `CpuPreviewTap` | **PASS** (365 aktualizacji) |
| Generic: prawidłowy czarny obraz nie jest odrzucany | **FAIL przed poprawką → PASS po poprawce** (zmiana w DLL) |
| Generic: wpływ preview na FPS i identyczność MP4 | **PASS** (−2,0% FPS; strumień wideo bitowo identyczny) |
| Regresja (pytest + smoke AMD Native) | **PASS** (141 passed; AMD smoke OK) |

---

## 2. Core Temp — implementacja

Plik: `src/monitoring/cpu_power_monitor.py`.

- Struktura `CoreTempSharedDataEx` (ctypes, `_pack_ = 4`) wg oficjalnej dokumentacji SDK
  (`https://www.alcpu.com/CoreTemp/developers.html`: kolejność pól, „4 Byte alignment”, `uiStructVersion = 2`).
  Rozmiar 4740 B, offsety: `uiCoreCnt` 1536, `fTemp` 1544, `sCPUName` 2584, `ucPowerSupported` 2687,
  `uiStructVersion` 2688, `uiTdp` 2692, `fPower` 3204, `fMultipliers` 3716 (sprawdzane testem i `assert`).
- Mapowanie `CoreTempMappingObjectEx` otwierane w przestrzeni nazw sesji (bez `Global\` — sprawdzone:
  `Global\CoreTempMappingObjectEx` nie istnieje), tylko do odczytu (`FILE_MAP_READ`).
  Brak dostępu do MSR, brak sterownika, brak instalacji czegokolwiek.
- Walidacja przed przyjęciem odczytu: `uiStructVersion >= 2`, `ucPowerSupported == 1`, `uiCPUCnt == 1`,
  `1 <= uiCoreCnt <= 256`, `fPower[0]` skończone i w (0, 1000) W, `fPower[1..127] == 0`.
- **Semantyka `fPower[]`:** dokumentacja SDK jej nie opisuje (jedynie „ważne, gdy `ucPowerSupported`”).
  Ustalono empirycznie: na tej maszynie wypełniony jest wyłącznie `fPower[0]` i jest on równy pierwszemu polu
  wiersza „Moc:” w oknie Core Temp, czyli mocy pakietu (Package = rdzenie + uncore; `Changes.txt` Core Temp:
  „Package Power reading for AMD Zen based CPUs”). Kod **nie zakłada**, że każdy wpis to Package: gdy
  niezerowych wpisów jest więcej lub procesorów fizycznych więcej niż jeden, odczyt jest odrzucany jako
  niejednoznaczny (diagnostyka w logu), a monitor próbuje kolejnych źródeł.
- **TDP:** `uiTdp[]` nie jest używane. Na tej maszynie `ucTdpSupported = 0`, `uiTdp[0] = 0`, pole „TDP:” w oknie puste.
- **Jednostki:** waty (float), potwierdzone porównaniem z oknem („8.0W”).
- **Brak danych:** brak mapowania, za mała sekcja, `fPower[0] == 0`/NaN/ujemne → `RuntimeError` z przyczyną.
- **Zamknięcie/restart Core Temp:** uchwyt i widok są otwierane i zamykane przy każdym odczycie, więc po zamknięciu
  Core Temp obiekt znika (odczyt = błąd → pętla ponawiania co 2 s), a po ponownym uruchomieniu jest podejmowany
  bez restartu aplikacji; dotychczasowa energia/max zostają. Struktura nie ma znacznika czasu, więc dodano wykrywanie
  zawieszonego wydawcy: bajtowo identyczna migawka przez > 30 s = „dane nie są odświeżane”.
- Kolejność źródeł: Core Temp → HWiNFO SM2 → LibreHardwareMonitor → OpenHardwareMonitor (trzy ostatnie bez zmian).

### 2.1. Rzeczywisty odczyt i zgodność z oknem Core Temp

Sonda `ct_ui.py`: co 1 s produkcyjna funkcja `coretemp_package_power()` oraz tekst kontrolek okna Core Temp
(`WM_GETTEXT`, wiersz „Moc:” — pola: Package / rdzenie / uncore).

```text
11:55:11 shm=6.803 W  | UI:  6.8W /  5.6W /  1.2W
11:55:12 shm=7.978 W  | UI:  8.0W /  1.9W /  6.0W
11:55:17 shm=6.936 W  | UI:  6.9W /  2.0W /  4.9W
11:55:20 shm=22.704 W | UI: 22.7W /  3.7W / 19.0W
11:55:21 shm=22.288 W | UI: 22.3W / 12.8W /  9.5W
11:55:32 shm=6.950 W  | UI:  6.9W /  2.0W /  5.0W
```

25/25 próbek: `fPower[0]` zaokrąglone do 0,1 W = pierwsze pole „Moc:” (Package). Zakres w próbie 6,8–22,7 W;
w spoczynku ~6,9–7,2 W (zgodne z wartością 6,9 W podaną w zadaniu). Wartość nie pokrywa się z polem rdzeni ani uncore.

### 2.2. Pomiar podczas rzeczywistego eksportu CPU (GX010370, 4K, 5476 klatek, libx265)

| Pomiar | Źródło | Średnia | Maks. | Energia | Próbki / czas |
|---|---|---:|---:|---:|---|
| Monitor w GUI (interwał 2 s) | Core Temp CPU Package Power | **29,9 W** | 35,2 W | **9,064 Wh** | 544 / 18:10 |
| Niezależny proces (interwał 1 s, okno dłuższe o ładowanie/zamykanie) | Core Temp CPU Package Power | 29,8 W | 35,7 W | 9,196 Wh | 1102 / 1109 s |

Kontrola spójności: 29,9 W × 1090 s / 3600 = 9,05 Wh.

---

## 3. Uprawnienia i zachowanie GUI

Zmiany:

- `CpuPowerMonitor(enabled=None)`: domyślnie `enabled = IsUserAnAdmin()`. Bez uprawnień wątek nie startuje, żadne
  źródło nie jest odpytywane, a do logu trafia jedna linia
  `[CPU POWER] Pomiar mocy CPU pominięty: aplikacja nie działa jako administrator`.
  Program nie żąda elewacji i nie restartuje się (brak `runas`/manifestu — nic takiego nie dodano).
- `power_stats.format_power`: dla źródeł „… CPU Package Power” brak pomiaru daje pusty tekst (pole ukryte);
  po rozłączeniu sensora pokazywane są zachowane wartości (bez słowa „niedostępne”). Źródła GPU
  (ADLX/NVML/Intel) — zachowanie bez zmian.
- `render_tab.py` (okno „Eksport zakończony”) i `export_log.py`: pusta linia mocy nie jest dopisywana;
  „Power Diagnostic” z przyczyną pozostaje w logu technicznym.

Wyniki w rzeczywistym oknie aplikacji (sonda `gui_probe.py`, prawdziwy `MainWindow`, przycisk Render):

| Scenariusz | Pasek stanu (próbki co 1 s) | Okno końcowe | Log |
|---|---|---|---|
| Zwykłe uruchomienie, eksport CPU z wycięciami | 0/100 próbek zawiera „Moc”, 0 zawiera „niedost…”; tooltip pusty | bez linii mocy | `Power Diagnostic: Pomiar mocy CPU pominięty…` |
| Bramka administratora wymuszona (`is_elevated → True`, odczyty Core Temp prawdziwe), eksport CPU pełny | 1079/1079 próbek z mocą, np. `Moc (Core Temp CPU Package Power): ostatnia 30.6 W, średnia 30.3 W, maksymalna 35.2 W, energia 4.582 Wh` | `Moc (Core Temp CPU Package Power): ostatnia 28.9 W, średnia 29.9 W, maksymalna 35.2 W, energia 9.064 Wh` | ta sama linia w podsumowaniu sesji |

Po zakończeniu eksportu wynik zostaje: etykieta `Moc: 28.9 W, śr 29.9 W, max 35.2 W, 9.064 Wh`, tooltip z pełnym opisem,
`_last_power_snapshot` (samples=544). Zapis do podsumowania kolejki korzysta z tej samej, niezmienionej ścieżki
(`_final_power_snapshot` → pola `power_*` zadania); **eksport przez kolejkę nie był w tej sesji uruchamiany — NOT TESTED**.

**NOT TESTED:** rzeczywiste uruchomienie SportCamHUD „jako administrator”. Sesja działała bez podniesionych
uprawnień i nie wolno jej ich podnosić; jedyną różnicą względem scenariusza symulowanego jest wynik `IsUserAnAdmin()`.
Uwaga techniczna: pamięć Core Temp czyta się też z procesu zwykłego użytkownika — ukrycie mocy bez admina jest
decyzją produktu z zadania, nie ograniczeniem technicznym.

---

## 4. Orientacja CPU 180° — `D:\GoPro\GX010370.MP4`

Źródło: HEVC Main 10 3840×2160, 29,97 fps, 182,7 s, Display Matrix −180°. Bez FIT (HUD z GPMF; nie dobierano FIT
— zgodnie z zasadą niezgadywania par). Eksport przez prawdziwe GUI, encoder `cpu`, podgląd włączony.

| Przypadek | Klatki | Czas / FPS | `[ROTATION CONTRACT]` | ffprobe | Niezależny parser `tkhd` |
|---|---:|---|---|---|---|
| Bez wycięć | 5476 | 18:11 / 5,0 | effective=180 noautorotate=True physical=0 required=180 actual=−180 | rotation −180 | `[-1 0 0 -1]`, tx,ty=(3840,2160) → 180° |
| Wycięcia [4–60 s], [64–178 s] | 381 (12,71 s; audio 12,71 s) | 01:40 / 3,8 | jw. | rotation −180 | jw. |

`tkhd.py` to własny czytnik ISO-BMFF (bez FFmpeg i bez kodu projektu); macierz wyjścia jest identyczna z macierzą źródła.

Obraz:

- `cuts_compare.png`: klatka źródła (autorotacja) vs wynik w widoku odtwarzacza — obraz i HUD w normalnym położeniu,
  HUD czytelny; ta sama klatka z `-noautorotate` jest odwrócona razem z HUD → obrót następuje dokładnie raz
  (macierz kontenera), brak podwójnego obrotu. Klatka po drugim cięciu (10 s wyjścia = 178 s+ źródła) poprawna.
- `full_compare.png`: 2 s / 90 s / 175 s eksportu bez wycięć vs źródło — zgodna orientacja.
- `qt_compare.png`: rzeczywiste odtwarzanie przez `QMediaPlayer` (Qt Multimedia), klatka z ~10 s:
  źródło, eksport pełny i eksport z wycięciami — wszystkie w poprawnej orientacji.

**Kod poprawki P0 nie został zmieniony.**
**NOT TESTED:** MPC-HC / VLC / Windows Media Player (prośba o dostęp do MPC-HC została odrzucona).

Obserwacja poza zakresem: podgląd podczas eksportu CPU pokazuje sam HUD na ciemnym tle (bez obrazu wideo).

---

## 5. Podgląd Generic D3D11 — 120+ aktualizacji

Eksport Generic (AMD Radeon, `amf_native`, HEVC 10-bit) całego GX010370 przez GUI z włączonym podglądem.
Sonda zapisuje każdą klatkę przekazaną do callbacku GUI (wątek, rozmiar, średnia jasność) oraz każdy ładunek
sygnału `sig_export_preview_ready`.

| Kryterium | Wynik (DLL po poprawce) |
|---|---|
| Liczba aktualizacji | 365 (wymagane ≥ 120) |
| Źródło klatek | wyłącznie wątek `GenericPreviewPump`; do Qt trafiło 365 × `gpu_tap_latest`, 0 innych ładunków |
| `CpuPreviewTap` | 0 utworzonych instancji; `render_tab._cpu_preview_tap is None`; 75 wywołań `_trigger_async_preview`, wszystkie zablokowane aktywną sesją Generic |
| Czarne / naprzemienne klatki | 0 klatek o średniej < 2; 0 spadków jasności względem sąsiadów; średnia 70,9–130,1 |
| Treść | `generic_preview_update_120.png` — pełny obraz wideo z HUD, poprawna orientacja |

Przebieg na DLL sprzed poprawki (`145bd3cb…`) dał identyczne liczby (365 / 0 / 0) — migotanie z P1 nie występuje.

### 5.1. Prawidłowy czarny obraz — wykryty błąd i poprawka

W `pv_collect()` poprawka P1 dodała heurystykę: klatka, której pierwsze 1000 pikseli (górny wiersz podglądu 960×540)
jest czarne, była odrzucana, poza pierwszą. To odrzuca prawidłowe ujęcia (noc, tunel, czarna górna krawędź, ściemnienie).

Test: klip `black_gpmf.mp4` (czarny obraz 4K HEVC 10-bit HLG, 40 s, z dźwiękiem i strumieniem GPMF skopiowanymi
z GX010370 — materiał pochodny wyłącznie do tego testu), eksport Generic przez GUI, oczekiwane ~80 aktualizacji:

| DLL | Aktualizacje podglądu | Klatki z czarnym górnym wierszem dostarczone |
|---|---:|---:|
| przed (`145bd3cb…`) | **1** (podgląd zamarza na pierwszej klatce) | 1 |
| po (`12bfc1be…`) | **80** | 80 |

Poprawka: usunięto heurystykę treści (slot stagingu jest czytany dopiero po zakończeniu zapytania o kopię, więc
zawiera dokładnie skomponowaną klatkę). Odpięcie RTV w `pv_capture()` z P1 pozostało. Przyczyną migotania był
równoległy `CpuPreviewTap`, co potwierdza przebieg na pełnym materiale bez tej heurystyki (0 czarnych klatek na 365).

### 5.2. Wpływ na FPS i identyczność MP4 (ten sam materiał, ustawienia i DLL; po jednym przebiegu)

| Przebieg | Klatki | Czas ścienny | FPS |
|---|---:|---:|---:|
| Podgląd wyłączony | 5476 | 153,6 s | 35,64 |
| Podgląd włączony | 5476 | 156,8 s | 34,92 (**−2,0%**) |
| Podgląd włączony, DLL sprzed poprawki | 5476 | 158,0 s | 34,66 |

MP4 z podglądem i bez: ten sam rozmiar (918 618 708 B), te same parametry strumieni (HEVC Main 10, 5476 pakietów,
182,698667 s, bt2020/HLG/pc, AAC 8564 pakiety), rotacja −180 (ffprobe i `tkhd`), **MD5 strumienia wideo identyczne**
(`215fd47c53a404c0033747db701c7a0f`, także dla DLL sprzed poprawki). Porównanie zdekodowanych klatek 5/90/170 s:
`max_diff = 0`, `MAE = 0.0`, `different_pixels = 0`.

---

## 6. Lista zmian

| Plik | Zmiana |
|---|---|
| `src/monitoring/cpu_power_monitor.py` | struktura i czytnik Core Temp, `parse_coretemp_package_power`, `is_elevated`, bramka `enabled`, Core Temp jako pierwsze źródło, treść diagnostyki |
| `src/monitoring/power_stats.py` | `_format_cpu_power`: ukrycie pola przy braku pomiaru CPU, zachowanie wyników po rozłączeniu |
| `src/gui/qt/tabs/render_tab.py` | okno końcowe nie dopisuje pustej linii mocy (1 miejsce) |
| `src/export_log.py` | pusta linia mocy nie trafia do logu sesji |
| `src/native/generic/d3d11_generic/telem_d3d11_generic.cpp` | usunięta heurystyka czarnej klatki w `pv_collect()` |
| `runtime/generic/bin/telem_d3d11_generic.dll` | przebudowa MSVC (`tools/build_generic_d3d11.py`), SHA-256 `12bfc1be5adf322a95d3fab70dc419d2a15224b0623e4c0f482c563d9bfb3eca`, `ABI_OK`; poprzednia jako `telem_d3d11_generic.dll.before_p8_20261113` (`145bd3cb…`) |
| `tests/test_cpu_power_monitor.py` | 21 testów (było 7): układ struktury, odrzucanie danych nieużywalnych/niejednoznacznych, restart Core Temp (mock), bramka administratora, ukrywanie pola; testy izolowane od działającego Core Temp |

Bez zmian: potoki eksportu CPU/Generic/AMD/NVIDIA/Intel, `displaymatrix.py`, `streaming.py`, `command_builder.py`,
HWiNFO/LHM/OHM, audio (brak ekstrakcji wstępnej).

---

## 7. Regresja

```text
pytest tests/test_cpu_power_monitor.py tests/test_power_final_snapshot.py tests/test_generic_preview_tap.py
       tests/test_generic_d3d11_abi_compat.py tests/test_export_orientation.py tests/test_nvidia_displaymatrix_fast.py
       tests/test_cpu_seek_segments.py tests/test_render_tab.py tests/test_export_ranges.py tests/test_cut_feature.py
141 passed in 24.30s
```

Smoke AMD Native (GUI, GX010370 z wycięciem [20–178 s], 740 klatek): zakończony, Render FPS 39,87, podgląd GPU
50 aktualizacji bez czarnych klatek, moc `ADLX GPUPower` wyświetlana jak dotąd (zmiana formatowania dotyczy tylko CPU).
To krótki smoke na innym materiale niż benchmark z `BENCHMARKS.md` — nie jest porównaniem wydajności.

Pełny zestaw testów repozytorium nie był uruchamiany (**NOT TESTED**).

---

## 8. Ryzyka i uwagi

1. Rzeczywiste uruchomienie jako administrator, zamknięcie/restart Core Temp na żywo, eksport przez kolejkę oraz
   odtwarzacze MPC-HC/VLC/WMP — **NOT TESTED** (patrz wyżej).
2. Semantyka `fPower[]` na procesorach Intel i w systemach wieloprocesorowych jest **NOT PROVEN**; czytnik w takich
   układach odrzuca odczyt, zamiast zgadywać (wtedy działają HWiNFO/LHM/OHM albo pole pozostaje ukryte).
3. Wykrywanie zawieszonego Core Temp opiera się na niezmienności całej migawki przez 30 s (brak znacznika czasu w SDK).
4. Każdy proces testowy GUI kończył się kodem `0xC0000005` przy `os._exit` po zapisaniu wyników — znany,
   wcześniejszy problem zamykania sond GUI; eksporty były zakończone, pliki kompletne.
5. `src/export_log.py`: `git diff` pokazuje zmianę znaków końca linii w całym pliku (w HEAD mieszane CR/CRLF, teraz CRLF);
   zmiana merytoryczna to 3 linie. Plik był już zmodyfikowany przed tą sesją — nie ustalono, czy normalizacja
   powstała teraz, czy wcześniej.
6. Przy nieudanym starcie Generic (klip bez znaczników koloru) pasek pokazał `Moc częściowa: niedostępne` dla ścieżki
   GPU — poza zakresem (zadanie dotyczy mocy CPU), do osobnej decyzji.
7. Pliki wynikowe eksportów CPU (ok. 1 GB) pozostały w katalogu tymczasowym sesji; nie są częścią repozytorium.

---

## 9. Izolacja backendów

AMD Native, NVIDIA, Intel: brak zmian w kodzie i bibliotekach. Zmiany współdzielone (`power_stats.py`, jedno miejsce
w `render_tab.py`, `export_log.py`) są aktywne tylko dla źródeł „CPU Package Power”; potwierdzone smoke AMD Native
i eksportami Generic (moc ADLX bez zmian). Zmiana natywna dotyczy wyłącznie `runtime/generic`.

## 10. Wynik końcowy

**PASS** z jawnie oznaczonymi pozycjami **NOT TESTED** (uruchomienie jako administrator, restart Core Temp na żywo,
kolejka, zewnętrzne odtwarzacze, pełny zestaw testów).
