# Generic — dostępność na sprzęcie: PARTIAL

Data: 2026-11-03. Katalog: C:\_DEV\SportCamHUD-generic. Nie użyto worktree ani operacji Git; git status zgłasza nieprawidłowy wskaźnik .git, więc nie było możliwości porównania z HEAD.

## Blokady i poprawki

GUI `_populate_encoders` blokowało Generic przez detekcję AMD/NVIDIA, probe 720p, vendor ID i TELEM_GENERIC_D3D11_DIAGNOSTIC, a nieudany probe tworzył wyłączoną pozycję. Usunięto te warunki. `get_available_backends` zawsze dodaje jedną pozycję Generic, `resolve_supported_backend` zachowuje jawny wybór, `validate_backend_available` dopuszcza go bez wymogu DLL i CPU. Auto zachowuje dotychczasowe priorytety. Wybór GUI zachowuje się po odświeżeniu; test automatyczny obejmuje ponowne wywołanie i jawne odtworzenie wyboru, lecz nie pełny restart aplikacji ani zmianę projektu.

Ścieżka Generic najpierw planuje D3D11 i sprawdza adapter oraz enkoder przez probe dla formatu i rozdzielczości. Preferencje: QSV dla Intel, AMF dla AMD, NVENC dla NVIDIA. Jeśli planowanie zwróci GenericFallback, istniejący renderer CPU realizuje HEVC/libx265 bez DLL. Zachowano HLG Main10; fallback Generic odrzuca inne nieobsługiwane formaty zamiast cicho zmieniać głębię lub HDR. CPU Generic używa ABR z zadanym bitrate zamiast domyślnego CRF. Log wskazuje żądany backend, ścieżkę, enkoder, przyczynę, format i głębię. Jest to log wyboru planu, a nie dowód, że późniejsza inicjalizacja lub wykonanie powiodły się.

## Macierz

| Sytuacja | Dostępność GUI/resolver | Wykonanie |
|---|---|---|
| Intel, AMD, NVIDIA | aktywna (symulacja) | vendor-native probe; Intel rzeczywisty fallback CPU |
| Nieznany producent | aktywna (symulacja) | CPU; Media Foundation nadal opt-in |
| Brak enkodera sprzętowego lub CPU | aktywna (symulacja) | jeśli brak działającej ścieżki, błąd wykonania |
| Nieudany probe D3D11 | aktywna; testy selekcji | CPU fallback na etapie planowania |
| Brak/niedostępność DLL | aktywna; test selekcji i test rzeczywisty konfliktu DLL | CPU fallback bez DLL |
| Tylko CPU | aktywna (symulacja) | CPU fallback |
| Main10 niedostępny sprzętowo | nadal aktywna | HLG Main10 przez x265, o ile runtime pozwala |

Nie wszystkie kombinacje przetestowano rzeczywistym eksportem. Kod nadal wybiera pierwszy pasujący adapter; automatyczna próba wszystkich adapterów i mechanizmów na nieznanym GPU nie zaimplementowana. Błąd otwarcia/wykonania już wybranego sprzętowego procesu nie uruchamia powtórnie CPU. Nie udowodniono wszystkich ścieżek zachowania formatu, jakości i braków enkoderów. Są to otwarte części P0.

## Test rzeczywisty Intel i7-1265U / Iris Xe

Źródło GX010418.MP4 i wskazany FIT; GUI harness `tools/generic_d3d11_real_export.py`, 60 klatek, 4K HEVC, mapa i HUD. Pierwsza próba przerwana brakiem 49 kafelków, po przygotowaniu projektu ponowiona. Cache nie przebudowywano ręcznie; test Intel raportuje downloaded=0. Ostateczny przebieg zakończył się kodem 0. `generic_final/export_stats.json` potwierdza poprawny plik, ffprobe: 60 klatek, 3840x2160, HEVC yuv420p10le, BT.2020 HLG, 2.002 s, AAC, rotacja -180. Pełne dekodowanie wideo przez ffmpeg: kod 0. Pierwsze cztery pakiety AAC mają identyczne SHA256 jak źródło; kod ścieżki używa kopiowania AAC do live mux, nie znaleziono końcowego remuksowania; rotację zapisywano przez iniekcję macierzy MP4. Obejrzana pierwsza klatka pokazuje poprawną orientację, HUD i mapę. Nie sprawdzono wszystkich pakietów audio ani wszystkich klatek wizualnie.

Wynik rzeczywisty to **CPU libx265**, nie QSV. DLL Generic nie mogła zostać załadowana: PySide6 wcześniej załadował avcodec-63.dll z innego katalogu i zadziałała kontrola separacji runtime. Log `Raporty/generic_universal_final.log`; ffprobe i MP4 w `Raporty/generic_universal_20261103/generic_final/`. ABR 40 Mb/s to cel średni, nie gwarantowany bitrate dla krótkiego fragmentu.

Intel Native: oddzielny harness `--test-intel-export --wait-prepared`, 60 klatek, kod 0, JSON success=true, inicjalizacja native i zaakceptowane parametry enkodera, MP4 `intel_native2.mp4`. Pierwsza próba bez oczekiwania na przygotowanie zakończyła się błędem gotowości, nie była dowodem regresji. Intel Native działa niezależnie od Generic w tej próbie.

## Regresje i ograniczenia

Testy `test_generic_universal.py`, `test_generic_d3d11_selection.py`, `test_dynamic_export_backends.py`: 44 PASS, 2 SKIP, 1 FAIL. Jedyna porażka: `test_queue_cross_vendor_silent_fallback_blocked` oczekuje zmiany `render_status` na error, faktycznie pozostaje queued; log potwierdza blokadę niedostępnego NV. Nie ustalono, czy defekt istniał wcześniej, ponieważ repozytorium Git jest niedostępne. Zmieniono przestarzałe asercje poprzednio wymagające ukrywania Generic. Kompilacja zmienionych modułów Python zakończona poprawnie. AMD/NVIDIA i pełny restart GUI niezweryfikowane sprzętowo. Nie potwierdzono działania Generic QSV w procesie GUI z konfliktem runtime. Brak podstaw do statusu PASS.
