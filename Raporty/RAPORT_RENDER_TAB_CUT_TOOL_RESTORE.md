# Raport — przywrócenie narzędzia wycinania fragmentów w zakładce Rendering

## Zadanie

Użytkownik zgłosił, że w zakładce Rendering nie ma narzędzia do wycinania
fragmentów filmu przed eksportem (pasek pokazywał tylko `IN` / `OUT` /
`Wyczyść zakres`).

## Stan początkowy

- Branch `main`, HEAD `26298e2`, drzewo robocze z wcześniejszymi
  niezacommitowanymi zmianami (zachowane, nie resetowane).
- Przyciski `✂` / cofnij / przywróć oraz znaczniki A–B zostały usunięte
  wcześniej z `VideoPreview` i `SeekBar`
  (`RAPORT_INTEGRATION_PREVIEW_RANGE_MARKERS_REMOVAL.md`). W `RenderTab`
  został tylko jeden ciągły zakres IN/OUT, bez możliwości wycięcia środka.
- Sam zakres IN/OUT działał: trzy prawdziwe eksporty AMD przed zmianą
  (GX010418 bezpośrednio i z kolejki: 57,09 s / 1711 klatek; GX010433+GX010434
  przez granicę klipów: 21,19 s / 635 klatek) dały dokładnie zaznaczoną długość.
- Model `controller._cut_regions` i ścieżka eksportu obsługują wiele regionów.

## Zmienione pliki

- `src/gui/qt/tabs/render_tab.py`
- `src/gui/qt/widgets/seek_bar.py`
- `tests/test_render_tab.py` (nowy test)

## Implementacja

W pasku IN/OUT (`_build_inout_bar`) dodano:

- `✂ Wytnij` — wycina z filmu fragment między IN i OUT, po czym zeruje IN/OUT,
  żeby można było zaznaczyć kolejny fragment albo zakres eksportu;
- `↶ Cofnij` — cofa ostatnie wycięcie;
- etykietę `Wycięcia: N (mm:ss)` z listą fragmentów w podpowiedzi;
- `Wyczyść zakres` czyści teraz także wycięcia.

Wycięcia środkowe są trzymane w `RenderTab._interior_cuts`. Gdy istnieją,
`cut_regions` kontrolera są budowane od zera (`_rebuild_cuts`) z wycięć i granic
IN/OUT, bo kontroler scala nachodzące regiony i usuwanie granicy po dokładnym
dopasowaniu przestałoby działać. Bez wycięć środkowych ścieżka IN/OUT jest
niezmieniona. Etykieta `Zakres` odejmuje wycięcia leżące wewnątrz zakresu.

Nie zmieniano `VideoPreview`, kontrolera ani kodu eksportu.

### Uzupełnienie: znaczniki na pasku przewijania tylko w Eksporcie

Na prośbę użytkownika dodano znaczniki wycięć, widoczne wyłącznie w zakładce
Rendering/Export:

- `src/gui/qt/widgets/seek_bar.py`: nowe, wyłącznie rysujące API
  `set_export_marks(in_s, out_s, cuts)` i `set_export_marks_visible(bool)`.
  Domyślnie wyłączone; nie zmienia osi czasu, mapowania ani obsługi myszy.
  Czerwone pasy = fragmenty poza eksportem, żółta kreska = IN, czerwona = OUT.
- `RenderTab`: `_sync_seekbar_marks()` wywoływane z `_update_inout_labels()`;
  `showEvent` włącza znaczniki, `hideEvent` je wyłącza (podgląd jest
  współdzielony z zakładką Projekt).

Weryfikacja w prawdziwym oknie (GX010418, wycięcie + zakres IN/OUT), liczba
czerwonych pikseli paska: Eksport 1912, Projekt 0, ponownie Eksport 1912,
po „Wyczyść zakres" 0. Kontrakt `test_seekbar_renders_only_track_and_playhead`
(pasek bez znaczników poza Eksportem) nadal przechodzi.

## Testy

- GUI w prawdziwym oknie (izolowana konfiguracja, kliknięcia QTest),
  GX010418, backend AMD: wycięcie → cofnięcie → wycięcie 30–90% → zakres
  IN 10% / OUT 95%. Regiony: `(0, 18.08) (55.99, 170.20) (179.68, 188.49)`.
  Eksport: 47,38 s / 1420 klatek, oczekiwane 47,38 s. PASS.
- `pytest tests/test_render_tab.py tests/test_cut_feature.py
  tests/test_preview_range_markers_removal.py
  tests/test_gui_v3_runtime_acceptance.py`: 43 passed, 2 failed.
  Oba niepowodzenia są w kodzie niezmienianym w tym zadaniu:
  `test_encoder_options` (lista enkoderów) i
  `test_preview_render_has_no_cut_region_overlay` (napis `WYCIĘTY FRAGMENT`
  w `preview_mixin.py`). Nie sprawdzano ich na czystym HEAD — NOT PROVEN, że
  są wcześniejsze, choć zmiana ich nie dotyka.

## NOT TESTED

- Wycięcie środkowe w projekcie wieloplikowym i z kolejki.
- NVIDIA, Intel, CPU, generyczny D3D11.
- Oględziny wyglądu paska w jasnym motywie przez człowieka.

## Ryzyka / znane ograniczenia (poza zakresem)

- Kolejka zapamiętuje regiony tylko dla AMD (`_amd_cut_regions`); dla innych
  enkoderów zadanie z kolejki eksportuje cały film.
- Intel Native odrzuca eksport z wycięciami, generyczny D3D11 przechodzi na CPU.

## Izolacja backendów

Zmiana dotyczy wyłącznie Qt (`RenderTab`). Kod AMD, NVIDIA, Intel i CPU nie
był modyfikowany. Nie wykonano commit ani push.

## Werdykt

**PASS (AMD, pojedynczy plik, eksport bezpośredni)** — narzędzie wycinania jest
z powrotem w GUI i eksport respektuje wycięcia. Pozostałe ścieżki: NOT TESTED.
