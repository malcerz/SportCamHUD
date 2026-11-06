# Raport: Końcowy test rzeczywistego GUI kolejki eksportu po zakończeniu serii

**Data wykonania:** 2026-11-05  
**Katalog roboczy:** `C:\_DEV\SportCamHUD-generic`  
**Środowisko:** Real GUI (PySide6 / MainWindow / RenderTab / ExportQueue) + sprzętowy potok Intel Iris Xe (HEVC Main10, Live Mux AAC)  
**Status końcowy:** **PASS** (10/10 kroków PASS, 100% poprawności)

---

## 1. Cel testu

Potwierdzenie w **rzeczywistym graficznym interfejsie użytkownika (GUI)**, że dodanie nowego filmu do kolejki po wcześniejszym zakończeniu serii i opróżnieniu kolejki (queue drain) **nie rozpoczyna samoczynnie jego eksportu**. Nowo dodane zadanie musi przejść w stan spoczynku (`queued`), oczekując na świadome kliknięcie przez użytkownika przycisku **„▶ Start”**.

Test w rzeczywistym GUI stanowi niezależną weryfikację akceptacyjną uzupełniającą zestaw 48/48 testów automatycznych schedulera opisanych w `Raporty/RAPORT_EXPORT_QUEUE_AUTO_START_AFTER_DRAIN_FIX.md`.

---

## 2. Metodologia i izolacja środowiska

