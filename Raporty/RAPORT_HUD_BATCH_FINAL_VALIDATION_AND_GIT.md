# RAPORT: Końcowa walidacja optymalizacji HUD (BatchContext) i kontrola Git

Data: 2026-11-10
Repozytorium: `C:\_DEV\SportCamHUD-generic` (gałąź `main`, HEAD `26298e2`)
Wynik ogólny: **PARTIAL** — rzeczywisty eksport NVIDIA Native jest **BLOCKED** (brak GPU NVIDIA na tej maszynie). Wszystko, co dało się sprawdzić na dostępnym sprzęcie, jest zgodne dla Batch OFF/ON.

---

## 1. Zadanie

1. Skorygować opis sprzętu w `RAPORT_HUD_PREPARATION_BATCH_OPTIMIZATION.md`.
2. Zweryfikować BatchContext w rzeczywistym eksporcie NVIDIA Native (`SPORTCAMHUD_PRESENTATION_BATCH=0` vs `=1`).
3. Usunąć ryzyko ukrywania błędów przez `except TypeError` wokół `provider.frame`.
4. Skontrolować Git i wyjaśnić rozbieżność między raportami.

## 2. Stan początkowy

| | |
| :--- | :--- |
| Gałąź / HEAD | `main` / `26298e239fa147d8cffa7d44258dd4e0c08da44b` |
| Drzewo robocze | 63 pliki zmodyfikowane, 65 wpisów nieśledzonych, 0 w indeksie |
| Sprzęt | GMKtec M5 Ultra-R, **AMD Ryzen 7 7730U with Radeon Graphics**, zintegrowany AMD Radeon (sterownik 31.0.21925.1001), 28 GB RAM, Windows 11 Pro 10.0.26300 |
| GPU NVIDIA | brak (`nvidia-smi` nie istnieje, brak `nvEncodeAPI64.dll`) |
| Python | 3.14.7 |

## 3. Zmienione pliki

| Plik | Zmiana |
| :--- | :--- |
| `src/prepared_native_hud.py` | fallback `TypeError` zastąpiony jednorazowym rozpoznaniem sygnatury (`_frame_accepts_channels`) |
| `tests/test_nvidia_compass_heading_channel.py` | 2 nowe testy regresyjne |
| `Raporty/RAPORT_HUD_PREPARATION_BATCH_OPTIMIZATION.md` | korekta opisu sprzętu (wyniki bez zmian) |
| `Raporty/RAPORT_HUD_BATCH_FINAL_VALIDATION_AND_GIT.md` | ten raport |

Nie zmieniono: `C:\_DEV\SportCamHUD`, żadnego `def_layout.json`, oryginalnych MP4/FIT, kodu natywnego, ścieżek AMD/Intel/NVIDIA DLL. SHA-256 `C:\_DEV\SportCamHUD\def_layout.json`, `def_layout.json` repozytorium, `GX010418.MP4` i rzeczywistego `session\active_layout.json` są identyczne przed i po testach (harnessy działały na izolowanych katalogach użytkownika).

## 4. Korekta danych raportu

W `RAPORT_HUD_PREPARATION_BATCH_OPTIMIZATION.md` (sekcja 3) „Intel Core i9 / RTX 4080" zastąpiono rzeczywistą konfiguracją AMD Ryzen 7 7730U i dodano notę o korekcie. Tabele wyników nie zostały zmienione, a testy nie były powtarzane z tego powodu.

Inne nieścisłości tamtego raportu (nie poprawiane w jego treści, odnotowane tutaj):

- **Git HEAD `b748959…`** — taki commit nie istnieje (patrz sekcja 8).
- **Opis API** — raport podaje `BatchContext(frame_count, timestamps, telemetry_cache)` i `resolve_column(indicator_id, field_name, batch_ctx)`; w kodzie jest `BatchContext(target_dts)` i `resolve_column(batch, samples, field, cfg, active_time_mapper=…)`.
- **„Generic D3D11 / AMD path" exit 0** — na tej maszynie backend Generic dla materiału HLG przechodzi na fallback CPU x265 (sekcja 6). Twierdzenie o eksporcie ścieżką D3D11: **NOT PROVEN**.
- **Przyspieszenie 4,66× dla GX010418** — w przepływie GUI zmierzono tu 1,29× dla całego etapu (sekcja 7). To inny zakres pomiaru i inny layout, więc liczby nie są porównywalne; wyniki syntetyczne z tamtego raportu **NOT TESTED** ponownie.

