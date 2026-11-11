# RAPORT: Przyspieszenie odczytu GPMF — binding natywny zwraca tablice NumPy (etap 1)

Data: 2026-11-10
Repozytorium: `C:\_DEV\SportCamHUD-generic` (`main`, HEAD `26298e2`, bez commit/push)
Sprzęt: GMKtec M5 Ultra-R, AMD Ryzen 7 7730U with Radeon Graphics, 28 GB RAM, Windows 11 Pro, Python 3.14.7, MSVC 19.44 (VS 2022 BuildTools)
Wynik: **PASS** (z jednym zastrzeżeniem dot. zgodności źródła z binarium — sekcja 7)

---

## 1. Zadanie

Przyspieszyć odczyt danych GPMF i ich przekazanie do programu. Etap 1 z trzech zaproponowanych: usunąć uśpienia i tworzenie krotek w bindingu `telem_gpmf_native`. Etapy 2 (kurs GPS) i 3 (ponowny odczyt cache) nie są częścią tego zadania.

## 2. Stan początkowy

Pomiar zimnej ścieżki ładowania (parser → `populate` → cache):

| Etap | GX010418 (3 min) | GX010316 (14 min) |
| :--- | :---: | :---: |
| Parser C++ (`extract_gpmf_data`) | 11 ms | 47 ms |
| Konwersja wyniku na słownik Pythona | ok. 220 ms | ok. 1060 ms |
| `populate_telemetry_from_native` | ok. 660 ms | ok. 610 ms |

Przyczyna kosztu konwersji: `gpmf_bindings.cpp` tworzył dla każdej próbki ACC/GYRO dwie krotki Pythona i co 5000 próbek wykonywał `sleep_for(1 ms)` z oddaniem GIL. Windows zaokrągla takie uśpienie do ok. 15,6 ms. Dowód: po ustawieniu rozdzielczości zegara na 1 ms (`timeBeginPeriod`) konwersja spadała z 1141 ms do 352 ms i z 252 ms do 70 ms.

Stan plików: `runtime/common/telemetry/gpmf/telem_gpmf_native.pyd` z 2026-11-01 (SHA `a47757fc…`), natomiast `gpmf_bindings.cpp` miał niezatwierdzoną zmianę z 2026-11-07 (filtr GPSFix dla prędkości), której ten moduł nie zawierał.

## 3. Zmienione pliki

| Plik | Zmiana |
| :--- | :--- |
| `src/native/common/gpmf/gpmf_bindings.cpp` | ACC/GYRO jako `ndarray float64 (N, 4)` `[ts, x, y, z]`; usunięte trzy pętle uśpień i nagłówki `<thread>`, `<chrono>` |
| `src/telemetry_native_gpmf.py` | `_channel_len`; `native_channel_counts`, `merge_native_channel_data` i `vector_array` przyjmują tablicę oraz dotychczasową listę krotek |
| `build_native_gpmf.py` | poprawione nieaktualne ścieżki źródeł (`src/native/common/gpmf`); wynik do wskazanego katalogu, domyślnie `build/native_gpmf`, nigdy wprost do `runtime/` |
| `runtime/common/telemetry/gpmf/telem_gpmf_native.pyd` | nowy moduł, SHA `52bfceb3ca23bcb50e7bd946f6f863aba0a3ccf425187d65af913fafd80a944a`, 403 456 B |
| `runtime/common/telemetry/gpmf/telem_gpmf_native.pyd.bak_before_numpy_imu_20261110` | kopia poprzedniego modułu (`a47757fc…`, 392 704 B) |
| `runtime/runtime_manifest.json` | nowy SHA, rozmiar i opis wpisu modułu GPMF |
| `tests/test_native_gpmf_imu_arrays.py` | 4 nowe testy |

## 4. Implementacja

- Funkcja `TimedVectorsToArray` kopiuje `timestamp, x, y, z` do jednej tablicy `py::array_t<double>`. To te same wartości `double`, które wcześniej trafiały do krotek.
- Pozostałe kanały (GPS, ISO, ekspozycja, temperatura) nadal są listami krotek — bez zmiany kontraktu.
- Uśpienia istniały po to, by długa pętla trzymająca GIL nie blokowała GUI. Po zmianie cała konwersja trwa 15–63 ms, więc nie są potrzebne.
- Kod Pythona działa z nowym i ze starym modułem oraz z danymi z parsera zastępczego (lista krotek).

## 5. Testy zgodności

Porównywano surowe bajty wartości `float64` wszystkich kanałów zwracanych przez moduł, na trzech klipach.

| Porównanie | GX010418 | GX010316 | GX010370 |
| :--- | :---: | :---: | :---: |
| Moduł dotychczasowy vs nowy (wgrany) — 21 pól słownika | 0 różnic | 0 różnic | 0 różnic |
| Wynik `metadata_only` | identyczny | identyczny | identyczny |
| `telemetry.npz` po `populate` + zapis cache — 14 tablic | 0 różnic | 0 różnic | 0 różnic |
| Liczniki kanałów i lista brakujących kanałów | identyczne | identyczne | identyczne |

Ścieżka przez GUI (GX010418, zimny izolowany cache, ten sam layout co w `RAPORT_HUD_BATCH_FINAL_VALIDATION_AND_GIT.md`):

