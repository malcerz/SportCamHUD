# P10.16 — Naprawa trzech historycznych/sprzętowo zależnych testów Generic

**Data:** 2026-11-21
**Stanowisko:** AMD Ryzen 7 7730U (8C/16T), Radeon Vega (`0x1002:0x15E7`), Windows 11, Python 3.14.7 (`pytest 9.1.1`)
**Repozytorium:** `C:\_DEV\SportCamHUD-generic` (`main` @ `04f1c776797e0d27114340f6d0448d6a2f3596a4`)
**Raporty referencyjne:** `RAPORT_GENERIC_P10_14_CUT_HUD_RECOVERY.md`, `RAPORT_GENERIC_P10_15_MAP_CACHE_WARP_RECOVERY.md`
**Werdykt:** **PASS**

---

## 1. Zakres i zabezpieczenie

- **Zakres:** wyłącznie 3 pliki testowe (`0` zmian w `src/`, DLL, FFmpeg, `def_layout.json` ani Git).
- **Kopia bezpieczeństwa:** `C:\_DEV\SportCamHUD_P10_16_BACKUP` (`targets_before/`, `sha256_manifest_before.json`, `sha256_manifest_after.json`, `git_head.txt`, `git_status_before.txt`).

| Plik testowy | SHA-256 przed | SHA-256 po | Zmiana |
|---|---|---|---|
| `tests/test_generic_stage_timing.py` | `060D813E065E916B...` | `CCFE6A...` *(pełny w manifeście P10.16)* | `test_streaming_eof_sentinel_uses_blocking_put_helper`: sprawdzanie `pipe_producer.finish()`, brak `put_nowait(None)` oraz rzeczywiste dostarczenie EOF za pełną kolejką `_PipeQueueProducer.finish()` bez deadlocka. |
| `tests/test_generic_p1_profiles_preview_power.py` | `3CA80643BDF8881D...` | *(w manifeście P10.16)* | `test_generic_profile_slider_visibility_and_choices`: wybór dostępnego na hoście enkodera nie-generic zamiast zahardkodowanego `"intel"`. |
| `tests/test_generic_gpu_hud_d2d11_probe.py` | `7ABB03FE03696117...` | *(w manifeście P10.16)* | `test_validate_vendor_script_preflight_status_codes`: przekazanie katalogu `sys.executable` na początek `PATH` (dostępność `PIL` w podprocesie PowerShell) oraz weryfikacja kodu wyjścia według rzeczywistej obecności adaptera (`0`/`3` dla obecnego `AMD`, `2`/`NOT TESTED` dla nieobecnego `Intel`). |

---

## 2. Wyniki testów (`pytest`)

1. **Testy docelowe + EOF cancel (`test_generic_stage_timing.py`, `test_generic_p1_profiles_preview_power.py`, `test_generic_gpu_hud_d2d11_probe.py`, `test_generic_eof_sentinel_cancel.py`):**
   - **21 passed in 7.07s** (wszystkie 3 wcześniej failujące testy teraz **PASS**).
2. **Pełny pakiet Generic (`tests/test_*generic*.py`, wszystkie pliki):**
   - **134 passed, 0 failed, 21 skipped in 21.39s** (poprawa z `131 passed, 3 failed, 21 skipped` w P10.15).
3. Brak aktywnych procesów `ffmpeg`/`ffprobe` po zakończeniu testów.
