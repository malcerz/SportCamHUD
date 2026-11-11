# RAPORT: Przyspieszenie odczytu GPMF — nachylenie i wygładzanie kursu (etap 4)

Data: 2026-11-11
Repozytorium: `C:\_DEV\SportCamHUD-generic` (`main`, HEAD `26298e2`, bez commit/push)
Sprzęt: GMKtec M5 Ultra-R, AMD Ryzen 7 7730U with Radeon Graphics, 28 GB RAM, Windows 11 Pro, Python 3.14.7
Wynik: **PASS**

---

## 1. Zadanie

Przyspieszyć dwa pozostałe kosztowne fragmenty `populate_telemetry_from_native`: liczenie nachylenia (`derive_slope_samples`) i wygładzanie kursu GPS (końcówka `derive_heading_samples`), bez zmiany wyników.

Poprzednie etapy: binding natywny (`RAPORT_GPMF_NATIVE_BINDING_NUMPY_IMU.md`), cofanie przy liczeniu kursu (`RAPORT_GPMF_HEADING_LOOKBACK_OPTIMIZATION.md`). Etap 3 (ponowny odczyt cache) został odrzucony po pomiarze: do pominięcia było tylko 4–9 ms na klip.

## 2. Stan początkowy

Profil `populate` na klipie 14-minutowym (GX010316, ok. 330 ms):

- **Nachylenie** — dla każdej próbki przegląd historii od najnowszej do najstarszej w poszukiwaniu punktu oddalonego o 20 m, z tworzeniem obiektu `timedelta` i wywołaniem `total_seconds()` przy każdym kroku (ponad 500 tys. wywołań).
- **Wygładzanie kursu** — dla każdego punktu `_circular_mean` liczył od nowa sinus i cosinus wszystkich próbek w oknie 2 s, a przy przesuwaniu okna wielokrotnie wywoływał `datetime.timestamp()`.

`src/telemetry_slope.py` był zgodny z HEAD; `src/telemetry_heading.py` zawierał wyłącznie zmianę z etapu 2.

## 3. Zmienione pliki

| Plik | Zmiana |
| :--- | :--- |
| `src/telemetry_slope.py` | `derive_slope_samples`: czasy jako całkowite mikrosekundy, historia jako indeksowany zakres, wyszukiwanie punktu bazowego bisekcją, wygładzanie na wycinku listy |
| `src/telemetry_heading.py` | `derive_heading_samples`: znacznik czasu, cosinus i sinus każdej próbki liczone raz; okno wygładzania jako zakres indeksów |
| `tests/test_slope_and_heading_smoothing_parity.py` | nowy plik, 33 testy |

Nie zmieniono: sygnatur i parametrów, `align_slope_samples`, `interpolate_slope`, `_circular_mean` (nadal dostępna dla innych wywołań), kodu natywnego, `runtime/`.

## 4. Implementacja

### Nachylenie

1. **Czas bez `timedelta`.** Każdy znacznik czasu jest raz zamieniany na dokładną liczbę całkowitą mikrosekund. Wyrażenie `(a − b) / 1000000` na liczbach całkowitych daje ten sam `float` co `(dt_a − dt_b).total_seconds()`, bo obie formy to poprawnie zaokrąglone dzielenie tej samej liczby całkowitej.
2. **Historia jako zakres indeksów.** Zamiast kolejki krotek są trzy listy (czas, dystans, wysokość) i wskaźnik początku. Warunki usuwania starych próbek są te same.
3. **Bisekcja punktu bazowego.** Gdy dystanse w historii są niemalejące, warunek „co najmniej 20 m za bieżącą próbką" jest spełniony dla początkowego fragmentu historii, więc najnowszy taki punkt znajduje bisekcja używająca tego samego odejmowania i porównania. Próbki o tym samym znaczniku czasu co bieżąca są pomijane tak jak wcześniej (wiek 0 nie jest bazą).
4. **Zabezpieczenie.** Jeśli w historii jest choć jedno zmniejszenie dystansu (dopuszczalne do 1e-6 m), używany jest dotychczasowy przegląd liniowy.
5. **Wygładzanie.** Okno to zakres indeksów; średnia liczona jest tym samym wbudowanym `sum` na wycinku listy, w tej samej kolejności.

### Wygładzanie kursu

Znacznik czasu, cosinus i sinus każdej próbki są liczone raz i zapamiętywane. Dla każdego punktu sumowane są wycinki tych list — te same wartości, w tej samej kolejności i tym samym `sum`, co w `_circular_mean`. Zachowany jest przypadek zerowego wektora średniego (zwracana najnowsza wartość).

W żadnym miejscu nie zmieniono kolejności działań zmiennoprzecinkowych, dlatego wyniki są identyczne co do bitu.

## 5. Testy zgodności

Wzorce: kopie modułów sprzed zmiany (nachylenie: wersja z HEAD; kurs: wersja oryginalna oraz wersja po etapie 2). Porównywano znaczniki czasu i bity `float64` każdej próbki.

| Zakres | Wynik |
| :--- | :---: |
| Nachylenie: 3 klipy × 4 warianty parametrów | 12/12 identyczne |
| Kurs: 3 klipy × 3 warianty okna wygładzania | 9/9 identyczne |
| Nachylenie: 400 losowych przypadków (jazda, postój, pełzanie, mikrospadki dystansu, resety, przerwy, powtórzone znaczniki czasu, `None`/NaN/inf/tekst, dane nieposortowane, strefa UTC i czas naiwny, losowe parametry) | 0 rozbieżności |
| Kurs: 140 losowych tras (w tym przeciwne kierunki dające prawie zerowy wektor średni, okna 0,05–600 s, daty przy zmianie czasu) | 0 rozbieżności |
| `telemetry.npz` po pełnej zimnej ścieżce — 14 tablic, 3 klipy, względem stanu sprzed wszystkich etapów | 0 różnic |

