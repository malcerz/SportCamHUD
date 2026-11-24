# Dystrybucja NVIDIA Native AV1 DLL

**Rekomendacja PASS** dla dystrybucji Windows x64 i trzech prób na RTX 5070 Ti. Walidacja z 24 listopada 2026 r., sterownik NVIDIA 610.88, compute capability 12.0.

## Źródła i publikacja

- Commit źródeł natywnego modułu: `ac15fed95c3b8c9688bb384e915f2600c6cd027b`. GitHub Actions zbudował DLL z commita dystrybucji `c1b26ff1539decf3e3cbdc5a0a3da49166754938` na gałęzi `fix/nvidia-native-av1-presets`. Katalog źródeł NVIDIA jest identyczny w obu commitach. [Commit źródeł](https://github.com/malcerz/SportCamHUD/commit/ac15fed95c3b8c9688bb384e915f2600c6cd027b)
- `telem_nvenc_native.dll` ma 3 980 116 bajtów i SHA-256 `e13c9149e18e452d4bdbe440968fa4c55648469ceabe255eead8a75680d23cc3`. ZIP zawiera DLL i `manifest.json`. SHA-256 ZIP to `2f347cc84d414340a4ab83314deabb01b24c7141bc48f806bff5c6160666ad94`. Publikacja zakończyła się sukcesem. [Przebieg GitHub Actions](https://github.com/malcerz/SportCamHUD/actions/runs/45411710914) · [Artefakt Actions](https://github.com/malcerz/SportCamHUD/actions/runs/45411710914/artifacts/14929825426) · [Paczka ZIP na GitHub](https://github.com/malcerz/SportCamHUD/releases/download/nvidia-native-av1-ac15fed/telem-nvenc-native-win-x64.zip)

## Zmiany dystrybucji

- `tools/build_nvidia_native.py` kompiluje produkcyjne źródła z `src/native/nvidia/d3d11_nvenc_pipeline`. WinLibs x64 POSIX/SEH/UCRT r2 dostarcza Clang 19.1.1, GCC 14.2.0 i MinGW-w64 12.0.0. Workflow przypina SHA-256 archiwum toolchaina `590b878568e86ef73e8ad4e806c6e91f19842891a289f0c0ab01970b520c31a1`. Skrypt sprawdza nagłówek NVENC SDK 13.1 z repozytorium (SHA-256 `0927c95e3ece8a0b70085c7aec7d7695f7f9e2c242dee0f03be30fcb6274a9ba`).
- Pierwsza kompilacja CI wykazała różnicę SHA-256 wynikającą ze zmiennego adresu bazowego PE. Linker ma teraz jawny adres bazowy i wyłączony znacznik czasu PE. Flagi `DYNAMIC_BASE` i `HIGH_ENTROPY_VA` oraz relokacje zachowują ASLR. Dwa lokalne buildy z różnych ścieżek i build GitHub Actions dały identyczny SHA-256 DLL.
- `.github/workflows/nvidia-native-dll.yml` buduje wyłącznie na gałęzi poprawki, sprawdza ZIP z pinem w `runtime/runtime_manifest.json`, publikuje artefakt Actions i trwały zasób prerelease. Przebieg sprawdza także pobranie opublikowanego ZIP.
- `tools/provision_runtime.py --vendors nvidia` instaluje brakującą lub zastępuje nieaktualną nowoczesną DLL. Weryfikuje rozmiar i SHA-256 względem pinu z Git oraz zgodność manifestu paczki z tym pinem. Podmienia plik dopiero po weryfikacji. `--check` sprawdza instalację bez pobierania. Uszkodzona DLL w ZIP została odrzucona przy poprawnym manifeście i zachowała poprzedni plik. Poprawna paczka zastąpiła nieaktualny plik, a kolejna weryfikacja obyła się bez pobrania. Po próbie nie pozostały pliki robocze provisioningu.
- `tools/build_portable_release.py` korzysta z manifestu wybranego commita, pobiera zweryfikowaną DLL do katalogu docelowego i rejestruje jej SHA-256 w `portable_manifest.json`. Składanie pakietu z prywatnego repozytorium korzysta z Git Credential Manager lub tokenu GitHub. Gotowa dystrybucja ma własną kopię DLL. Skorygowano też źródło istniejącego parsera GPMF w packagerze. Skrypt kopiuje go z katalogu runtime z kontrolą tego samego pinu, ponieważ binarium jest poza Git i `git archive` nie mogło go odczytać. Instrukcja instalacji jest w `README.md`.

## Walidacja na czystym checkoutcie

Świeży klon gałęzi w `C:/_DEV/SportCamHUD-av1-distribution/clean` początkowo nie miał DLL NVIDIA i `--check` zakończył się kodem 1. Provisioning pobrał DLL z prerelease przez GitHub API. Ponowny `--check` zakończył się kodem 0. Pozostałe niezbędne binaria pozyskano z istniejącej dystrybucji i zweryfikowano z pinami projektu. Natywna DLL NVIDIA w checkoutcie pochodziła z opublikowanej paczki.

Kanoniczny `tools/nvidia_short_real_export.py` uruchomiono z `GX020079.MP4` i `GX020079.fit` z `BENCHMARKS.md`, `def_layout.json`, `--encoder nv --backend native_d3d11 --start 0 --frames 120 --bitrate 40M`. Każda próba miała odrębne katalogi danych aplikacji i TEMP. Wrapper zamykał okno GUI standardową metodą po wyjściu z harnessu. Timeout eksportu wynosił 90 s, procesu harnessu 240 s, a każdego polecenia weryfikacji MP4 100 s.

W każdym eksporcie `[NVENC CONFIG]` po inicjalizacji sterownika pokazał HQ (`tuning=1`), VBR (`rc=1`), bitrate 40 Mb/s, limit 50 Mb/s i VBV 40 Mbit. GUID-y i parametry efektywne odpowiadały wartościom z walidacji naprawy.

| Próba | GUID presetu przyjęty przez sterownik | Multipass / lookahead / B-frames | AQ / temporal AQ / B-ref / filtr temporalny | Ring | Klatki DLL / pakiety wideo / dekoder | Czas harnessu eksportu | Wynik |
|---|---|---|---|---:|---|---:|---|
| AV1 P1 | `FC0A8D3E-45F8-4CF8-80C7-298871590EBF` | 0 / 0 / 0 | 0 / 0 / 0 / 0 | 8 | 120 / 120 / 120 | 1,90 s | PASS |
| AV1 P5 | `21C6E6B4-297A-4CBA-998F-B6CBDE72ADE3` | 2 / 16 / 5 | 1 / 1 / 2 / 0 | 32 | 120 / 120 / 120 | 3,22 s | PASS |
| HEVC P3 | `36850110-3A07-441F-94D5-3670631F91F6` | 0 / 0 / 0 | 1 / 0 / 0 / 0 | 8 | 120 / 120 / 120 | 1,91 s | PASS |

- `ffprobe` potwierdził 120 klatek metadanych i 120 pakietów wideo w każdym MP4, 3840×2160, 30000/1001 FPS, `yuv420p10le`, BT.2020, HLG i macierz obrotu 180°. Profile to AV1 Main oraz HEVC Main 10. Pełne dekodowanie wideo i AAC do wyjścia `null` przez `ffmpeg -xerror` zakończyło się kodem 0 i `progress=end` dla wszystkich MP4.
- `NVIDIA LIVE MUX` zgłosił `audio=copy segments=1 video_ts=setts`. Wszystkie 188 pakietów AAC w każdym eksporcie zachowało ich SHA-256, PTS i długość z oryginalnego MP4. Audio i wideo startowały od 0, a audio kończyło się 6,667 ms po obrazie. Nie powstały pośrednie pliki audio.
- Każdy eksport ładował DLL z izolowanego `runtime/nvidia/bin` i zwrócił `actual_backend=nv`, `fallback_reason=none`. Po zwykłym zamknięciu GUI wszystkie trzy katalogi TEMP były puste. Kontrola po testach nie znalazła związanych z nimi procesów Python, FFmpeg ani ffprobe.
- Testy selektora, ABI telemetrii, ABI statystyk QP i izolacji runtime NVIDIA dały 36 zaliczeń i 1 pominięcie. Wstępne sprawdzenie szerszego zestawu przed provisioningiem wykazało brakujące biblioteki runtime. Wynik kwalifikujący pochodzi z testów uruchomionych po instalacji wskazanych zależności.
- Produkcyjny loader powiązał wszystkie 25 funkcji C zadeklarowanych w `telem_nvenc_api.h`. `TelemFrameState` ma 656 bajtów w C++ i ctypes. Przeszedł test struktury statystyk QP i odczytu stanu z zainstalowanej DLL. Windows załadował bibliotekę bez zależności od instalacji WinLibs.
- Złożono pełny katalog portable z dołączonym Pythonem 3.14.7. SHA-256 DLL był zgodny z `portable_manifest.json` i pinem repozytorium. Uruchomiony z dołączonego Pythona loader bez tokenu GitHub i override'u wybrał wariant `modern` dla RTX 5070 Ti i załadował DLL z katalogu portable.

Surowe dane lokalne znajdują się w `C:/_DEV/SportCamHUD-av1-distribution/published-validation`. Obejmują trzy MP4, logi GUI i harnessu, JSON z ffprobe i raporty postępu dekodowania.

## Zakres potwierdzenia

Kod NVENC, HUD, Generic P10.40/P10.41, Pascal oraz konfiguracje AMD i Intel zachowano. Pakowanie przeszło dotychczasową kontrolę ABI AMD. Eksporty sprzętowe AMD, Intel i Pascal nie były częścią tej walidacji na RTX. Nie powtórzono pełnej macierzy P1–P7 ani nie publikowano kompletnego pakietu programu. Zmiany są wyłącznie na gałęzi poprawki AV1, a prerelease wskazuje commit z tej gałęzi.