## 5. Walidacja NVIDIA

### 5.1 Rzeczywisty eksport NVIDIA Native — BLOCKED

Kanoniczny harness `tools/nvidia_short_real_export.py` (`--encoder nv`, `hevc_main10`, P1, 40M, start 1000, 300 klatek, `GX010418.MP4`):

```text
exit code: 1
RuntimeError: UNSUPPORTED_BACKEND_RENDER_START=BLOCKED: Backend 'nv' is not available on this machine
(NVIDIA backend niedostępny: Brak karty graficznej NVIDIA). SILENT_CROSS_VENDOR_FALLBACK=NO.
```

MP4 nie powstał, proces zakończył się sam, brak procesów potomnych. W konsekwencji dla NVIDIA **NOT TESTED**: framemd5 MP4, czas do pierwszej klatki, FPS eksportu, LIVE MUX, Main10/HLG, VBR/QP, rotacja. Wymaga powtórzenia na komputerze z GPU NVIDIA tymi samymi poleceniami (sekcja 10).

### 5.2 Dane przekazywane do DLL NVIDIA — Batch OFF vs ON (bez GPU)

Projekt załadowano tą samą ścieżką co harness NVIDIA (AppController, izolowane katalogi użytkownika), a następnie przechwycono wszystko, co Python przekazuje do `telem_nvenc_native.dll` (ta sama kolejność wywołań co `export_nvidia_native_d3d11`: `provider.cache.static.auto_ranges` → `build_canonical_indicators` → `upload_metric_values`).

Materiał: `C:\GoPro\2026-11-02\GX010418.MP4`, tylko GPMF (bez FIT — parowania FIT nie zgadywano), 5649 klatek, layout sesji użytkownika (kopia izolowana, SHA layoutu identyczny w obu przebiegach).

| Element | Batch=0 | Batch=1 | Zgodność |
| :--- | :--- | :--- | :---: |
| `nvidia_states.bin` (5649 × 656 B = 3 705 744 B) | `3d4b8a36…51cdb8d9` | `3d4b8a36…51cdb8d9` | **IDENTYCZNE** |
| `nvidia_states.bin` z przygotowania GUI | `3d4b8a36…` | `3d4b8a36…` | **IDENTYCZNE** |
| Wartości HUD w stanach (klatki 0, 1000, 1150, 1299, 5648; wszystkie pola) | — | — | **IDENTYCZNE** |
| `compass#heading` (5649 próbek float32, 4390 NaN) | `0b069936…` | `0b069936…` | **IDENTYCZNE** |
| `speed_text#value` | `f23c3d5f…` | `f23c3d5f…` | **IDENTYCZNE** |
| `alt_text#value` | `0052d98b…` | `0052d98b…` | **IDENTYCZNE** |
| `fit_distance_text#value` | `2dcdb4f2…` | `2dcdb4f2…` | **IDENTYCZNE** |
| `auto_scale`: `alt_text` [-35.6072, 52.4936], `speed_text` [0, 42.6816], `fit_distance_text` [0, 4.18705] | — | — | **IDENTYCZNE** |
| Deskryptory wskaźników `TelemIndicatorDesc` (10 szt., surowe bajty) | — | — | **IDENTYCZNE** |
| Pliki snapshotu (35 kanałów `.npy`, `columns.npz`, `hud_frames.pickle`) | — | — | **37/38 IDENTYCZNE** |

Jedyny różniący się plik to `columns/manifest.json`; jego treści nie porównano (**NOT TESTED**) — wszystkie kanały danych, do których się odnosi, są bitowo zgodne.

Flaga rzeczywiście przełącza ścieżkę: log przy `=0` zawiera `[HUD PREP BATCH] columns_batch=0 columns_scalar=5 fallback=[]`.

