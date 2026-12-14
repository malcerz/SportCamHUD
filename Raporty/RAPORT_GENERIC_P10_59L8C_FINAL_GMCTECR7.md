# SportCamHUD 1.19.0 — P10.59L8c: ostateczna akceptacja (`GMCTECR7`)

- **Data:** 2026-12-14
- **Stanowisko:** `GMCTECR7` (AMD `AMD Radeon (TM) Graphics`, sterownik `31.0.21925.1001`, Windows 11 x64, Python `3.14.7`)
- **Katalog aktywnego rozwoju:** `C:\_DEV\SportCamHUD-generic`
- **Wymagany commit końcowy:** `f8bd4b40c5677b194d705d83116d35d6c0a7340b`
- **Aktualny `HEAD` (`main`):** `f8bd4b40c5677b194d705d83116d35d6c0a7340b` (`APP_VERSION = '1.19.0'`)
- **Status stanowiska `GMCTECR7` (aktualizacja, bundle, ABI, piny, L8b):** **`GO`**
- **Jednoznaczny status publikacji `1.19.0`:** **`NO-GO`** *(brak raportów akceptacyjnych P10.59L8c/L8a/L7b ze stanowisk RTX, Surface oraz DELLUCK)*

---

## 1. Aktualizacja, zabezpieczenie danych i weryfikacja bundle

1. **Git fetch:** wykonano `git fetch origin`; `origin/main` = `248dee8de090065091b5cf8d92ae19bc2bf95b7b`, `origin/reports` zaktualizowane do `fea62bdbdbd4da1064e63527675990041c39bc7c`. Nie cofano lokalnego `main` do `origin/main`, nie używano `git reset --hard` ani `git clean`.
2. **Zabezpieczenie danych lokalnych:** potwierdzono obecność wcześniejszych niezależnych kopii zapasowych z etapów L8a/L8b (`D:\SportCamHUD-L8a-backup-20261214-075712` oraz `D:\SportCamHUD-L8b-backup-20261214-090708`); w bieżącym zadaniu nie modyfikowano `def_layout.json`, presetów, kolejki, fontów ani grafik użytkownika.
3. **Weryfikacja bundle:** `Z:\SportCamHUD-1.19.0-RC\validation\SportCamHUD-248dee8d-to-f8bd4b40.bundle`:
   - **SHA-256:** `37FBADDEBD9BF5C03E491380D73CA901161488CCFFA30666A9AFACE6DB4EF9DD` (zgodny z wymaganym `37fbaddebd9bf5c03e491380d73ca901161488ccffa30666a9aface6db4ef9dd`);
   - **`git bundle verify`:** `okay`, ref `f8bd4b40c5677b194d705d83116d35d6c0a7340b HEAD`, wymaga `248dee8de090065091b5cf8d92ae19bc2bf95b7b`.
4. **Stan repozytorium:** lokalny `HEAD` znajdował się już dokładnie na wymaganym commicie `f8bd4b40c5677b194d705d83116d35d6c0a7340b` (fast-forward już zastosowany wcześniej).
5. **Zakres zmian L8b (`bc048009..f8bd4b40`):** `git show --stat f8bd4b40` potwierdza zmiany wyłącznie w 3 plikach dokumentacji licencyjnej i pochodzenia:
   - `SOURCE_PROVENANCE_MANIFEST.json`
   - `THIRD_PARTY_NOTICES.txt`
   - `licenses/Qt_PySide6.txt`

---

## 2. Provisioning, ABI i zgodność pinów runtime

| Sprawdzenie | Polecenie | Kod wyjścia | Wynik |
|---|---|---:|---|
| Provisioning runtime | `.\python\python.exe tools\provision_runtime.py --check` | `0` | `provision: OK` |
| ABI i manifest dev-tree (`py -3` z `pefile`) | `py -3 tools\runtime_dist_check.py --dev-tree --load-intel .` | `0` | `ok: true`, `manifest_files_checked: 27`, `native_imports_checked: 32`, `intel.present: true` (`sha256: 7110b6c8...`), `intel_load.loaded: true`, `problems: []` |
| Testy pinów i provisioning | `py -3 -m pytest tests\test_runtime_release_provisioning.py -q` | `0` | `8 passed in 1.19s` |

- `APP_VERSION` w `src/version.py`: `'1.19.0'`.
- Piny runtime, DLL i PYD pozostały niezmienione; nie wykonywano przebudowy binariów.

---

## 3. Zakres stanowiskowy (RTX, Surface, DELLUCK)

Zgodnie z zasadą rozpoznania stanowiska (`GMCTECR7` / AMD):
- **Sekcja 2 (RTX i Surface):** `NOT TESTED` na `GMCTECR7` (brak sprzętu RTX i Surface; nie dotyczy tego stanowiska).
- **Sekcja 3 (DELLUCK — `tests/test_nvidia_qp_stats.py::test_qp_stats_real_4k_export`):** `NOT TESTED` na `GMCTECR7` (brak sprzętu DELLUCK / NVIDIA; nie dotyczy tego stanowiska).
- W `Z:\SportCamHUD-raporty\Raporty\` obecne są dotychczas wyłącznie raporty `RAPORT_GENERIC_P10_59L8_RELEASE_CANDIDATE_1_19_0.md`, `RAPORT_GENERIC_P10_59L8A_FINAL_GMCTECR7.md` oraz `RAPORT_GENERIC_P10_59L8B_FINAL_LICENSE_COMPLIANCE.md` — brak raportów końcowych z RTX, Surface i DELLUCK.

---

## 4. Ograniczenia i decyzja końcowa

- Zachowano wszystkie ograniczenia zadania: brak diagnostyki CUDA, brak pełnej walidacji L5, brak przebudowy DLL/PYD, brak zmian kodu/pinów/wersji, brak pełnego pytest, brak push `main`, brak publikacji wydania, brak wydzielania audio do plików pośrednich.
- **Decyzja dla `GMCTECR7`:** **`GO`** (commit `f8bd4b40c5677b194d705d83116d35d6c0a7340b`, bundle zweryfikowany, `APP_VERSION=1.19.0`, provisioning/ABI/piny `OK`).
- **Decyzja publikacji `1.19.0`:** **`NO-GO`** do czasu dostarczenia i zaliczenia raportów P10.59L8c ze stanowisk **RTX**, **Surface** i **DELLUCK**.
