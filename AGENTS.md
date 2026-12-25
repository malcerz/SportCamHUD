# SportCamHUD — AGENTS.md

> Instrukcje dla agentów programistycznych. Kodowanie pliku: **UTF-8**.
> Stan zasad: 2026-11-15. Rzeczywisty kod, konfiguracja i wyniki testów mają pierwszeństwo przed historycznymi raportami.

## 1. Projekt i środowisko

- Nazwa projektu: **SportCamHUD** (nie TeleM ani BikeRideHUD).
- Jedyny katalog aktywnego rozwoju: `C:\_DEV\SportCamHUD-generic`.
- Repozytorium: `https://github.com/malcerz/SportCamHUD`, gałąź rozwojowa `main`.
- `C:\_DEV\SportCamHUD` jest katalogiem historycznym. Nie modyfikuj ani nie usuwaj go bez osobnej zgody.
- Windows 11; aplikacja przetwarza MP4 z HUD i telemetrią FIT/GPX/GPMF.
- **Jedna linia rozwojowa**: Generic D3D11 jako wspólna architektura, z zachowaniem backendów NVIDIA Native, AMD Native, Intel Native i CPU. Nie twórz osobnych gałęzi rozwojowych per producent GPU.
- Obsługiwane konfiguracje dotyczą **jednej aktywnej karty GPU**. Multi-GPU nie należy zakładać bez osobnego zadania.
- Generic ma być dostępny w GUI bez ukrytej flagi diagnostycznej, a brak konkretnej ścieżki sprzętowej ma być raportowany jawnie.

## 2. Bezpieczeństwo Git i danych użytkownika

Przed zmianami sprawdź co najmniej:

```powershell
git status -sb
git rev-parse HEAD
git branch --show-current
git remote -v
```

- **Nie zakładaj, że working tree jest czysty.** Mogą znajdować się w nim niezatwierdzone poprawki oraz prywatne raporty i artefakty testowe.
- Nie wykonuj zbiorczego `git add .` ani `git add -A`. Dodawaj wyłącznie przejrzane, nazwane pliki po sprawdzeniu różnicy.
- Nie umieszczaj w commitach prywatnych ścieżek, współrzędnych, tras, wyników z rzeczywistych nagrań, danych kont, sekretów, logów diagnostycznych ani niepotrzebnych binariów.
- Nie wykonuj bez wyraźnej zgody: `git reset --hard`, `git clean`, masowego `git restore`, `git checkout -- .`, `git rebase`, przepisywania historii lub `git push --force`/`--force-with-lease`.
- **Nie commituj ani nie wykonuj push bez polecenia w bieżącym zadaniu.** Nie zmieniaj innych repozytoriów.
- Nie modyfikuj `def_layout.json`, prywatnej konfiguracji, oryginalnych MP4/FIT/GPX ani katalogów backupu, chyba że użytkownik wyraźnie tego zażąda.
- Przed operacją mogącą wpłynąć na lokalne pliki zachowaj niezależny backup i potwierdź jego odczytywalność. Nigdy nie nadpisuj istniejącego backupu.
- Historia opublikowana wcześniej na GitHub może zawierać prywatne ścieżki. Nie kopiuj ich do nowych raportów lub commitów. Nie przepisuj już opublikowanej historii bez osobnej decyzji użytkownika.

## 3. Granice backendów i routing

- Zachowaj funkcje NVIDIA Native D3D11/NVENC, AMD Native D3D11/AMF, Intel Native/QSV, Generic D3D11 i CPU.
- Zmiana wspólnej warstwy wymaga ukierunkowanych testów regresji odpowiednich backendów; brak sprzętu oznacz `NOT TESTED`, nie `PASS`.
- Rozróżniaj **backend żądany**, **faktyczny backend**, **enkoder** i **adapter**. W logu i GUI pokazuj `actual_backend`, `actual_encoder`, `actual_adapter` i `fallback_reason`.
- Nie wykonuj cichego fallbacku CPU, gdy użytkownik wybrał sprzętowe kodowanie. Jawny wybór CPU zachowuj i oznacz czytelnie w GUI.
- Zachowuj HEVC Main10/HLG, AV1 tam, gdzie obsługiwany, VBR ze zmiennym QP, poprawną rozdzielczość i obrót. Nie zmieniaj jakości dla pozornego wzrostu FPS.
- Natywne DLL i PYD mogą być ignorowane przez Git. Zgodność `runtime_manifest.json`, zależności, ABI i hashy sprawdzaj przed deklaracją możliwości uruchomienia na czystym Windows 11.
- Nie nadpisuj działającej DLL inną wersją tylko po to, by dopasować SHA w manifeście. Nie przebudowuj DLL bez potrzeby i testu zgodności.

