# RAPORT P10.49 — scalenie do `main` i konsolidacja katalogu głównego (RTX 5070 Ti)

Data: 2026-11-27. Stanowisko: Ryzen 9 5950X + RTX 5070 Ti, Windows 11.
Katalog: `C:\_DEV\SportCamHUD-generic`.

## Podsumowanie

| Pozycja | Wynik |
| --- | --- |
| `origin/main` (GitHub) | **`b6595402fd57f7997fdb70b4836ad3aba75a321b`** (wcześniej `b6e4b81`), fast-forward, bez force |
| lokalny `main` | **`b6595402fd57f7997fdb70b4836ad3aba75a321b`**, `## main...origin/main` (0 przed / 0 za) |
| `integration/p10-42-unified` | `b659540` (bez zmian, zachowana) |
| Gałęzie / tagi zdalne | wszystkie zachowane (7 gałęzi; tagi `runtime-p10-48`, `nvidia-native-pascal-9ae958ea`, `nvidia-native-av1-ac15fed`) |
| Katalog główny | na `main` b659540; jedyna śledzona zmiana: `def_layout.json` (layout użytkownika, celowo zachowany) |
| Runtime | kompletny, zgodny z manifestami (SHA-256) — provisioning z GitHub Releases |
| Walidacja | Generic HEVC 120 kl. **PASS**, NVIDIA Native AV1 P1 120 kl. **PASS** (eksport/mux), GUI/podgląd/zamknięcie **PASS** |
| Gotowość do dalszego rozwoju | **READY** — `main` jest wspólną bazą rozwojową (nie wydaniem stabilnym) |

## 1. Stan wejściowy

- `C:\_DEV\SportCamHUD-generic`: gałąź `main`, HEAD `04f1c77`, `[behind 5]` względem `origin/main` `b6e4b81`.
- Working tree: 184 wpisy statusu (55 zmienionych plików śledzonych + usunięty `agent.md`, 128 nieśledzonych), czyli tyle samo co w P10.48.
- `origin/integration/p10-42-unified` = `b659540` (zweryfikowany commit). `git merge-base --is-ancestor origin/main b659540` → **TAK**: 38 commitów przed `main`, 0 commitów na `main` spoza integracji. Brak konfliktu.
- Kopie z poprzednich etapów: `refs/backup/p10-43-local-20261126` (`066203b`) i `refs/backup/p10-48-local-20261126` (`0ffcdd8`); oba zachowane.

### Czy od P10.48 pojawiły się nowe zmiany lokalne?

- Pliki śledzone: drzewo robocze jest **identyczne** z `refs/backup/p10-48-local-20261126` (`git diff` = 0 dla wszystkich śledzonych zmian; 7 nieśledzonych plików źródłowych z kopii — `git hash-object` identyczne).
- Pliki nieśledzone (nieignorowane): 273 z 280 **nie było** w kopii P10.48. Kopia P10.48 obejmowała tylko źródła Generic GPU HUD / stage timing. Brakowało w niej:
  - 202 plików w `Raporty/` (dane i skrypty wcześniejszych raportów), 4 raportów `RAPORT_*.md` w katalogu głównym;
  - ~70 narzędzi, testów i źródeł eksperymentalnych (`tools/*`, `tests/test_generic_gpu_hud_*`, `tests/test_generic_amf_p*`, `src/native/generic/d3d11_generic/tg_gpu_hud.*`, `tg_amf_collect.h`, `tests/native/test_amf_nonblocking_collect.cpp` itd.);
  - 4 kopii `.bak`/`.before_*` DLL/PYD w `runtime/`.
  Nie są to zmiany nowsze niż P10.48 (daty do 26.11), tylko pliki pominięte w tamtej kopii. Zabezpieczono je w P10.49 (pkt 2).

## 2. Zabezpieczenie danych lokalnych

Nic nie zostało usunięte bez kopii. Wszystkie kopie zweryfikowano.

1. **`refs/backup/p10-49-local-20261127` = `a6a6c3af43518c087d5925a045757a775601b62e`** (rodzic `04f1c77`; utworzony przez tymczasowy indeks, bez zmiany indeksu repozytorium). Zawiera wszystkie zmiany śledzone (z usunięciem `agent.md` i lokalnym `def_layout.json`) oraz **wszystkie** pliki nieśledzone, nieignorowane (~8 MB). Weryfikacja: `git hash-object` każdego pliku z drzewa roboczego = blob w kopii → **0 różnic**. Ref nie jest gałęzią i nie został wypchnięty.
   Przywrócenie pliku: `git checkout refs/backup/p10-49-local-20261127 -- <ścieżka>`.