Ścieżka przez GUI (GX010418, zimny izolowany cache):

| Element | Wynik |
| :--- | :--- |
| `nvidia_states.bin` | SHA `3d4b8a36…51cdb8d9` — bez zmian |
| `compass#heading`, kanały `#value`, `auto_ranges`, deskryptory wskaźników | identyczne |
| Pliki snapshotu | 37/38 identyczne; różni się tylko `columns/manifest.json` (jak dotąd; treści nie analizowano) |
| Rzeczywisty eksport 300 klatek 4K (harness Generic → fallback CPU x265) | exit 0, COMPLETED, `export.mp4` SHA `314e2ff8…3712b12b` — identyczny z eksportami sprzed wszystkich etapów |
| Procesy po teście | `[PROC] registry empty`, brak procesów `python`/`ffmpeg` |

Pytest:

- `tests/test_slope_and_heading_smoothing_parity.py`: 33 passed (wyrocznie to oryginalne algorytmy).
- Łącznie 19 plików (nachylenie, kurs, kompas, HUD, cache, moduł natywny): 234 passed, 13 skipped, **3 failed**. Trzy nieudane testy są w `tests/test_slope_rendering.py` (wiązanie źródła i schemat wskaźnika nachylenia) i nie przechodzą również po chwilowym przywróceniu oryginalnych modułów, więc nie wynikają z tej zmiany. Nie naprawiano ich.

Pełny zestaw pytest: **NOT TESTED**.

## 6. Wydajność

Pojedyncze funkcje (domyślne parametry):

| Funkcja | Klip | Przed | Po |
| :--- | :--- | :---: | :---: |
| `derive_slope_from_streams` | GX010418 | 39 ms | 9 ms |
| | GX010316 | 144 ms | 38 ms |
| | GX010370 | 35 ms | 8 ms |
| `derive_heading_samples` | GX010418 | 31 ms | 29 ms |
| | GX010316 | 126 ms | 74 ms |
| | GX010370 | 28 ms | 24 ms |

Cała zimna ścieżka (parser + `populate` + zapis/odczyt cache), pojedyncze przebiegi:

| Klip | Stan wyjściowy | Po etapie 1 | Po etapie 2 | Teraz |
| :--- | :---: | :---: | :---: | :---: |
| GX010418 (3 min) | 979 ms | 760 ms | 168 ms | 136 ms |
| GX010316 (14 min) | 1946 ms | 752 ms | 580 ms | 413 ms |
| GX010370 | 745 ms | 496 ms | 153 ms | 128 ms |

`populate` na GX010316: 659 ms → 343 ms (etap 2) → 183 ms.

W GUI (`[LoadProfile] gpmf_decode_ms`, GX010418): 268 ms → 263–265 ms. Na krótkim klipie ten etap GUI zyskuje niewiele, bo nachylenie i wygładzanie były tam małe; zysk rośnie z długością nagrania (GX010316 w GUI: **NOT TESTED**).

Pozostały czas zimnej ścieżki na GX010316 (413 ms): `populate` 183 ms, zapis i odczyt cache ok. 165 ms, parser z konwersją 63 ms.

## 7. Ryzyka i izolacja backendów

- Obie funkcje są wspólne dla GPMF, FIT i GPX. Zgodność wykazano na danych GPMF i syntetycznych; rzeczywiste pliki FIT/GPX: **NOT TESTED**.
- Różnica w zachowaniu przy błędnych parametrach: bardzo duże okno wygładzania nachylenia (ponad ok. 2,7 mln lat w sekundach) zgłasza teraz `OverflowError` od razu, a nie dopiero przy pierwszej próbce z wartością; dla dat bliskich roku 1 dawny kod mógł zgłosić przepełnienie, nowy nie. Nie dotyczy realnych danych.
- Zmiana nie dotyka kodu AMD/Intel/NVIDIA ani binariów. Osobny smoke AMD_NATIVE_D3D11 i eksport NVIDIA: **NOT TESTED** (materiał HLG przechodzi tu na CPU x265; brak GPU NVIDIA).
- W obu modułach pozostał nieużywany już import `deque` (nie usuwano, by nie zmieniać nic poza zakresem).
- Zastrzeżenie z etapu 1 pozostaje aktualne: zwykłe uruchomienie `build_native_gpmf.py` wkompilowałoby niewalidowany filtr GPSFix.
- Nie zmieniono: `C:\_DEV\SportCamHUD`, `def_layout.json`, oryginalnych MP4/FIT (SHA-256 sprawdzone po testach).

## 8. Podsumowanie

| Kryterium | Wynik |
| :--- | :---: |
| Nachylenie bitowo identyczne (3 klipy, 400 przypadków losowych) | **PASS** |
| Kurs bitowo identyczny (3 klipy, 140 tras losowych) | **PASS** |
| `telemetry.npz` identyczny (3 klipy) | **PASS** |
| `nvidia_states.bin` i kanały NVIDIA identyczne | **PASS** |
| Rzeczywisty eksport: MP4 identyczny, exit 0, brak osieroconych procesów | **PASS** |
| Przyspieszenie | **PASS** (nachylenie ok. 4×, kurs do 1,7×) |
| Rzeczywiste FIT/GPX, smoke AMD_NATIVE_D3D11, eksport NVIDIA, pełny pytest | **NOT TESTED** |

**WYNIK: PASS**
