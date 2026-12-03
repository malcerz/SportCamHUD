# RAPORT — P10.56E: wydanie 1.17.1

**Status końcowy: PASS (zakres zadania: budowa, minimalna kontrola pakietu, publikacja i weryfikacja pobierania). Eksporty i testy sprzętowe: NOT TESTED, poza zakresem.**

Wydanie: https://github.com/malcerz/SportCamHUD/releases/tag/portable-1.17.1-276efeb7ab977331f7fb82e70e98634adf1860e2
Bezpośredni link do EXE: https://github.com/malcerz/SportCamHUD/releases/download/portable-1.17.1-276efeb7ab977331f7fb82e70e98634adf1860e2/SportCamHUD-1.17.1-win64.exe

## 1. Stan wejściowy

- Katalog: `C:\_DEV\SportCamHUD-generic`, gałąź `main`, HEAD = `8b5f2e24eb0744c46c7866ef0e30b15689c3d54f` (P10.56D), równy `origin/main` (`git fetch origin` wykonany; fast-forward: *Already up to date*).
- Working tree niewyczyszczony (171 wpisów: usunięte pliki śledzone, nieśledzone raporty, narzędzia, `python/`, źródła `tg_gpu_hud.*`). Nie ruszano ich; do commita trafiło wyłącznie 5 nazwanych plików.
- Backup przed zmianami: `C:\_DEV\SportCamHUD_backup_p10_56e_20261203_075517` (status, lista i kopie 210 plików nieśledzonych bez `python/`, `def_layout.json`, `presets/`, kopia `%APPDATA%\SportCamHUD`). Odczyt potwierdzony (210/210 plików nieśledzonych skopiowane). Istniejących backupów nie nadpisano.
- Runtime: `python tools/provision_runtime.py --check --vendors common,amd,intel,nvidia,generic,generic_pascal,app` → `provision: OK`, kod 0. Pozycje `intel/bin/avdevice-63.dll` i `avfilter-12.dll` raportowane jako MISSING są świadomie niedostarczane (komentarz w `build_portable_release.py`: nie są importowane przez łańcuch Intel).

## 2. Zmiany (commit `276efeb7ab977331f7fb82e70e98634adf1860e2`, opublikowany na `origin/main`)

| Plik | Zmiana |
| --- | --- |
| `src/version.py` | `APP_VERSION` 1.17 → **1.17.1** |
| `pyproject.toml` | `version` 1.17 → **1.17.1** |
| `tools/build_sfx_exe.py` | domyślne `--name SportCamHUD-1.17.1-win64.exe`, `--file-version 1.17.1.0`, docstring |
| `README.md`, `README_PL.md` | wzmianka o 1.17.1 (porządkowanie Ustawień, osobne okno licencji; bez zmian silników i LIVE MUX), nazwa EXE w poleceniu budowy |

Nie zmieniano: silników renderowania/kodowania, LIVE MUX, DLL/PYD, `def_layout.json`. Nie przebudowywano bibliotek natywnych. Nie wydzielano audio.

## 3. Budowa

Narzędzia kanoniczne: `tools/build_portable_release.py` (z commita `276efeb`, kod 0; 7059 plików, 1769,8 MB, Python 3.14.7) i `tools/build_sfx_exe.py` (kod 0).
ZIP tworzony według procedury z `docs/PORTABLE_ZIP_AND_EXE_RELEASE.md` (korzeń `SportCamHUD/`, Deflate poziom 6, `testzip()` bez błędów).
Klucze natywne w pakiecie (z `portable_manifest.json`): AMD `87ecec85…`, Intel `fcf2e445…`, Generic `12b048fe…`, NVIDIA `406a4099…` — zgodne z pinami; żadnej DLL nie podmieniano.

| Plik | Rozmiar [B] | SHA-256 |
| --- | ---: | --- |
| `SportCamHUD-1.17.1-win64.exe` | 681 546 974 | `3d91f5030453e313a901335c7bca03ec0ab83c47ddde45b5e948c2b7e9a854d5` |
| `SportCamHUD-1.17.1-win64-portable.zip` | 681 343 686 | `bcb35c63fb048a232d82cbc88cb0e8da7544a08daacf63a6113e3a6162eb4210` |
| `portable_manifest.json` | — | `ca7146ccad19dc7d15614ce2dff814cafee27ed5b23ad2b0e6ee48ca1d25f7b4` |