2. **`stash@{0}`** (`7f9f078`): `P10.49 pre-main local tracked changes on 04f1c77 (also refs/backup/p10-49-local-20261127)` — te same zmiany śledzone, odwracalnie odłożone przed fast-forward (zamiast `restore`/`checkout -- .`).
3. **Kopia plikowa** `C:\_DEV\backups\SportCamHUD-generic_P10_49_pre_main_20261127\` (nowy podkatalog w istniejącej lokalizacji backupów, nic nie nadpisano):
   - `root\def_layout.json`, `root\presets\` (10 presetów), `appdata_SportCamHUD\` (`app_preferences.json`, `export_queue.json`), `git_status_porcelain_ignored.txt`, `tracked_changes_vs_04f1c77.diff`, `SHA256SUMS` (16 plików, `sha256sum -c` → 0 błędów);
   - `colliding_untracked\` + `colliding_untracked.SHA256SUMS` — 13 plików nieśledzonych, które `main` zaczął śledzić (kopia → `cmp` → dopiero wtedy usunięcie z drzewa): 6 identycznych z `main` oraz 7 różnych (`src/ffmpeg/generic_gpu_hud.py`, `generic_stage_timing.py`, 4 testy, fixture `chart_frame_layout.json`) i ignorowany `Raporty/RAPORT_NVIDIA_AV1_DLL_DISTRIBUTION.md` (lokalna wersja ≠ `main`);
   - `runtime_replaced\nvidia\bin\telem_nvenc_native.dll` — poprzednia, nieaktualna DLL NVIDIA Native (`790de0e9…ced0c`, 3 975 639 B, 7.11), zastąpiona przypiętą wersją.
4. Ustawienia poza repozytorium (`%APPDATA%\SportCamHUD`) i cache map (`cache\`, `~\.telem_map_tiles`) nie były zmieniane. Po wszystkich testach `app_preferences.json`, `export_queue.json`, `presets\` i `def_layout.json` są bajtowo identyczne z kopią (`def_layout.json` sha256 `462b3654…8d4f8651`).

Niezintegrowane eksperymenty pozostają **tylko w kopiach** i nie zostały przywrócone nad `main`: instrumentacja Generic GPU HUD/AMF P1–P2 (`telem_d3d11_generic.cpp/.h`, `generic_d3d11*.py`, `streaming.py`, `shared_memory.py`, `compositor.py`, `prepared_hud_frames.py`, `render_mixin.py`, `main_window.py`), liczniki cache czcionek NVIDIA (`font_cache.cpp`, `hud_profile_counters.h`) i refaktor `src/indicators/time_display.py` (wydzielenie `time_display_value_strings`/`compose_time_display_block` na potrzeby GPU HUD). **Uwaga dla P10.50 (czas letni/zimowy):** lokalny refaktor `time_display.py` istnieje w `refs/backup/p10-49-local-20261127`, ale nie dotyczy strefy czasowej. Nie przywracać go bez osobnej decyzji.

## 3. Konsolidacja Git

```
git fetch --all --tags --prune
git merge-base --is-ancestor origin/main b659540   -> TAK
git ls-remote origin refs/heads/main               -> b6e4b81 (bez nowych zmian)
git push origin b6595402fd57f7997fdb70b4836ad3aba75a321b:refs/heads/main
   b6e4b81..b659540  -> main        (fast-forward, bez --force)