Obserwacja poza zakresem (nie naprawiana): `compass#heading` ma 4390/5649 próbek NaN, a kompas hybrydowy raportuje `status: unavailable` dla tego klipu — identycznie w obu trybach.

Uwaga do narzędzia: skrypt zrzutu (scratch, poza repozytorium) kończył się kodem 139 przy wymuszonym `os._exit` po zapisaniu wyników; dotyczy wyłącznie skryptu pomocniczego, nie ścieżki produktu.

## 6. Rzeczywisty eksport A/B na dostępnym sprzęcie (zastępczo, nie NVIDIA)

Harness `tools/generic_d3d11_real_export.py` (uruchomiony z izolacją katalogów użytkownika), identyczne parametry: `GX010418.MP4`, GPMF, 300 klatek od 0, `resolution=source` (3840×2160), `bitrate=40M`, `rotation=auto`, podgląd wyłączony, layout SHA `924d64ac…` w obu przebiegach.

Backend faktyczny: **Generic → fallback CPU x265** (`fallback_reason='no hardware encoder passed the probe; required HEVC Main10 (HLG preserve)'`). To nie jest test ścieżki D3D11 ani NVENC.

| | Batch=0 | Batch=1 |
| :--- | :--- | :--- |
| Exit code harnessu | 0 | 0 |
| Status w logu | COMPLETED | COMPLETED |
| `export.mp4` rozmiar | 47 726 335 B | 47 726 335 B |
| `export.mp4` SHA-256 | `314e2ff8…3712b12b` | `314e2ff8…3712b12b` |
| framemd5 wideo (300 klatek) SHA-256 | `0205fcdb…11cd7573` | `0205fcdb…11cd7573` |
| framemd5 audio (469 pakietów) SHA-256 | `5bfb1268…47557bb1` | `5bfb1268…47557bb1` |
| Walidacja wyjścia | valid, 10,01 s, audio | valid, 10,01 s, audio |
| Wątek renderujący po zakończeniu | zakończony | zakończony |
| Rejestr procesów | `[PROC] registry empty` | `[PROC] registry empty` |

**MP4 są identyczne bajt w bajt.** Po testach w systemie pozostały wyłącznie trzy procesy Pythona uruchomione 5–7 listopada (istniały przed zadaniem); brak `ffmpeg`.

Parametry strumienia (ffprobe, oba pliki):

| Cecha | Źródło | Wynik |
| :--- | :--- | :--- |
| Kodek / profil | HEVC Main 10 | HEVC **Main 10**, `yuv420p10le` |
| HLG | `arib-std-b67` | `arib-std-b67`, BT.2020 — zachowane |
| Rotacja | displaymatrix −180° | displaymatrix **−180°** — zachowana |
| Bitrate | 51,7 Mb/s | 37,9 Mb/s przy zadanych 40M (x265 ABR; tryb QP **NOT TESTED**) |
| Audio / LIVE MUX | AAC | AAC 48 kHz stereo; 469 pakietów bitowo równych pierwszym 469 pakietom oryginału (kopiowanie strumienia wprost z MP4), brak pośrednich plików audio |

## 7. Wyniki przygotowania HUD i czasy

GX010418, 5649 klatek, layout sesji (5 kolumn metrycznych), pojedyncze przebiegi.

| Pomiar | Batch=0 | Batch=1 |
| :--- | :---: | :---: |
| `[PROJECT HUD DATA PREPARE] READY elapsed_s` | 3,15 s | 2,45 s |
| `build_s` danych HUD (przebieg eksportu / przebieg zrzutu) | 1,83 / 1,83 s | 1,15 / 1,10 s |
| Załadowanie projektu do `ready` (harness eksportu / zrzut) | 6,53 / 4,91 s | 5,61 / 4,42 s |
| `prepare_native_states` (mediana z 5) | 0,304 s | 0,293 s |
| Pierwsza klatka od startu kodera (log eksportu) | 1,5 s | 1,8 s |
| FPS eksportu (log, 300 klatek) | 5,9 | 6,0 |
| Czas ścienny eksportu | 59,22 s | 58,32 s |