| Element | Wynik |
| :--- | :--- |
| `nvidia_states.bin` | SHA `3d4b8a36…51cdb8d9` — identyczny jak przed zmianą |
| `compass#heading`, kanały `#value`, `auto_ranges`, deskryptory wskaźników | identyczne |
| Pliki snapshotu | 37/38 identyczne; różni się tylko `columns/manifest.json` (jak w poprzednich porównaniach; treści nie analizowano) |
| Rzeczywisty eksport 300 klatek 4K (harness Generic → fallback CPU x265) | exit 0, COMPLETED, `export.mp4` SHA `314e2ff8…3712b12b` — identyczny bajt w bajt z eksportem sprzed zmiany |
| Procesy po teście | `[PROC] registry empty`; tylko trzy procesy Pythona istniejące przed zadaniem |

Testy pytest:

- `tests/test_native_gpmf_imu_arrays.py`, `test_tmpc_native_and_cache.py`, `test_v114_load_performance.py`: 16 passed, 5 skipped (brak materiałów `D:\GoPro\2026-08-31`).
- Zestaw 15 plików związanych z GPMF, cache i izolacją runtime: 161 passed, 7 skipped, **8 failed**. Te same 8 testów nie przechodzi również po chwilowym przywróceniu poprzedniego modułu, więc nie wynikają z tej zmiany:
  - `test_gpmf_cache.py` ×3 (`cache_missing` zamiast oczekiwanego powodu unieważnienia),
  - `test_gpmf_timing.py::test_iso_and_shut_use_stream_timing_without_deduplication`,
  - `test_single_pass_gpmf_and_dll_isolation.py::test_canonical_export_60_frames_intel_and_generic` (ffmpeg „Conversion failed"),
  - `test_vendor_runtime_isolation.py` ×2 (brak `runtime/intel/bin/avcodec-63.dll`),
  - `test_lean_imu_contract.py::test_zero_offset_subtracts`.
  Nie naprawiano ich (poza zakresem).

Pełny zestaw pytest: **NOT TESTED**.

## 6. Wydajność

Konwersja wyniku natywnego do Pythona (`extract_gpmf_dict`, 5 przebiegów):

| Klip | Przed | Po | Przyspieszenie |
| :--- | :---: | :---: | :---: |
| GX010418 (75 tys. próbek IMU) | 209–250 ms | 14,7–15,6 ms | ok. 15× |
| GX010316 (333 tys. próbek IMU) | 1104–1159 ms | 61,9–64,0 ms | ok. 18× |
| GX010370 | 229–299 ms | 15,1–16,8 ms | ok. 15× |

Cała zimna ścieżka (parser + `populate` + zapis/odczyt cache), pojedyncze przebiegi:

| Klip | Przed | Po |
| :--- | :---: | :---: |
| GX010418 | 979 ms | 760 ms |
| GX010316 | 1946 ms | 752 ms |
| GX010370 | 745 ms | 496 ms |

W GUI (`[LoadProfile] gpmf_decode_ms`, GX010418): 1112–1257 ms → 837–891 ms.

Pozostały czas to prawie wyłącznie `populate_telemetry_from_native` (420–690 ms), głównie `derive_heading_samples` — etap 2. Ładowanie z gotowego cache (ok. 73 ms) nie zmienia się: ta zmiana dotyczy pierwszego otwarcia klipu.

## 7. Ryzyka i zastrzeżenia

- **Binarium nie odpowiada 1:1 plikowi źródłowemu.** Zgodnie z decyzją użytkownika wgrany moduł zbudowano ze źródła roboczego z jedną różnicą: logika `speed_samples` jak w dotychczasowym module (`speed3d`, a gdy brak — `speed2d`, bez filtra GPSFix), czyli jak w wersji z HEAD. Niezatwierdzona zmiana z 2026-11-07 pozostaje w `gpmf_bindings.cpp` nieskompilowana — tak jak przed tym zadaniem.
- **Zwykłe uruchomienie `build_native_gpmf.py` wkompiluje filtr GPSFix.** Zmierzony skutek takiego wariantu: GX010370 ma 374 zamiast 1827 próbek prędkości, GX010418 ma 0 próbek (kanał trafia na listę brakujących i wymaga ścieżki zastępczej), zmieniają się też `heading_samples`. Ten wariant nie był walidowany i wymaga osobnej decyzji.
- Moduł jest wspólny (`runtime/common`) dla wszystkich backendów. Zmiana nie dotyka kodu AMD/Intel/NVIDIA; neutralność wykazano zgodnością bitową danych oraz identycznym MP4. Osobny smoke AMD_NATIVE_D3D11 i eksport NVIDIA: **NOT TESTED** (materiał HLG przechodzi tu na CPU x265; brak GPU NVIDIA).
- Zewnętrzny kod, który czytałby `accelerometer_samples`/`gyroscope_samples` wprost ze słownika natywnego jako krotki, dostanie teraz wiersze tablicy. W repozytorium jedynym odbiorcą jest `populate_telemetry_from_native`.
- Wersja Portable: nie przebudowywano ani nie testowano paczki.
- Nie zmieniono: `C:\_DEV\SportCamHUD`, `def_layout.json`, oryginalnych MP4/FIT (SHA-256 sprawdzone przed i po). Brak wstępnego wydzielania audio.

## 8. Podsumowanie

| Kryterium | Wynik |
| :--- | :---: |
| Dane modułu bitowo identyczne (3 klipy) | **PASS** |
| `telemetry.npz` identyczny (3 klipy) | **PASS** |
| `nvidia_states.bin` i kanały NVIDIA identyczne | **PASS** |
| Rzeczywisty eksport: MP4 identyczny, exit 0, brak osieroconych procesów | **PASS** |
| Przyspieszenie konwersji | **PASS** (15–18×) |
| Manifest runtime zgodny z wgranym modułem | **PASS** |
| Smoke AMD_NATIVE_D3D11 / eksport NVIDIA / paczka Portable | **NOT TESTED** |

**WYNIK: PASS**
