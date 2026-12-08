# SportCamHUD P10.59C — konsolidacja kanonicznych źródeł natywnych

Data 2026-12-08. Python 3.14.7. Bazowy commit `main` to `abfeb15802786641a5f5691ec5e1b7bd333829ea`.
Końcowy commit na `origin/main` to `acd1ece8e94a72fd720fe7394c486da85c23f255`.

**Status P10.59C: PASS względem bazy.** Sprawdzono lokalizacje, ABI i akceptację produkcyjnych
DLL/PYD przez narzędzia wydania. W obu uruchomieniach pakietu pytest wystąpiło tych samych pięć
błędów AMD. Etap objął organizację źródeł, bez kompilacji, eksportów i pomiarów wydajności.

## Przygotowanie i P10.58B

- Przeczytano raporty P10.59A i P10.59B. Zabezpieczono niezatwierdzone pliki i różnice Git, layouty,
  presety, preferencje, profil użytkownika i kolejki. Odczyt kopii sprawdzono przy użyciu SHA-256.
  Końcowy status indeksu i drzewa roboczego jest identyczny ze stanem lokalnym sprzed zadania.
- `git fetch origin` i `git merge --ff-only origin/main` zakończyły się kodem 0. Lokalna gałąź była już aktualna.
- Provisioning offline według manifestu zakończył się `provision: OK`, kod 0.
  Opcjonalne Intel `avdevice-63.dll` i `avfilter-12.dll` były nieobecne przed i po sprawdzeniu.
  Zależności Intel z `provided_by` zweryfikowano przez wskazany współdzielony runtime.
- Kontrola aktywnych procesów, worktree, gałęzi, zmian roboczych i dostępnych katalogów eksperymentalnych
  nie wykazała aktywnego użycia przenoszonych katalogów przez P10.58B. Źródła Intel i Generic D3D11
  pozostały na swoich ścieżkach. Środowiska eksperymentalnego nie uruchamiano ani nie modyfikowano.
  Potwierdzenie dotyczy dostępnego lokalnego stanu i nie obejmuje zewnętrznych środowisk.

## Ścieżki i pochodzenie

| Komponent | Przed | Po | Weryfikacja pochodzenia |
|---|---|---|---|
| AMD Native | `native/d3d11_amf_pipeline/` | `src/native/amd/d3d11_amf_pipeline/` | Drzewo identyczne z `e04d2a4`. Pin `a808baa`, tag `amd-native-c4abd57f76a3` i build info DLL `b3004eec` wskazują P10.58D. |
| Intel Native | `src/native/intel/d3d11_intel_pipeline/` | `src/native/intel/d3d11_intel_pipeline/` | Drzewo identyczne z `a6a08c8`. Źródło zgadza się z pinem budowania, DLL `7cc71ac2` z manifestem. Obsługa SDR P10.58G zachowana bajtowo. |
| NVIDIA Modern | `src/native/nvidia/d3d11_nvenc_pipeline/` | `src/native/nvidia/d3d11_nvenc_modern/` | Drzewo źródeł produkcyjnych identyczne z `77e8ce0`. Pin `056ef8b` i tag `nvidia-native-gaugeneedle-77e8ce0` potwierdzają DLL `c7ca0ec8`. P10.57D/D2, NUT, UHQ P7, SDR/HLG i ABI 656 B zachowane. |
| NVIDIA Pascal | `native/d3d11_nvenc_pipeline/` | `src/native/nvidia/d3d11_nvenc_pascal/` | Drzewo źródeł produkcyjnych identyczne z `65ffbbc`. Pin `3de074c` i tag `nvidia-native-pascal-82a5f0a4` potwierdzają DLL `82a5f0a4`. P10.57E, API 13.0 i ABI 648 B zachowane. |
| Generic D3D11 | `src/native/generic/d3d11_generic/` | `src/native/generic/d3d11_generic/` | Śledzone źródła mają drzewo z `22ee221` i odpowiadają pochodzeniu w manifeście. DLL `12b048fe` sprawdzona z pinem `11c0022`. |
| Track-Up | `src/native/generic/trackup_rotate/` | `src/native/generic/trackup_rotate/` | Źródła z `08af30a`, zgodność z wejściem skryptu i pin DLL `8b2e9790` sprawdzona. |
| GPMF | `src/native/common/gpmf/` | `src/native/common/gpmf/` | Drzewo zgodne z rewizją w `eb658b3`, zmiana źródłowa `238384f`. PYD `178ad2de` sprawdzony z manifestem. |

