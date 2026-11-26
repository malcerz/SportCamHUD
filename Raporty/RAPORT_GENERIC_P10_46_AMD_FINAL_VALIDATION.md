# SportCamHUD — P10.46: końcowa walidacja AMD

- **Data:** 2026-11-26
- **Stanowisko:** domowy komputer AMD (24/7) — AMD Ryzen 7 7730U z Radeon Graphics (Vega iGPU, `vendor 0x1002`, `device 0x15E7`), sterownik `31.0.21925.1001`, AMF runtime `1.4.31`, Windows 11 Pro 26300. Jedna aktywna karta GPU (dodatkowo wirtualny „Microsoft Remote Display Adapter”).
- **Repozytorium / gałąź:** `malcerz/SportCamHUD`, `integration/p10-42-unified` (nie scalono do `main`)
- **Testowany kod produktu:** `51cd353db339dffc505a8151fbd0e6bf32434c5e` (commit bazowy zadania)
- **Commit końcowy (tylko poprawka harnessu):** `872b05967c54223ec1e8fdabc566d4a4a70c70ce`
- **Katalog roboczy:** istniejący `C:\_DEV\SportCamHUD-generic` (bez nowych checkoutów i gałęzi; lokalna gałąź śledzi `origin/integration/p10-42-unified`)
- **Materiał (kanoniczny, `BENCHMARKS.md` §1):** `GX020079.MP4` + `GX020079.fit` (4K HEVC Main10 HLG, `rotation=-180`, 1131 kl., 29.97 fps), layout `def_layout.json` z gałęzi (`layout_sha256` znormalizowanego layoutu w harnessie: `3ebd862c…21cd0cb`)
- **Harness:** `tools/generic_d3d11_supervise.py` + `tools/generic_d3d11_real_export.py` (`QT_QPA_PLATFORM=offscreen`, `TELEM_GENERIC_ALLOW_CPU_FALLBACK=0`, `rotation=auto`, 40M dla 4K / 20M dla 1080p), sekwencyjnie z twardym timeoutem i zabijaniem drzewa procesów; `tools/cut_export_probe.py` (cięcie, tryb kolejki); `tools/queue_restart_harness.py` (kolejka po restarcie).

## Werdykt

**PASS (z zastrzeżeniami opisanymi w „Ograniczenia”)** dla Generic AMF i AMD Native na AMD. Brak błędów blokujących wydanie w kodzie produktu. Jedyną poprawką jest błąd harnessu testowego (profil AMD Native), opublikowany w `872b059`.

| Obszar | Status |
|---|---|
| Runtime, manifesty, SHA-256, ABI | **PASS** (uwagi: wpisy `required:false` Intel raportowane jako MISSING; nieaktualny wpis `libwinpthread-1.dll`) |
| Macierz sprzętowa (7 pozycji) | **PASS** |
| SDR / 10-bit HLG | **PASS** AMD Native (HLG Main10 i HLG→SDR Main 8-bit); Generic: HLG **PASS**, SDR **NOT TESTED** (źródło HLG, Generic nie ma tone-mappingu; brak kanonicznego SDR) |
| Kontrole poprawności (sekcja 3) | **PASS** (moc CPU: niedostępna, pominięta zgodnie z zasadami) |
| Packager | **PASS (analiza statyczna)** — budowa paczki nie była uruchamiana |
| Synchronizacja raportów | **FAIL / brak synchronizatora** — ręcznie zsynchronizowano w ramach zadania |

## 1. Przygotowanie i zabezpieczenie

