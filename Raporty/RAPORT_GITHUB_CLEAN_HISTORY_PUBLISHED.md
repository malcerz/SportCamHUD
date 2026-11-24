# GitHub main — oczyszczenie nieopublikowanej historii i publikacja

Data: 2026-11-14. Wynik: **PASS dla zakresu nowych commitów**; starsza historia nadal zawiera prywatne ścieżki i identyfikatory nagrań.

## Historia i publikacja

- Oryginalny lokalny HEAD: `1fca518c68ad94b482e6f11866d7af5b401ce9b1`.
- GitHub main przed: `e8d1fe5e476f7b488c6a215fda0cb05cbf6d8802`; po: `04f1c776797e0d27114340f6d0448d6a2f3596a4`.
- Odtworzono cztery commity z zachowaniem ich kolejności: `e9f78f2` → `339842fb8187f7cb8ee2673caf24b7601325916c`, `1084aa5` → `1987975fac82f240b3cae234106377c9259a606c`, `abd40e8` → `127eed0c1b59606cdc02d3bbbebfa1cf459e5981`, `1fca518` → `04f1c776797e0d27114340f6d0448d6a2f3596a4`.
- Punktem wyjścia w osobnej kopii był dokładny opublikowany commit. `merge-base --is-ancestor` exit 0; zwykły `git push origin main:main` zakończył się exit 0, fast-forward `e8d1fe5..04f1c77`. Nie użyto force push i nie przepisano opublikowanych commitów.
- GitHub API branches/main zwróciło końcowy SHA. API listy commitów potwierdziło wszystkie cztery nowe commity i ich przodka; API repozytorium podało visibility `private`.

## Oczyszczenie i kontrola

- Wyłączono 26 plików dowodowych z `Raporty/CORETEMP_FINAL_GUI_VALIDATION/` i `Raporty/CPU_LONG_CUT_FFMPEG_FIX/`, w tym queue.json, decode_benchmark.json, gx_cpu_final.json, seek_scaling_isolated.json, hud_mapping.json i binarny hud_source_frame_indices.npy. Oryginały zachowano lokalnie.
- Dziewięć raportów produkcyjnych oraz raport snapshotu skrócono do anonimowych podsumowań; pełne lokalne raporty zachowano. Usunięto prywatne ścieżki z nowych testów i narzędzia benchmarkowego; usunięto dwie ścieżki do innego repozytorium w teście FFmpeg. Narzędzie dla konkretnego nagrania zastąpiono ogólnym `tools/verify_telemetry_hud.py` przyjmującym pliki wejściowe, bez szczegółowych asercji charakterystycznych dla prywatnej trasy.
- Skan treści 65 zmienionych obiektów czterech commitów oraz ich wiadomości: brak nowych dopasowań wybranych wzorców prywatnych ścieżek/nazw nagrań i tokenów; brak nowych binarnych blobów. Skontrolowano dodane linie i porównano trafienia pełnych plików z opublikowanym rodzicem. Skan wzorcowy nie dowodzi matematycznie braku wszystkich możliwych danych prywatnych. Wcześniej opublikowana historia zawiera prywatne ścieżki i nazwy nagrań i nie została zmieniona.
- `git diff` oryginalny HEAD → oczyszczony HEAD dla `src/`: brak różnic. Intel, AMD, NVIDIA, Generic, GPMF, BatchContext, cięcia, kolejka, monitor mocy i równoległe ładowanie zachowane. Zmiany poza `src/` dotyczą powyższych raportów, narzędzi, testów i usuniętych dowodów. `def_layout.json` i manifesty runtime bez zmian w publikowanej różnicy. `git fsck --full` exit 0 (dangling blobs w kopii, brak uszkodzeń).

## Testy

W kopii testowej: pierwsze uruchomienie 159 passed, 14 skipped, 7 failed z powodu braku ignorowanej DLL Generic. Po skopiowaniu istniejącego runtime z backupu: **166 passed, 14 skipped**, exit 0. `tools/test_telemetry_p1_matrix.py`: A–J PASS, exit 0. `verify_telemetry_hud.py --help` i kompilacja Python: exit 0; pełny test tego narzędzia na danych prywatnych nie był wykonywany. Logi w `C:\_DEV\SportCamHUD_clean_publish_20261114_202317_871666`. Brak procesów python/ffmpeg po testach. Długich benchmarków i eksportów GPU nie powtarzano.

## Stan lokalny i backup

- Lokalny HEAD = origin/main = GitHub main: `04f1c776797e0d27114340f6d0448d6a2f3596a4`. Poprzedni HEAD zachowano w `refs/backup/pre-cleanup-20261114-202317`.
- Oryginalny zweryfikowany pełny bundle: `C:\_DEV\SportCamHUD_private_cleanup_backup_20261114_200755_253470\original_main.bundle`. Backup zapisanych plików: ten sam katalog; dodatkowy backup bieżącego drzewa: `C:\_DEV\SportCamHUD_clean_publish_20261114_202317_871666\working_backup`.
- Przed reset --mixed sprawdzono stan i indeks oraz SHA-256 45 zmodyfikowanych/nieśledzonych plików; po operacji wszystkie 45 pozostały identyczne. `def_layout.json` SHA-256 przed i po: `462b3654b510293c33749f5f9ef4b832defff67c94473d5b736fad896f4d8651`. Nowy ogólny skrypt utworzono z opublikowanego HEAD bez nadpisywania istniejących plików.
- Drzewo jest celowo nieczyste: oryginalne pełne raporty, dwa testy i benchmark zachowały wersje lokalne jako zmodyfikowane, a prywatne dowody i stary skrypt jako nieśledzone. **Nie dodawać ich bez oczyszczenia do kolejnych commitów.** Ten raport także pozostaje nieśledzony.
- Nie modyfikowano oryginalnych MP4/FIT, DLL, manifestów, TeleM ani innych repozytoriów. Starsza historia GitHub nadal zawiera wcześniej opublikowane prywatne ścieżki.
