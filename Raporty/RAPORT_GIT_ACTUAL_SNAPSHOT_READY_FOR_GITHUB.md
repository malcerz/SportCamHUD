# RAPORT: P0 — lokalny snapshot aktualnego kodu SportCamHUD-generic (gotowy do publikacji)

Data: 2026-11-14
Repozytorium: `C:\_DEV\SportCamHUD-generic`, gałąź `main`
Wynik ogólny: **PARTIAL** — snapshot, backup i bundle są kompletne i zweryfikowane, eksport NVIDIA Native Batch OFF/ON dał identyczne MP4; smoke AMD/Intel pozostaje **NOT TESTED**, a produkcyjne DLL nadal nie są śledzone w Git (odtwarzalne z backupu lub procesu budowania).

---

## 1. Zadanie

Zabezpieczyć w Git aktualny kod produkcyjny (AMD, Intel, NVIDIA, Generic, BatchContext, GPMF) lokalnym commitem na `main`, z niezależnym backupem i Git Bundle poza repozytorium. Bez push, bez zmiany historii.

## 2. Stan początkowy i rozbieżność HEAD

| | |
| :--- | :--- |
| HEAD oczekiwany w zleceniu | `26298e239fa147d8cffa7d44258dd4e0c08da44b` |
| HEAD faktyczny | `e8d1fe5e476f7b488c6a215fda0cb05cbf6d8802` |
| `origin/main` (`git ls-remote`) | `e8d1fe5e476f7b488c6a215fda0cb05cbf6d8802` |
| Drzewo robocze | 34 pliki zmodyfikowane, 73 wpisy nieśledzone (97 plików), 0 w indeksie |
| `git fsck --full` | exit 0, dwa wiszące bloby, brak błędów |