- Stan wejściowy: `main @ 04f1c77`, 63 zmodyfikowane pliki śledzone (m.in. `def_layout.json`, `src/**`), wiele nieśledzonych raportów i artefaktów.
- Niezależny backup (przed jakąkolwiek operacją): `%USERPROFILE%\Backups\SportCamHUD_P10_46_20261126_131818` — `tracked_changes.patch` (zweryfikowany `git apply --check -R` → RC 0), kopie 4593 zmodyfikowanych/nieśledzonych plików, 1206 ignorowanych binariów (`*.dll/*.pyd/*.exe`) z listą SHA-256, `status.txt`, `HEAD.txt`.
- Dodatkowo `git stash` (`stash@{0}`: „P10.46 pre-checkout backup of local main changes”). Lokalne zmiany **nie zostały nadpisane**; 45 z 62 plików było już bajt-w-bajt na `integration/p10-42-unified`, 17 różni się (w tym `def_layout.json`, `Start_SportCamHUD.cmd`).
- 22 nieśledzone pliki blokujące checkout: 20 identycznych z gałęzią, 2 różne (`tests/test_nvidia_cut_frame_plan.py`, `tools/verify_intel_sync.py`) — wszystkie są w backupie; usunięto je dopiero po porównaniu hashy z backupem.
- Testy używały `def_layout.json` z gałęzi; lokalny layout użytkownika jest w stash i backupie (do przywrócenia `git stash pop` po powrocie na `main`).

## 2. Runtime (`tools/provision_runtime.py`)

`--check --vendors common,amd,intel,nvidia,generic,generic_pascal,app` przed: 6 problemów; po provisioningu (`--vendors nvidia,generic_pascal`): `provision: OK`, pozostają tylko `MISSING intel/bin/avdevice-63.dll` i `avfilter-12.dll` — w manifeście `required:false`, „not imported … not shipped” (nieblokujące; skrypt mimo to je wypisuje).

| Komponent | SHA-256 (zweryfikowany) | Akcja |
|---|---|---|
| `amd/bin/telem_amd_native.dll` | `bbca75fb…7e5e54ca5f` (= pin packagera, ABI 9) | bez zmian |
| `generic/bin/telem_d3d11_generic.dll` | `12bfc1be…9bfb3eca` | bez zmian |
| `generic/bin/telem_trackup_rotate.dll` | `8b2e9790…c4403e8a7e` | bez zmian |
| `generic/bin/*` FFmpeg 9.0.1 | zgodne z `ffmpeg_runtime_manifest.json` | bez zmian |
| `generic/bin_pascal/*` FFmpeg NVENC 13.0 | zgodne z `ffmpeg_runtime_pascal_manifest.json` | **uzupełnione** (artefakt GH Actions) |
| `nvidia/bin/telem_nvenc_native.dll` | `e13c9149…a75680d23cc3` | **pobrana z release** `nvidia-native-av1-ac15fed` (poprzednia `790de0e9…` → backup; nieużywana na AMD) |
| `nvidia/bin/telem_nvenc_p400.dll` | `9ae958ea…f280ace3` | bez zmian |
| `intel/bin/telem_intel_native.dll` | `fcf2e445…dc8417106` | bez zmian |

Importy PE (parser własny): `telem_amd_native.dll` → MSVC (`MSVCP140`, `VCRUNTIME140(_1)`), `d3d11`, `D3DCOMPILER_47`, MF; **nie importuje `libwinpthread-1.dll`**, choć manifest ma ją jako `required:true` (nieaktualny wpis, nieszkodliwy). Generic DLL → `avcodec-63/avformat-63/avutil-61`, `d2d1`, `VCRUNTIME140`. Testy ABI: `test_generic_d3d11_abi_compat.py` PASS.

## 3. Wyniki sprzętowe

Wszystkie przebiegi: supervisor `exit_code=0`, brak timeoutu, `fallback_reason=none`, po każdym `0` procesów `python/ffmpeg/ffprobe/mpv`, `ffprobe` RC 0, pełne dekodowanie `ffmpeg -v error -xerror … -f null -` **RC 0**, podgląd bez zielonego obrazu (`green_dom=0.0000`).

