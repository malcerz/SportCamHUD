# Generic D2D — źródło wzrostu uchwytów Windows

Data: 2026-11-16. **Status całości: PARTIAL. Pochodzenie pozostających Section/Mutant: PROVEN — `nvspcap64.dll`.**

## Najważniejszy wynik

Uzyskano rzeczywiste stosy wywołań otwierających podejrzane uchwyty. Zwrócone przez `NtOpenSection` i `NtOpenMutant` wartości uchwytów zostały powiązane z nazwami obiektów i sprawdzone po zakończeniu `Release` urządzeń/kontekstów. Ich bezpośrednia ścieżka wywołania przechodzi przez **NVIDIA Game Proxy / Capture (`nvspcap64.dll`)**. To dowód mocniejszy niż zgodność ciągu GUID w binarium.

Po pięciu cyklach rozgrzewki:

- **A, samo sprzętowe D3D11:** 277 → 277 uchwytów po 10 cyklach.
- **B, sprzętowe D3D11 + D2D:** 291 → 311 → 331 po 10 i 20 cyklach.
- **C, Generic GPU HUD:** 459 → 479 → 499 po 10 i 20 cyklach.
- **W, programowy D3D11 WARP + D2D, bez `nvspcap64.dll`:** 215 → 215 po 10 cyklach.

W B i C przyrost wynosi dokładnie **+2 uchwyty na jedno utworzenie/następujące po nim zniszczenie renderera**: jedna Section i jeden Mutant. W badanych 20 cyklach nie wystąpiło plateau liczby uchwytów. **Nie dowiedziono zachowania bez ograniczenia w dowolnie długiej sesji** — nie wykonywano długiego testu.

Nie wykryto dodatkowego przyrostu liczby uchwytów specyficznego dla HUD ponad minimalne B. Nie oznacza to certyfikacji braku wszystkich wycieków aplikacji. Przyczyna całego wzrostu RAM pozostaje częściowo nierozdzielona; z tego powodu całość ma status PARTIAL.

**Eksporty MP4: ZERO. Nie zmieniano kodu aplikacji, DLL prototypowej/produkcyjnej ani ustawień NVIDIA.**

## Środowisko i zachowanie danych

- Repozytorium `C:\_DEV\SportCamHUD-generic`, `main`, HEAD `04f1c776797e0d27114340f6d0448d6a2f3596a4`.
- Przeczytano aktualny AGENTS.md i wskazany raport cyklu życia; sprawdzono Git status, HEAD, gałąź i remotes. Zachowano wszystkie zastane modyfikacje.
- Windows 11 Pro, build **26300**. Proces diagnostyczny bez SeDebugPrivilege w tokenie; nie używano administratora.
- Jedyny wykryty sprzętowy GPU: RTX 5070 Ti, sterownik `32.0.16.1088`. Pozostałe wpisy to adapter Remote Display i USB Virtual Display, nie sprzęt AMD/Intel. Nie udostępniono drugiej maszyny testowej ani gotowej sesji z innym GPU.
- `nvspcap64.dll`: NVIDIA Game Proxy, wersja **11.0.8.299**, SHA-256 `3D892235AC110F2D1784FEA441764AD4C7A005032D6B9AB422ACF1D9983A7C3D`.
- Nowe artefakty wyłącznie w `scratch/generic_d2d_handle_growth_20261116/` oraz ten nowy raport w `Raporty/`. Istniejący minimalny reproducer skopiowano do nowego katalogu; kopię DLL zweryfikowano hashem. Oryginalnych artefaktów nie nadpisywano.
- Porównanie SHA-256 przed/po: AGENTS.md, def_layout.json, DLL produkcyjna i prototypowa — **identyczne**. Stan `git status --porcelain` przed dodaniem nowego raportu również identyczny z wejściowym.
- Bez stagingu, commitów, push, reset/clean, zmian Native NVIDIA/AMD/Intel, prywatnej konfiguracji, MP4/FIT ani domyślnego włączenia GPU HUD.

## Metoda pomiarów A/B/C/W

