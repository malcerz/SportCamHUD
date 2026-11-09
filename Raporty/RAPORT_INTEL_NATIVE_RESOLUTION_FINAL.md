# RAPORT — Intel Native: domknięcie poprawki rozdzielczości

**Data:** 2026-11-09 · **Gałąź:** `main` · **Commit poprawki:** `915fe81` (rodzic `a2f6ec2`)
**Sprzęt:** Intel Iris Xe 0x46A8, sterownik 32.0.101.7085, AC · **Poprzedni raport:** `RAPORT_INTEL_VBR_AND_RESOLUTION_FIX.md`
**Status:** **PASS z ograniczeniami** (AV1 nie do przetestowania na tym GPU; ~50 FPS 4K nieosiągalne w tej sesji z powodu limitu mocy — patrz §4)

Obsługi rozdzielczości nie przebudowywano (ta sama DLL `fcf2e445…`).

## 1. Routing a kodek

**Problem:** routing Intel → Generic D3D11 mógł zamienić AV1/H.264 na HEVC (Generic na Intel koduje wyłącznie `hevc_qsv` Main10 — `VENDOR_ENCODERS[0x8086] = ["hevc_qsv"]`).

**Poprawka** (`src/ffmpeg/resolution_route.py`, `src/gui/qt/tabs/render_tab.py`):
- `decide(..., codec=)`; `RouteDecision.error`.
- HEVC Main10 → Generic tylko wtedy, gdy Native nie obsługuje źródła/rozdzielczości; ten sam kodek, HLG/BT.2020, VBR, QSV (komunikat podaje kodek).
- AV1 / H.264 w konfiguracji nieobsługiwanej przez Native → **brak routingu, brak zmiany kodeka**; `_start_render` zwraca `False`, ustawia `_render_start_rejection` i emituje `sig_error` z komunikatem (ta sama ścieżka co istniejąca walidacja kodeka; dotyczy eksportu bezpośredniego i kolejki). Log: `[RESOLUTION ROUTE] refused before export: …; codec=h264 not available on Generic`.
- HEVC 8-bit SDR nie korzysta z Native (ścieżka FFmpeg QSV) — nie jest przekierowywany.
- AV1/H.264/HEVC dla źródła 4K i wyjścia ≤ 4K zostają w Native (DLL skaluje dla każdego kodeka).
- Nigdy CPU. VBR, HDR, presety bez zmian.

## 2. Manifest i wydanie portable

Rzeczywista zawartość: `runtime/intel/bin/telem_intel_native.dll` SHA256 `fcf2e4450b7c8db60ea72d9e5911449f4fbc95fc2efe058b4904880dc8417106`, 254 976 B (policzone z pliku przed wpisaniem).

| Miejsce | Przed | Po |
|---|---|---|
| `runtime/runtime_manifest.json` (sha256/size/purpose/origin) | `dafa1b9b…` / 247 808 (nieaktualne już przed zadaniem) | `fcf2e445…` / 254 976, origin = źródło w repo |
| `tools/build_portable_release.py` `EXPECTED_SHA256` | `dafa1b9b…` | `fcf2e445…` |
| `tools/build_portable_release.py` `FORBIDDEN_SHA256` | — | + `b158f173…` (DLL z wkompilowanym 4K; zweryfikowane z pliku backupu) |

Inne weryfikacje SHA/rozmiaru tej DLL: brak (przeszukano `*.py/*.json/*.ps1/*.toml`; `tools/provision_runtime.py` czyta manifest). Backupy i inne DLL nietknięte. DLL jest w `.gitignore` (`*.dll`) — nie jest commitowana; manifest zapisuje jej hash.

**Test pakowania (rzeczywiste funkcje, bez pełnego buildu Nuitka — brak `build/nuitka/SportCamHUD.dist`):**
- `build_portable_release.copy_checked()` → skopiowana DLL `fcf2e445…` ✔; stara `b158f173…` → `Refusing superseded binary` ✔.
- Przepływ Windows 11 EXE (`tools/build_portable_exe.py` → `assemble_dist.copy_tree(runtime/…)`) → w `runtime/intel/bin` dystrybucji: `telem_intel_native.dll` = `fcf2e445…` ✔.
- **Uwaga (stan sprzed zadania, nie zmieniano):** `assemble_dist` kopiuje też `telem_intel_native.dll.before-preview-20261026` (wykluczane są tylko `.bak_`/`.prev_`) — martwy plik w dystrybucji, nieładowany.
- Pełny build portable (Nuitka + ZIP): **NOT TESTED**.

