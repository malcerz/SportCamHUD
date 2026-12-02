# RAPORT P10.56B — wydanie SportCamHUD 1.17 (PL/EN)

Data: 2026-12-02 · Stanowisko: AMD Ryzen 7 7730U (Generic D3D11 / AMF), Windows 11, Python 3.14.7
Commit wersji 1.17 (HEAD i `origin/main`): **`018ad998c17db849d8d11f334977e76f39c53ac2`** (`Release 1.17: bump version, PL/EN interface release`), poprzedni: `e0f3b21b250d2d03be709ead50a4b1b47f501967` (P10.56A3).

**STATUS: PARTIAL** — wydanie opublikowane i zweryfikowane (pakiety, SHA-256, tag, pobieranie bez uwierzytelnienia, aktualizacja z 1.16.1, eksport kanoniczny). Jedna pozycja walidacji **nie została wykonana na EXE 1.17**: ręczna zmiana języka *kliknięciem w GUI* (patrz §6, „NOT TESTED”). Wcześniejsze powiadomienie ntfy zawierało słowo „PASS” — poprawione osobnym powiadomieniem (§9).

## 1. Przygotowanie

- Przeczytano raport P10.56A3. `git fetch origin`; `main` == `origin/main` == `e0f3b21` (fast-forward nie był potrzebny). Runtime: `tools/provision_runtime.py --check --vendors common,amd,intel,nvidia,generic,generic_pascal,app` → `provision: OK`.
- Ustawienia/layout/presety/kolejka użytkownika: pracowano wyłącznie na **kopiach** w izolowanym profilu (`F:\_DEV\p10_56b_pkg\run`); prawdziwy profil nie był modyfikowany. Lokalne zmiany robocze (usunięte stare pliki, nieśledzone raporty/narzędzia) pozostały nietknięte i **nie** weszły do commita. Bez `reset --hard`, `clean`, `add -A`.
- Piny NVIDIA w zbudowanym pakiecie: **Modern `telem_nvenc_native.dll` = `406a4099…`**, **Pascal `telem_nvenc_p400.dll` = `6adff5fe…`** (zgodnie z poleceniem). Pozostałe: AMD `87ecec85`, Generic `12b048fe`, `telem_trackup_rotate` `8b2e9790`, Intel `fcf2e445`. DLL/PYD nie były przebudowywane.

## 2. Wersja 1.17 (commit `018ad99`, 5 plików, +9/−9)

`src/version.py` (`APP_VERSION='1.17'`), `pyproject.toml` (`version = "1.17"`), `tools/build_sfx_exe.py` (domyślna nazwa `SportCamHUD-1.17-win64.exe`, file version `1.17.0.0`), `README.md`, `README_PL.md` (nazwa w poleceniu budowy + zdanie, że 1.17 zweryfikowano na Ryzen 7 7730U; stwierdzenie o testach 1.16.1 na czterech stanowiskach zachowano bez zmian). Brak zmian funkcjonalnych. Testy: `test_indicator_availability` + `test_ui_localization` — 21 passed (zgodność wersji z `pyproject`). Stary test `test_p10_54g_cuda_notice_and_version.py` (zakłada „1.16”) jest przestarzały — nie naprawiano.

## 3. Budowa (wyłącznie z commita `018ad99`)

`tools/build_portable_release.py --commit 018ad99` (7059 plików, 1769,7 MB, Python 3.14.7, `portable_manifest.json`: `source_commit=018ad998…`, `app_version=1.17`) → ZIP z korzeniem `SportCamHUD/` → `tools/build_sfx_exe.py --file-version 1.17.0.0`.

| Artefakt | Rozmiar (B) | SHA-256 |
|---|---:|---|
| `SportCamHUD-1.17-win64.exe` | 681 545 716 | `ea8d771a1f7bd713a3d479abec4ab06aa3568183e3cdf5e2f4e58d6c4ec96281` |
| `SportCamHUD-1.17-win64-portable.zip` | 681 342 940 | `164d38e6b65faec210c56c03cd4f3ab39fe8a32dc9e1d12d5098fd69139e0ecb` |
| `portable_manifest.json` | 896 112 | `689a38d90338968d0447dab371039201fc3c356636d3167c5023ca623241d014` |

Zawartość sprawdzona: `src/gui/qt/translations/{en,pl}.json`, `PySide6/translations/qtbase_pl.qm` (+`qtbase_en.qm`), `README.md`, `README_PL.md`, runtime AMD, Intel, NVIDIA Modern i Pascal (`telem_nvenc_p400.dll`), Generic (+ manifesty FFmpeg Generic/Pascal). Brak plików `.fit/.gpx/.log/.mp4/.bak/.pdb`, `app_preferences.json`, kolejki, tokenów/kluczy, cache i materiałów testowych (przeszukanie drzewa poza `python/`; jedyne dopasowanie nazwy: kod `src/gui/export_queue.py`).