## 4. Twarda zasada audio: LIVE MUX

- **NIE WOLNO wydzielać dźwięku z MP4 przed eksportem.**
- **NIE WOLNO tworzyć pośrednich plików audio ani przywracać `ensure_audio_cache`.**
- Audio ma pochodzić z oryginalnego MP4 podczas **LIVE MUX**; bez późniejszego remuksowania jako standardowego etapu.
- Przy wycięciach audio i wideo muszą korzystać z tego samego planu segmentów i zachować synchronizację.

## 5. Telemetria, czas i HUD

- Priorytet źródła pojedynczej metryki: **FIT → GPX → GPMF**. Przy braku FIT/GPX zachowaj wskaźniki z dostępnego GPMF.
- Zachowaj `DATA_REBIND`, identyfikację źródła metryki, unieważnianie właściwych cache oraz tryb prędkości/dystansu **2D/3D**.
- Dane GPS z jawnym `GPSFix=0` są niewiarygodne; nie twórz skoków dystansu ani mostków przez brak fixu.
- Zachowaj `auto_scale` oraz niezależny kanał NVIDIA `compass#heading`; kompas i mapa nie mogą zależeć od tego samego warunku obecności wskaźnika.
- Rozróżniaj brak danych `-- RPM` od przyciętego napisu. Pozycje `Unit X/Y` powinny działać w rendererach, które je obsługują, i nie mogą przesuwać samej wartości bez potrzeby.
- Przy zmianach HUD sprawdzaj poprawność podglądu i eksportu oraz Z-order, clipping, skalę, obrys, kursory wykresów i brak ghostingu.
- Dane wejściowe, indeksy klatek i znaczniki czasu muszą zachować znaczenie na wszystkich etapach przetwarzania.

## 6. Wycięcia A/B, kolejka i oś czasu

- Rozróżniaj indeks **SOURCE** (oryginalny materiał) i **OUTPUT** (po wycięciach). Nie mieszaj ich przy dekodowaniu, pobieraniu HUD i live mux audio.
- Przy wycięciach zapewnij poprawne mapowanie `source_frame = frame_index_map[output_frame]`, bez pominięć i duplikatów na granicach.
- Nie maskuj `HUDNotReady` uzupełnianiem fałszywych stanów ani usuwaniem kontroli zakresu.
- Bez wycięć dotychczasowa ścieżka eksportu powinna działać bez regresji. Z wycięciami kontroluj liczbę klatek wyniku, stan kolejki, anulowanie i ponowienie.
- Polecenie „Dodaj do kolejki” nie może automatycznie uruchamiać eksportu.
- Nie przywracaj osobnego ekranu „Wczytywanie” po otwarciu projektu ani okna „Przygotowywanie wskaźników”. Przygotowuj HUD, mapy, telemetrię i pierwszą klatkę równolegle z ładowaniem pliku.

## 7. Mapy i kolejność warstw

- Podczas renderowania klatek nie wykonuj synchronicznych żądań HTTP o kafelki. Zachowaj trwały cache map między uruchomieniami, także dla Esri tam, gdzie dostęp jest prawidłowo skonfigurowany.
- W ścieżkach z trwałymi teksturami i dirty-region dbaj o czyszczenie poprzedniej pozycji wskaźnika, nie usuwając uprzednio narysowanej mapy ani innych warstw.
- Dotychczasowe optymalizacje AMD Native: GPU Track-Up map, AFTER-MAP HR/Cadence i AFTER-MAP Speed Gauge traktuj jako **istniejące ścieżki wymagające ochrony przed regresją**, a nie jako aktualne zadanie do ponownej implementacji. Zachowaj zastane flagi `AMD_GPU_MAP_ROTATE`, `AMD_AFTER_MAP_CHART_GPU`, `AMD_AFTER_MAP_GAUGE_GPU` i ich bezpieczne tryby fallback.
- W AMD kolejność warstw ma znaczenie: VIDEO → BELOW HUD → GPU Track-Up Map → CPU ABOVE → AFTER-MAP GPU charts/gauge → final composite. Nie przesuwaj wskaźnika względem mapy bez dowodu poprawnego Z-order; usuwaj poprzednie dirty-region bez ghostingu.
- Zachowaj porządek kompozycji odpowiedni dla konkretnego backendu; nie wnioskuj o kolejności wyłącznie z nazw funkcji. Istniejących trybów i flag kompatybilności nie usuwaj bez osobnego zadania.
- Jeżeli porównujesz obraz, preferuj powierzchnie sprzed kodowania; raportuj `max_diff`, `MAE` i liczbę różnych pikseli. Nie przypisuj różnic kompresji bez dowodu.