## 3. Wyniki testów (harness `--test-intel-export --wait-prepared`, ffprobe)

GX010418.MP4 + 2026-11-02_14-55-08.fit (para z eksportu użytkownika; kanoniczne pary `BENCHMARKS.md` nie istnieją na tej maszynie). Fast. Wszystkie po zmianie routingu.

| # | Test | Kod wyjścia | ffprobe | Kodek | Klatki | HDR | Rot. | Audio Δ | Bitrate (cel) | Postęp |
|---|---|---|---|---|---|---|---|---|---|---|
| F1 | 4K→1080p HEVC, direct | 0 | 1920×1080 | hevc Main 10 | 300/300 | HLG/BT.2020 | −180 | −5 ms | 11.49 (11M) | ✔ |
| F2 | 4K→720p HEVC, **kolejka** | 0 | 1280×720 | hevc Main 10 | 300/300 | HLG/BT.2020 | −180 | −5 ms | 6.27 (6M) | `pct=100.0% status=finalizing` |
| F3 | 4K→4K HEVC, direct | 0 | 3840×2160 | hevc Main 10 | 300/300 | HLG/BT.2020 | −180 | −5 ms | 40.79 (40M) | ✔ |
| F4 | 4K→1080p **H.264**, direct | 0 | 1920×1080 | **h264 High** (zachowany) | 300/300 | SDR BT.709 (jak dotąd dla H.264) | −180 | −5 ms | 11.48 (11M) | ✔ |
| F5 | 4K→5.3K HEVC (routing) | 0 | 5312×2988 | **hevc Main 10** (zachowany), Generic `hevc_qsv` GPU | 90/90 | HLG/BT.2020 | −180 | −16 ms | 42.71 (40M) | `pct=100.0%` |
| F6 | 4K→5.3K **H.264** (routing niedozwolony) | 1* | brak pliku | — (nie zmieniono na HEVC) | 0 | — | — | — | — | odmowa przed eksportem |
| — | AV1 | — | — | — | — | — | — | — | — | **NOT TESTED** (sprzęt: `AV1_AVAILABLE=False`; AV1 nie pojawia się w GUI); routing AV1 pokryty testami jednostkowymi |

\* F6: odmowa zalogowana przed eksportem; harness nie nasłuchuje odrzucenia startu i zakończył się watchdogiem (240 s) — ograniczenie harnessu, nie aplikacji (GUI pokazuje `sig_error`).

Wcześniejsze testy z poprzedniego raportu (1080p direct+kolejka, 720p, 4K 3000 kl., GPMF, VBR 6M/16M) pozostają ważne — ta sama DLL i exporter.

**VBR:** każdy przebieg `rc=2 (VBR)`, wartości GUI = przyjęte przez sterownik (np. 11000/13750/2750/1375); rzeczywisty bitrate 101–107 % celu. Poprzednio: 6M→6.21, 16M→16.53 Mb/s na identycznym fragmencie. Bez zmian w implementacji.

**Pasek postępu / finalizacja:** kolejka kończy `pct=100.0% status=finalizing` → `QUEUE DRAINED series_completed=True`; testy `test_export_finalization_lifecycle`, `test_finalization_tracker`, `test_qp_post_export_and_progress` przechodzą.

**Testy jednostkowe** (Intel, routing, rozdzielczość, finalizacja, postęp): **346 passed, 9 failed, 7 skipped**. Te same 9 testów padało przed zmianami (zweryfikowane w poprzednim etapie z przywróconym exporterem): `test_intel_av1_quantizer` ×2, `test_intel_map_broker` ×2, `test_intel_queue_native_fallback_hwdownload` ×1, `test_intel_start_seed` ×1, `test_intel_telemetry_freeze` ×2, `test_intel_vbr_control` ×1. Nowe: `tests/test_intel_native_resolution.py` (59 przypadków łącznie z route).

Snapshot commita zweryfikowany osobno: tymczasowy worktree z HEAD + tylko zestagowany diff → kompilacja i 59 testów PASS (bez pozostałych zmian użytkownika).