Wnioski: etap przygotowania HUD w GUI jest szybszy o ok. 0,7 s (1,29×; sam `build_s` ok. 1,6×). `prepare_native_states` nie zależy od flagi (przekazywanie `channels` jest zawsze aktywne). Czas do pierwszej klatki i FPS są w granicach szumu pojedynczego przebiegu — eksport ogranicza koder x265, nie przygotowanie HUD.

## 8. Fallback TypeError

Poprzednio w `prepare_native_states`:

```python
try:
    data = provider.frame(i, channels)
except TypeError:
    use_channels = False
    data = provider.frame(i)
```

Każdy `TypeError` rzucony wewnątrz przygotowania klatki był traktowany jak „stara sygnatura": klatka była po cichu liczona ponownie bez kanałów i tak samo wszystkie następne, a prawdziwy błąd znikał.

Teraz sygnatura jest rozpoznawana raz, przed pętlą (`inspect.signature(provider.frame)`): wywołanie dwuargumentowe, gdy `frame` przyjmuje co najmniej dwa argumenty pozycyjne lub `*args`; w przeciwnym razie (także gdy sygnatury nie da się odczytać) `frame(index)`. W pętli nie ma `try/except`, więc `TypeError` z przygotowania klatki propaguje. Brak kosztu na klatkę.

Testy (`tests/test_nvidia_compass_heading_channel.py`):

- `test_frame_type_error_is_not_hidden_by_the_one_argument_fallback` — wewnętrzny `TypeError` wychodzi na zewnątrz, bez ponownego wywołania `frame(i)`.
- `test_frame_signature_is_resolved_once_for_old_and_new_providers` — jedno sprawdzenie sygnatury na wywołanie; stary mock `lambda i:`, nowy provider `(i, channels=None)` i `Mock` działają.

Wynik: `tests/test_nvidia_compass_heading_channel.py`, `test_presentation_batch_parity.py`, `test_hud_skip_disabled_columns.py`, `test_hud_source_rebind.py` — **86 passed**. Pełny zestaw pytest: **NOT TESTED**. Eksporty z sekcji 5–6 wykonano już z tą poprawką.

Ograniczenie: opakowanie `def frame(*a, **kw)` delegujące do jednoargumentowej implementacji dostanie teraz jawny `TypeError` zamiast cichego fallbacku.

## 9. Stan Git