| Backend | Profil | Rozdz. | Klatki | Status | Faktyczny backend / enkoder / adapter | FPS (pipeline / render / eff.) | Wall | VRAM ded. peak (Δ) | Moc GPU (ADLX GPUPower) śr./max, Wh | Wynik `ffprobe` |
|---|---|---|---:|---|---|---|---|---|---|---|
| Generic AMF HEVC | Balanced | 4K | 120 | **PASS** | `generic_d3d11` / `amf_native` / AMD Radeon (TM) Graphics, zero-copy 1/1 | 23.5 / 15.1 / 10.9 | 11.8 s (+37.7 s zimny load) | 1769.5 MB (+360) | 32.0 / 33 W, 0.065 Wh | Main10 yuv420p10le 3840×2160 pc/bt2020nc/HLG/bt2020, rot −180, 120/120; AAC 187 kl. 3.989 s |
| Generic AMF HEVC | Balanced | 4K | 1000 | **PASS** | jw. | 31.8 / 29.2 / 27.1 | 37.6 s | 1772.2 MB (+363) | 33.7 / 34 W, 0.318 Wh | jw., 1000/1000, 33.367 s; AAC 1564, 33.365 s |
| AMD Native HEVC | Balanced | 4K | 120 | **PASS** | `amd` / AMF `AMFVideoEncoderHW_HEVC` quality=BALANCED, P010 10-bit | render 28.4 | 8.6 s | 1768.5 MB (+360) | 28.2 / 33 W, 0.056 Wh | Main10 HLG 3840×2160, obrót wypalony w pikselach (bez displaymatrix), 120/120; AAC 188, 4.011 s |
| AMD Native HEVC | Balanced | 4K | 1000 | **PASS** | jw. | render 36.7 | 32.1 s | 1774.5 MB (+363) | 29.6 / 33 W, 0.251 Wh | jw., 1000/1000, 33.367 s; AAC 1564, 33.365 s |
| Generic AMF HEVC | Balanced | 1080p | 120 | **PASS** | `generic_d3d11` / `amf_native` | 68.3 / 31.7 / 16.5 | 8.0 s | 1599.3 MB (+186) | 28.3 / 32 W, 0.024 Wh | Main10 HLG **1920×1080**, rot −180, 120/120 |
| AMD Native HEVC | Fast | 4K | 120 | **PASS** | `amd` / AMF quality=FAST | render 26.4 | 8.3 s | 1774.7 MB | 28.2 / 31 W, 0.056 Wh | Main10 HLG, 120/120, 23.97 MB |
| AMD Native HEVC | Quality | 4K | 120 | **PASS** | `amd` / AMF quality=QUALITY | render 25.6 | 9.0 s | 1772.9 MB | 29.3 / 31 W, 0.062 Wh | Main10 HLG, 120/120, 22.83 MB |
| AMD Native HEVC SDR | Balanced, `tonemap_sdr` | 4K | 120 | **PASS** | `amd` / AMF quality=BALANCED, NV12 8-bit | render 28.5 | 8.4 s | 1655.3 MB (+241) | 27.9 / 31 W, 0.055 Wh | **HEVC Main yuv420p tv/bt709/bt709/bt709**, 120/120 |

Dodatkowo (pierwszy przebieg AMD bez `TELEM_MAX_FRAMES`): AMD Native Balanced, pełny klip **1131/1131** kl., render 33.5 FPS, 37.9 s, `RC=0`, dekodowanie RC 0.

Uwagi pomiarowe:
- FPS „render” AMD Native i Generic nie są wprost porównywalne z „pipeline” Generic (różne definicje w statystykach backendów). Krótkie przebiegi 120 kl. są zdominowane przez start; do porównania wydajności miarodajne są 1000 kl.: **Generic 29.2 FPS vs AMD Native 36.7 FPS** (render), wall 37.6 s vs 32.1 s.
- Pierwszy przebieg Generic miał zimny load 37.7 s (cache telemetrii/map); kolejne 2.3–2.9 s.
- Moc CPU (Package Power): brak źródła (Core Temp/HWiNFO/LHM nieuruchomione) → pominięta, bez estymacji. Moc GPU: ADLX GPUPower (sensor dostępny).
- Brak optymalizacji wydajności w tym zadaniu.