## 4. Kontrolowany test wydajności 4K Fast

Identyczne: materiał, layout, 1500 klatek, 40M, HEVC, source(4K), harness, AC. Naprzemiennie stara/nowa DLL (`TELEM_INTEL_NATIVE_DLL`), 120 s przerwy, start dopiero przy obciążeniu CPU < 10 %, próbkowanie co 5 s `% Processor Performance` i obciążenia; moc GPU/SoC z monitora Level Zero. Temperatury: **niedostępne** (WMI thermal: Access denied bez uprawnień administratora).

| Run | DLL | Render FPS | Moc SoC śr. | CPU perf | Obciążenie |
|---|---|---|---|---|---|
| C1 | stara | 25.86 | 15.0 W | 62 % | 45 % |
| C2 | nowa | 10.14 | 10.2 W | 51 % | 25 % |
| C3 | stara | 14.21 | 11.4 W | 54 % | 35 % |
| C4 | nowa | 13.90 | 11.4 W | 56 % | 33 % |
| C5 | stara | 22.28 | 13.6 W | 59 % | 58 % |
| C6 | nowa | 22.67 | 13.5 W | 53 % | 44 % |

- **Wszystkie 6 strumieni wideo bitowo identyczne** (MD5 `be135a31…`), wcześniej 4 przebiegi 3000 kl. — także identyczne.
- Przy tej samej mocy wyniki są równe (C3/C4: 14.2 vs 13.9; C5/C6: 22.3 vs 22.7). FPS koreluje z mocą pakietu i poziomem wydajności CPU (51–62 % — throttling/limit mocy), nie z DLL.
- **Brak dowodu regresji; różnic nie przypisano DLL.** Wyniki nadal zmienne w czasie (10–26 FPS) — przyczyna po stronie platformy (limit mocy/temperatura; w tle aktywny AnyDesk), niekontrolowalna bez uprawnień administratora.
- Poziomu ~50 FPS nie osiągnięto w tej sesji dla **żadnej** z DLL: **NOT PROVEN** w tej sesji.

## 5. Commit

`915fe81 Intel Native: encode the selected resolution; routing keeps the codec` — 11 plików, +627/−38:

`src/native/intel/d3d11_intel_pipeline/telem_intel_native.c`, `src/ffmpeg/intel_native_exporter.py`*, `src/ffmpeg/resolution_route.py`, `src/gui/qt/tabs/render_tab.py`*, `src/gui/qt/application.py`*, `runtime/runtime_manifest.json`*, `tools/build_portable_release.py`, `tools/build_intel_native.py`, `tests/test_intel_native_resolution.py` (nowy), `tests/test_resolution_route.py`, `Raporty/RAPORT_INTEL_VBR_AND_RESOLUTION_FIX.md`.

\* pliki z wcześniejszymi zmianami użytkownika: zestagowano wyłącznie hunki tego zadania (patch na bazie HEAD; dla `application.py` blob = HEAD + 2 edycje harnessu, bo kontekst nakładał się na zmiany użytkownika). Zmiany użytkownika pozostały niezacommitowane w drzewie roboczym (np. exporter: te same 92 linie co na początku). Bez `git add -A`, bez toolchainu, bez plików testowych. Ten raport: osobny commit.

## 6. Ograniczenia

- AV1: brak sprzętowego kodera na Iris Xe — eksport AV1 **NOT TESTED**; routing AV1 tylko jednostkowo.
- Pełny build portable (Nuitka/ZIP): **NOT TESTED**; przetestowano funkcje kopiowania obu przepływów.
- Harness nie wykrywa odrzucenia startu (F6 kończy watchdog).
- Wydajność ~50 FPS: **NOT PROVEN** w tej sesji (limit mocy platformy); regresja wykluczona bitową identycznością i parami o równej mocy.
- Rotacja 90/270 i rzeczywisty eksport ze źródła nie-4K: **NOT TESTED** (brak sparowanego FIT).
- GUI użytkownika (PID 19308) ma w pamięci starą DLL do restartu.

Artefakty: `C:\GoPro\TO\intel_res_20261109\` (`final/`, `perf/`, skrypty). Brak pozostawionych procesów testowych.
