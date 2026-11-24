# SportCamHUD-generic — P1.1: Naprawa finalizacji AMF NONBLOCKING i mechanizmu oczekiwania

**Data:** 2026-11-19  
**Stanowisko deweloperskie:** RTX 5070 Ti (Windows 11 x64, CPython 3.14.6 x64, `clang-mingw` WinLibs LLVM UCRT)  
**Baza:** aktualne źródła RC2 + AMF P1 (`git HEAD 04f1c776797e0d27114340f6d0448d6a2f3596a4`)  
**Status deweloperski / pakietu:** **PASS** (naprawa drainu i oczekiwania + 11 deterministycznych testów C++ + regresje RTX + pakiet)  
**Status sprzętowy AMD:** **NOT TESTED** (test A/B na fizycznym GPU AMD do wykonania z nowego pakietu)

---

## 1. Analiza wyników AMD P1 i przyczyny źródłowej

### Obserwacje z przebiegu B na AMD (`NONBLOCKING_COLLECT=1`)
- `steady FPS`: `19,06 / 19,04`
- `D2D draw`: `0,539 / 0,526 ms`, `D2D EndDraw`: `24,955 / 50,371 ms`
- `AMF collect`: `25,824 / 0,003 ms`
- `zakodowane pakiety`: `120 / 115`
- `QueryOutput total`: `27946`, `blocking calls`: `27593`, `sum_query_block_ms`: `28,965 ms`
- `watchdog`: `20001 waits / 22,2 ms`, `finish_rc = -51` (`TG_ERR_ENCODE`)

### Przyczyna źródłowa błędu drainu (`finish_rc = -51`, `115/120` pakietów)
1. W P1 `amf_open()` ustawiał `HevcQueryTimeout = 0` przed `Init()`, a po `Init()` sprawdzał jedynie `SetProperty(50) -> GetProperty() == 50`.
2. Runtime AMD AMF zaakceptował zapis i odczyt właściwości (`qt_dynamic = true`), ale **nie zmienił rzeczywistego zachowania `QueryOutput()`** — w `amf_flush()` (drain) wywołania `QueryOutput()` wracały z `AMF_REPEAT` niemal natychmiast (~1 µs na wywołanie, `28,965 ms` łącznie dla `27593` wywołań).
3. Ponieważ `driver_wait` było `true` (na podstawie fałszywego dowodu z `GetProperty`), pętla w `tg_amf_collect_packets()` pomijała `Sleep(1)` (`if (!driver_wait) ops.sleep_ms(1);`), wpadła w ciasny busy-wait i po `20001` iteracjach (zaledwie `22,2 ms`) przedwcześnie uruchomiła limit `spin_limit = 20000`, przerywając `amf_flush()` kodem `-51` z 5 niedodrenowanymi klatkami.
4. Dodatkowo zaobserwowano, że zaoszczędzone w `AMF collect` ~25 ms przeniosło się w całości do `D2D EndDraw` (`24,955 -> 50,371 ms`) z powodu współdzielenia kolejki/urządzenia D3D11 między Direct2D i AMF (poza zakresem P1.1 — bez zmian w D2D/Flush/pierścieniu).

---

## 2. Wprowadzone poprawki (P1.1)

1. **Brak zaufania do odczytu właściwości `HevcQueryTimeout` (`telem_d3d11_generic.cpp`):**
   - Usunięto test `SetProperty(50)/GetProperty` po `Init()` jako dowód blokowania; w trybie `NONBLOCKING_COLLECT=1` `query_timeout_dynamic` jest ustawiane na `false` (`0`), a `HevcQueryTimeout = 0` pozostaje stałe od `Init()`.
2. **Kontrolowane oczekiwanie oparte o realnie zmierzony czas `QueryOutput` (`tg_amf_collect.h`):**
   - Jeśli w trybie blokującym (`block=true`) `QueryOutput()` zwróci `AMF_REPEAT` / `AMF_NEED_MORE_INPUT` natychmiast (`q_ms < 1.0 ms`), nawet przy `driver_wait == true` pętla automatycznie wyłącza `driver_wait` (oraz `query_timeout_dynamic`) i wykonuje kontrolowane `Sleep(1)` — **zero busy-wait**.
3. **Zastąpienie przedwczesnego limitu iteracji kontrolą czasu monotonicznego i braku postępu (`tg_amf_collect.h`):**
   - Usunięto przedwczesne przerywanie pętli po liczbie iteracji (`spin_limit`) z `tg_amf_collect_packets()`, `tg_amf_submit_frame()` (`AMF_INPUT_FULL`) oraz `tg_amf_drain_all()` (`Drain() -> AMF_INPUT_FULL`).
   - Zamiast tego pętle kontrolują rzeczywisty czas monotoniczny (`ops.now_ms()`) od ostatniego postępu (`st->received` / `wait_t0`) względem `watchdog_ms` (domyślnie `30000 ms`, `TELEM_GENERIC_AMF_WATCHDOG_MS`).

---

## 3. Zmienione pliki

- `src/native/generic/d3d11_generic/tg_amf_collect.h`
- `src/native/generic/d3d11_generic/telem_d3d11_generic.cpp`
- `tests/native/test_amf_nonblocking_collect.cpp` (+2 nowe deterministyczne testy P1.1: symulacja fałszywego `SetProperty(50)` z natychmiastowym `AMF_REPEAT` oraz reset watchdoga przy postępie > `max_spins`)
- `tests/test_generic_amf_p1_nonblocking.py`

Produkcyjne `runtime/generic/bin/telem_d3d11_generic.dll`, `def_layout.json` oraz wcześniejsze pakiety RC2/P1 nie zostały nadpisane.

---

## 4. Kompilacja, testy i pakiet

- **Izolowana DLL:** `build/generic_amf_p1_20261119/telem_d3d11_generic.dll`
  - **SHA-256 DLL:** `c36f5fac31cd0e8ac13253d51cc0f2643b086c8033c12c4a63d5700c5594d8d5`
  - `tg_verify_libav_abi`: **rc=0** (`ABI_OK`)
- **Testy na RTX (0 eksportów MP4):**
  - `tests/test_generic_amf_p1_nonblocking.py` (11 scenariuszy C++ + ABI + `frames.csv`): **3/3 PASS**
  - `tests/test_generic_d3d11_selection.py` + `tests/test_generic_gpu_hud_integration.py` + `tests/test_generic_gpu_hud_d2d11_probe.py`: **78/78 PASS** (exit 0)
- **Nowy izolowany pakiet dla AMD:**
  - **Ścieżka:** `C:\_DEV\SportCamHUD-packages\SportCamHUD_RC2_AMF_P1_1_TEST.zip`
  - **Rozmiar:** `258 061 541 B`
  - **SHA-256 ZIP:** `b8c82dc71ddb5c8c142de2b62659e3e831fe8476626a47e4fd9dac9c79fc9b24`
  - **Integralność po rozpakowaniu:** CRC OK, 642/642 pliki SHA-256 zgodne, `verify_generic_gpu_hud_rc2.py` **PASS** (exit 0), `pytest tests/test_generic_amf_p1_nonblocking.py` **3/3 PASS**.
- **Test sprzętowy AMD A/B:** **NOT TESTED**

---

## 5. ntfy

**MalcerzPOP** · HTTP **200** · ID **6k2CUPoueEd9** (`2026-11-19`, potwierdzone odpowiedzią JSON z `ntfy.sh`).