Wykorzystano minimalną ścieżkę z `scratch/gpu_hud_lifecycle_20261116/trace.cpp`. Nowy `probe_native.cpp` udostępnia tę samą sekwencję tworzenia/zwalniania i zwraca wartości końcowych `Release` zamiast tylko drukować wynik. Nie zawiera hooków ani obsługi AV z poprzedniego helpera.

Każdy wariant uruchomiono **sekwencyjnie, w osobnym procesie**, z tym samym narzędziem obserwacyjnym:

1. 5 cykli rozgrzewki, z pomiarami po każdym cyklu.
2. Bazowy snapshot po rozgrzewce i rozgrzaniu samej enumeracji uchwytów/modułów.
3. 10 cykli pomiarowych; dodatkowe 10 tylko w B i C, gdzie liczba uchwytów rosła monotonicznie.
4. Pomiary po pełnym zwolnieniu zasobów, z odstępem 100 ms, oraz kontrola po dodatkowej 1 sekundzie.

Jedna iteracja B/C oznacza **jedno** utworzenie urządzenia D2D, inaczej niż wieloetapowy cykl poprzedniej sondy. Nie wykonywano fault injection ani dodatkowych open/close wewnątrz iteracji pomiarowej.

A: hardware D3D11 create → ClearState/Flush → release kontekstu/urządzenia.

B: MTA cookie → hardware D3D11 → IDXGIDevice → D2D device/context → Flush/ClearResources → release D2D/DXGI/D3D11 → zwolnienie cookie.

C: istniejąca, nieprzebudowana prototypowa DLL, `tg_hud_offscreen_open(960,540)` → pusta klatka i sprawdzenie braku starych pikseli → syntetyczna telemetria → wskaźniki speed/bateria/mapa z odczytanego layoutu → render/readback → `tg_hud_offscreen_close`. Bez dekodera, enkodera, sieci map i GUI. Layout tylko czytano. DLL załadowano bez aplikacyjnych hooków zgodności FFmpeg. Nie zmieniano jej kodu w celu uzyskania pomiaru.

W: ta sama minimalna sekwencja B, z istniejącym systemowym `D3D_DRIVER_TYPE_WARP` zamiast sprzętowego sterownika. To wybór parametru w naszym procesie diagnostycznym, bez zmian ustawień użytkownika.

Zbierano liczbę uchwytów procesu, ich typy/nazwy, Private Bytes, RSS, liczbę wątków i DXGI local/nonlocal CurrentUsage procesu na adapterze 0. Monitor DXGI otwierano raz przed rozgrzewką. Śledzenie NT i debugger były **wyłączone podczas macierzy pamięciowej**, żeby ich bufory nie zniekształcały trendu.

## Uchwyty — wyniki liczbowe

| Wariant | Po kolejnych 5 cyklach rozgrzewki | Baza | +10 cykli | +20 cykli | Po dodatkowej 1 s | Przyrost pomiarowy |
|---|---|---:|---:|---:|---:|---:|
| A D3D11 HW | 277,277,277,277,277 | 277 | 277 | niepotrzebne | 277 | **0** |
| B D3D11+D2D HW | 283,285,287,289,291 | 291 | 311 | 331 | 331 | **+40** |
| C Generic HUD | 451,453,455,457,459 | 459 | 479 | 499 | 499 | **+40** |
| W WARP+D2D | 215,215,215,215,215 | 215 | 215 | niepotrzebne | 215 | **0** |

Każdy pomiar B/C: dokładnie +2 względem poprzedniego. Dodatkowa sekunda po Release nie usuwa pozostających uchwytów. Koszt startowy jest oddzielny: np. A przed rozgrzewką ma 208 uchwytów, po pierwszym utworzeniu 277 i dalej stabilnie. Nie należy traktować tego startowego skoku jako liniowego wycieku.

Pozostające nazwy w B i C:

| Typ | Pełna nazwa | Nowe pozostające referencje po 20 cyklach |
|---|---|---:|
| Section | `\Sessions\1\BaseNamedObjects\{2627E361-24E2-4F14-99ED-A20D0685D8DD}_v21` | 20 |
| Mutant | `\Sessions\1\BaseNamedObjects\{2627E361-24E2-4F14-99ED-A20D0685D8DD}_v21_0` | 20 |

To otwieranie kolejnych referencji do nazwanych obiektów. Nie jest to dowód tworzenia 20 odrębnych tekstur lub 20 nowych sekcji danych. W B surowa różnica slotów zawiera też jeden wpis File bez odczytanej nazwy; **przyrost całkowity procesu wynosi nadal 40**, a nie 41. Nie przypisano tego przesunięcia slotu do wycieku: wartości uchwytów mogą być recyklingowane, a adresy obiektów jądra w użytym kontekście są wyzerowane. Pełny raw diff zachowano w B.json. W C różnica typów odpowiada dokładnie 20 Section + 20 Mutant.

Nie zamykano żadnego z tych uchwytów ręcznie.

### Dlaczego poprzednio było +64 po „20 cyklach”

Poprzednia sonda miała w jednym cyklu trzy próby tworzenia D2D: główne open, wymuszone nieudane open już po utworzeniu D2D i poprawne recovery open. Punkt odniesienia przy cyklu 9 zapisywano po głównym close, ale przed fault/recovery.

Do starego punktu odniesienia było 9×3+1 = 28 utworzeń D2D; na końcu 20 cykli było 60. Różnica **32 utworzenia × 2 uchwyty = 64**. Analogicznie wcześniejsze +184 po 40 cyklach odpowiada (120−28)×2. Obecne +40/20 dotyczy jednego utworzenia na cykl i jest spójne z wcześniejszym wynikiem.

## Pochodzenie uchwytów — dowód wykonania

### Próba NT handle tracing