Payload EXE = bajt w bajt ZIP (SHA ładunku = SHA ZIP). Zestaw do wydania przygotowany w `dist\p10-56e-276efeb\release\` wraz z `SHA256SUMS.txt`.
`portable_manifest.json` zawiera jedynie publiczne adresy `github.com/malcerz/SportCamHUD`; brak ścieżek użytkownika.

## 4. Minimalna kontrola pakietu (izolowany katalog instalacji, izolowany `APPDATA`/`LOCALAPPDATA`; rzeczywista instalacja i ustawienia użytkownika nie były używane)

| Kryterium | Wynik |
| --- | --- |
| Integralność: `--sfx-verify` na zainstalowanym pakiecie | **PASS** — rc 0, 7057/7058 plików zweryfikowane (1 plik manifestu sam siebie nie weryfikuje), `missing=[]`, `mismatch=[]`, brak pozostałości `.sfxtmp` |
| Uruchomienie EXE | **PASS** — proces żył po 25 s, okno `SportCamHUD v1.17.1 — 276efeb`, po zamknięciu okna kod wyjścia 0 |
| Brak okien konsoli | **PASS (z uwagą)** — jedyne widoczne okno to okno Qt; 0 okien klasy konsoli. W drzewie procesów jest bezokienkowy `conhost.exe` (typowe dla `CREATE_NO_WINDOW`) |
| Brak stdout/stderr | **PASS wg konstrukcji** — launcher kieruje stdin/stdout/stderr do `NUL`, `CREATE_NO_WINDOW`; zawartości strumieni nie można odczytać, brak okna błędu i kod wyjścia 0 |
| Tłumaczenia PL/EN | **PASS** — katalogi `pl.json` (84 wpisy) i `en.json` (1607 wpisów) w pakiecie; sonda offscreen: język `polski` → przycisk „Licencje komponentów zewnętrznych”, `english` → „Third-party component licenses” |
| Nowy układ Ustawień | **PASS** — 0 `QSplitter`, 0 osadzonych paneli licencji w zakładce, przycisk widoczny |
| Osobne okno licencji | **PASS** — `LicenseDialog` jako okno najwyższego poziomu, niemodalne, 52 dokumenty, `portable_manifest.json` nie jest wyświetlany jako dokument |
| Zachowanie ustawień przy aktualizacji | **PASS** — instalacja EXE 1.16.1, modyfikacja `def_layout.json` i dodanie presetu użytkownika, nadpisanie EXE 1.17.1: oba pliki bez zmian (hash), `app_preferences.json` w `APPDATA` bez zmian, wersja po aktualizacji 1.17.1 |

Nie wykonywano (zgodnie z zadaniem): testów eksportu, benchmarków, pełnego pytest.

## 5. Publikacja

- `git push origin main`: **wykonane**, `8b5f2e2..276efeb`, `origin/main` = `276efeb7ab977331f7fb82e70e98634adf1860e2`.
- `gh` nie był zalogowany. Po pierwszej, zablokowanej próbie i wyraźnej zgodzie użytkownika użyto tokenu z Git Credential Managera, przekazanego wyłącznie jako `GH_TOKEN` w pojedynczych wywołaniach `gh` (token nie był wypisywany ani zapisywany).
- Wydanie utworzone najpierw jako **draft** (4 pliki, stan `uploaded`, rozmiary zgodne), następnie opublikowane z `--latest`. Tag `portable-1.17.1-276efeb7ab977331f7fb82e70e98634adf1860e2` (konwencja jak poprzednie wydania) wskazuje commit `276efeb`; tytuł „SportCamHUD 1.17.1 (276efeb)”. Release Notes PL/EN: porządkowanie zakładki Ustawienia, osobne okno licencji.
- Pliki wydania: `SportCamHUD-1.17.1-win64.exe`, `SportCamHUD-1.17.1-win64-portable.zip`, `SHA256SUMS.txt`, `portable_manifest.json`.
- Weryfikacja publiczna (bez uwierzytelnienia, `curl` bez tokenu, świeży katalog): wszystkie 4 pliki HTTP 200; rozmiary EXE 681 546 974 B i ZIP 681 343 686 B zgodne; `sha256sum -c SHA256SUMS.txt` → EXE OK, ZIP OK, `portable_manifest.json` OK; `https://github.com/malcerz/SportCamHUD/releases/latest` → 302 na tag 1.17.1; `gh release list` pokazuje 1.17.1 jako *Latest*. Repozytorium publiczne.

## 6. Ograniczenia i ryzyko

- Brak testów eksportu i sprzętowych w tym zadaniu (`NOT TESTED`): NVIDIA, AMD, Intel, Generic, CPU. Wydanie nie zmienia silników; ryzyko regresji backendów oceniane jako niskie, ale nie udowodnione testem.
- `tests/test_p10_54g_cuda_notice_and_version.py` asertuje `APP_VERSION == "1.16"` (nieaktualny już od 1.17; nie uruchamiano, poza zakresem zadania).
- Kod startowy EXE nie pokazuje treści stdout/stderr (są odrzucane przez design).

## 7. Metryki przed/po

Nie dotyczy (brak zmian w ścieżkach wydajnościowych).