## 4. Walidacja finalnego EXE 1.17 (izolowany profil, kopie realnych ustawień, brak połączeń zdalnych — proxy na martwy port)

| Kryterium | Wynik |
|---|---|
| Aktualizacja z **rzeczywistego 1.16.1** (pobrany z Releases, SHA-256 zgodne z `.sha256`; zainstalowany, uruchomiony: okno „v1.16.1”) | **PASS**: EXE 1.17 uruchomione nad instalacją 1.16.1 → ekstrakcja 237 s, okno „SportCamHUD v1.17 — 018ad99” |
| Zachowanie ustawień/layoutów/presetów/kolejki | **PASS**: 14 plików (preferencje, kolejka, `def_layout.json`, 10 presetów, plik użytkownika) — hashe identyczne po aktualizacji; log: `kept user file` |
| Brak ponownej ekstrakcji przy kolejnym uruchomieniu | **PASS**: log „installed build matches (1.17-018ad99-164d38e6b65faec2); extraction skipped”, okno po 5,1 s |
| Integralność pakietu | **PASS**: `--sfx-verify` rc=0, 7056 plików OK, `missing=0`, `mismatch=0`, `tmp_leftovers=0` |
| GUI po polsku (auto z Windows pl-PL) | **PASS**: zakładki Wczytywanie/Projekt/Eksport/Ustawienia, preferencje bez zapisu języka |
| GUI po angielsku | **PASS**: `ui_language=English` w preferencjach → 4 zakładki, **223 elementy, 0 polskich**; trwałość po restarcie (preferencja czytana przy starcie) |
| Brak okien konsoli | **PASS**: 0 okien `ConsoleWindowClass` we wszystkich uruchomieniach |
| stdout/stderr | **PASS**: 0 B / 0 B (wszystkie uruchomienia EXE) |
| Opcjonalny zapis logów eksportu | **PASS**: przełącznik w GUI (UI Automation, Toggle) On→Off zapisany jako `export_logging_enabled=false`/`amd_export_logging_enabled=false`; przy fladze włączonej eksport zapisał `export.log` |
| Ręczna zmiana języka kliknięciem w GUI na EXE 1.17 | **NOT TESTED** (§6) |
| Automatyczny wybór **angielskiego** z języka Windows | **NOT PROVEN** (system pl-PL; logika pokryta testem jednostkowym) |

## 5. Eksport kanoniczny z finalnego EXE (Generic D3D11, 60 klatek, 4K HLG)

Uruchomiony kodem **zainstalowanego pakietu 1.17** (zainstalowany `python.exe` + zainstalowane `src`, harness `tools/generic_d3d11_real_export.py` skopiowany do izolowanej instalacji testowej), MP4/FIT/layout kanoniczne `GX020079`, ten sam przygotowany cache map, `--encoder generic --bitrate 40M --resolution source --rotation auto`.

- Kod wyjścia **0**; `ffprobe -count_frames`: **60 klatek**, HEVC Main 10, 3840×2160, yuv420p10le, bt2020nc / arib-std-b67 (HLG), 64,45 Mb/s; obrót: Display Matrix **−180°** (zachowany); dekodowanie całego MP4 przez `ffmpeg -f framehash` OK (60 skrótów).
- **VBR**: `VBR Config: Default VBR`. **Routing**: `actual_backend=generic_d3d11`, `actual_adapter=AMD Radeon (TM) Graphics`, `actual_encoder=amf_native`, `fallback_reason=none`.
- **LIVE MUX**: `[LIVE MUX] exit=0`; strumień audio AAC LC (93 pakiety); w logu i katalogu eksportu brak pośrednich plików audio (`.aac/.m4a/.wav`, `audio_cache`: 0). Skrót strumienia audio i **60/60 skrótów klatek identyczne** z eksportem PL z P10.56A3 (czyli bez regresji względem e0f3b21).
- Statystyki: moc `ADLX GPUPower` avg 29,0 W, 0,0284 Wh, 8 próbek; czas ściany 8,2 s (informacyjnie — bez benchmarku).

## 6. Ograniczenia / NOT TESTED / NOT PROVEN