Dla Track-Up potwierdzono aktywną ścieżkę i tożsamość przypiętej DLL. Test nie odtwarzał
kompilacji. Dwa lokalne, nieśledzone pliki eksperymentalne Generic D3D11 zachowano poza commitem.

## Zachowane kopie

| Kopia | Ścieżka pierwotna | Archiwum | Wynik porównania |
|---|---|---|---|
| AMD | `src/native/amd/d3d11_amf_pipeline/` | `archive/native_legacy/amd/d3d11_amf_pipeline/` | `08af30a`. 32 wspólne pliki identyczne, 6 wspólnych plików zmienionych, 0 plików wyłącznie w kopii. W starszej implementacji zachowano regularny plik pośredni wideo `.h265`, poprzednie ustawienia MF/D3D11 VP i uproszczone warunki ponownej konfiguracji formatu oraz inicjalizacji enkodera. Wspólne nagłówki AMF używane przez Generic są bajtowo identyczne. |
| NVIDIA Modern | `native/d3d11_nvenc_modern/` | `archive/native_legacy/nvidia/d3d11_nvenc_modern/` | `08af30a`. 5 wspólnych plików identycznych, 22 wspólne pliki zmienione, 1 plik wyłącznie w kopii (`README.md`). Zachowano oryginalny wariant recepty CMake, funkcje `telem_nvenc_debug_alpha_probe` i `telem_nvenc_debug_composite_hud` oraz starszy kod profilowania `TELEM_NV_PROFILE`, hashowania FNV-1a i zrzutów BGRA tekstur HUD. |

Obie kopie zachowano w całości przez `git mv`. Test ABI Modern wcześniej czytał nagłówek ze starej
kopii. Obecnie sprawdza kanoniczny nagłówek wskazany przez skrypt produkcyjny. Aktywne skrypty i
wygenerowane konfiguracje CMake nie odwołują się do archiwum. Sprawdzono również listę plików
rzeczywiście eksportowanych z końcowego commitu przez etap aplikacyjny narzędzia wydania.
Portable i MSIX nie pobierają drzewa archiwalnego ani `src/native`.

## Skrypty i konfiguracja

- `tools/build_amd_native.py` i ustawienie CMake w VS Code wskazują kanoniczne AMD.
- `tools/build_nvidia_native.py` oraz filtr ścieżek workflow GitHub Actions wskazują Modern.
  Zachowano dotychczasowe warunki uruchamiania workflow.
- `tools/build_nvenc_p400_cull.py` wskazuje źródła Pascal. Ścieżka domyślna LLVM-MinGW 20261006
  jest względna wobec repozytorium i dostępna jest opcja `--toolchain`. W trybach budowania bieżąca
  DLL jest porównywana z manifestem. `verify-both` zachowuje historyczne sumy referencyjne i wymaga
  historycznych plików. CMake Pascal deklaruje nazwę pliku `telem_nvenc_p400.dll` oraz API 13.0
  używane w wydaniu produkcyjnym. Modern nadal używa osobnego nagłówka i SDK 13.1.
- `tools/build_generic_d3d11.py` i `tools/build_generic_d3d11_clang.py` wskazują aktywne nagłówki AMF
  i kod wskaźników Modern. Skrypty Intel, Track-Up i GPMF zachowały dotychczasowe ścieżki.
- Testy, harnessy, rozpoznawanie lokalnego artefaktu deweloperskiego AMD, `.gitignore` oraz dokumentacja
  używają docelowych ścieżek. Harnessy NVIDIA wybierają własny artefakt i korzystają ze wspólnych
  wiązań Pythona, które stosują właściwy krok tablicy telemetrii dla każdego DLL.

## Testy i kody zakończenia

