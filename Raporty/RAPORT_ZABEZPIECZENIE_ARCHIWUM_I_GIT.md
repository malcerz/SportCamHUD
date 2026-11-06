# RAPORT — zabezpieczenie poprawek NVIDIA i stan Git

Data: 2026-11-02. Katalog: `C:\_DEV\SportCamHUD-generic`. Stary katalog `C:\_DEV\SportCamHUD` nie był analizowany ani zmieniany.

## Archiwum
- Lokalizacja: `J:\pip\backup\SportCamHUD-generic_2026-11-02.zip` (444 MB, poza repo).
- SHA-256: `42c6fef2e5a5cc13de6acfc4330771e91d4b8d58bf0b6484283075c7db8bed9a` (plik `.sha256` obok).
- Zawartość: 7358 plików (ukryte, nieśledzone, runtime DLL, plik `.git`), manifest SHA-256 wewnątrz archiwum i jako `manifest_source.json`; treść wskaźnika `.git` w `_ARCHIVE_INFO.txt`.
- Weryfikacja: `testzip` OK; 7358/7358 skrótów z archiwum zgodnych z manifestem; drzewo robocze zgodne z manifestem (stan z chwili archiwizacji). Archiwum nie zawiera tego raportu (napisany później).
- Żaden plik projektu nie został usunięty ani nadpisany.

## Git
- `.git` to plik: `gitdir: C:/_DEV/SportCamHUD/.git/worktrees/SportCamHUD-generic-p2c`; ten katalog nie istnieje na dysku.
- Brak katalogu `.git`, brak informacji o remote (GitHub Desktop, `gh`), brak `.git` w `TeleM_project.zip`. Historia niedostępna z tej maszyny.
- Nie wykonano: init, reset, clean, stash, force, klonowania, zmian `.git`.
- Opcje (wymagają decyzji): (1) jeśli istnieje remote lub kopia `.git` — sklonować do katalogu tymczasowego, sprawdzić `main`, podmienić wskaźnik prawdziwym `.git` (najpierw zmienić nazwę wskaźnika na `.git.broken`); (2) jeśli historii nie ma — `git init -b main`, `.gitignore` (scratch, cache, build, debug, `__pycache__`, `.pytest_cache`), jeden commit bazowy.

## Walidacja poprawek NVIDIA
- `tests/test_nvidia_telemetry_abi.py`: 4 PASS; `TelemFrameState` = 656 B zgodne z nagłówkiem.
- `telem_nvenc_set_telemetry` w izolowanych procesach (1, 1000, 54928 stanów): OK dla `telem_nvenc_native.dll` (656 B) i `telem_nvenc_p400.dll` (648 B przez adapter).
- DLL niezmodyfikowane (`telem_nvenc_native.dll` sha256 `45304ba3…`). Poprawki obecne w archiwum (`nvidia_config.py`, test ABI, raport ABI).
- Benchmarków nie powtarzano.

## Nierozwiązane
- Historia Git nieodzyskiwalna bez remote/kopii.
- Testy i skrypty z `C:\_DEV\SportCamHUD` w ścieżkach: `test_nvidia_p400_native_integration.py`, `test_nvidia_qp_stats.py`, `tools/build_nvenc_p400_cull.py` i inne skrypty budowania DLL.
- Test sumy `telem_nvenc_p400.dll` zawodził już wcześniej.
- AMD, Intel i eksport na prawdziwym Pascalu: NOT TESTED.