### VBR i zmienny QP

- Generic: `amf_native … preset=BALANCED rc=PEAK_CONSTRAINED_VBR target=40000 max=50000 vbv=80000 kbit gop=60 profile=2 depth=10`.
- AMD Native: `rc=VBR target_bitrate=40000000 peak_bitrate=60000000 live_mux=yes`; GUI pokazuje `RC: VBR | QP: 35 | QP avg: 30.7`.
- Analiza bitstreamu (`src/qp_post_export.py`): strumień ma `cu_qp_delta_enabled_flag=1` → dokładne QP bloków **niedostępne** (status `unavailable`, zgodnie z zasadą nieprezentowania Slice QP jako QP). Dowody zmienności: bazowe SliceQpY w zakresie 15–37 (17–21 różnych wartości), współczynnik zmienności rozmiaru pakietów 0.41–0.88. → **VBR i zmienny QP: PASS** (bez deklarowania średniego QP z bitstreamu).

### Profile AMD Native — błąd harnessu (naprawiony)

`generic_d3d11_real_export.py` przekazywał `--profile` tylko jako `encoder_profile`, a AMD Native czyta `amd_encoder_quality` (GUI: `cmb_amd_quality`). Kontrola z **niezałatanym** harnessem: `--encoder amd --profile fast` → `[AMD ENCODER] … quality=QUALITY` (wartość z layoutu). Po poprawce (`872b059`): FAST/BALANCED/QUALITY trafiają do AMF zgodnie z żądaniem (logi powyżej). Dodano też `--amd-hdr-mode` (selektor „Tryb HDR”), aby przetestować HLG→SDR. Kod produktu bez zmian.

## 4. Kontrola poprawności