| Sprawdzenie | Wynik |
|---|---|
| Ten sam zakres 17 modułów pytest na bazie i po zmianach | W obu przypadkach 130 zaliczonych, 2 pominięte i 5 błędów, kod 1. Identyczna lista niezaliczonych testów. |
| CMake configure/generate, AMD, NVIDIA Modern i NVIDIA Pascal | 3/3 zaliczone, kod 0. Sprawdzono ścieżki, nazwy artefaktów i definicje wariantów. Bez wywołania build. |
| Kontrakt ścieżek skryptów i harnessów | Zaliczone. `--help` z katalogu spoza repozytorium, próba wejścia do skryptu Pascal z zastąpionym kompilatorem, test buforów harnessów 656/648 B, piny SDK Modern i ścieżki Generic. |
| Provisioning i piny wydania | Zaliczone. Weryfikacja rozmiaru/SHA-256, 7 przypiętych natywnych bibliotek zaakceptowanych przez `copy_checked`. AMD `verify_amd_dll` potwierdził ABI 9, wymagane eksporty i flagi kolorów `0x7`. |
| Allowlista wydania, chronione pliki i lokalny status Git | Zaliczone, kod 0. Próbny eksport wyłącznie plików aplikacji do katalogu tymczasowego. Zgodność SHA-256 i zachowanie wszystkich wcześniejszych lokalnych zmian. |

Błędy odtworzone przed i po zmianach:

- `test_amd_native_etap2.py::test_gpu_hud_uses_complete_direct_nv12_compositor`
- `test_amd_native_etap4.py::test_d3d11va_range_conversion_is_explicit_and_isolated`
- `test_amd_native_etap4.py::test_python_d3d11va_branch_does_not_start_rawvideo_pipe`
- `test_amd_pipeline_watchdog.py::test_native_live_mux_write_is_overlapped_bounded_and_checked`
- `test_amd_pipeline_watchdog.py::test_profiling_gpu_queries_have_a_deadline`

Dwa pominięte przypadki AMD wymagały lokalnego deweloperskiego DLL z CMake. Testy sprzętowe,
benchmarki, eksporty wideo oraz kompilacje DLL/PYD i pakietów nie były częścią tego etapu.
Nie uruchamiano wydzielania audio. Zachowanie VBR, NUT, PTS/DTS oraz LIVE MUX opiera się tutaj
na zachowaniu źródeł i binariów oraz na testach istniejących kontraktów. Sprawdzono zakończenie
poleceń i brak procesów pozostałych po kontroli.

## SHA-256 źródeł i binariów

Bezpośrednio po przeniesieniu **175/175** śledzonych plików objętych inwentaryzacją miało
identyczną sumę SHA-256. Po zmianach konfiguracji i harnessów **172/175** nadal jest identycznych.
Trzy wyjątki to CMake Pascal i dwa harnessy Python NVIDIA. Ich wersje znajdujące się w commitach
relokacji są dokładnymi kopiami źródłowych blobów. Każda suma drzewa poniżej obejmuje posortowany
wykaz ścieżek względnych i sum plików.

| Drzewo | Pliki | SHA-256 przed | SHA-256 po aktualizacji konfiguracji |
|---|---:|---|---|
| `archive/native_legacy/amd/d3d11_amf_pipeline` | 38 | `bd7140b352f3a62c711b12b5b120be1ba34cd04cdbb801e53627335c750f8d15` | identyczna |
| `archive/native_legacy/nvidia/d3d11_nvenc_modern` | 28 | `fe8b7cf3d59dbd345758b61d454ffb04f0068ce14cc2deafe6bb0a37ead0696a` | identyczna |
| `src/native/amd/d3d11_amf_pipeline` | 41 | `98ba0a58ec0939a110ab7a2c85b1713202dc6cab3490ad9697c9aa872d80c227` | identyczna |
| `src/native/nvidia/d3d11_nvenc_modern` | 32 | `b3509ed22d25161f171eb803380e2a3da52d2b319bb8e7f49adb9a0efc1ce6f3` | `e412a71033dc30463c690684ec109cc05c6e55553d05443625358bf868617ab9` |
| `src/native/nvidia/d3d11_nvenc_pascal` | 28 | `671d3097753986e868ff4277fdc0a8ad47076215709ad06d46da5bf108758c59` | `8cc609f1a944ffcd4d274312f6fc5c1501fb0d31f7427491d64085a771f3cfc2` |
| `src/native/intel/d3d11_intel_pipeline` | 1 | `798aac4f619e6595e9c8e11e9044e0d3621faa4b8000a95c3c659bc492f8bfd5` | identyczna |
| `src/native/generic/d3d11_generic` | 2 | `430d42aaa568db213983be741752d96485320c06fa081da13fceb0e17e6c7466` | identyczna |
| `src/native/generic/trackup_rotate` | 2 | `0eca351b6e9b5f62ab363eaf55b4dc98bcf981ef2b0e6ba7158d46cd99752e6c` | identyczna |
| `src/native/common/gpmf` | 3 | `38ccff1ab74b0510783abbbc69809a43878b2bfe814d02011dae54e2b712d3d7` | identyczna |
Pomiar przed i po potwierdził zgodność **36/36 DLL/PYD** w drzewie runtime i w katalogu
głównym (MPV), łącznie z obecnymi lokalnie wariantami diagnostycznymi. Pełne sumy produkcyjnych
bibliotek natywnych pozostały identyczne.

