# RAPORT: Przyspieszenie odczytu GPMF — liczenie kursu GPS bez kwadratowego cofania (etap 2)

Data: 2026-11-11
Repozytorium: `C:\_DEV\SportCamHUD-generic` (`main`, HEAD `26298e2`, bez commit/push)
Sprzęt: GMKtec M5 Ultra-R, AMD Ryzen 7 7730U with Radeon Graphics, 28 GB RAM, Windows 11 Pro, Python 3.14.7
Wynik: **PASS**

---

## 1. Zadanie

Etap 2 przyspieszania odczytu GPMF: usunąć kwadratowy koszt `derive_heading_samples` na postoju, bez zmiany wyników. Etap 1 (binding natywny) opisuje `RAPORT_GPMF_NATIVE_BINDING_NUMPY_IMU.md`. Etap 3 (ponowny odczyt cache po zapisie) nie jest częścią tego zadania.

## 2. Stan początkowy

Po etapie 1 zimne ładowanie zdominował `populate_telemetry_from_native` (420–690 ms), a w nim `derive_heading_samples`.

Dla każdego punktu GPS funkcja cofała się odcinek po odcinku, aż zebrała 5 m drogi, i przy każdym kroku od nowa liczyła odległość haversine oraz różnicę czasu. W ruchu to kilkanaście kroków na punkt. Na postoju cofanie sięga do początku postoju, więc koszt rośnie z kwadratem jego długości:

| Klip | Punkty GPS | Wywołania haversine | Na punkt | Czas |
| :--- | :---: | :---: | :---: | :---: |
| GX010418 (głównie postój) | 1878 | 501 357 | 267 | 590 ms |
| GX010316 (jazda) | 8363 | 135 936 | 16 | 257 ms |

`src/telemetry_heading.py` był zgodny z HEAD (brak wcześniejszych niezatwierdzonych zmian w tym pliku).

## 3. Zmienione pliki

| Plik | Zmiana |
| :--- | :--- |
| `src/telemetry_heading.py` | `derive_heading_samples`: odcinki liczone raz; długie cofanie sumowane przez NumPy |
| `tests/test_telemetry_heading_lookback_parity.py` | nowy plik, 16 testów |

Nie zmieniono: sygnatury i parametrów funkcji, wygładzania, pozostałych funkcji modułu, kodu natywnego, `runtime/`.

## 4. Implementacja

1. **Odcinki liczone raz.** Długość, czas trwania i prędkość odcinka między sąsiednimi punktami są wyznaczane jednokrotnie, tymi samymi wyrażeniami co wcześniej, i używane zarówno jako krok „bezpośredni" punktu, jak i przy każdym późniejszym cofaniu. Liczba wywołań haversine spada do `liczba punktów − 1`.
2. **Długie cofanie w NumPy.** Pierwsze 32 kroki cofania wykonuje ta sama pętla co dotąd. Jeśli to nie wystarczy (postój), pozostałe długości są dodawane blokami przez `np.cumsum`, który sumuje ściśle od lewej do prawej — każda suma częściowa jest tym samym `float64`, jaki dałaby pętla skalarna. Punkt bazowy wyznacza `searchsorted` na tych sumach.
3. **Zabezpieczenie.** Ścieżka NumPy jest używana tylko wtedy, gdy w pozostałym zakresie nie ma odcinka, który przerwałby pętlę (przerwa czasowa, nierealna prędkość) ani odcinka o nieskończonej długości. W przeciwnym razie działa dotychczasowa pętla skalarna, krok po kroku.

Kolejność sumowania nie została zmieniona, dlatego wynik jest identyczny co do bitu, a nie tylko „w granicach tolerancji". Wariant z sumami prefiksowymi odrzucono, bo inna kolejność dodawania mogłaby przestawić pojedyncze wartości na granicy progu 5 m.

## 5. Testy zgodności

Wzorzec: kopia `telemetry_heading.py` sprzed zmiany (SHA `ef435e68…`). Porównywano znaczniki czasu i bity `float64` każdej próbki.

| Zakres | Wynik |
| :--- | :---: |
| 3 klipy × 5 wariantów (z prędkością, bez prędkości, bez wygładzania, próg 25 m, lookback 1 s) | 15/15 identyczne |
| 140 losowych tras (1–40 000 punktów: jazda, postój, pełzanie, zamrożona pozycja, przerwy, skoki, NaN, cofnięty czas, strefa UTC i czas naiwny, losowe parametry) | 0 rozbieżności |
| Postój 10 minut przy 10 Hz (6300 punktów) | identyczne |
| `telemetry.npz` po pełnej zimnej ścieżce — 14 tablic, 3 klipy, względem stanu sprzed etapu 1 | 0 różnic |

Ścieżka przez GUI (GX010418, zimny izolowany cache):