| Kontrola | Wynik |
| :--- | :--- |
| HEAD | `26298e239fa147d8cffa7d44258dd4e0c08da44b` (2026-11-09 20:40), `main` |
| Lokalizacja `.git` | `C:\_DEV\SportCamHUD-generic\.git` (zwykły katalog, jeden worktree) |
| `git status` | 63 zmodyfikowane, 65 nieśledzonych, 0 w indeksie |
| `git reflog` | 13 wpisów, wyłącznie `commit`, liniowo `08af30a` → `26298e2`; brak reset/amend/rebase/checkout |
| Commit `26298e2` | **dostępny** (obecny HEAD) |
| Commit `b748959` | **niedostępny**: brak w bazie obiektów, w reflogu i wśród obiektów nieosiągalnych (`git fsck`: jeden wiszący blob) |
| `origin` | `https://github.com/malcerz/SportCamHUD.git`; `git ls-remote` nie zwraca żadnych refów (repozytorium puste) |
| `C:\_DEV\SportCamHUD` | HEAD `3fa4f15`; nie zawiera ani `b748959`, ani `26298e2` |
| Git bundle | **nie znaleziono** żadnego pliku `.bundle` na `C:\_DEV`, `C:\GoPro`, `D:\`, `A:\` ani w profilu użytkownika. Bundle opisane w raportach z 2026-10-19 (`C:\GoPro\TeleM_backup_20261018\…`) nie istnieją na tej maszynie i dotyczyły historii TeleM |
| Kopia na `A:\` | `SportCamHUD-generic20261110-1400.zip` (1,16 GB, 14:26) zawiera `.git` z `main` = `26298e2` |

### Wyjaśnienie rozbieżności

- `RAPORT_GITHUB_SPORTCAMHUD_INITIAL_PUBLICATION.md` (13:00) podaje HEAD `26298e2` i stwierdza, że oczekiwany `b748959` oraz raport `RAPORT_GIT_LOCAL_SNAPSHOT_COMMITTED.md` nie istnieją. **To jest zgodne ze stanem faktycznym.**
- `RAPORT_HUD_PREPARATION_BATCH_OPTIMIZATION.md` (18:15) podaje HEAD `b748959…`. **To jest błędne**: reflog nie zawiera żadnego wpisu po 2026-11-09 20:40, a obiektu o tym hashu nie ma nigdzie w dostępnych kopiach.

Commit snapshotowy `b748959` nie powstał w tym repozytorium. Hash występuje wyłącznie w treści tych dwóch raportów, więc najpewniej został przeniesiony z treści zlecenia, a nie odczytany z Gita. Nie można wykluczyć, że istnieje na innym komputerze — tutaj nie ma po nim śladu.

Skutek praktyczny: cała praca od 2026-11-09 (w tym optymalizacja Batch i dzisiejsza poprawka) istnieje tylko jako niezatwierdzone zmiany w drzewie roboczym; jedyną kopią poza nim jest ZIP na `A:\` z godz. 14:26, sprzed optymalizacji Batch.

Nie wykonano: commit, push, reset, rebase, merge, cherry-pick ani żadnej operacji zmieniającej historię. HEAD przed i po zadaniu: `26298e2`.

## 10. Do powtórzenia na maszynie z GPU NVIDIA

```text
set SPORTCAMHUD_PRESENTATION_BATCH=0   (potem =1)
python tools/nvidia_short_real_export.py <OUT> --video C:\GoPro\2026-11-02\GX010418.MP4 --fit "" --start 1000 --frames 300
```

Porównać framemd5 obu MP4, `export_stats.json` (FPS, czas), log eksportu (pierwsza klatka, LIVE MUX, VBR/QP) oraz ffprobe (Main10/HLG, rotacja).

## 11. Ryzyka i izolacja backendów

- Zmiana kodu dotyczy wspólnego `src/prepared_native_hud.py` (używanego przez eksportery NVIDIA i Intel). Dowód neutralności: `nvidia_states.bin` identyczny z wersją sprzed poprawki przygotowaną przez GUI oraz identyczne MP4 A/B. Ścieżki AMD_NATIVE_D3D11, QSV i kod natywny nie były dotykane; osobny smoke AMD_NATIVE_D3D11: **NOT TESTED** (materiał HLG nie przechodzi tu na ścieżkę sprzętową).
- Parowania z `BENCHMARKS.md` nie użyto — katalog `Video/` nie istnieje na tej maszynie. Zastosowano `GX010418.MP4` bez FIT (ten sam materiał co w raporcie optymalizacji).
- Pomiary czasu to pojedyncze przebiegi.

## 12. Podsumowanie

| Kryterium | Wynik |
| :--- | :---: |
| Korekta sprzętu (AMD Ryzen 7 7730U) | **PASS** |
| Rzeczywisty eksport NVIDIA Native Batch OFF/ON | **BLOCKED** (brak GPU NVIDIA) |
| Dane NVIDIA: `nvidia_states.bin`, `compass#heading`, `auto_scale`, wartości HUD | **PASS** (bitowo identyczne) |
| framemd5 / FPS / pierwsza klatka / LIVE MUX / Main10-HLG / VBR-QP / rotacja — NVIDIA | **NOT TESTED** |
| To samo na fallbacku CPU x265 (zastępczo) | **PASS** (MP4 identyczne; tryb QP NOT TESTED) |
| Przygotowanie HUD szybsze z Batch | **PASS** (3,15 s → 2,45 s) |
| Poprawka fallbacku `TypeError` + testy | **PASS** (86 passed) |
| Stan Git ustalony, rozbieżność wyjaśniona, historia nietknięta | **PASS** |

**WYNIK: PARTIAL**