**Przyczyna rozbieżności:** 2026-11-11 15:58 powstał commit `e8d1fe5` („Snapshot: GPMF optimizations + P5 validation, QP post-export analysis, render-tab cut tool", 124 pliki), którego jedynym rodzicem jest `26298e2`. Reflog zawiera wyłącznie wpisy `commit`, liniowo `08af30a` → `e8d1fe5`; nie było reset/amend/rebase. Ten commit jest już na GitHubie — zdalny `main` wskazuje `e8d1fe5`. Zlecenie opisywało więc stan sprzed 11 listopada.

Skutek: BatchContext, `resolve_column`, poprawka `provider.frame`/`TypeError`, DATA_REBIND, FIT → GPX → GPMF, 2D/3D, GPSFix i `compass#heading` były już zatwierdzone w `e8d1fe5`. Niezatwierdzona pozostawała praca z 12–13 listopada (Generic ABI v2, wycinki, ścieżka CPU, monitor mocy, edytor cięć, równoległe ładowanie projektu). Commit `b748959` nie istnieje (`git cat-file`: nieprawidłowa nazwa obiektu) i nie był odtwarzany.

Sprzęt tej maszyny: AMD Ryzen 9 5950X, **NVIDIA GeForce RTX 5070 Ti** (to nie jest komputer AMD z raportu z 10 listopada).

## 3. Niezależny backup (przed zmianą indeksu)

Katalog: `C:\_DEV\backups\SportCamHUD-generic_P0_snapshot_20261114-1612\` (nowy, 570 MB + bundle; istniejące kopie na `A:` i `C:` nietknięte).

| Zawartość | Plik / katalog |
| :--- | :--- |
| Status repozytorium | `git_status_sb.txt`, `git_status_porcelain.txt`, `git_status_ignored.txt`, `HEAD.txt`, `git_log.txt` |
| `git diff --binary` | `working_tree.diff` (249 577 B, 34 pliki) |
| Lista plików nieśledzonych | `untracked_files.txt` (97), `modified_files.txt` (34) |
| Kopie zmienionych i nieśledzonych plików | `files\` (131 plików) |
| Binaria runtime, także ignorowane przez `.gitignore` | `runtime_binaries\runtime\` (pełna kopia `runtime/`, 565 MB) |
| Sumy kontrolne | `SHA256SUMS.txt` (175 wpisów) |

Weryfikacja odczytu: SHA-256 wszystkich 131 plików w `files\` zgodne ze źródłem; `diff -rq` kopii `runtime/` bez różnic; `git apply --check -R working_tree.diff` przechodzi. Po testach `git diff --binary` miał ten sam SHA-256 co kopia w backupie, a `git status` był identyczny — testy nie zmieniły drzewa.

## 4. Kontrola zawartości

### Dodane do commita (88 plików)

- 33 zmodyfikowane pliki śledzone (`src/`, `tests/`, `tools/build_generic_d3d11_clang.py`).
- Nowe źródła: `src/export_ranges.py`, `src/ffmpeg/kept_segments.py`, `src/monitoring/cpu_power_monitor.py`.
- 7 nowych testów w `tests/`.
- 9 raportów `Raporty/RAPORT_*.md` oraz katalogi dowodowe `Raporty/CORETEMP_FINAL_GUI_VALIDATION/` i `Raporty/CPU_LONG_CUT_FFMPEG_FIX/` (JSON, skrypty pomiarowe, jeden `.npy` 39 kB).
- 10 narzędzi w `tools/`, do których odwołują się raporty lub testy (sondy GUI, weryfikacja cięć, macierz telemetrii, benchmarki CPU).

### Pominięte celowo (pozostają w drzewie roboczym i w backupie)

| Element | Powód |
| :--- | :--- |
| `def_layout.json` (zmodyfikowany) | zlecenie zabrania jego ruszania; różnica to klucze wstrzyknięte w czasie działania (`_resolved_source`, `_source_fallback`) i dwa wskaźniki z zakresami z danych użytkownika. Plik niezmieniony przez to zadanie (SHA-256 identyczny przed i po testach) |
| 4 raporty `RAPORT_*.md` w katalogu głównym | bajtowo identyczne duplikaty plików z `Raporty/`; reguła projektu: raporty tylko w `Raporty/` |
| `*.dll.before_*`, `*.dll.bak_*`, `*.pyd.bak_*` (4 pliki) | kopie zapasowe binariów |
| 34 skrypty ad hoc w `tools/` (`inspect_*`, `test_*`, `patch_*`, `read_*` itd.) | jednorazowe, bez odwołań w raportach i testach |
| MP4/FIT, `cache/`, `build/`, `dist/`, `scratch/`, logi | wykluczone przez `.gitignore` |

Kontrola sekretów w 88 plikach: brak tokenów, haseł i kluczy; jedyne trafienie to wyrażenie maskujące `api_key` w `src/export_log.py`.

### Zachowane funkcje (obecne w `HEAD`)

| Funkcja | Miejsce |
| :--- | :--- |
| BatchContext, `resolve_column`, `SPORTCAMHUD_PRESENTATION_BATCH` | `src/telemetry_presentation_batch.py`, `src/telemetry_precompute.py` |
| Rozpoznanie sygnatury `provider.frame` zamiast `except TypeError` | `src/prepared_native_hud.py` (`_frame_accepts_channels`) |
| DATA_REBIND | `src/hud_source_rebind.py` |
| `compass#heading` | `src/ffmpeg/nvidia_metric_values.py`, `src/prepared_native_hud.py` |
| GPSFix, 2D/3D, FIT → GPX → GPMF, `auto_scale` | `src/telemetry_extract.py`, `src/telemetry_gpmf_new.py`, `src/indicators/`, potwierdzone macierzą A–J |
| Intel Native (rozdzielczość, VBR, przypięty build) | bez żadnej różnicy względem `e8d1fe5` w `src/ffmpeg/intel_native_exporter.py`, `src/native/intel`, `tools/build_intel_native.py`, `tools/intel_native_build_pins.json`; commity `915fe81`, `7f83e11`, `26298e2` nietknięte |
| Mapa Q (route cull) | commit `7d12d4e`, kod natywny bez zmian |
| Skrypty Portable EXE | `tools/build_portable_exe.py/.ps1`, `assemble_dist.py`, `create_portable_zip.py`, `build_portable_release.py/.ps1` (śledzone) |

## 5. Kontrola manifestów i binariów

`runtime/runtime_manifest.json` względem plików na dysku:

| Plik | Wynik |
| :--- | :--- |
| `common/ffmpeg/ffmpeg.exe`, `ffprobe.exe` | zgodne |
| `telemetry_parser.cp314-win_amd64.pyd`, `common/telemetry/gpmf/telem_gpmf_native.pyd` | zgodne |
| `amd/bin/telem_amd_native.dll`, `libwinpthread-1.dll` | zgodne |
| `intel/bin/telem_intel_native.dll` | zgodne |
| `nvidia/bin/telem_nvenc_native.dll` (`790de0e9…`) | zgodne |
| `intel/bin/av*.dll`, `sw*.dll` (7 wpisów) | brak w `intel/bin` — manifest wskazuje `provided_by: generic/bin/...`; 5 plików FFmpeg w `generic/bin` zgodnych z `runtime/generic/ffmpeg_runtime_manifest.json` |
| `nvidia/bin/telem_nvenc_p400.dll` (`required: false`) | **NIEZGODNE**: na dysku `9ae958ea…`, w manifeście `b6255731…` (i inny rozmiar). Nie naprawiane — poza zakresem |

Uwagi:

- `runtime/generic/bin/telem_d3d11_generic.dll` (SHA-256 `12bfc1be5adf322a…`, 104 960 B) nie ma wpisu w `runtime_manifest.json`.
- Wszystkie produkcyjne DLL/PYD są ignorowane przez `.gitignore` (`*.dll`, `*.pyd`) i **nie znajdują się w Git**. Można je odtworzyć z kopii w backupie (`runtime_binaries\`) albo skryptami `tools/build_amd_native.py`, `build_intel_native.py` (przypięte wersje), `build_nvidia_native.py`, `build_generic_d3d11*.py`, `build_generic_trackup.py`. Odtworzenie przez ponowną kompilację: **NOT TESTED**; buildy NVIDIA nie są bajtowo powtarzalne.

## 6. Testy kontrolne

Interpreter: `python` z PATH (3.10.11), ten sam, którego używa `Start_SportCamHUD.cmd`. Python 3.14.6 na tej maszynie nie ma modułu `requests`, więc moduły `cp314` (`telemetry_parser`, `telem_gpmf_native`) nie były ładowane — GPMF szedł ścieżką zapasową w Pythonie (`FALLBACK_REASON=native_unavailable_or_rejected`). Natywne wiązanie GPMF: **NOT TESTED**.

| Test | Wynik |
| :--- | :--- |
| pytest: batch parity, skip disabled columns, source rebind, compass heading channel, indicator availability, rtx_hud_p0, GPMF first sample, NVIDIA telemetry ABI, compass presentation, export ranges, CPU seek segments, Generic ABI compat, HUD load gate, CPU power monitor, NVIDIA displaymatrix, queue HUD availability | **218 passed, 1 skipped**, exit 0 |
| pytest GUI: cut feature, render tab, parallel project load, HUD loading real gate, preview range markers, AMD queue trim snapshot | **65 passed, 1 skipped**, exit 0 |
| `tools/test_telemetry_p1_matrix.py` (fallback źródeł, DATA_REBIND, 2D/3D, GPSFix) | scenariusze **A–J PASS**, exit 0 |
| Pełny zestaw pytest | **NOT TESTED** |

### Przygotowanie natywnego HUD — Batch OFF/ON (dane syntetyczne, 3000 klatek, osobne procesy)

| Element | Batch=0 | Batch=1 |
| :--- | :--- | :--- |
| Stany natywne (1 968 000 B) SHA-256 | `bee65886fb7731d0…` | `bee65886fb7731d0…` — identyczne |
| `auto_ranges` | `speed_text` [30, 40], `alt_text` [100, 198] | identyczne |
| Pliki snapshotu `columns/` (29 kanałów `.npy`, `columns.npz`, `manifest.json`) | — | 30/31 bajtowo identyczne |

**`columns/manifest.json` — porównanie semantyczne:** jedyna różnica w całym drzewie JSON to `build_ms` (328,2 → 32,5), czyli zmierzony czas budowy. Pozostałe klucze (`frames`, `fps`, `base_dt`, `cache_key`, `channel_files`, `static`, `string_tables`, liczniki) są równe. To wyjaśnia różnicę oznaczoną jako NOT TESTED w raporcie z 10 listopada: jest nią pole czasu, nie dane.

### Rzeczywisty eksport — kanoniczny harness `tools/generic_d3d11_real_export.py`

Materiał: `K:\GoPro\2026-10-06\GX010345.MP4`, bez FIT (parowania nie zgadywano; zestawy z `BENCHMARKS.md` nie istnieją na tej maszynie — pomiar niekanoniczny), 120 klatek, 3840×2160, 40M, podgląd wyłączony, izolowane `TELEM_CONFIG_DIR` i `APPDATA`.

| | Batch=0 | Batch=1 |
| :--- | :--- | :--- |
| Exit code | 0 | 0 |
| Backend faktyczny | Generic D3D11, `hevc_nvenc`, RTX 5070 Ti, bez fallbacku | to samo |
| `export.mp4` SHA-256 | `b2262f7865f673dd…` | `b2262f7865f673dd…` |
| framemd5 wideo / audio | `f72bb2accb9186b0…` / `144fed389a4d230d…` | identyczne |
| Strumień | HEVC Main 10, `yuv420p10le`, HLG (`arib-std-b67`), 120 klatek, displaymatrix −180° | to samo |
| Procesy po zakończeniu | `[PROC] registry empty`, brak `ffmpeg`/`python` | to samo |

Log przy `=0`: `[HUD PREP BATCH] columns_batch=0 columns_scalar=9 fallback=[] frames=56092`. MP4 są identyczne bajt w bajt.

### Rzeczywisty eksport NVIDIA Native — `tools/nvidia_short_real_export.py` (uzupełnienie, po commicie `1084aa5`)

Wykonany po wyraźnej zgodzie użytkownika, na kodzie z `1084aa5` (drzewo bez zmian). Ten sam materiał (`GX010345.MP4`, bez FIT, niekanoniczny), `--start 1000 --frames 120`, `hevc_main10` P1, 40M, Default VBR, izolowane `TELEM_CONFIG_DIR` i `APPDATA`.

| | Batch=0 | Batch=1 |
| :--- | :--- | :--- |
| Exit code | 0 | 0 |
| Backend | NVIDIA Native D3D11, `telem_nvenc_native.dll` `790de0e9…` | to samo |
| `nvidia_short_export.mp4` (20 071 774 B) SHA-256 | `421b86c40a50b14a…` | `421b86c40a50b14a…` |
| framemd5 wideo / audio | `776c3a85f2a94cdd…` / `f323d13819215175…` | identyczne |
| Strumień | HEVC Main 10, `yuv420p10le`, HLG, 120 klatek, 39,8 Mb/s, displaymatrix −180° | to samo |
| Walidacja wyjścia | valid, 4,01 s, audio | to samo |
| `avg_qp` | 15,49 | 15,49 |
| LIVE MUX | `audio=copy segments=1 video_ts=setts` | to samo |
| FPS potoku (120 klatek, pojedynczy przebieg) | 169,8 | 169,7 |
| `hud_d2d_ms` | 4,52 | 4,54 |
| Procesy po zakończeniu | brak `ffmpeg`/`python` | to samo |

Log przy `=0`: `[HUD PREP BATCH] columns_batch=0 columns_scalar=5 fallback=[] frames=56092`. **MP4 są identyczne bajt w bajt.** Komunikaty `Error parsing global options` w logu harnessu pochodzą z sondy QSV Intela (brak adaptera 0x8086) i nie dotyczą eksportu. Tryb QP i dłuższe przebiegi: **NOT TESTED**. `def_layout.json` i drzewo robocze bez zmian po testach.

### Nie wykonano

- Smoke `AMD_NATIVE_D3D11` i Intel Native: **NOT TESTED** (brak sprzętu AMD/Intel).
- Długie benchmarki: pominięte zgodnie ze zleceniem.

## 7. Commit

| | |
| :--- | :--- |
| SHA przed | `e8d1fe5e476f7b488c6a215fda0cb05cbf6d8802` |
| SHA snapshotu | `e9f78f2be8dc0b6271f75fc57a14ebad647ca4df` |
| Tytuł | `feat: integrate HUD batch optimization and latest Generic telemetry fixes` |
| Zakres | 88 plików, +11 181 / −1 463 |
| `git diff --cached --check` | brak znaczników konfliktu; 5216 ostrzeżeń „trailing whitespace" i 4 „new blank line at EOF" w 60 plikach — to zakończenia linii CRLF, w repozytorium od dawna mieszane, nie zmieniane |
| Commit raportowy | osobny commit z tym plikiem, potomek `e9f78f2` (bez amend); jego SHA podaje podsumowanie zadania i `git log` |

Treść commita wykracza poza tytuł narzucony w zleceniu (BatchContext był już w `e8d1fe5`); faktyczny zakres opisuje treść komunikatu.

## 8. Stan po commicie

- `git fsck --full`: exit 0, te same dwa wiszące bloby.
- `git status -sb`: `main...origin/main [ahead 1]` po snapshocie (`[ahead 2]` po commicie raportowym).
- Pozostają niezatwierdzone: `def_layout.json` (M) oraz pliki pominięte z sekcji 4.

## 9. Git Bundle

- Po snapshocie: `C:\_DEV\backups\SportCamHUD-generic_P0_snapshot_20261114-1612\SportCamHUD-generic_main_e9f78f2_20261114.bundle` (84,7 MB). `git bundle verify`: „records a complete history … is okay"; `list-heads`: `e9f78f2… refs/heads/main`.
- Po commicie raportowym tworzony jest drugi, końcowy bundle w tym samym katalogu, `SportCamHUD-generic_main_final_20261114.bundle`, z kopią na `A:\`. Po uzupełnieniu raportu o test NVIDIA powstaje kolejny commit raportowy i bundle `SportCamHUD-generic_main_final2_20261114.bundle`; wynik jego weryfikacji i końcowy HEAD podaje podsumowanie zadania (nie da się ich zapisać w pliku, który sam wchodzi do tego commita).

## 10. Origin i push

- `origin`: `https://github.com/malcerz/SportCamHUD.git`
- Zdalny `main` przed i po zadaniu: `e8d1fe5`.
- **Push nie został wykonany.** Nie utworzono gałęzi ani worktree, nie użyto reset/clean/rebase/amend.

## 11. Ryzyka i izolacja backendów

- Produkcyjne DLL nie są w Git; ich jedyne kopie to katalog roboczy, backup z sekcji 3 oraz starsze archiwa. Utrata obu wymaga ponownej kompilacji.
- `telem_nvenc_p400.dll` nie zgadza się z manifestem (opcjonalny, Pascal).
- Snapshot obejmuje wspólne moduły (`streaming.py`, `command_builder.py`, `prepared_hud_process.py`, `render_telemetry_cache.py`) i jedną zmianę w `amd_native_exporter.py` (10 linii). Na tej maszynie potwierdzono ścieżki Generic/NVENC i NVIDIA Native oraz testy jednostkowe; regresja AMD/Intel: **NOT PROVEN**.
- Nie dotknięto `C:\_DEV\SportCamHUD` (katalog nie istnieje), oryginalnych MP4/FIT ani `def_layout.json`.

## 12. Podsumowanie

| Kryterium | Wynik |
| :--- | :---: |
| Audyt i wyjaśnienie rozbieżności HEAD | **PASS** |
| Niezależny, odczytywalny backup | **PASS** |
| Kontrola zawartości i sekretów | **PASS** |
| Zachowanie Intel Native, GPMF, BatchContext | **PASS** |
| Testy regresyjne (283 passed, 2 skipped; macierz A–J) | **PASS** |
| Batch OFF/ON: stany natywne, kanały, MP4 Generic | **PASS** (bitowo identyczne) |
| `columns/manifest.json` semantycznie | **PASS** (różni się tylko `build_ms`) |
| Manifesty binariów | **PARTIAL** (`telem_nvenc_p400.dll` niezgodny; Generic DLL bez wpisu) |
| Rzeczywisty eksport NVIDIA Native Batch OFF/ON | **PASS** (MP4 identyczne; tryb QP NOT TESTED) |
| Smoke AMD / Intel | **NOT TESTED** |
| Commit lokalny, bundle zweryfikowany, brak push | **PASS** |

**WYNIK: PARTIAL**

## 13. Ponowna weryfikacja snapshotu — 2026-11-14

- HEAD na początku ponownego audytu: `abd40e890e73ee9d9500b2091e508eed723754c3`. Rozbieżność z `26298e2` wynika z czterech kolejnych liniowych commitów: `e8d1fe5`, `e9f78f2` i dwa commity raportowe; reflog potwierdza ich utworzenie. Żądany commit produkcyjny `e9f78f2be8dc0b6271f75fc57a14ebad647ca4df` już istnieje i obejmuje 88 plików. Wcześniejszy snapshot `e8d1fe5` obejmuje 124 pliki. Nie odtwarzano `b748959` ani nie zmieniano historii.
- Przed zmianą indeksu zapisano pełny status, diff binarny, listę nieśledzonych oraz kopie zmienionych, nieśledzonych i runtime (w tym ignorowanych): `C:\_DEV\SportCamHUD_snapshot_backup_20261114_184012_837028`. 83 skopiowane pliki odczytano i zweryfikowano SHA-256.
- Intel Native, rozdzielczość i VBR są zachowane w istniejącej historii; GPMF, BatchContext, resolve_column, DATA_REBIND, TypeError i compass w istniejącym snapshotcie. Zmiany Intel eksportera po `26298e2` są zachowane w `e8d1fe5`, bez cofania.
- Ponowny pytest: 116 passed, 1 skipped, exit 0; `tools/test_telemetry_p1_matrix.py`: A–J PASS, exit 0. Logi w powyższym backupie. Obejmują Batch ON/OFF, DATA_REBIND, telemetry fallback, GPSFix, TypeError, kanał NVIDIA i przygotowanie HUD. Brak procesów python/ffmpeg po testach. Hash `def_layout.json` bez zmian: `462b3654b510293c33749f5f9ef4b832defff67c94473d5b736fad896f4d8651`.
- Semantyczne porównanie `columns/manifest.json` oraz testy payloadu i rzeczywistego eksportu z poprzedniej walidacji są opisane w sekcji 6; ponownie nie generowano manifestów i nie wykonywano długich eksportów. Stwierdzona w poprzednim porównaniu jedyna różnica to `build_ms`.
- Wszystkie wymagane wpisy runtime manifestu oraz pięć bibliotek FFmpeg Generic ponownie zgodne z rozmiarem i SHA-256. Opcjonalny Pascal `telem_nvenc_p400.dll` nie zgadza się z manifestem; Generic DLL nie jest w nim wymieniona (SHA-256 `12bfc1be5adf322a95d3fab70dc419d2a15224b0623e4c0f482c563d9bfb3eca`). Produkcyjne DLL/PYD są ignorowane przez Git; skopiowano je do backupu, a istniejące skrypty budowania wskazano w sekcji 5. Odtworzenia z kompilacji nie sprawdzono. Snapshot Git sam w sobie nie zawiera tych binariów.
- Przejrzano różnicę `def_layout.json` i pozostałe wpisy: ustawienia użytkownika, duplikaty raportów, kopie DLL oraz doraźne skrypty pozostawiono poza indeksem; oryginalnych danych nie zmieniano. Raporty w `Raporty/` są śledzone. Niniejsza aktualizacja jest jedynym plikiem nowego commita raportowego; jego końcowy SHA i stan po commicie wynikają z `git log` i weryfikacji bundle, ponieważ plik nie może zawierać własnego SHA.
- Docelowy nowy bundle pełnej historii main: `C:\_DEV\SportCamHUD_snapshot_backup_20261114_184012_837028\SportCamHUD_main_final.bundle`. Weryfikacja po commicie jest konieczna i zostanie podana w odpowiedzi; w tej chwili nie jest jeszcze wykonana.
- Origin: `https://github.com/malcerz/SportCamHUD.git`. Push w tym zadaniu nie był wykonywany. Werdykt **PARTIAL** z powodu ograniczeń binariów oraz braku ponownego niezależnego porównania manifestów kolumn i testu sprzętowego AMD/Intel.