| Element | Wynik |
| :--- | :--- |
| `nvidia_states.bin` | SHA `3d4b8a36…51cdb8d9` — bez zmian |
| `compass#heading`, kanały `#value`, `auto_ranges`, deskryptory wskaźników | identyczne |
| Pliki snapshotu | 37/38 identyczne; różni się tylko `columns/manifest.json` (jak dotąd; treści nie analizowano) |
| Rzeczywisty eksport 300 klatek 4K (harness Generic → fallback CPU x265) | exit 0, COMPLETED, `export.mp4` SHA `314e2ff8…3712b12b` — identyczny z eksportami sprzed etapów 1 i 2 |
| Procesy po teście | `[PROC] registry empty`, brak procesów `python`/`ffmpeg` |

Pytest:

- `tests/test_telemetry_heading_lookback_parity.py`: 15 przypadków porównania z wyrocznią (oryginalny algorytm) przy wymuszonych granicach bloków (`_LOOKBACK_SCALAR_STEPS` 0/1/5/32/∞, `_LOOKBACK_FIRST_CHUNK` 1/2/3/256) oraz test liczby wywołań haversine na postoju (2999 dla 3000 punktów).
- Łącznie z 12 plikami testów kursu, kompasu, HUD i modułu natywnego: **170 passed, 13 skipped**.

Pełny zestaw pytest: **NOT TESTED**. Osiem testów niezwiązanych z tą zmianą, opisanych w raporcie etapu 1, nadal nie przechodzi (nie były uruchamiane ponownie ani naprawiane).

## 6. Wydajność

`derive_heading_samples` (domyślne parametry, z próbkami prędkości):

| Klip | Przed | Po |
| :--- | :---: | :---: |
| GX010418 | 590 ms | 34 ms |
| GX010316 | 257 ms | 121 ms |
| GX010370 | 335 ms | 27 ms |
| Postój 10 min (syntetyczny) | 1252 ms | 145 ms |

Cała zimna ścieżka (parser + `populate` + zapis/odczyt cache), pojedyncze przebiegi:

| Klip | Stan wyjściowy | Po etapie 1 | Po etapie 2 |
| :--- | :---: | :---: | :---: |
| GX010418 (3 min) | 979 ms | 760 ms | 168 ms |
| GX010316 (14 min) | 1946 ms | 752 ms | 580 ms |
| GX010370 | 745 ms | 496 ms | 153 ms |

W GUI (`[LoadProfile] gpmf_decode_ms`, GX010418): 1112–1257 ms → 837–891 ms (etap 1) → 268 ms (etap 2).

Co zostało w `derive_heading_samples` na klipie w ruchu (121 ms): ok. połowa to wygładzanie kołowe (okno 2 s), reszta to pętla po punktach. Pozostały czas `populate` na GX010316 (343 ms) to głównie `derive_slope_from_streams` i konwersje na `datetime` — nieoptymalizowane w tym etapie.

## 7. Ryzyka i izolacja backendów

- Funkcja jest wspólna: korzystają z niej także kurs z FIT i GPX, `map_gps.py` oraz prezentacja kompasu. Zgodność wykazano na danych GPMF i syntetycznych; rzeczywiste pliki FIT/GPX: **NOT TESTED** (ten sam kod i te same typy danych, ale bez osobnego pomiaru).
- Zmiana nie dotyka kodu AMD/Intel/NVIDIA ani binariów. Osobny smoke AMD_NATIVE_D3D11 i eksport NVIDIA: **NOT TESTED** (materiał HLG przechodzi tu na CPU x265; brak GPU NVIDIA).
- Pamięć: trzy listy `float` i jedna lista `int` długości liczby punktów GPS oraz, przy długim postoju, jedna tablica `float64` — pomijalne.
- Zastrzeżenie z etapu 1 pozostaje aktualne: zwykłe uruchomienie `build_native_gpmf.py` wkompilowałoby niewalidowany filtr GPSFix z `gpmf_bindings.cpp`.
- Nie zmieniono: `C:\_DEV\SportCamHUD`, `def_layout.json`, oryginalnych MP4/FIT (SHA-256 sprawdzone po testach).

## 8. Podsumowanie

| Kryterium | Wynik |
| :--- | :---: |
| Kurs bitowo identyczny (3 klipy, 140 tras losowych, postój) | **PASS** |
| `telemetry.npz` identyczny (3 klipy) | **PASS** |
| `nvidia_states.bin` i kanały NVIDIA identyczne | **PASS** |
| Rzeczywisty eksport: MP4 identyczny, exit 0, brak osieroconych procesów | **PASS** |
| Usunięcie kosztu kwadratowego na postoju | **PASS** (590 → 34 ms) |
| Rzeczywiste FIT/GPX, smoke AMD_NATIVE_D3D11, eksport NVIDIA | **NOT TESTED** |

**WYNIK: PASS**