| Kryterium | Status | Dowód |
|---|---|---|
| Generic w GUI bez flag | **PASS** | `get_available_backends()` → `['auto','amd','cpu','generic']`; kolejka z GUI: `cmb_encoder=generic`; `test_generic_universal.py` PASS |
| Rzeczywisty adapter i enkoder AMF | **PASS** | `actual_backend=generic_d3d11`, `actual_encoder=amf_native`, `actual_adapter=AMD Radeon (TM) Graphics`, LUID `0000af56`; sonda `hevc_amf` (FFmpeg) zwróciła błąd otwarcia P010 i plan jawnie wybrał `amf_native` (probe OK, SPS profile 2 / 10-bit) — bez CPU |
| VBR i zmienny QP | **PASS** | sekcja 3 |
| Rozdzielczość i orientacja | **PASS** | 3840×2160 / 1920×1080; Generic: displaymatrix −180; AMD Native: obrót wypalony; klatki 60 i 900 obu backendów obejrzane — obraz i HUD poprawnie zorientowane |
| Parytet HUD (Pillow) | **PASS z obserwacją** | Klatki 60 i 900, Generic vs AMD Native: wykresy kadencji/HR z kursorem, `0 RPM` (brak danych nie przycięty), jednostki, Garmin Battery, Solar, mapa Esri track-up z trasą, nachylenie, prędkościomierz, dystans, wysokość, dane GoPro — treść i wartości zgodne. **Obserwacja:** czerwienie HUD (wskazówka, trasa, wykres HR) w AMD Native są pomarańczowe, w Generic czyste czerwone; nakładanie „SOLAR”/„8%” występuje identycznie w obu (layout). Kompas: `compass=true` w layoucie, osobnego widżetu nie wyodrębniono wizualnie — identycznie w obu backendach (**NOT PROVEN** jako osobny element) |
| Podgląd podczas eksportu | **PASS** | `preview_first.bgra` 960×540, `green_dom=0`; 1000 kl.: 67 aktualizacji, ~2.1–2.6/s; `gui_grab`: pixmapa 1112×626 mieści się w etykiecie, pełny ekran otwarty i zamknięty |
| Cięcie i synchronizacja obraz/HUD/audio | **PASS** | `cut_export_probe.py queue`, cięcie [3 s, 6 s], 240 kl.: oba backendy `done`, 240/240. Mapowanie klatek (MAE na miniaturach): wyjście 84–89 → źródło 84–89, **90 → 180**, 91–95 → 181–185 (bez pominięć i duplikatów). Audio (korelacja): przed cięciem 0 ms, po cięciu −3 ms (Generic) / +13 ms (AMD) — poniżej 1 klatki. Asercje HUD mapowania w sondzie bez błędów |
| LIVE MUX | **PASS** | `[GENERIC D3D11 LIVE MUX] audio=copy`, AMD `live_mux=yes`; brak pośrednich plików audio; różnica czasu A/V ≤ 15 ms (bez cięć) |
| Anulowanie i ponowienie | **PASS** | Generic: cancel na kl. 40 → worker zakończony, brak `export.mp4`/`.tmp`, restart 60/60 RC 0. AMD: cancel na kl. 42 → brak pliku częściowego, restart 300/300 (limit `TELEM_MAX_FRAMES`) RC 0 |
| Kolejka | **PASS** | `queue_restart_harness.py`: 2 zadania (Generic, AMD) dodane **bez uruchomienia eksportu** (0 plików), odtworzone w nowym procesie bez załadowanego projektu, oba `done`, kolizja nazwy rozwiązana (`out_1_001.mp4`), 90/90 kl., dekodowanie RC 0 |
| ffprobe i pełne dekodowanie | **PASS** | wszystkie 15 plików MP4 |
| FPS, VRAM, moc GPU | **PASS** | sekcja 3 (moc CPU niedostępna — pominięta) |
| Osierocone procesy / TEMP | **PASS z uwagą** | 0 procesów po każdym przebiegu; aplikacja czyści katalogi HUD (`[HUD TEMP] cleaned up`). Jedyna pozostałość: `SportCamHUD_prepared_gen_*` (1.8 MB) po `queue_restart_harness.py`, który kończy proces bez zamknięcia okna/controllera (inne harnessy wywołują `win.close()` + `cleanup_temporary_resources`). Artefakt własnego testu usunięto |

Testy jednostkowe (ukierunkowane, 16 s): `test_generic_universal`, `test_generic_d3d11_selection`, `test_generic_d3d11_abi_compat`, `test_nvidia_dll_selector`, `test_generic_pascal_portable`, `test_attempt_output_cancel_cleanup`, `test_temp_dir_lifecycle`, `test_amd_live_mux_audio_finalization`, `test_amd_gui_range_contract`, `test_export_queue_basic`, `test_export_queue_lifecycle` → **171 passed**.

## 5. Dystrybucja (packager)

`tools/build_portable_release.py` (analiza kodu, bez budowania paczki):
- AMD: `telem_amd_native.dll` z pinem `bbca75fb…` (= runtime), weryfikacja ABI 9 i eksportów (`verify_amd_dll`), app-local `msvcp140/vcruntime140/_1`.
- Intel: `telem_intel_native.dll` (`fcf2e445…`) + `avcodec/avformat/avutil/swresample/swscale` (avdevice/avfilter celowo pominięte — nieimportowane).
- NVIDIA Modern: `telem_nvenc_native.dll` z release `nvidia-native-av1-ac15fed` (`provision_nvidia`).
- NVIDIA Pascal: `telem_nvenc_p400.dll` z pinem manifestu (lub `download_url` release `nvidia-native-pascal-9ae958ea`).
- Generic FFmpeg: **oba warianty** — `runtime/generic/bin` (`ffmpeg_runtime_manifest.json`) i `runtime/generic/bin_pascal` (`ffmpeg_runtime_pascal_manifest.json`) z pinami SHA-256, plus `telem_d3d11_generic.dll` i `telem_trackup_rotate.dll`.
- Status: **PASS (statycznie)**; pełna budowa i uruchomienie paczki na czystym Windows 11 — **NOT TESTED**. Nie przebudowywano żadnej DLL.