Test przeprowadzono za pomocą dedykowanego harnessu GUI [`tests/test_export_queue_gui_real_run.py`](file:///C:/_DEV/SportCamHUD-generic/tests/test_export_queue_gui_real_run.py):
1. **Izolacja konfiguracji i danych użytkownika:**
   - Wykorzystano `isolate_harness_config` z kopią layoutu w katalogu tymczasowym,
   - Zmienna środowiskowa `APPDATA` została skierowana do dedykowanego folderu tymczasowego, dzięki czemu istniejąca baza kolejki użytkownika (`export_queue.json`) i dane produkcyjne nie zostały w żaden sposób naruszone,
   - Brak modyfikacji repozytorium `C:\_DEV\SportCamHUD`, brak operacji niszczących Git, brak tworzenia worktree.
2. **Media testowe:**
   - Zadanie 1: `C:\GoPro\2026-11-02\GX010418.MP4` + `2026-11-02_14-55-08.fit` (10-bit HEVC 4K, audio AAC, telemetria GPMF + Garmin FIT),
   - Zadanie 2: `C:\GoPro\2026-11-02\GX010417.MP4` + `2026-11-02_14-55-08.fit` (niezależny kolejny film z sesji),
   - Zastosowano krótkie sekwencje testowe (60 klatek / 2.0 s per zadanie) sterowane zmienną `TELEM_MAX_FRAMES=60`.
3. **Ścieżka renderowania:**
   - Koder sprzętowy Intel QSV (`hevc_main10` / 10-bit HDR),
   - Pojedynczy potok Live Mux dla audio i wideo bez zewnętrznego dumpowania dźwięku i bez końcowego remuksowania.

---

## 3. Szczegółowe wyniki kroków 1–10

| Krok | Wymagane zachowanie / Czynność | Status | Czas | Szczegóły techniczne i stan kontrolek |
|---|---|:---:|:---:|---|
| **1** | **Uruchom aplikację** | **PASS** | 0.000 s | Inicjalizacja `MainWindow`, `RenderTab` i `ExportQueue`. Stan początkowy: kolejka pusta (`jobs=0`), wstrzymana (`is_paused=True`), brak zadań aktywnych. |
| **2** | **Dodaj do kolejki krótki testowy eksport (Job 1)** | **PASS** | 4.578 s | Wczytano film 1 (`GX010418.MP4`), poczekano na stan `ready`. W RenderTab kliknięto `+ Dodaj`. Utworzono Job 1 (`4f77b057...`), status: `queued` ("Oczekuje"). Kolejka pozostaje `is_paused=True`. Przycisk **Start: aktywny**, **Pauza: nieaktywna**. |
| **3** | **Kliknij Start** | **PASS** | 0.222 s | Kliknięto `btn_queue_start`. Pętla schedulera obudzona, przestawienie na `is_paused=False`. Job 1 przeszedł w stan `running`, worker renderingu wystartował (`rendering=True`). |
| **4** | **Poczekaj na ukończenie eksportu i finalizację MP4** | **PASS** | 4.608 s | Renderowanie 60 klatek w potoku sprzętowym Intel QSV. Job 1 osiągnął status `done`. Plik wyjściowy `queue_test_job1.mp4` poprawnie zapisany i sfinalizowany (rozmiar: **11 215 577 bajtów** / 10.70 MB). |
| **5** | **Zweryfikuj status ukończonego zadania** | **PASS** | 0.001 s | Job 1 ma status `done`. Po sfinalizowaniu ostatniego zadania serii scheduler wywołał `_check_series_finished()`. Kolejka natychmiast przeszła w stan **Auto-Pause** (`is_paused=True`, `active_render_id=None`). GUI ustawiło: **Start: aktywny**, **Pauza: nieaktywna**. |
| **6** | **Dodaj kolejny film przyciskiem "+ Dodaj" (Job 2)** | **PASS** | 16.769 s | Wczytano źródła drugiego filmu (`GX010417.MP4`), poczekano na `ready`. W RenderTab kliknięto `+ Dodaj`. Dodano Job 2 (`0756e79e...`). Liczba zadań w kolejce wzrosła do 2. |
| **7** | **Okres obserwacji (4.0 s) — brak samoczynnego startu** | **PASS** | 4.024 s | Przeprowadzono 39 cykli próbkowania stanu (co ~100 ms) w pętli zdarzeń Qt. Wszystkie krytyczne niezmienniki zachowane w 100% czasu (szczegóły w rozdziale 4). |
| **8** | **Kliknij Start — start dopiero po kliknięciu** | **PASS** | 0.239 s | Kliknięto `btn_queue_start`. Scheduler ruszył z drugą serią (`is_paused=False`). Job 2 przeszedł ze stanu `queued` do `running`, worker renderu rozpoczął przetwarzanie. |
| **9** | **Poczekaj na zakończenie drugiego zadania** | **PASS** | 5.571 s | Renderowanie 60 klatek drugiego filmu. Job 2 osiągnął status `done`. Plik `queue_test_job2.mp4` sfinalizowany (rozmiar: **9 676 771 bajtów** / 9.23 MB). |
| **10** | **Potwierdź powrót kolejki do stanu oczekiwania** | **PASS** | 0.001 s | Po zakończeniu Job 2 kolejka ponownie przeszła w stan auto-pause (`is_paused=True`, `active_render_id=None`). Wszystkie zadania mają status `done`. Przycisk **Start: aktywny**, **Pauza: nieaktywna**. |

---

## 4. Szczegółowa weryfikacja niezmienników w Kroku 7 (Obserwacja)

W kroku 7 przez 4,024 s monitorowano stan aplikacji w celu definitywnego wykluczenia regresji samoczynnego startu.

Wykonano 39 kolejnych sprawdzeń stanu, w każdym z nich potwierdzono:
1. `job2.render_status == "queued"`: **TAK** (status bezwzględnie „Oczekuje”),
2. `render_tab._rendering == False`: **TAK** (worker renderu nie wystartował),
3. `q._active_render_id is None`: **TAK** (brak aktywnego zadania w schedulerze),
4. `out2_mp4.exists() == False`: **TAK** (nie powstał żaden tymczasowy ani docelowy plik wynikowy),
5. `btn_queue_start.isEnabled() == True`: **TAK** (przycisk Start gotowy do świadomego uruchomienia),
6. `btn_queue_pause.isEnabled() == False`: **TAK** (przycisk Pauza nieaktywny, ponieważ kolejka nie pracuje).

**Wniosek:** Naprawa schedulera w pełni zabezpiecza stan kolejki po drainie — dodanie filmu przyciskiem `+ Dodaj` nie wyzwala renderu.

---

## 5. Weryfikacja techniczna plików wynikowych MP4

Pliki wyjściowe zostały poddane szczegółowej inspekcji za pomocą `ffprobe`:

### Zadanie 1 (`queue_test_job1.mp4`):
- **Rozmiar:** 11 215 577 bajtów (10.70 MB)
- **Czas trwania:** 2.002 s (60 klatek przy 29.970 FPS)
- **Kontener:** MP4 (`mov,mp4,m4a,3gp,3g2,mj2`)
- **Strumień wideo:** HEVC (`hevc`), Profil: `Main 10`, Rozdzielczość: `3840x2160` (4K UHD)
- **Strumień audio:** AAC (`aac`), częstotliwość 48000 Hz, stereo
- **Architektura Live Mux:**
  - Wykonano w pojedynczym potoku Live Mux (`[INTEL NATIVE 8A ASYNC PIPELINE EXPORT COMPLETE (HEVC)]`),
  - `Mux Wall Time: 0.000 s` (kontener składany na bieżąco w locie),
  - Brak wydzielania pośrednich plików audio na dysku (0 plików `.wav`, 0 plików `.aac`),
  - Brak wtórnego remuksowania (single-pass direct live mux).

### Zadanie 2 (`queue_test_job2.mp4`):
- **Rozmiar:** 9 676 771 bajtów (9.23 MB)
- **Czas trwania:** 2.002 s (60 klatek przy 29.970 FPS)
- **Kontener:** MP4 (`mov,mp4,m4a,3gp,3g2,mj2`)
- **Strumień wideo:** HEVC (`hevc`), Profil: `Main 10`, Rozdzielczość: `3840x2160` (4K UHD)
- **Strumień audio:** AAC (`aac`), częstotliwość 48000 Hz, stereo
- **Architektura Live Mux:**
  - Identyczna zgodność z kontraktem Live Mux, brak plików tymczasowych audio, brak remuksu.

---

## 6. Zestawienie metryk wykonawczych

```ini
GUI_VALIDATION_RESULT=PASS
STEP_1_INIT=PASS (0.000s)
STEP_2_ADD_JOB1=PASS (4.578s)
STEP_3_START_JOB1=PASS (0.222s)
STEP_4_FINISH_JOB1=PASS (4.608s, 11215577 bytes)
STEP_5_DRAIN_VERIFY=PASS (0.001s, series_completed=True, auto_pause=True)
STEP_6_ADD_JOB2=PASS (16.769s)
STEP_7_OBSERVE_NO_AUTOSTART=PASS (4.024s, 39/39 checks passed)
STEP_8_START_JOB2=PASS (0.239s, started on demand)
STEP_9_FINISH_JOB2=PASS (5.571s, 9676771 bytes)
STEP_10_FINAL_DRAIN=PASS (0.001s, all done, queue idle)

CONTAINER=MP4
VIDEO_CODEC=HEVC (Main 10)
AUDIO_CODEC=AAC
LIVE_MUX=YES
SEPARATE_AUDIO_EXTRACTION=NO
FINAL_REMUX=NO
SCHEDULER_REGRESSIONS_DETECTED=0
SCHEDULER_MODIFICATIONS_NEEDED=NO
```

---

## 7. Podsumowanie i werdykt

1. Test w rzeczywistym GUI w 100% potwierdził poprawne działanie mechanizmu auto-pause i wykrywania zakończenia serii (drain):
   - Po ukończeniu wszystkich zaplanowanych prac kolejka samoczynnie przechodzi w stan spoczynku (`_paused = True`),
   - Dodanie nowego filmu przyciskiem `+ Dodaj` umieszcza go w kolejce ze statusem **"Oczekuje"**, nie uruchamiając workera ani nie tworząc pliku wyjściowego,
   - Renderowanie nowego zadania rozpoczyna się **dopiero po świadomym kliknięciu przycisku „▶ Start”** przez użytkownika,
   - Po ukończeniu drugiego zadania kolejka powtórnie poprawnie przechodzi w stan spoczynku.
2. Zgodnie z wytycznymi, scheduler nie wymagał żadnych dodatkowych modyfikacji.
3. Końcowy werdykt: **PASS**.
