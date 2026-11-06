# RAPORT — pliki częściowe, orientacja, spadek FPS, moc w kolejce, preset w GUI (v1.15)

Data: 2026-11-02. Git nadal uszkodzony; kopie oryginałów: `J:\pip\backup\p\`, `J:\pip\backup\q\`. Wyniki testów: `J:\pip\qtest\` (poza repo).
Dodatkowo: wersja 1.14 → 1.15 (`src/version.py`), tytuł okna bez „— unknown” (`src/gui/qt/main_window.py`).

## 1. Pliki częściowe i orientacja
**Przyczyna blokady:** każdy backend miał stałą nazwę pliku roboczego (`<film>.tmp.mp4` NVIDIA, `.part` AMD, `.part.mp4` Intel)
i na starcie zgłaszał `PARTIAL_OUTPUT_EXISTS`, gdy taki plik już istniał (stan `partial_valid`).
**Obsługa:** nowy `src/ffmpeg/attempt_output.py` — każda próba ma własny plik roboczy
`<film>.<job8>-<HHMMSS>-<rnd>.tmp.mp4` (job = id zadania kolejki lub `direct`). Stare częściowe NIE blokują, NIE są
używane ani kontynuowane, NIE są usuwane (log `[PARTIAL KEPT]`); anulowana próba NVIDIA/Generic/Intel też jest zachowana
(wcześniej była kasowana). Rozróżnienie: poprzedni częściowy (zachowany) / bieżący plik roboczy / gotowy MP4.
Gotowy film powstaje wyłącznie przez atomowe `replace` PO weryfikacji (NVIDIA: macierz obrotu zapisana i odczytana na pliku
roboczym, dopiero potem promocja — wcześniej promocja była przed weryfikacją; Generic: ffprobe pliku roboczego, potem promocja).
Istniejący gotowy film nie jest kasowany przy starcie próby (GUI pyta o nadpisanie, kolejka wybiera unikalną nazwę); zastępowany
jest dopiero przy promocji zweryfikowanego pliku.
**Orientacja:** źródło ma display matrix 180°; klatki są fizycznie nieobrócone, kontener niesie obrót (NVIDIA zapisywała go
dopiero po finalizacji → częściowy plik bez obrotu). Teraz `orient_partial()` zapisuje macierz 180° (tylko metadane, bez
obracania klatek) w sfinalizowanym częściowym pliku (NVIDIA anulowanie/błąd muxa); Generic zapisuje obrót w live mux.
Brak podwójnego obrotu: ta sama macierz co w źródle, ten sam bajtowy zapis; obraz wyjściowy i źródłowy po autorotacji są
w tej samej orientacji (test wizualny). Nieukończony (niesfinalizowany) kontener MP4 nie ma jeszcze `moov` → wtedy
`orientation=not_finalized`, plik nie jest oznaczany jako poprawny.
**Testy (świeże procesy, kolejka):** NVIDIA: 2× anulowanie → 2 zachowane częściowe (macierz −180°, 1140 kl.), potem Start →
`done`, 3000/3000 klatek od klatki 0, macierz −180° jak źródło, audio MD5 = źródło, FPS bez zmian (~173).
Generic: anulowanie → częściowy zachowany (macierz −180°) → ponowny Start → `done`, 3000 kl., −180°. Uchwyty: po anulowaniu
rename pliku roboczego działa, brak procesów ffmpeg. Restart + requeue: OK.
Nieprzetestowane: AMD Native i Intel (brak sprzętu; zmieniona tylko nazwa pliku roboczego, usunięty blok, zachowanie częściowych),
obroty 90°/270° (pipeline NVIDIA/Generic obsługuje 0°/180°; macierz 90/270 wg ffmpeg zweryfikowana tylko na pliku testowym),
CUDA/CPU (ścieżka `streaming.py` poza Generic bez zmian).

## 2. Spadek FPS — NVIDIA Native (zadanie z kolejki: GX010413+414+415, 119731 kl., FIT 2026-11-01_12-56-20, P1/HEVC_FAST)
Instrumentacja: `src/monitoring/export_perf_sampler.py` (domyślnie włączona, okno 10 s, `TELEM_EXPORT_PERF=0` wyłącza):
chwilowy FPS, CPU procesu/systemu, wątki, częstotliwość CPU, odczyt/zapis dysku, NVML (GPU/NVENC/NVDEC util, zegary, temp, moc,
VRAM, PCIe, powody throttlingu). Użyto też wbudowanego profilera DLL (`TELEM_NV_PROFILE=1`) — DLL i pipeline NIE zmieniane.
Dowody:
- Odtworzono spadek: okno 0–8000 kl. ≈185–210 FPS, potem 53–140 FPS (średnia 134 przy 18000 kl.).
- Brak throttlingu (lista powodów pusta), temp. 40–52 °C, GPU util 13–19 %, NVENC 15–55 %, CPU: jeden wątek ≈96–98 %
  (reszta ≤15 %), CPU sys ≈10 % → pętla ograniczona jednym wątkiem (etap HUD D2D), nie GPU/PCIe/dysk.
- Zależność od materiału, powtarzalna: start=0: 226/232 FPS (hud_d2d 4,0 ms); start=30000: 220 FPS; start=7500 (dwa
  powtórzenia): 89/90 FPS (10,7 ms); start=9000: 81 FPS (11,9 ms).
- Profil DLL: wszystkie wskaźniki mają ten sam koszt (start 0 vs 9000), rośnie wyłącznie `d2d.Flush`: 1,0 → 8,5 ms/klatkę.
- Layout bez mapy (`track_map` wyłączony): start=9000 → 233 FPS, Flush 1,2 ms → źródłem jest mapa (rasteryzacja
  trasy/kafli w D2D Flush) w odcinkach o gęstej geometrii trasy. `TELEM_NV_MAP_ROUTE_CULL=0`: 7,7 FPS (hud 130 ms) —
  culling trasy działa i jest niezbędny; mimo niego odcinek ~7500–17000 kl. jest kosztowny.
- Kolejka vs bezpośredni (ten sam zakres 9000, ten sam preset/layout): 80,9 FPS vs 68,3 FPS (ten sam rząd; różnica = prep/okno);
  podgląd GPU włączony: 67,8 vs 68,3 → podgląd bez wpływu. Przejścia między klipami (granica 57600/111360) nie mierzono
  osobno (NOT TESTED); liczba workerów HUD nie dotyczy NVIDIA Native (HUD w DLL, jeden wątek).
Wniosek: spadek zależy od materiału (położenie na trasie → geometria widoczna na mapie), nie od throttlingu, PCIe, dysku,
podglądu ani kolejki. Nie wprowadzono optymalizacji. Kandydat do osobnego zadania (wymaga zmiany DLL):
kosztowny `d2d.Flush` mapy (np. uproszczenie/decymacja geometrii trasy w widocznym obszarze, cache zrasteryzowanej trasy).
Uwaga o niedeterminizmie: pojedyncze długie uruchomienie (F2/F3) dawało niższe FPS niż krótkie powtórzenia tego samego zakresu —
nie wyjaśnione, powtarzalność potwierdzona tylko dla krótkich przebiegów.

## 3. Statystyki mocy w kolejce
`ExportJob` + `power_avg_w/max_w/energy_wh/source/samples/partial` (None = brak danych, bez fikcyjnych zer), zapis w
`export_queue.json`, stare zadania ładują się bez pól. Źródło: końcowa migawka monitora (`_final_power_snapshot`, brany także
przy anulowaniu/błędzie; wtedy `power_partial=true`). Wiersz rozwiniętego zadania: `Moc [NVIDIA NVML]: śr 44.4 W, max 64.2 W,
energia 0.063 Wh` (z „(częściowa)” przy przerwanym). Test: zadanie done → zapis w JSON → nowy proces → wiersz z mocą OK;
anulowane: `power_partial=true`. ADLX: ten sam mechanizm (snapshot), NOT TESTED (brak AMD).

## 4. Preset w GUI
Kontrolki encodera pokazywały bieżący wybór użytkownika (Zbalansowany/P3), a zadanie używało P1. Teraz przy starcie zadania
z kolejki GUI pokazuje ustawienia zadania (encoder, backend, kodek, jakość/profil), po zakończeniu wraca wybór użytkownika;
snapshot zadania nie jest zmieniany. Test: w trakcie zadania `encoder=nv, P1`, po zadaniu `auto, P3`.

## 5. Zmienione pliki
`src/version.py`, `src/gui/qt/main_window.py`, `src/ffmpeg/attempt_output.py` (nowy), `src/ffmpeg/nvidia_native_exporter.py`,
`src/ffmpeg/streaming.py` (tylko Generic), `src/ffmpeg/amd_native_exporter.py`, `src/ffmpeg/intel_native_exporter.py`,
`src/gui/qt/_mixins/render_mixin.py`, `src/gui/export_queue.py`, `src/gui/qt/tabs/render_tab.py`,
`src/monitoring/export_perf_sampler.py` (nowy), `tools/queue_restart_harness.py`, `tools/nvidia_short_real_export.py`,
`tests/test_queue_counters_and_snapshot.py`. Testy: 64 PASS; istniejące niepowodzenie `test_notify_render_done_success_queues_upload`
(`ENABLE_YOUTUBE_UPLOAD=False`).
