# RAPORT_GENERIC_D3D11_P1E_INTEGRATION — samowystarczalna aplikacja z Generic D3D11

- **Data:** 2026-10-31 (20:58–21:12)
- **Nowa gałąź:** `feature/generic-d3d11-integration` — worktree `C:\_DEV\SportCamHUD-generic-integration`
- **Nowe HEAD:** commit z tym raportem na `35bf77c` (patrz §5)
- **Status ogólny: SUKCES z zastrzeżeniami** — świeży `git clone` gałęzi buduje Generic, uruchamia aplikację i kończy eksporty; zastrzeżenia: brak wizualnego dowodu podglądu z przechwytu ekranu (§8), `telem_nvenc_p400.dll` na gałęzi = wersja ze snapshotu, nie z bieżącej instalacji (§9), Main10 GPU na tym AMD nadal tylko DIAGNOSTIC ONLY.
- **Dowody:** `Raporty/GENERIC_D3D11_P1E/` (JSON, wycinki logów); pełne logi/MP4: `D:\SCH_GENERIC_P1E\`.

## 1. Audyt stanu Git (zweryfikowany, nie przepisany z raportów)

| commit | pełny SHA | opis | gałąź |
|---|---|---|---|
| `551345f` | 551345fef7e9… | Generic P0 | feature/generic-d3d11 |
| `9564d47` | 9564d476d1be… | Generic P1.A | feature/generic-d3d11 |
| `7a8a3e2` | 7a8a3e258f5e… | Generic P1.B–D | feature/generic-d3d11 |
| `7b119f0` | 7b119f069e82… | raport P1 (HEAD starej gałęzi Generic) | feature/generic-d3d11 |
| `5e0cc0f` | 5e0cc0f67e7e… | snapshot aplikacji 2026‑10‑29, rodzic `1601497` | **brak gałęzi** |
| `3fa4f15` | 3fa4f15d962e… | HEAD `nvidia/p400-route-culling` (22 commity po `1601497`) | nvidia/p400-route-culling |

Worktree przed i po: `C:\_DEV\SportCamHUD` (nvidia/p400-route-culling @ 3fa4f15, 1334 wpisy statusu — **nietknięty**), `C:\_DEV\SportCamHUD-generic-d3d11` (feature/generic-d3d11 @ 7b119f0 — **nietknięty, punkt powrotu**), `SportCamHUD-gui-baseline`, `SportCamHUD-gui-regression` (nietknięte, „prunable”). Nowy: `C:\_DEV\SportCamHUD-generic-integration`. Katalog testu świeżego klonu: `C:\_DEV\SportCamHUD-p1e-fresh` (osobny klon, nie worktree).

## 2. Wybór bazy i uzasadnienie

Porównanie (tylko zacommitowane wersje; stan roboczy użyty wyłącznie do wskazania, którą wersję użytkownik faktycznie uruchamia):

| kandydat | wynik |
|---|---|
| `feature/generic-d3d11` (na `3fa4f15`) | nie uruchamia eksportu z czystego checkoutu (`AttributeError: … export_readiness_state` — P1) |
| `main`, `origin/main`, `fix/gui-freeze-hud-composite`, `cpu-optimization`, `fix/gui-licenses-control-locks` | brak `src/config_paths.py`, `project_preparation.py`, `prepared_hud_frames.py` — niekompletne |
| `5e0cc0f` sam | kompletne GUI/HUD/telemetria, ale bez 22 późniejszych commitów linii użytkownika (P400 culling, selektor GPU P1.6, NVIDIA modern) |
| **`5e0cc0f` + scalenie `3fa4f15`** | **wybrana**: 11 konfliktów; w 10 z nich kopia robocza użytkownika jest bajtowo równa stronie `3fa4f15` (i to ona jest późniejszą, większą wersją tej samej pracy); `runtime_paths.py` — `3fa4f15` zawiera selektor DLL P1.6 zastępujący prostszy wybór P400 ze snapshotu |

Wynik bazy (`5ac8f4a`): **230 z 236** śledzonych plików `.py` w `src/` i `tools/` jest bajtowo identycznych z działającą aplikacją użytkownika; 6 różni się wyłącznie niezacommitowanymi zmianami NVIDIA użytkownika (`nvidia_config.py`, `nvidia_native_exporter.py`, `prepared_native_hud.py`, `runtime_paths.py`, `tools/nvidia_hud_parity_crops.py`, `tools/nvidia_short_real_export.py`) — celowo nieprzeniesione. W aplikacji użytkownika istnieje dodatkowo 8 nieśledzonych narzędzi diagnostycznych NVIDIA (`tools/nvidia_alpha_*` itd.) — nie są potrzebne do działania.

Uwaga: scalenie przenosi na gałąź integracyjną pracę NVIDIA z `3fa4f15`, bo jest ona częścią aplikacji, którą użytkownik uruchamia; nie modyfikowano gałęzi `nvidia/p400-route-culling` ani żadnego worktree.

## 3. Przeniesione zmiany Generic (selektywnie)

`git cherry-pick -n 551345f 9564d47 7a8a3e2 7b119f0` → bez konfliktów, każdy plik współdzielony przejrzany przed commitem:

- nowe: `src/native/generic/` (DLL, ABI check, shadery, Lanczos‑3), `src/ffmpeg/generic_d3d11.py` (DXGI, izolowany probe), `src/ffmpeg/generic_d3d11_exporter.py` (plan, fallback, adapter live mux), `third_party/ffmpeg-headers/`, manifest runtime, DLL, narzędzia (build, harness, nadzór, parytet, A/B), testy, dokumentacja, raporty P0/P1;
- haki we wspólnych plikach (59 linii): `streaming.py` (gałąź `generic`, `Popen` → `else`, warunek rotacji 180), `backend_capabilities.py` (walidacja `generic`), `detection.py` (`generic` w liście CPU), `render_mixin.py` (mapa: konsument `cpu` dla generic), `render_tab.py` (wpis tylko przy `TELEM_GENERIC_D3D11_DIAGNOSTIC=1`);
- 9 modułów przywróconych w P1.A jest identycznych z bazą — brak zmian.
- Rozwiązane konflikty: brak w etapie przenoszenia; konflikty bazy opisane w §2.

Nie zmieniano: implementacji AMF, dirty rectangles, renderowania mapy, GPU HUD, kodeków, kolejek D3D11, domyślnego wyboru enkodera. Generic dostępny wyłącznie jawnie (`encoder="generic"` / `TELEM_GENERIC_D3D11_DIAGNOSTIC=1`).

## 4. Nowe zależności i odtwarzalność

- `tools/provision_runtime.py` — instaluje wyłącznie pliki z `runtime/runtime_manifest.json`, `runtime/generic/ffmpeg_runtime_manifest.json` i przypięty `libmpv-2.dll`; weryfikuje rozmiar + SHA‑256, odrzuca niezgodne, nie nadpisuje istniejących. Zainstalowane binaria zgodne z manifestami (`ffmpeg.exe d95d1567…`, `ffprobe.exe 68fdc500…`, `libwinpthread-1.dll 1bbd639c…`, FFmpeg 9.0.1 DLL `f958e8ae…` itd., `libmpv-2.dll 7079ebfb…`).
- `docs/GENERIC_D3D11_BUILD.md` — sekwencja świeżego checkoutu.
- Źródło binariów w testach: istniejąca instalacja `C:\_DEV\SportCamHUD` (tylko jako nośnik bajtów zweryfikowanych hashami z manifestów); FFmpeg 9.0.1 shared DLL = te same pliki co `runtime/intel/bin`.

## 5. Nowe commity (`feature/generic-d3d11-integration`)

| commit | opis |
|---|---|
| `5ac8f4a` | merge `3fa4f15` → baza `5e0cc0f` (konflikty → strona `3fa4f15`) |
| `f45a521` | port Generic D3D11 P0/P1 |
| `35bf77c` | provisioning SHA‑256, dokumentacja, DLL przebudowany z tej gałęzi |
| (ten commit) | raport P1.E + dowody |

Bez push, bez merge do main/AMD/Intel/NVIDIA; stara gałąź `feature/generic-d3d11` zachowana.

## 6. Test świeżego checkoutu (najważniejszy warunek) — **PASS**

`git clone --branch feature/generic-d3d11-integration --single-branch C:\_DEV\SportCamHUD C:\_DEV\SportCamHUD-p1e-fresh` → `35bf77c`, czysty status; moduły aplikacji obecne z Git (`src/config_paths.py`, `src/project_preparation.py` …); binaria nieobecne do czasu provisioningu.

| krok | wynik |
|---|---|
| `provision_runtime.py --from … --vendors common,amd,app` | OK (ffmpeg/ffprobe/libwinpthread/libmpv skopiowane po weryfikacji) |
| `build_generic_d3d11.py --ffmpeg-bin …` | **exit 0**, `ABI_OK runtime 63.1.101/63.1.101/61.1.101 (9.0.1) headers 63.20/63.10/61.14` |
| `provision_runtime.py --check --vendors common,amd,app,generic` | OK |
| `pytest tests/test_generic_d3d11_selection.py` | 12 passed |
| GUI (`TeleMGP.py --test-first-preview`, nadzorowany) | **pass**, first GUI frame 5.06 s, ready 14.2 s, mapa 8.9 s, exit 0 |
| Eksport Generic domyślny 4K/60 | exit 0, `path=CPU_X265_FALLBACK` (probe Main10 odrzucony), Main 10 HLG, 60 kl., audio 1.984 s |
| Eksport Generic DIAGNOSTIC ONLY 4K/60 | exit 0, `path=GPU hevc_amf main10=True`, Main 10 HLG, 60 kl. |

Nie kopiowano żadnych plików Python z innych katalogów.

## 7. Wyniki eksportów w worktree integracyjnym (nadzorowane, sekwencyjne)

| test | exit | ścieżka | FPS (gui) | ffprobe |
|---|---|---|---|---|
| I1 Generic 4K/300 domyślnie | 0 | **CPU_X265_FALLBACK** (= test fallbacku CPU) | 8.18 | Main 10, 300 kl., 10.010 s, audio 10.005 s, rot −180, pc/bt2020/arib‑std‑b67 |
| I2 Generic 4K/300 **DIAGNOSTIC ONLY** | 0 | GPU hevc_amf | 34.16 (P1: 34.54) | jw. |
| I3 Generic 1080p/300 **DIAGNOSTIC ONLY** | 0 | GPU, Lanczos‑3 | 61.42 (P1: 63.7 ± 1.8) | Main 10 1920×1080, 300 kl., audio OK |
| I4 AMD Native 4K/300 (kontrolny) | 0 | AMD Native AMF QUALITY | 37.47 (P1: 37.37) | Main 10 HLG, 300 kl., audio OK (bez metadanych rotacji — tak samo w P0/P1, zachowanie istniejące) |
| I5 anulowanie (Generic DIAGNOSTIC, klatka 150) | 0 | — | — | worker zakończony 0.7 s po żądaniu, częściowy MP4 150 kl./5.005 s + audio 4.992 s, brak procesów |

Krótki test kontrolny wydajności: brak istotnej regresji względem P1 (pojedyncze przebiegi, w granicach szumu P1). Długiego benchmarku 1800 klatek nie powtarzano.

Parytet 1080p Lanczos (zrzuty HUD z I3, przed kodowaniem): poza HUD Y max 1–3 / MAE 0.015–0.018, U/V max 1; HUD Y max 2 / MAE 0.079–0.082 — jak w P1.

Audio we wszystkich eksportach: live mux z oryginalnego MP4 (`-c:a copy`, ten sam przebieg), bez wydzielania/cache/remuksu.

## 8. Status uruchomienia GUI

Harness `--test-first-preview` (pełne okno, wczytanie MP4 + FIT, HUD, mapa, podgląd) w worktree integracyjnym: **pass** (first GUI frame 1.87 s, ready 11.1 s, mapa 208 kafelków, telemetria z cache). Zastrzeżenie: przechwyty ekranu harnessu (`0_visible_screen.png`, `0_visible_preview.png`) pokazują wyłącznie tapetę pulpitu — okno aplikacji nie było na ekranie w tej sesji, więc **wizualna poprawność podglądu: NOT PROVEN** (potwierdzono tylko sygnały harnessu: dostarczona klatka, widget widoczny, brak wyjątków). Poprawność HUD i mapy w wyjściu potwierdzają eksporty i parytet.

## 9. Backendy producentów

| DLL | gałąź integracyjna | `3fa4f15` | plik w instalacji użytkownika |
|---|---|---|---|
| telem_nvenc_p400_cull.dll | acc25f06 | acc25f06 | acc25f06 |
| telem_nvenc_native.dll | 81488580 | 81488580 | 81488580 |
| telem_amd_native.dll | 6ecf3987 | 6ecf3987 | 6ecf3987 |
| telem_intel_native.dll | 69859c36 (ze snapshotu) | b5d7bdc3 | **69859c36** |
| telem_nvenc_p400.dll | 3f0c419f (śledzony w snapshocie) | nieśledzony | **5bcda4c9** (nowszy, nieśledzony) |

(Identyfikatory blobów git.) Żadnej DLL nie modyfikowano. Uwaga: `telem_nvenc_p400.dll` na gałęzi to wersja ze snapshotu `5e0cc0f`, nie bieżąca nieśledzona wersja użytkownika (P1.6: SHA‑256 `b6255731…`); P400 jest niedostępny na tym komputerze — test BLOCKED. Domyślny wybór enkodera bez zmian. AMD Native: PASS.

## 10. PASS / FAIL / BLOCKED

```text
1. Gałąź zawiera kompletny kod aplikacji            PASS (230/236 .py identycznych z działającą aplikacją)
2. Build Generic bez plików z innych worktree       PASS (świeży klon, binaria wg manifestów SHA-256)
3. SportCamHUD uruchamia się                         PASS (harness), wizualny podgląd NOT PROVEN
4. Krótki eksport kończy się poprawnie               PASS (świeży klon: fallback CPU + DIAGNOSTIC GPU)
5. Backendy producentów nienaruszone                 PASS (żadna DLL nie zmieniona; p400.dll = wersja snapshotu, §9)
6. Audio live mux                                    PASS
7. Testy zakończone i zweryfikowane                  PASS (nadzór, exit code, ffprobe, brak procesów)
8. Raport                                            PASS
Generic Main10 GPU na AMD 31.0.21925 / AMF 1.4.31     BLOCKED produkcyjnie (bramka FFmpeg), DIAGNOSTIC ONLY
Intel UHD 730 / Quadro P400                          BLOCKED (brak sprzętu)
Rotacja 0°                                           NOT TESTED (brak materiału)
```

## 11. Rekomendacja P2

1. Zatwierdzić `feature/generic-d3d11-integration` jako bazę dalszych prac (lub wskazać inną) i zdecydować o 6 niezacommitowanych plikach NVIDIA oraz o bieżącej `telem_nvenc_p400.dll`.
2. Main10 na AMD: sterownik ≥ 23.30 lub minimalna natywna ścieżka AMF w Generic (też szansa na 38 FPS jak AMD Native).
3. Brudne obszary HUD z `paint_bounds` renderera (zmiana wspólnej pętli CPU z pełną regresją backendów).
4. Testy Intel UHD 730 / Quadro P400 na sprzęcie docelowym; materiał z rotacją 0°.
5. Wizualna weryfikacja podglądu w interaktywnej sesji (okno na ekranie).
