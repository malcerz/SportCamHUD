# P10.16A — Naprawa deadlocku SQLite `TileCache` w `src/moving_map.py`

**Data:** 2026-11-21
**Stanowisko:** AMD Ryzen 7 7730U, Windows 11, Python 3.14.7 (`pytest 9.1.1`)
**Repozytorium:** `C:\_DEV\SportCamHUD-generic` (`main` @ `04f1c776797e0d27114340f6d0448d6a2f3596a4`)
**Werdykt:** **PASS**

---

## 1. Przyczyna źródłowa

1. `TileCache._lock` w `src/moving_map.py` jest nierekurencyjną blokadą `threading.Lock()`.
2. Metody `TileCache.clear()` oraz `TileCache.prune_if_needed()` w bloku `except sqlite3.DatabaseError as exc:` wywoływały `self._handle_db_corruption(exc)` **będąc już wewnątrz `with self._lock:`**, podczas gdy `_handle_db_corruption()` ponownie wchodziło w `with self._lock:`, co powodowało natychmiastowy **self-deadlock**.
3. Ponadto `clear()` wywoływało `esri_client.clear_ram()` wewnątrz `with self._lock:`, podczas gdy `set_cache_dir()` słusznie zwalnia `TileCache._lock` przed przejęciem blokady klienta Esri (`esri_client._lock`), aby uniknąć odwrócenia kolejności blokad (`EsriClient._lock` → `TileCache` vs `TileCache._lock` → `EsriClient._lock`).

---

## 2. Zastosowana poprawka i kopia bezpieczeństwa

- **Kopia bezpieczeństwa:** `C:\_DEV\SportCamHUD_P10_16A_BACKUP` (`moving_map.py.before`, `sha256_manifest_before.json`).
- **SHA-256 `src/moving_map.py`:** `AFAB6E2547A65973...` → `A2F2916AA6D2B5A259751953C6958E2B6B355069B7EB9D3E0679418D2451B045`.
- **Zmiany w `src/moving_map.py`:**
  - Wydzielono `_is_corruption_error(exc)` i `_repair_corrupt_db_locked(exc)` (zakłada, że wywołujący już trzyma `self._lock`; tworzy kopię `tilecache.sqlite.corrupt.<ts>` bez nadpisywania istniejących kopii w tej samej sekundzie).
  - `_handle_db_corruption(exc)` (używane przez `get_tile_metadata()` bez blokady) pobiera `with self._lock:` i deleguje do `_repair_corrupt_db_locked(exc)`.
  - `clear()` i `prune_if_needed()` wywołują bezpośrednio `self._repair_corrupt_db_locked(exc)` wewnątrz `with self._lock:`.
  - `clear()` wywołuje `esri_client.clear_ram()` dopiero **po** wyjściu z `with self._lock:`.
- **Nie zmieniono:** formatu bazy SQLite, kluczy `provider/service/version/user_context`, polityki ważności kafelków, Generic D3D11, AUTO RECTS, GPU HUD Direct2D, NVIDIA, DLL, FFmpeg ani `def_layout.json`.

---

## 3. Wyniki testów (`pytest`)

Polecenie:
`python -m pytest -v tests/test_tilecache_corruption_deadlock.py tests/test_generic_merge_map_cache.py tests/test_persistent_map_cache.py tests/test_esri_persistent_cache.py tests/test_esri_cache_final_fix.py`

- **Wynik:** **39 passed in 8.11s** (`0 failed`, `0 skipped`).
- **Nowe deterministyczne testy (`tests/test_tilecache_corruption_deadlock.py`, 4/4 PASS):**
  - `test_corrupt_db_clear_does_not_deadlock_and_preserves_backup` (osobny proces z `timeout=10s`, brak deadlocka, zachowana kopia `.corrupt.*`, działający cache po naprawie),
  - `test_corrupt_db_prune_does_not_deadlock_and_preserves_backup` (osobny proces z `timeout=10s`, brak deadlocka, zachowana kopia `.corrupt.*`, działający cache po naprawie),
  - `test_healthy_db_clear_and_prune_leave_no_corrupt_backup`,
  - `test_get_tile_metadata_corrupt_db_recovers_cleanly`.
- **Istniejące testy map cache / OSM / CARTO / Esri / izolacji kontekstów (`35/35 PASS`):**
  - `tests/test_generic_merge_map_cache.py` (**10/10 PASS**),
  - `tests/test_persistent_map_cache.py` (**11/11 PASS**),
  - `tests/test_esri_persistent_cache.py` (**7/7 PASS**),
  - `tests/test_esri_cache_final_fix.py` (**7/7 PASS**).
- Brak aktywnych procesów `ffmpeg`/`ffprobe` i brak procesów potomnych po zakończeniu testów.