`NtSetInformationProcess(ProcessHandleTracing)` dla własnego procesu: **STATUS_SUCCESS**. `NtQueryInformationProcess` zwraca operacje OPEN/CLOSE i PID/TID, ale wszystkie pola `Stacks[16]` są zerowe. W tym sposobie odczytu stos pozostaje **NOT PROVEN**. Jest to zgodne z opisanym przez autorów użytych struktur problemem wyzerowanych adresów w nowszym Windows; nie podnoszono uprawnień. [Struktury phnt](https://github.com/winsiderss/systeminformer/blob/master/phnt/include/ntpsapi.h), [opis ograniczenia](https://github.com/winsiderss/systeminformer/issues/2101), [Microsoft: handle tracing](https://learn.microsoft.com/en-us/windows-hardware/drivers/debuggercmds/-htrace).

### Sprzętowe breakpointy — skuteczny odczyt

Ponieważ cdb/WinDbg/xperf nie były dostępne, zbudowano mały debugger wyłącznie dla własnego minimalnego procesu potomnego. Używa Windows Debug API i sprzętowych breakpointów wykonania DR0–DR3 na `NtCreateSection`, `NtOpenSection`, `NtCreateMutant`, `NtOpenMutant`. Rejestruje nazwę argumentu ObjectAttributes, rozwija stack przez StackWalk64, łapie powrót funkcji i odczytuje zwrócony handle. Po pełnym Release dziecko wywołuje checkpoint DebugBreak.

**Bez DLL injection, WriteProcessMemory, patchowania kodu/IAT/sterownika, odłączania modułów NVIDIA lub zmiany usług.** Odczyt nazwy podczas checkpointu wykorzystuje kopię referencji uchwytu w procesie debuggera; zamykana jest tylko ta własna kopia. Źródłowy uchwyt dziecka pozostaje nietknięty. Proces potomny kończy się normalnie.

Właściwy dowód: **`hardware_trace_verified.log`**. Początkowe logi rozwojowe narzędzia zachowano, ale nie są podstawą wniosku.

W końcowej próbie: PID dziecka **22588**, TID **2920**, debugger **exit 0**, dziecko **exit 0**, 175 trafień API, 8 dopasowanych nazw, 0 niepowodzeń ustawienia sprzętowych breakpointów.

| Checkpoint po Release | ID operacji | API i wynik | Zwrócony handle | Nadal otwarty o tej samej nazwie |
|---|---:|---|---|---|
| 1 | 3 | NtOpenSection, STATUS_SUCCESS | 0x630 | TAK |
| 1 | 4 | NtOpenMutant, STATUS_SUCCESS | 0x634 | TAK |
| 2 | 3,7 | NtOpenSection, STATUS_SUCCESS | 0x630, 0x594 | TAK, oba |
| 2 | 4,8 | NtOpenMutant, STATUS_SUCCESS | 0x634, 0x6D4 | TAK, oba |

Inne otwarcia z początkowej ścieżki D3D11 nie pozostają w checkpointach. Nie pomylono ich z parą przyrastającą po D2D.

Fragment rzeczywistego stacku **operacji 3, pozostającej Section** (od API w stronę wywołującego):

```text
ntdll.dll+0x166ab0                 NtOpenSection
KernelBase.dll+0x6800e
kernel32.dll+0xc993
nvspcap64.dll+0x7745a
nvspcap64.dll+0x76288
nvspcap64.dll+0x751dc
nvspcap64.dll+0x74e4e
... dalsze ramki nvspcap64.dll ...
nvspcap64.dll+0x4e4c7
nvwgf2umx.dll+0x52f7ec
nvwgf2umx.dll+0x653741
... dalsze ramki sterownika NVIDIA ...
d3d11.dll+0x52e48
... dalsze ramki D3D11 ...
```

Dla **operacji 4, pozostającego Mutant**:

```text
ntdll.dll+0x1689c0                 NtOpenMutant
KernelBase.dll+0x1b5cc
kernel32.dll+0xcc14
nvspcap64.dll+0x76459
nvspcap64.dll+0x7527f
nvspcap64.dll+0x74e4e
... dalej ta sama ścieżka NVIDIA/D3D11 ...
```

**Udział `nvspcap64.dll` w otwieraniu konkretnych pozostających uchwytów: PROVEN.** Prywatnych nazw funkcji NVIDIA bez symboli PDB nie odtworzono; identyfikacja modułu i RVA wystarcza do wskazania właściciela wywołania. Nie przypisuje się na tej podstawie całego wzrostu RAM temu modułowi ani nie określa dokładnego wewnętrznego błędu kodu NVIDIA.

## Zwolnienie COM i pamięć GPU

- A: wszystkie zmierzone końcowe `Release` kontekstu D3D11 i urządzenia zwróciły **0**.
- B i W: wszystkie końcowe `Release` kontekstu/urządzenia D2D oraz kontekstu/urządzenia D3D11 zwróciły **0**. Tworzenie HRESULT=0, zwolnienie MTA cookie HRESULT=0. Zawartość każdego wyniku jest w snapshotach JSON.
- C: zamknięcie API jest `void`, nie eksponuje liczników Release; **COM release counts: NOT EXPOSED**. Po close liczba wskaźników=0, kolejne open zaczyna od pustego HUD. Nie przebudowano aplikacji tylko po to, by dodać logowanie liczników.
- DXGI local i nonlocal po zwolnieniu: **0 → 0** dla wszystkich wariantów. Brak wzrostu liczby wątków po zamknięciu: A 5→5, B 6→6, C 29→29, W 6→6.
- Pomiar podczas życia pierwszego mierzonego HUD C wykazał local **25 378 816 B**, nonlocal **4 370 432 B**, 130 wątków i 839 uchwytów. Po close wskaźniki wracają do poziomu zamkniętego renderera. To potwierdza, że pomiar DXGI nie był stale zerowym stubem.

Zero DXGI po close nie jest pełnym census wszystkich obiektów COM ani dowodem braku każdego możliwego wycieku CPU. Nie używano debug layera do całościowego live-object census.

## Private Bytes i RSS

Wszystkie liczby w bajtach. Poniższa tabela obejmuje stałe punkty po cyklach, **przed końcowym dodatkowym wyliczeniem listy modułów**:

| Wariant | Private baza | Private +10 | Private +20 | RSS baza | RSS +10 | RSS +20 |
|---|---:|---:|---:|---:|---:|---:|
| A | 31 899 648 | 34 787 328 | — | 32 735 232 | 35 119 104 | — |
| B | 32 518 144 | 33 869 824 | 35 332 096 | 35 074 048 | 38 174 720 | 41 623 552 |
| C | 893 075 456 | 900 210 688 | 899 596 288 | 94 027 776 | 98 512 896 | 101 474 304 |
| W | 11 665 408 | 11 550 720 | — | 24 223 744 | 24 326 144 | — |

Interpretacja:

- **C Private Bytes nie rosną liniowo jak uchwyty.** Pierwsze 10: +7 135 232 B; kolejne 10: **−614 400 B**, mimo następnych +20 uchwytów. To zachowanie zgodne z rozgrzewaniem/cache/fragmentacją; nie dowodzi samo w sobie braku wycieku.
- B ma mniejszy, nieidealnie monotoniczny trend wzrostowy Private: +1 351 680 B, następnie +1 462 272 B. Nie ustalono stacków tych alokacji RAM ani ich podziału na Windows/sterownik/overlay/obserwator. **Przypisanie całego RAM do NVIDIA: NOT PROVEN.**
- A ma stałą liczbę uchwytów, ale Private wzrasta nieliniowo o ok. 2,9 MB; końcowe próbki oscylują koło 34–35 MB. RSS może rosnąć także przez wchodzenie stron do working set.
- W ma Private w przybliżeniu stabilne i bardzo mały wzrost RSS, bez przyrostu uchwytów.
- Absolutnych poziomów A/B i C nie porównuje się jako kosztu samego GPU: C ładuje dodatkowo runtime Pythona, NumPy i budowę opisów wskaźników.

Końcowy odczyt po liście modułów i dodatkowej 1 s ma delty Private/RSS względem bazy: A **+2 887 680 / +2 433 024 B**, B **+3 862 528 / +6 635 520 B**, C **+7 585 792 / +7 606 272 B**, W **−12 288 / +299 008 B**. Obserwator enumeruje uchwyty/moduły i przechowuje wyniki; ma własny koszt pamięci. W szczególności końcowe wyliczenie modułów dodaje ok. 1 MB do B/C. Nie przedstawia się tego jako pamięci pozostawionej wyłącznie przez renderer.

## Kontrola bez NVIDIA Capture/Overlay

**Dostępne środowisko kontrolne znaleziono bez zmiany ustawień:** systemowy WARP we własnym procesie. Po rozgrzewce i na końcu wariantu W lista modułów nie zawiera `nvspcap64.dll` ani `nvwgf2umx.dll`; D2D pozostaje załadowany. W rezultacie 10 cykli D2D kończy się bez wzrostu uchwytów.

To pokazuje, że obserwowane +2 nie są nieuniknionym kosztem samego Windows D2D na każdej ścieżce. **WARP zmienia również sterownik renderowania**, dlatego sam wynik WARP nie byłby wystarczającym dowodem winy overlayu. Rozstrzygający dowód pochodzenia uchwytów pochodzi ze sprzętowych stacków, zwróconych handle i checkpointów, a nie tylko z porównania WARP/HW.

Ten sam RTX z wyłączonym overlayem: **NOT TESTED**. Taka zmiana ustawień wymaga osobnej zgody użytkownika. Nie wyłączano overlayu, nie zatrzymywano procesów/usług, nie wymagano restartu. Nie jest to konieczne do powyższego dowodu pochodzenia konkretnych uchwytów, ale byłoby przydatne do osobnego rozdzielenia całego RAM i potwierdzenia zniknięcia przyrostu na tym samym sterowniku.

## Właściciel problemu i ograniczenia

| Kategoria | Wniosek |
|---|---|
| Własne zasoby Generic HUD | Brak dodatkowych przyrastających uchwytów ponad B; GPU wraca do zera. Pełny brak wycieków COM/CPU: **NOT PROVEN**. Nie ma dowodu uzasadniającego poprawkę aplikacji. |
| Windows D3D11/D2D | D3D11 HW i D2D WARP mają stabilne uchwyty w krótkiej próbie, końcowe Release=0. Nie wykazano samodzielnej przyczyny po stronie Windows. |
| NVIDIA Capture/Overlay | Otwiera dokładnie wskazane pozostające Section/Mutant: **PROVEN** rzeczywistymi stackami, return handle i kontrolą po Release. Wzrost uchwytów należy do zewnętrznej ścieżki NVIDIA. |
| Cache/sterownik/RAM | C Private wykazuje plateau/oscylacje zamiast +stała na cykl w drugiej dziesiątce. Dokładne źródło każdego bajtu RAM i długoterminowy limit: **NOT PROVEN**. |

Nie usuwano ani nie odłączano bibliotek NVIDIA. Nie dodawano workaroundu zamykającego cudze uchwyty i nie modyfikowano poprawnego cyklu życia HUD z powodu błędu zewnętrznego komponentu.

Ograniczenia: brak pełnych symboli prywatnych NVIDIA, redakcja adresów NT tracing w zwykłym tokenie, brak prób na AMD/Intel i tego samego RTX bez overlayu, brak stacków alokacji RAM, maksymalnie 20 cykli pomiarowych na rosnący wariant. Nie wolno na tej podstawie deklarować ani „RAM na pewno nie wycieka”, ani „uchwyty rosną bez ograniczenia w nieskończoność”.

## Testy, pliki i zakończenie

Macierz pomiarowa: A 5+10, B 5+20, C 5+20, W 5+10. Każdy proces **exit 0**, co oznacza poprawne zakończenie diagnostyki, nie PASS dla braku wzrostu uchwytów. Osobne krótkie próby pochodzenia obejmowały NT tracing i rozwój debuggera; końcowy dowód to dwucyklowy target z `hardware_trace_verified.log`, również parent/child exit 0. Bez testów obciążeniowych, benchmarków FPS, pytest i eksportów MP4.

Nowe pliki diagnostyczne w `scratch/generic_d2d_handle_growth_20261116/`: `probe_native.cpp/.dll`, `matrix_probe.py`, `handle_trace.py`, `debug_target.cpp/.exe`, `hardware_trace.cpp/.exe`, kopia poprzedniego reproduktora, preflighty WARP/NT, logi i JSON A/B/C/W, `summary.json`, pliki exit, stan Git i hashe. Kod i binaria aplikacji **bez zmian**. Wyniki `py_compile` sond: PASS.

Każdy proces testowy nadzorowano do terminalnego końca. Po zakończeniu prób sprawdzono brak python.exe, ffmpeg.exe, ffprobe.exe, debug_target.exe i hardware_trace.exe. Nie dotykano działających procesów NVIDIA.

**Status: PARTIAL** — źródło liniowego wzrostu konkretnych uchwytów zostało udowodnione i oddzielone od Generic HUD. Pełny podział wzrostu RAM oraz ogólny brak wycieków nie zostały udowodnione. **Brak wzrostu uchwytów na HW D2D/HUD: FAIL; pochodzenie NVIDIA: PROVEN.**

## Ntfy

Wysłano na **MalcerzPOP, HTTP 200**. Powiadomienie zawiera status PARTIAL, pochodzenie NVIDIA PROVEN, pozostające +40 uchwytów po 20 cyklach B/C, kontrolę A/W, zastrzeżenie dotyczące RAM, ZERO eksportów i względną ścieżkę raportu. Bez prywatnych danych wejściowych. Odpowiedź zachowano w `ntfy_response.json` w katalogu diagnostyki. Przed wysłaniem ponownie sprawdzono brak procesów testowych i zgodność hashy chronionych plików. Jedyny nowy wpis Git względem stanu wejściowego to ten raport; scratch jest ignorowany przez repozytorium.
