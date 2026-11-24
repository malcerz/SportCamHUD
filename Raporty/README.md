# SportCamHUD — centralne raporty

**Jedyne kanoniczne miejsce raportów:** repozytorium `malcerz/SportCamHUD`, gałąź `reports`, katalog `Raporty/`.

Adres: https://github.com/malcerz/SportCamHUD/tree/reports/Raporty

## Zasady dla wszystkich agentów i stanowisk

1. Na każdym komputerze używaj osobnego checkoutu `C:\_DEV\SportCamHUD-raporty` gałęzi `reports`; nie mieszaj go z produkcyjnym `SportCamHUD-generic`, testami ani worktree gałęzi funkcyjnych.
2. Po zadaniu zapisz kompletny raport Markdown bezpośrednio do `C:\_DEV\SportCamHUD-raporty\Raporty\` i opublikuj na `origin/reports`. Raporty w lokalnych katalogach testowych lub na gałęziach funkcjonalnych nie są wystarczającym zakończeniem zadania.
3. Nazwy jednoznaczne, np. `RAPORT_GENERIC_P10_41_RTX5070TI_AB.md`, `RAPORT_NVIDIA_AV1_DLL_DISTRIBUTION.md`. Nie nadpisuj raportu innego stanowiska; przy aktualizacji zachowaj historię.
4. Podaj w raporcie datę, komputer/GPU, commit SHA testowanego kodu, gałąź kodu, zakres i wynik PASS/FAIL/BLOCKED, użyty harness, wyniki pomiarów, odnośniki do dowodów/artefaktów i ograniczenia.
5. Przy równoległych zapisach: `git fetch origin reports`, commit lokalnego raportu, `git pull --rebase origin reports`, `git push origin reports`. Gdy wystąpi konflikt, rozwiąż go bez utraty raportów lub zgłoś BLOCKED. **Zakaz force push**.
6. Raporty i małe manifesty tekstowe należą do Git; duże MP4, binaria, buildy, cache i surowe logi przechowuj poza repo, podając w raporcie ich lokalizację/odnośnik.
7. Na końcu zweryfikuj, że raport można odczytać na zdalnej gałęzi `reports`. Następnie wyślij ntfy do tematu `MalcerzPOP` z etapem, wynikiem i URL raportu. Monitoruj testy aż do zakończenia, nie raportuj PASS przed walidacją.
8. **Nie modyfikuj `main` wyłącznie w celu publikacji raportu.** Kod i poprawki pozostają na właściwych gałęziach rozwojowych, a raport zawiera ich SHA.

## Pierwsza konfiguracja na każdym komputerze

```powershell
git clone --single-branch --branch reports https://github.com/malcerz/SportCamHUD.git C:\_DEV\SportCamHUD-raporty
```

Gdy checkout już istnieje, użyj `git -C C:\_DEV\SportCamHUD-raporty pull --ff-only origin reports` przed pracą, jeśli stan lokalny jest czysty.

Raporty historyczne można przenieść z dotychczasowych gałęzi do tego folderu bez usuwania oryginalnych commitów.