## 6. Centralny magazyn raportów

- **Automatyczna dwukierunkowa synchronizacja: FAIL — nie istnieje.** Na AMD brak zaplanowanego zadania (Task Scheduler), usługi lub skryptu synchronizującego `C:\_DEV\SportCamHUD-raporty` z `origin/reports`; brak skryptu sync na gałęzi `reports`. Udział SMB `_DEV` (`C:\_DEV`) istnieje — klienci zapisują przez `Z:`.
- **Dlaczego P10.42–P10.44 nie były widoczne:** zostały zapisane przez stanowisko RTX 5070 Ti przez `Z:` do `C:\_DEV\SportCamHUD-raporty\Raporty\` (10:40, 11:15, 11:55) i pozostały **nieśledzone** w lokalnym checkoucie — nigdy nie zostały zacommitowane ani wypchnięte (brak w całej historii Git), ponieważ synchronizator opisany w `Raporty/README.md` (pkt 3) nie został wdrożony.
- **P10.45 (komputer służbowy):** dostępny na `origin/reports` (`8fe5b27`); lokalny checkout był 3 commity za `origin/reports`, a nieśledzona lokalna kopia P10.45 była bajt-w-bajt identyczna (blob `768932ba`). Po synchronizacji w tym zadaniu P10.45 jest dostępny lokalnie na AMD z historii Git.
- W tym zadaniu wykonano ręczną synchronizację (fast-forward, bez force push), publikując P10.42–P10.44 (sprawdzone pod kątem sekretów) i niniejszy raport. Wdrożenie automatu (zadanie co 5 min) wymaga trwałej zmiany konfiguracji systemu — pozostawione do decyzji użytkownika.

## 7. Ograniczenia i ryzyka

- AMD Native honoruje limit klatek wyłącznie przez `TELEM_MAX_FRAMES` (opcja harnessu `max_frames` jest ignorowana) — ograniczenie narzędzia testowego, nie funkcji użytkownika; przebiegi AMD 120/1000 wykonano z `TELEM_MAX_FRAMES`. Restart po anulowaniu AMD dał więc 300 kl. zamiast 60.
- Różnica kolorów HUD (czerwień → pomarańcz) w AMD Native względem Pillow/Generic — istniejąca ścieżka AMD, bez zmian; do osobnej analizy, nie blokuje Generic.
- Generic SDR: NOT TESTED (brak kanonicznego materiału SDR; Generic zachowuje HLG). AV1: NOT TESTED (Vega/7730U nie obsługuje AV1 encode; nie wymuszano).
- QP: tylko dowody pośrednie (Slice QP, rozmiary pakietów), bez średniego QP bloków.
- `provision_runtime.py --check` zgłasza opcjonalne Intel `avdevice/avfilter` jako MISSING; manifest AMD zawiera nieaktualny wpis `libwinpthread-1.dll` (`required:true`, nieimportowany) — kosmetyka manifestu.
- `queue_restart_harness.py` nie wykonuje normalnego zamknięcia sesji → pozostawia katalog HUD w TEMP (tylko harness).
- NVIDIA i Intel: **NOT TESTED** na tym stanowisku (brak sprzętu); backendy niezmienione.
- Packager: tylko analiza statyczna.

## 8. Rekomendacja

**PASS** dla walidacji AMD gałęzi `integration/p10-42-unified` (kod `51cd353`, harness `872b059`): Generic AMF i AMD Native działają z jawnym adapterem/enkoderem, bez fallbacku, z poprawnym HLG/SDR, VBR, orientacją, LIVE MUX, cięciem, anulowaniem, kolejką i czystym zakończeniem. **Synchronizacja raportów: FAIL** (brak automatu) — do wdrożenia osobnym zadaniem. Nie scalano do `main`.