## 8. Wydajność Generic D3D11

- W Generic rozróżniaj czas **uruchamiania**, czas do pierwszej klatki, całkowity FPS oraz FPS ustalony. Nie porównuj ich zamiennie.
- Dobór liczby workerów HUD musi respektować projektowy limit. W zweryfikowanej konfiguracji 4K na Ryzen 9 5950X było to **4, nie 31 procesów**; inne konfiguracje dobieraj według polityki kodu, nie przez sztywne `cpu_count()-1`.
- Współdzielona pamięć i potok producent–konsument muszą mieć ograniczone bufory oraz bezpieczne domykanie EOF, anulowanie i obsługę martwego odbiorcy.
- Generic może przygotowywać pełną teksturę HUD 4K przez Pillow i wysyłać RGBA do D3D11. To znane ograniczenie architektoniczne, **nie polecenie automatycznej przebudowy na Direct2D**.
- Instrumentację szczegółowych czasów włączaj tylko w zadaniach diagnostycznych. Nie nazywaj zysku FPS potwierdzonym bez rzeczywistego pomiaru po zmianie.

## 9. Monitoring mocy i statystyki

- Rozdzielaj **CPU Package Power [W]/[Wh]** oraz **GPU Board Power [W]/[Wh]**. Nie pokazuj NVML GPU jako mocy CPU i nie sumuj automatycznie źródeł.
- Nie estymuj mocy CPU z TDP, taktowania ani procentowego obciążenia. Dla Core Temp sprawdzaj rzeczywiste pole mocy i **aktualność próbek**; stały odczyt może wymagać diagnostyki źródła.
- Bez administratora używaj tylko dostępnych i wiarygodnych źródeł (np. pamięci współdzielonej działającego Core Temp). Jeśli odczytu CPU brak, pomijaj go bez komunikatu „niedostępne”.
- Zapisuj wiarygodne dane W/Wh również w końcowym podsumowaniu oraz kolejce; Wh licz z czasu rzeczywistych próbek.
- FPS GUI, FPS potoku i średni FPS całego eksportu muszą mieć jednoznaczne definicje i zakres pomiaru.

## 10. Dyscyplina testów i benchmarków

- **Najpierw użyj istniejącego kanonicznego harnessu**. Testy ad hoc są tylko uzupełnieniem, nigdy jego zastępstwem.
- Przed benchmarkiem sprawdź `BENCHMARKS.md` i dostępność wymaganych plików. **Nie zgaduj parowania MP4 i FIT** na podstawie nazwy, folderu lub daty. Gdy zestaw kanoniczny jest niedostępny, oznacz zastępczy jako niekanoniczny.
- Porównuj ten sam MP4, FIT/GPX/GPMF, layout, zakres klatek, rozdzielczość, preset, bitrate i flagi. Odnotuj różnice (np. NVENC P3 vs p4).
- **Domyślnie testy krótkie**: jednostkowe i 60–90 klatek do weryfikacji wyglądu; do 120–180 klatek do smoke i porównania FPS, tylko gdy potrzebne. Ustalony przez użytkownika limit liczby eksportów/klatek jest nadrzędny.
- Nie wykonuj pełnych, wielominutowych eksportów, pełnego pytest ani całej macierzy GPU bez uzasadnienia i zgody w zadaniu.
- Nie uruchamiaj sprzętowych testów NVIDIA na AMD ani odwrotnie; brak sprzętu oznacz `NOT TESTED`.
- Po każdym teście dopilnuj **terminalnego zakończenia**: sprawdź kod wyjścia, liczbę klatek, `ffprobe`, logi, kompletność MP4, mux i procesy potomne. Kod `0xC0000005` nie jest sukcesem nawet wtedy, gdy plik wynikowy powstał — rozdziel sukces eksportu od awarii harnessu.
- Nie oznaczaj `PASS`, jeżeli którekolwiek kryterium akceptacji nie zostało faktycznie sprawdzone. Używaj `PARTIAL`, `FAIL`, `NOT TESTED`, `NOT PROVEN` lub `BLOCKED`.

## 11. Zakres prac i zasady zmian

