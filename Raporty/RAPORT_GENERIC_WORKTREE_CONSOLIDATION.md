# RAPORT — konsolidacja katalogów i Git (Generic D3D11)

Status: **PASS** (bez blokerów po stronie Generic; patrz sekcja 6 — katalogi spoza zakresu).

## 1. Stan przed (MEASURED)

| katalog | gałąź / HEAD | stan |
|---|---|---|
| `SportCamHUD` | `nvidia/p400-route-culling` @ 3fa4f15 | oryginał — nie ruszany |
| `SportCamHUD-generic-p2c` | `feature/generic-d3d11-p2c-workers` @ 786b942 | czysty (P2.C) |
| `SportCamHUD-generic-p2b` | `…-p2b-hud` @ 9223a61 | czysty; tylko build/, cache, scratch (ignorowane) |
| `SportCamHUD-generic-p2` | `…-p2-amf` @ 717abca | j.w. |
| `SportCamHUD-generic-integration` | `…-integration` @ 6f0a5fd | j.w. |
| `SportCamHUD-generic-d3d11` | `feature/generic-d3d11` @ 7b119f0 | j.w. |
| `SportCamHUD-p1e-fresh` | osobny klon, `…-integration` @ 35bf77c | HEAD zawarty w P2.C; jedyna zmiana: przebudowana binarka DLL |
| `SportCamHUD-generic-test`, `-test-p0` | kopie bez Git (po 138 MB) | starsze migawki testowe P0 |
| `SportCamHUD-gui-baseline`, `-gui-regression` | rejestracje „prunable” (katalogów brak) | poza Generic |
| `SportCamHUD-Android`, `-backups`, `-portable`, `-Intel-transfer.zip` | nie-Generic | nie ruszane |

## 2. Weryfikacja zawartości P2.C

- Gałęzie `integration`, `p2-amf`, `p2b-hud` są przodkami `p2c-workers` (`merge-base --is-ancestor` = TAK); łańcuch commitów: 5ac8f4a → f45a521 (port P0/P1) → 35bf77c → 6f0a5fd (P1.E) → 717abca (P2.A) → 9223a61 (P2.B) → 786b942 (P2.C).
- `feature/generic-d3d11` (oryginalne commity P0/P1: 551345f, 9564d47, 7a8a3e2, 7b119f0) **nie** jest przodkiem — P0/P1 zostały przeniesione commitem f45a521. Wszystkie 256 plików dodanych w tamtej gałęzi istnieją w P2.C (sprawdzone po ścieżkach). Gałąź zachowana jako historia.

## 3. Zachowane (nic nie usunięto z Git)

Wszystkie gałęzie i tagi zostały: `feature/generic-d3d11`, `…-integration`, `…-p2-amf`, `…-p2b-hud`, `…-p2c-workers`, `fix/gui-licenses-control-locks`, `backup/*`, `safety/*`. Commit `e21d625` (dawny gui-baseline) jest osiągalny z `backup/*` i `cpu-optimization`. Punkty powrotu = commity/gałęzie. Dodatkowo: `git tag generic-p2c-2026-11-01` na 786b942 (patrz sekcja 7).

Zabezpieczone poza repozytorium (`D:\SCH_GENERIC_ARCHIVE\`): 9 plików różniących się od wersji w Git z kopii `generic-test` / `generic-test-p0` (starsze wersje `build_generic_d3d11.py`, `generic_d3d11*.py`, `streaming.py`, DLL, ślad `queue_trace.txt`), przebudowana DLL z `p1e-fresh`, katalog `scratch` z p2b. Raporty i wyniki P2.A/B/C są w repozytorium (`Raporty/`) oraz `D:\SCH_GENERIC_P2B`, `D:\SCH_GENERIC_P2C` (nietknięte).

## 4. Operacje

1. `git worktree move C:\_DEV\SportCamHUD-generic-p2c C:\_DEV\SportCamHUD-generic` — katalog docelowy nie istniał; brak nowego klonu; HEAD i gałąź bez zmian (786b942), stan roboczy czysty.
2. Usunięto katalogi (Remove-Item, bez `git clean`, `reset`, `--force` Git): `generic-d3d11`, `generic-integration`, `generic-p2`, `generic-p2b`, `p1e-fresh`, `generic-test`, `generic-test-p0` — po sprawdzeniu, że drzewa śledzone były czyste, a reszta to artefakty budowy/pamięć podręczna odtwarzalne z `provision_runtime.py` i `build_generic_d3d11.py`.
3. `git worktree prune`: usunął rejestracje czterech usuniętych worktree **oraz** dwóch już wcześniej „prunable” (`gui-baseline`, `gui-regression`; ich katalogów już nie było, gałęzie i commity zostały).
4. Jedyna poprawka odwołań: `tools/generic_d3d11_invalid_input.py` miał na sztywno `…\SportCamHUD-generic-p2c`; teraz ścieżka wynika z położenia pliku. Pozostałe skrypty/konfiguracje używają ścieżek względnych (przeszukanie bez `Raporty/` — brak innych trafień).

## 5. Stan po

`C:\_DEV` zawiera aplikacje: `SportCamHUD` (oryginał) i `SportCamHUD-generic` (jedyna kopia rozwojowa; `feature/generic-d3d11-p2c-workers`). `git worktree list` pokazuje tylko te dwa wpisy.

## 6. Bloker / uwagi

W `C:\_DEV` zostają jeszcze `SportCamHUD-Android`, `SportCamHUD-backups` (3.8 GB), `SportCamHUD-portable` i `SportCamHUD-Intel-transfer.zip`. Nie są kopiami Generic i nie były przedmiotem zadania, więc ich nie usuwałem — decyzja użytkownika, jeśli „tylko dwa katalogi” ma obejmować także je.

## 7. Test uruchomieniowy z `C:\_DEV\SportCamHUD-generic` (MEASURED)

| test | wynik |
|---|---|
| `provision_runtime.py --check` (common, amd, app, generic) | OK |
| `build_generic_d3d11.py` | Build successful, `tg_verify_libav_abi` **ABI_OK** (FFmpeg 9.0.1). Hash nowej binarki różni się od zacommitowanej (budowa nie jest bitowo powtarzalna); zacommitowana DLL `b5d74cdf…` przywrócona przez kopię pliku — brak zmiany DLL w Git |
| GUI (`TeleMGP.py --test-first-preview`, nadzorowany) | PASS: pierwsza klatka 2.08 s, gotowe 10.69 s, exit 0 |
| rzeczywisty eksport Generic 4K/300, natywny AMF Main10 (harness `generic_d3d11_ab_bench.py` + nadzór) | exit 0; 300 kl.; HEVC Main 10, `yuv420p10le`, `arib-std-b67`; 38.63 fps; 4 workery (polityka P2.C); `BufferError` 0 |
| MD5 strumienia wideo | `6aa18a13…` = P2.A/B/C (bez zmiany obrazu) |
| audio | AAC 10.005 s, MD5 `28e04fd6…` = źródło; live mux, bez wydzielania |
| procesy osierocone | brak |

Wyniki surowe: `D:\SCH_GENERIC_CONSOL\`. Nie zmieniono wydajności, rendererów, liczby workerów, wyboru enkodera ani DLL AMD/Intel/NVIDIA. Brak push/merge.

## 8. Zasada na przyszłość

Prace Generic: wyłącznie `C:\_DEV\SportCamHUD-generic`. Punkty powrotu: commity, tagi, gałęzie — nie kopie aplikacji. Logi i benchmarki poza katalogiem źródeł (`D:\SCH_*`).