| Biblioteka | SHA-256 przed i po |
|---|---|
| `libmpv-2.dll` | `7079ebfba8459573a45279f2cc23feb6b228b47c43821cf0620fa5eff9ae1ca1` |
| `runtime/amd/bin/telem_amd_native.dll` | `b3004eec457a08643b5b41d8e630bbce1429e2f52bdc215b74e3282fd38f6272` |
| `runtime/common/telemetry/gpmf/telem_gpmf_native.pyd` | `178ad2de77afa72a065bac0b41e9d1dee48080ce8b216b91e33f34a433101f98` |
| `runtime/common/telemetry/telemetry_parser/telemetry_parser/telemetry_parser.cp314-win_amd64.pyd` | `32e8a0a21489bf325284469c46a8bba1561ad1ff98058ae18bf18b6639f2cbf2` |
| `runtime/generic/bin/telem_d3d11_generic.dll` | `12b048fe5673b68e8b320b31c058f713368717641fd491bd5f66cd335d463495` |
| `runtime/generic/bin/telem_trackup_rotate.dll` | `8b2e9790c798ad7320c083be426e0e8b2cdbb4cec8de4831ef9718c4403e8a7e` |
| `runtime/intel/bin/telem_intel_native.dll` | `7cc71ac2b9f09a67c9f0d69aed1c1bb12eea565e719d4903c4c27924a22c96c9` |
| `runtime/nvidia/bin/telem_nvenc_native.dll` | `c7ca0ec8afe43d63fd29276c314482f935aed47c06420923837f2a2810c6797a` |
| `runtime/nvidia/bin/telem_nvenc_p400.dll` | `82a5f0a4fbb8294d8cc90dc278ca58939fd5e60b464d43670ba7f8580bd352f8` |
| `runtime/telemetry_parser/telemetry_parser/telemetry_parser.cp314-win_amd64.pyd` | `32e8a0a21489bf325284469c46a8bba1561ad1ff98058ae18bf18b6639f2cbf2` |


Manifest runtime jest identyczny bajtowo. Jego SHA-256 to
`47fb96e6cd7bef90c7fca551ffd45dee5aa5e40e8b243f6ce5249427d7824d19`.
`ffmpeg.exe` i `ffprobe.exe` przeszły walidację pinów po zmianach.
Wersja aplikacji i historyczne informacje o pochodzeniu plików pozostały zachowane.

## Publikacja i P10.59D

Archiwizacja jest w `a9757ca`, relokacja AMD i Pascal w `b4e8b90`, relokacja Modern w
`2dada05`, a aktualizacja konfiguracji, testów i narzędzi w `acd1ece8e94a72fd720fe7394c486da85c23f255`.
`git log --follow` prowadzi z nowych lokalizacji do rewizji źródłowych produkcji i starych kopii.
Komunikat o pustej linii na końcu źródła AMD w zbiorczym diffie wynika z porównania dwóch różnych
drzew w tej samej dawnej ścieżce. Plik został przeniesiony bajtowo, a kontrola każdego commitu
oddzielnie zakończyła się kodem 0.

**Gotowość dla P10.59D:** kanoniczne wejścia budowania i sprawdzone ścieżki są dostępne.
Przebudowy i testy docelowych bibliotek pozostają pracą etapu P10.59D. Dla Intel i Generic
należy skoordynować przebudowę z migracją LGPL z P10.58B zgodnie z zależnością opisaną w P10.59A.