- **NOT TESTED — kliknięcie zmiany języka w GUI EXE 1.17.** W trakcie walidacji sesja Windows była rozłączona/zablokowana (`quser`: stan *Disc*, działa `LogonUI`; `GetForegroundWindow()=0`), więc symulowane kliknięcia myszą nie mogły dotrzeć do okna (skrypt przerwał je zabezpieczeniem „okno nie na pierwszym planie”). Próby przez UI Automation (Select/Invoke/ValuePattern na liście) nie zmieniają wartości `QComboBox`. Zmianę języka kliknięciem wykonano i zweryfikowano na pakiecie z P10.56A3 (`e0f3b21`: wybór „English” → zapis → komunikat o restarcie → GUI angielskie → powrót do „Polski”). Diff `e0f3b21..018ad99` obejmuje wyłącznie 5 plików (numer wersji, nazwa EXE, README) — kod GUI jest identyczny. Na EXE 1.17 sprawdzono natomiast ładowanie zapisanego języka (preferencja `English` → GUI angielskie) i zapis przełącznika logów przez GUI.
- **NOT PROVEN** — automatyczny wybór angielskiego z języka Windows na EXE (nie zmieniano języka systemu).
- Benchmarków i pełnego `pytest` nie wykonywano (zgodnie z poleceniem). NVIDIA i Intel Native: **NOT TESTED** (brak sprzętu; zmiany nie dotykają silników).
- Test aktualizacji wykonano w izolowanym katalogu (`SPORTCAMHUD`-instalacja pod `F:\_DEV\p10_56b_pkg\run\local\Programs`), nie nad prawdziwą instalacją użytkownika. Magazyn poświadczeń Windows (klucz Esri) jest współdzielony — tylko odczyt.
- `gh` nie jest zalogowany; do publikacji użyto tego samego mechanizmu tokenu co `tools/provision_runtime.py` (`GH_TOKEN` lub `git credential fill`), token nie był wypisywany ani zapisywany.

## 7. Publikacja

- `git push origin main`: `e0f3b21..018ad99`; `origin/main == 018ad998c17db849d8d11f334977e76f39c53ac2`.
- Release (regularny, **nie** prerelease, nie szkic): tag **`portable-1.17-018ad998c17db849d8d11f334977e76f39c53ac2`** → commit `018ad998…` (potwierdzone `git ls-remote`); nazwa „SportCamHUD 1.17 (018ad99)”. Najpierw utworzony jako szkic, po wgraniu wszystkich plików opublikowany (`make_latest`).
- Assety: `SportCamHUD-1.17-win64.exe`, `SportCamHUD-1.17-win64-portable.zip`, `…exe.sha256`, `…zip.sha256`, `SHA256SUMS.txt`, `portable_manifest.json` (`source_commit=018ad998…`, `app_version=1.17`). Release Notes po angielsku i polsku w opisie wydania (kopia: `F:\_DEV\p10_56b_pkg\release\RELEASE_NOTES.md`).
- **Weryfikacja po publikacji (bez uwierzytelnienia, `curl` bez nagłówka autoryzacji; repozytorium publiczne):** EXE i ZIP pobrane (HTTP 200, rozmiary 681 545 716 / 681 342 940 B), `sha256sum -c SHA256SUMS.txt` → EXE OK, ZIP OK, manifest OK; skróty zgodne z §3.
- `https://github.com/malcerz/SportCamHUD/releases/latest` → przekierowuje na tag wydania 1.17 (HTTP 200).
- Wcześniejsze wydania zachowane (1.16.1, 1.16, 1.15 i wydania runtime/DLL — lista z API).

Bezpośrednie linki:
- Strona wydania / latest: https://github.com/malcerz/SportCamHUD/releases/latest
- EXE: https://github.com/malcerz/SportCamHUD/releases/download/portable-1.17-018ad998c17db849d8d11f334977e76f39c53ac2/SportCamHUD-1.17-win64.exe
- ZIP: https://github.com/malcerz/SportCamHUD/releases/download/portable-1.17-018ad998c17db849d8d11f334977e76f39c53ac2/SportCamHUD-1.17-win64-portable.zip
- SHA256SUMS: https://github.com/malcerz/SportCamHUD/releases/download/portable-1.17-018ad998c17db849d8d11f334977e76f39c53ac2/SHA256SUMS.txt
- Manifest: https://github.com/malcerz/SportCamHUD/releases/download/portable-1.17-018ad998c17db849d8d11f334977e76f39c53ac2/portable_manifest.json

## 8. Artefakty lokalne

`F:\_DEV\p10_56b_pkg\` — `exe\`, ZIP + `.sha256`, `release\` (zestaw wgrany do GitHub), `dl\` (pobrane po publikacji), `old\` (EXE 1.16.1), `run\` (profil testowy), `export_final\pl\result\` (eksport kanoniczny). Katalog `stage\` zawiera drzewo pakietu.

## 9. Powiadomienie ntfy

Temat `MalcerzPOP`: wiadomość z wynikiem i linkiem do wydania wysłana, **dostarczona** (serwer ntfy.sh: HTTP 200, id `odvW3RnlhAVR`). Treść zawierała „PASS”, co jest nieścisłe względem statusu PARTIAL powyżej; wysłano powiadomienie korygujące („status PARTIAL, nie PASS”) — dostarczone, HTTP 200, id `KDN0niLccUEL`.