- Jedno zadanie = jeden konkretny problem. Nie wykonuj oportunistycznych refaktoryzacji ani następnego etapu optymalizacji bez polecenia.
- Preferuj minimalne patche, istniejące API, jawne diagnostyki i odwracalne przełączniki eksperymentalne.
- Nie przywracaj historycznych branchy, nazw TeleM/BikeRideHUD, ścieżek do starych worktree, ani zależności na scratch.
- Wydanie Portable EXE wymaga sprawdzenia kompletności runtime, wersji Python i ABI `.pyd`, manifestów, licencji i odtwarzalności zależności. Czysty clone bez DLL/PYD nie jest dowodem gotowości.

## 12. Raporty, zakończenie zadania i ntfy

- **Każde zadanie kończy się raportem Markdown zapisanym wyłącznie w `Raporty/`**; nie umieszczaj raportów w katalogu głównym ani `scratch/`.
- Raport powinien zawierać: stan wejściowy, diagnozę, zmienione pliki, wyniki testów i kody wyjścia, ograniczenia, ryzyko regresji, status końcowy i ewentualne metryki przed/po.
- Raporty mogą zawierać prywatne ścieżki i wyniki: **nie dodawaj ich automatycznie do Git**. Przed publikacją anonimizuj dane, sprawdzaj indeks i historię commitów.
- Po faktycznym zakończeniu prac i testów wyślij powiadomienie **ntfy na temat `MalcerzPOP`**, podając status, krótki wynik i ścieżkę raportu. Nie umieszczaj danych prywatnych w publicznej treści powiadomienia.
- Jeśli nie udało się wysłać ntfy, odnotuj ten fakt; nie twierdź, że powiadomienie wysłano.
- Końcowa odpowiedź agenta ma zawierać zwięźle: `TASK`, `STATUS`, `CHANGED`, `TESTED`, `NOT TESTED`, `PERFORMANCE`, `RISKS`, `REPORT`, `NTFY`.

## 13. Miejsce na dysku i sprzątanie (obowiązkowe)

Dotyczy każdego zadania i każdego hosta, także gdy wynik to `PARTIAL`, `BLOCKED`, `FAIL` lub zadanie anulowano.

**Przed zadaniem**

- Zmierz i zapisz wolne miejsce na każdym dysku, którego użyjesz. Jeśli go brakuje, zgłoś to; nie zwalniaj miejsca kosztem cudzych plików.
- **Jeden katalog roboczy na zadanie**, poza repozytorium Generic i nie bezpośrednio w katalogu głównym dysku, np. `<dysk>:\_tmp\<ETAP>`. Trafia tam wszystko: worktree, rozpakowane pakiety, `TEMP`, profile i cache testowe, eksporty, logi.
- Nie powielaj bez potrzeby runtime, repozytoriów ani środowisk Python. Używaj worktree zamiast kolejnego klonu, Pythona z testowanego pakietu i `tools/provision_runtime.py --from`. Oryginalne nagrania czytaj z ich miejsca; kopię rób tylko wtedy, gdy test jej wymaga.

**Przekazywanie**

- Artefakty potrzebne na innych hostach kopiuj na zweryfikowany udział `Z:` (na hoście, który go udostępnia, jest to katalog lokalny) razem z `SHA256SUMS.txt`.
- Lokalną kopię usuń dopiero po ponownym policzeniu SHA-256 plików odczytanych z udziału. Nie nadpisuj plików innych hostów.

**Po zadaniu**

- Zakończ wszystkie własne procesy: testowe, potomne i obserwatory. Nie zatrzymuj cudzych.
- Usuń zbędne pliki tymczasowe, worktree, klony, buildy, cache testowe, wyniki eksportu i kopie materiałów. Duże wyniki pośrednie usuwaj już w trakcie, gdy są zmierzone.
- Przed usunięciem potwierdź, że commity są w gałęzi lub bundle, raporty i wyniki są zapisane, a katalog nie zawiera niezatwierdzonych zmian. Worktree usuwaj przez `git worktree remove` bez `--force`.
- Zostaw wyłącznie potrzebne raporty, logi, commity i artefakty dystrybucyjne.
- Nie usuwaj oryginalnych nagrań, danych i cache użytkownika, katalogów innych zadań ani pakietów na udziale, z których ktoś może korzystać. W razie wątpliwości zostaw katalog i opisz go w raporcie.

**Raport**

- Każdy raport ma sekcję `CLEANUP`: wolne miejsce przed i po (w bajtach, dla każdego dysku), listę i rozmiar usuniętych artefaktów, uzasadnienie każdego pozostawionego katalogu oraz potwierdzenie, że nie działa żaden proces zadania.
- Powiadomienie ntfy wysyłaj dopiero po sprzątaniu. Zadanie bez wykonanego sprzątania nie jest zakończone.