git stash push -m "P10.49 ..."   (zmiany śledzone)
git merge --ff-only origin/main  -> 04f1c77..b659540
git checkout refs/backup/p10-49-local-20261127 -- def_layout.json ; git reset -- def_layout.json
```

Nie tworzono gałęzi ani katalogów roboczych. Nie wykonywano `reset --hard`, `clean`, `rebase` ani force push. Nic nie zostało zatwierdzone lokalnie (P10.49 nie ma commitu). Raport i dowody leżą wyłącznie w `Z:\SportCamHUD-raporty\Raporty`.

## 4. Runtime (provisioning z GitHub Releases)

- `python tools/provision_runtime.py --vendors common,amd,intel,nvidia,generic,generic_pascal,app --check`: 1 problem — `HASH MISMATCH runtime/nvidia/bin/telem_nvenc_native.dll` (stara lokalna DLL z 7.11). Opcjonalne `intel/bin/avdevice-63.dll`, `avfilter-12.dll` (`required: false`, nieużywane) — MISSING bez znaczenia.
- Starą DLL skopiowano do backupu (`cmp` OK), następnie `provision_runtime.py --vendors common,amd,nvidia,generic,generic_pascal,app` → `[nvidia] downloaded` z wydania `nvidia-native-av1-ac15fed` (pin `e13c9149…23cc3`, 3 980 116 B) → **`provision: OK`**.
- `runtime/generic/bin_pascal` (5 DLL FFmpeg NVENC 13.0) pobrane z `runtime-p10-48`.
  **Obserwacja (bez poprawki):** pobranie nastąpiło już przy wywołaniu z `--check`, czyli `--check` dla `generic_pascal` nie jest w pełni „tylko weryfikacją”. Zgłoszone do kolejnych etapów.
- Niezależna weryfikacja SHA-256 (osobny skrypt): `runtime_manifest.json` 11/11 obecnych plików OK, Intel FFmpeg przez `provided_by` → `generic/bin` (OK); `ffmpeg_runtime_manifest.json` 5/5 OK; `ffmpeg_runtime_pascal_manifest.json` 5/5 OK; `libmpv-2.dll` i `wzor/rower_ico.png` OK.
- Starsze kopie `*.bak*`/`*.before_*` w `runtime/` pozostawiono (nieśledzone, zabezpieczone w refie). Nie nadpisywano działających DLL innymi wersjami.
- Uruchamianie: `Start_SportCamHUD.cmd` → `python SportCamHUD.py` (brak `.venv`, `C:\Python\python.exe` 3.10.11 z kompletem zależności: PySide6 6.11.1, numpy, Pillow, OpenCV, psutil). Tytuł okna: `SportCamHUD v1.15 — b659540`.

## 5. Walidacja (wyłącznie z `C:\_DEV\SportCamHUD-generic`)

Dane kanoniczne wg `BENCHMARKS.md`: `Video/GX020079.MP4` + `Video/GX020079.fit` (odczyt z `C:\_DEV\SportCamHUD-p10-41-rtx\Video`, tylko do odczytu; 4K HEVC Main10 HLG, `rotation=-180`). Layout: `def_layout.json` użytkownika z katalogu głównego, kopiowany przez harness do prywatnego `TELEM_CONFIG_DIR`. Harnessy kanoniczne: `tools/generic_d3d11_supervise.py` + `tools/generic_d3d11_real_export.py` (Generic), `tools/nvidia_short_real_export.py` (NVIDIA Native), `SportCamHUD.py --test-first-preview` / `tools/first_preview_harness.py` (GUI). Opakowanie nadzorcze: skrypt P10.48 `run_smoke.py`/`run_preview_smoke.py` przeniesiony bez zmian logiki (cel = katalog główny, interpreter `C:\Python`). Izolowane TEMP/APPDATA/USERPROFILE, ciepły cache map z P10.42 (kopia per próba), outer timeout 420 s / 200 s, kontrola procesów potomnych. Dowody: `Z:\SportCamHUD-raporty\Raporty\GENERIC_P10_49_MAIN_CONSOLIDATION\smoke\`.

| Test | Wynik | Szczegóły |
| --- | --- | --- |
| Generic HEVC 4K, balanced, 40M, **120 kl.** | **PASS** | rc 0, `actual_backend=generic_d3d11 actual_encoder=hevc_nvenc actual_adapter=NVIDIA GeForce RTX 5070 Ti fallback_reason=none`; HEVC Main 10 `yuv420p10le`, BT.2020/`arib-std-b67`, 3840×2160, `rotation=-180`, 120/120 kl.; dekodowanie V+A rc 0; TEMP pusty, 0 procesów; render 15,3 FPS / user 12,0 FPS (krótka próba, zdominowana rozruchem, nie benchmark), wall harnessu 39,8 s |
| NVIDIA Native **AV1 P1**, 40M, **120 kl.** | **PASS** (eksport, mux, procesy) / **PARTIAL** (TEMP harnessu) | rc 0, `actual_backend=nv actual_encoder=nv fallback_reason=none`, `[NVIDIA PRESET] preset=P1`, `[NVENC CONFIG] codec=av1`; AV1 Main `yuv420p10le` HLG, 3840×2160, `rotation=-180`, 120/120 kl.; dekodowanie rc 0; potok 266 FPS. W TEMP próby został `SportCamHUD_prepared_gen_*`, bo `nvidia_short_real_export.py` wywołany bezpośrednio nie woła `cleanup_temporary_resources` (P10.48 używał nakładki `native_close.py`, której nie ma w repozytorium). Normalne zamknięcie aplikacji sprząta TEMP (test GUI poniżej). |
| **LIVE MUX** | **PASS** | Generic: `[GENERIC D3D11 LIVE MUX] audio=copy` (FFmpeg z `runtime\common\ffmpeg`, wejście audio = oryginalny MP4); NVIDIA: `[NVIDIA LIVE MUX] audio=copy segments=1 video_ts=setts`. Pakiety AAC identyczne (framemd5) z pierwszymi pakietami źródła: 187/187 (Generic) i 188/188 (AV1). **Brak plików audio pośrednich** (`.aac/.wav/.m4a/...` = 0) |
| GUI: otwarcie MP4 + FIT, HUD, podgląd (zwykłe okno Qt) | **PASS** | rc 0, pierwsza widoczna klatka po 10,4 s, `hud_frame=done`, mapa gotowa (74 kafelki, 20 pobranych), HUD ukryty na Ustawieniach, provider współdzielony; zrzut: poprawna orientacja, HUD, mapa, kompas, wykresy |
| Prawidłowe zamknięcie aplikacji | **PASS** | test GUI: wyjście 0, TEMP pusty, 0 żywych procesów potomnych; sonda koderów: `GUI closeEvent complete`, `PREVIEW RESOURCE RELEASE reason=app_shutdown worker_alive=0`; po testach brak procesów `python/ffmpeg/ffprobe` |
| Dostępność Generic i NVIDIA Native w GUI | **PASS** (sonda uzupełniająca, niekanoniczna) | Koder: `auto`, `nv`, `cpu`, `generic`; Backend NVIDIA: `NVIDIA Native D3D11`, `NVIDIA CUDA`; kodek NVIDIA: AV1 10-bit HDR, H.265 Main10/HDR, H.264, H.265 8-bit |
| Zachowanie ustawień użytkownika | **PASS** | `def_layout.json`, `presets\`, `%APPDATA%\SportCamHUD\*` bajtowo równe kopii po wszystkich testach |

Nie uruchamiano pełnego pytest ani benchmarków (zgodnie z zakresem). AMD, Intel, Pascal: **NOT TESTED** w tym zadaniu (brak sprzętu na stanowisku; zwalidowane w P10.45–P10.48B).

## 6. Katalogi SportCamHUD na RTX — propozycja porządkowania

Rozmiary: `du -sm` z 2026-11-27. **Żaden katalog nie został usunięty ani zmieniony** (poza odczytem i tworzeniem twardych dowiązań do plików). Usunięcie wymaga Twojej zgody.

Zabezpieczenia wykonane w P10.49 dla katalogów-kandydatów:
- `refs/backup/p10-49-generic_20261113-snapshot` = `8624f4bab34e0b999098bedd1ab27c0e3d509d07` (w repozytorium `SportCamHUD-generic`): drzewo robocze `SportCamHUD-generic_20261113` (zmiany śledzone na `04f1c77` + 247 plików nieśledzonych, bez osadzonego `python/`), weryfikacja `hash-object` → 0 różnic;
- `refs/backup/p10-49-generic-gpu-hud-rc1` = `df35daafd8e01a24d2bf4427b60dbd1c3269bdd3`: 575 plików źródłowych/konfiguracyjnych/dokumentacji pakietu RC1 (bez `python/`, `build/` i binariów), weryfikacja → 0 różnic;
- twarde dowiązania NTFS (bez dodatkowego miejsca; dane przetrwają usunięcie katalogu źródłowego):
  - `C:\_DEV\SportCamHUD-packages\p10-48-release\`: ZIP portable `b659540` + `.sha256` (OK), `RELEASE_CANDIDATE_P10_48.json`, `runtime-release\` (8/8 OK z `SHA256SUMS.txt`, + 2 paczki NVIDIA), `map-warm-p10-42.sqlite`;
  - `C:\_DEV\SportCamHUD-generic\Video\GX020079.mp4` / `.fit` (kanoniczne dane z `BENCHMARKS.md`, ignorowane przez Git) — katalog główny ma teraz własne dane benchmarku;
  - `C:\_DEV\backups\SportCamHUD-generic_P10_49_pre_main_20261127\unique_binaries\`: DLL Generic GPU HUD RC1 (`1275ee5b…`, `12bfc1be…`) i lokalna, nieprzypięta DLL AV1 z `av1-distribution\local` (`0d515ebf…` + zip `e6a3917d…`).

| Katalog | Rozmiar | Zawartość unikatowa | Stan zabezpieczenia | Bezpieczne usunięcie |
| --- | ---: | --- | --- | --- |
| `C:\_DEV\SportCamHUD-p10-41-rtx` | 15 325 MB | Git: `integration/p10-42-unified` = `b659540` = `main`; gałęzie lokalne na `origin` (0 niewypchniętych commitów). Nieśledzony: raport P10.41 (identyczny w `Z:`). Ignorowane: `Video\` (kanoniczne GX020079), `dist\p10-41…p10-48` (~13,9 GB surowych dowodów testów P10.41–P10.48: krótkie MP4, logi, pytest), pakiet portable i paczki runtime P10.48, ciepły cache map, `.venv`, runtime | Kod: GitHub. Pakiet P10.48 + runtime: GitHub Release `runtime-p10-48` + dowiązania w `SportCamHUD-packages\p10-48-release`. Video + cache map: dowiązania. Raporty: `Z:`. **Surowe dowody `dist\` nie są skopiowane osobno** | **TAK, po zgodzie.** Jeśli surowe dowody P10.41–48 mają zostać, przenieść wcześniej `dist\` na `Z:` (≈14 GB; wolne 31 GB) |
| `C:\_DEV\SportCamHUD-av1-distribution` | 4 539 MB | Bez Git. Workspace walidacji dystrybucji AV1: `portable\` (1,5 GB), `winlibs\` + archiwum `.7z` (1,6 GB, toolchain do pobrania), `clean\` (1 GB), `fixture\` (GX020079, identyczne bajtowo), `published-validation\` (59 MB wyników), `local\` (nieprzypięta DLL AV1) | DLL AV1 przypięta: Release `nvidia-native-av1-ac15fed`. Lokalna DLL: dowiązanie w backupach. Raport: `Raporty/RAPORT_NVIDIA_AV1_DLL_DISTRIBUTION.md` w `main`. `published-validation\` nie jest skopiowane | **TAK, po zgodzie** (opcjonalnie wcześniej skopiować `published-validation\`, 59 MB) |
| `C:\_DEV\SportCamHUD-generic_20261113` | 2 571 MB | Kopia z 13.11 na `04f1c77`: 64 zmiany śledzone (17 wersji plików niewystępujących w innych kopiach — stany pośrednie, zastąpione przez `main`), 247 plików nieśledzonych, osadzony `python\` (878 MB) | `refs/backup/p10-49-generic_20261113-snapshot` (0 różnic). Gałęzie i refy znane w głównym repozytorium | **TAK, po zgodzie** |
| `C:\_DEV\SportCamHUD-nvidia-av1-fix` | 1 712 MB | Czysty checkout `fix/nvidia-native-av1-presets` = `ac15fed` (na `origin`, tag), 0 zmian, 0 nieśledzonych; ignorowane `build\`, `cache\`, przypięta DLL | Wszystko w GitHub (gałąź, tag, Release) | **TAK, po zgodzie** |
| `C:\_DEV\SportCamHUD_Generic_GPU_HUD_RC1` | 686 MB | Pakiet RC1 Generic GPU HUD (bez Git, brak ZIP w `SportCamHUD-packages`); eksperyment niezintegrowany z `main` | Źródła: `refs/backup/p10-49-generic-gpu-hud-rc1`. DLL GPU HUD: dowiązania w backupach. Raporty RC1: `Z:` | **TAK, po zgodzie** |
| `C:\_DEV\SportCamHUD_RC2_AMF_P2_TEST` | 652 MB | Rozpakowany `SportCamHUD_RC2_AMF_P2_TEST.zip`; różnice wobec ZIP tylko `cache\`, `__pycache__\` i generowany `scratch\gui_nvidia_runtime_snapshot.json` | ZIP + `.sha256` (OK) w `SportCamHUD-packages` | **TAK, po zgodzie** |
| `C:\_DEV\SportCamHUD_RC2_AMF_P1_1_TEST` | 1 MB | Pusty katalog | ZIP + `.sha256` (OK) w `SportCamHUD-packages` | **TAK, po zgodzie** |

Razem do odzyskania ≈ **25,5 GB** na `C:` (obecnie ~2,6 GB wolnego).

**Zostają (nie są kandydatami):** `C:\_DEV\SportCamHUD-generic` (katalog główny), `C:\_DEV\SportCamHUD-packages` (8,3 GB, pakiety), `C:\_DEV\backups` (912 MB, z P10.49), `C:\_DEV\SportCamHUD-raporty` (checkout gałęzi `reports`, 378 MB), `C:\_DEV\SportCamEvaluator` (osobny projekt). Historyczny `C:\_DEV\SportCamHUD`: nie istnieje.

Po decyzji o usunięciu: refy `refs/backup/*` istnieją tylko lokalnie w `C:\_DEV\SportCamHUD-generic\.git`. Nie należy go usuwać ani klonować na nowo bez wcześniejszego wypchnięcia tych refów lub zrobienia `git bundle`.

## 7. Procedura aktualizacji pozostałych komputerów (AMD, Surface, komputer służbowy)

Cel: każdy komputer ma `C:\_DEV\SportCamHUD-generic` na gałęzi `main` (`b659540` lub nowszej). Komputerów nie przełączano. Procedurę wykonuje się ręcznie albo przez agenta na danym stanowisku.

1. Zamknąć SportCamHUD. W `C:\_DEV\SportCamHUD-generic`:
   `git status -sb`, `git rev-parse HEAD`, `git branch --show-current`, `git remote -v`, `git fetch origin --tags --prune`.
2. **Backup przed zmianami** (nigdy nie nadpisywać istniejącego):
   - ref z pełnym stanem (zmiany śledzone + nieśledzone) przez tymczasowy indeks:
     `$env:GIT_INDEX_FILE="$env:TEMP\bk.idx"; git read-tree HEAD; git add -A; $t=git write-tree; Remove-Item Env:GIT_INDEX_FILE; $c=git commit-tree $t -p HEAD -m "backup przed main"; git update-ref refs/backup/<etap>-local-<data> $c`,
     następnie weryfikacja `git hash-object` vs `git rev-parse <ref>:<plik>`;
   - kopia plikowa do `C:\_DEV\backups\SportCamHUD-generic_<etap>_<data>\`: `def_layout.json`, `presets\`, `%APPDATA%\SportCamHUD\`, lista `git status --porcelain --ignored`, `SHA256SUMS`.
3. Odłożyć zmiany śledzone: `git stash push -m "<etap> pre-main"`. Pliki nieśledzone, które `main` zaczął śledzić (`git ls-files --others` ∩ `git ls-tree -r --name-only origin/main`), skopiować do backupu i dopiero wtedy usunąć z drzewa.
4. Przejść na `main`: jeśli bieżąca gałąź to `main` → `git merge --ff-only origin/main`. Jeśli inna (np. `integration/p10-42-unified`, `fix/...`) → `git switch main` (lub `git switch --track origin/main`, gdy brak lokalnego `main`), potem `git merge --ff-only origin/main`. Gdy ff-only się nie powiedzie: **stop i zgłoszenie** (bez rebase i force).
5. Przywrócić layout użytkownika, jeśli był zmieniony: `git checkout refs/backup/<ref> -- def_layout.json; git reset -- def_layout.json`. **Nie przywracać** starego kodu ani DLL.
6. Runtime: najpierw `python tools/provision_runtime.py --vendors <lista> --check`, potem bez `--check`:
   - AMD: `common,amd,generic,app`;
   - Surface (Intel): `common,intel,generic,app`;
   - komputer służbowy (Pascal P400 + Intel UHD 730): `common,nvidia,intel,generic,generic_pascal,app`.
   Plik z `HASH MISMATCH` (poza DLL NVIDIA, którą narzędzie samo zastępuje) przenieść do `C:\_DEV\backups\...\runtime_replaced\` i ponowić provisioning. Wynik: `provision: OK`.
7. Krótka walidacja: `SportCamHUD.py --test-first-preview` (GX020079 + FIT) oraz jeden eksport 120 klatek kanonicznym harnessem na koderze danego stanowiska (AMD Native / Intel Native / Generic / NVIDIA Native Pascal). Kontrola: rc, `ffprobe`, LIVE MUX `audio=copy`, brak plików audio pośrednich, TEMP, procesy.
8. Raport do `Z:\SportCamHUD-raporty\Raporty\`, ntfy `MalcerzPOP`.

## 8. Ograniczenia i ryzyka

- Walidacja tylko na RTX 5070 Ti. AMD/Intel/Pascal z `main`: NOT TESTED w P10.49 (te same binaria i commit co w P10.48A/B).
- AV1: TEMP pozostawiony przez sam harness `nvidia_short_real_export.py` (brak sprzątania w tym narzędziu), nie przez aplikację. Brak poprawki (zakaz zmian funkcjonalności).
- `provision_runtime.py --check` pobrał `bin_pascal` (efekt uboczny trybu sprawdzania).
- W globalnym `%TEMP%` (`J:\pip\tmp`) jest ~450 starszych katalogów `SportCamHUD_prepared_*`/`SportCamHUD_harness_*` (343 MB, 18–26.11) z wcześniejszych etapów; w P10.49 nie powstał żaden nowy. Nie usuwano ich.
- Dysk `C:` ma ~2,6 GB wolnego miejsca. To ryzyko dla eksportów i provisioningu; porządkowanie z pkt 6 je zmniejszy.
- Pole `frames_rendered` w statystykach NVIDIA Native pokazuje 1131 (długość materiału) przy eksporcie 120 klatek. To istniejąca semantyka statystyk, poza zakresem.
- Znane problemy na kolejne etapy: P10.50 (czas letni/zimowy: 07:00 zamiast 06:00 w nagraniach zimowych — **nie rozpoczęto**), GPS, HUD, bateria, nierozstrzygnięte wyniki pytest.

## 9. Status końcowy

**PASS** — `main` = `b659540` lokalnie i na GitHub, katalog główny zaktualizowany i uruchamialny, runtime zweryfikowany SHA-256, dane lokalne zabezpieczone (ref + stash + kopia plikowa), walidacja RTX zaliczona (AV1: TEMP harnessu jako PARTIAL, bez wpływu na wynik eksportu). Żaden katalog nie został usunięty.

## 10. ntfy

Wysłano na temat `MalcerzPOP`: HTTP 200, id `uHKGx65VNblJ` (potwierdzone odpowiedzią JSON ntfy.sh). Tytuł: `SportCamHUD P10.49 PASS`; treść: status, SHA `b6595402fd57`, wyniki testów i ścieżka raportu.

## 11. Usunięcie katalogów (po zgodzie użytkownika, 2026-11-27)

Na wyraźne polecenie użytkownika („Delete all 7”) trwale usunięto: `SportCamHUD-p10-41-rtx`, `SportCamHUD-av1-distribution`, `SportCamHUD-generic_20261113`, `SportCamHUD-nvidia-av1-fix`, `SportCamHUD_Generic_GPU_HUD_RC1`, `SportCamHUD_RC2_AMF_P2_TEST`, `SportCamHUD_RC2_AMF_P1_1_TEST`. Przed usunięciem żaden proces nie używał tych katalogów.

Po usunięciu sprawdzono:
- wolne miejsce na `C:`: z ~2,4 GB na **27 GB**;
- dane z twardych dowiązań są nadal czytelne: ZIP portable `b659540` (sha256 OK), `runtime-release` 8/8 OK, `map-warm-p10-42.sqlite`, `SportCamHUD-generic\Video\GX020079.mp4/.fit`, `unique_binaries\*`;
- refy `refs/backup/p10-49-local-20261127`, `p10-49-generic_20261113-snapshot`, `p10-49-generic-gpu-hud-rc1`, `p10-48-local-20261126`, `p10-43-local-20261126` istnieją;
- `SportCamHUD-generic`: `## main...origin/main`.

Utracone zgodnie z decyzją: surowe dowody testów `dist\p10-41…p10-48` (~14 GB; raporty pozostają w `Z:`), `av1-distribution\published-validation\` (59 MB), odtwarzalne środowiska (`.venv`, `python\`, toolchain winlibs, runtime przypięty w Releases).

Pozostały: `SportCamHUD-generic`, `SportCamHUD-packages`, `SportCamHUD-raporty`, `backups`, `SportCamEvaluator`, `Garmin` oraz luźny plik `C:\_DEV\def_layout.json`, który istniał wcześniej i nie był ruszany.
ntfy cleanup: HTTP 200, id fDDeyjLWkKtG.
