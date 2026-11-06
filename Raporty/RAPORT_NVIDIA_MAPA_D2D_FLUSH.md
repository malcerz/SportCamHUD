# RAPORT — NVIDIA Native D3D11: koszt mapy (`d2d.Flush`)

Data: 2026-11-02. Materiał: `K:\GoPro\2026-11-01\GX010413+414+415.MP4` + `2026-11-01_12-56-20.fit` (119731 kl., NIEkanoniczny — brak BENCHMARKS.md na tej maszynie), layout `def_layout.json`, 4K, HEVC Main10 P1, harness `tools/queue_restart_harness.py` (nowy proces, 1500 klatek/przebieg). Git uszkodzony (bez commitów). Wyniki i buildy poza repo: `J:\pip\tmp\mapopt\`.

## 1. Przyczyna kosztownego Flush
Ablacja (start 9000): bez trasy `d2d.Flush` 8,5 → 0,8 ms; bez kafli lub znacznika bez zmian; bez efektu pitch 0,5 ms. Zapis poleceń (cała mapa) to ~0,9 ms/kl., więc koszt leży w **Flush**: Direct2D na CPU, w jednym wątku, tesseluje obrys linii trasy (grubość 12, okrągłe złącza/końce, ~2100 segmentów w oknie) **w każdej klatce**, także gdy nic się nie zmienia (sekcja ~7500–9000 jest niemal statyczna: 1 przebudowa okna cull na 1500 klatek, 4 unikalne skróty HUD). Geometria nie jest przeliczana w kodzie (okno cull jest cache'owane), ale D2D nie cache'uje tesselacji obrysu dla komendy rysowania w command liście efektu pitch. Route culling działa i został bez zmian.

## 2. Wprowadzone zmiany (`native/d3d11_nvenc_modern/src/indicators/map_indicator.{h,cpp}`)
- Diagnostyka tylko przy `TELEM_NV_PROFILE=1`: `[NV MAP PROF]` (czasy zapisu etapów, przebudowy, segmenty, wywołania) i `TELEM_NV_MAP_SKIP=tiles,route,marker,pitch` (tylko atrybucja kosztu, zmienia obraz).
- Opcjonalna ścieżka `TELEM_NV_MAP_ROUTE_REALIZE=1`: `ID2D1GeometryRealization` (obrys tesselowany raz na okno cull) zamiast `DrawGeometry`. Geometria w układzie lokalnym względem całkowitego początku okna (współrzędne świata ~8 mln px nie mieszczą się w float32 — wersja bez tego nie rysowała trasy wcale); macierz = float'owe wpisy `mapTransform` z początkiem wliczonym w tłumaczenie w double. `TELEM_NV_MAP_REAL_TOL` (0,1) — nie wpływa na wynik.
- **Domyślnie WYŁĄCZONA**: obraz różni się na krawędziach trasy (p. 4). Domyślna ścieżka jest bit-w-bit identyczna z oryginalnym DLL (3 klatki, max_diff 0).
- Zmieniony DLL NIE został zainstalowany w `runtime/nvidia/bin` (build: `J:\pip\tmp\mapopt\build_opt\bin\telem_nvenc_native.dll`, użycie przez `TELEM_NVENC_DLL_OVERRIDE`). Inne wskaźniki, NVENC, dekodowanie, live mux, moc, Generic/AMD/Intel — bez zmian.

## 3. FPS przed/po (job FPS, 3 powtórzenia, 1500 kl.; baza = niezmodyfikowane źródła)
| Start | baza | realizacja ON | d2d.Flush baza → ON (ms) |
|---|---|---|---|
| 0 | 125,7 / 138,7 / 141,2 | 134,8 / 148,6 / 148,1 | 1,0–1,2 → 0,69–0,84 |
| 7500 | 59,2 / 59,3 / 59,4 | 143,1 / 150,2 / 151,4 | 10,4 → 0,65 |
| 9000 | 73,5 / 73,5 / 64,8 | 148,4 / 151,0 / 137,5 | 7,2–8,3 → 0,66–0,83 |
| 17000 | 61,1 / 60,1 / 55,0 | 61,7 / 60,2 / 54,7 | 3,2–3,3 → 1,8–2,6 |
| 30000 | 52,1 / 51,8 / 51,8 | 54,0 / 55,1 / 54,5 | 3,1 → 2,5 |
Na 17000 i 30000 FPS niemal się nie zmienia mimo mniejszego Flush: tam ogranicza inny etap (RenderHud ~16–18 ms przy zmianie, poza zakresem tego zadania — NIE zbadane). Obciążenie (średnie, baza → ON, gdzie zebrane): CPU procesu ~115% (jeden wątek) → ~113–124%, GPU util 20–46% (bez zmian), NVENC 15–29% (bez zmian); VRAM ~2,7–3,3 GB (bez wzrostu ponad rozrzut). Pamięć realizacji: jedno okno (<1 MB), przebudowa 16 ms jednorazowo.
Segmenty: okno 1384 (start 0) / 2098 (9000) segmentów z 5055 punktów; 1 wywołanie rysowania trasy/klatkę (DrawGeometry → DrawGeometryRealization); 114–127 kafli/kl.

## 4. Zgodność obrazu (HUD przed enkodowaniem, `TELEM_NV_HUD_DUMP`, te same klatki/konfiguracja; realizacja OFF vs ON)
| Start | max_diff | MAE | różne piksele (z 8 294 400) |
|---|---|---|---|
| 0 (ruch, 5 klatek) | 32–42 | 0,00033–0,00042 | 1874–2362 |
| 7500 | 27 | 0,00067 | 3849 |
| 9000 | 29 | 0,00069 | 3868 |
| 17000 | 135 | 0,00091 | 4620 |
| 30000 | 33 | 0,00048 | 2717 |
Różnice wyłącznie przy obrysie linii trasy (antyaliasing siatki realizacji ≠ rasteryzacja `DrawGeometry`); tolerancja spłaszczania nie zmienia wyniku. To **nie jest zgodność pikselowa** — dlatego domyślnie OFF. Obraz MP4 po enkodowaniu NOT TESTED (porównano powierzchnię przed enkodowaniem).

## 5. Regresje / ograniczenia
- Default (OFF) = oryginał bit-w-bit; prosty fragment start 0: bez regresji FPS (125–148).
- NOT TESTED: inne poziomy zoomu, początek/koniec trasy, brak danych GPS, ostre zakręty poza materiałem, zgodność podglądu, MP4 po enkodowaniu. Wyłącznie ścieżka z `has_pitch` i mapą 576×576 została zmierzona; ścieżka bez pitch używa tej samej realizacji, ale nie była uruchamiana.
- Pierwsze podejście (współrzędne absolutne) rysowało pustą trasę — pozorne 2× FPS; odrzucone, wykryte porównaniem pikseli.
- Pierwsza macierz pomiarów była zakłócona równoległym uruchomieniem — odrzucona i powtórzona.
- Różnice HUD zależą od długości przebiegu (preload kafli), więc porównania A/B tylko przy tym samym zakresie.
- Decyzja do podjęcia: włączenie realizacji domyślnie (×2–2,5 FPS na trudnych odcinkach kosztem różnic AA na krawędzi trasy) wymaga zgody; wtedy trzeba zainstalować DLL (`runtime/nvidia/bin`) i zaktualizować sumy kontrolne.

## 6. Zmienione pliki
`native/d3d11_nvenc_modern/src/indicators/map_indicator.cpp`, `map_indicator.h`; ten raport. Żadnych DLL w repo.

## 7. AKTUALIZACJA — realizacja WŁĄCZONA domyślnie (decyzja użytkownika: „fps ponad wszystko")
- `map_indicator.cpp`: `realize` domyślnie true; `TELEM_NV_MAP_ROUTE_REALIZE=0` przywraca `DrawGeometry` (A/B).
- Zainstalowano `runtime/nvidia/bin/telem_nvenc_native.dll` (nowy sha256 `e4d50b51...3159`, 1650327 B), zaktualizowano `runtime/runtime_manifest.json`. Poprzedni DLL: `J:\pipackup	elem_nvenc_native.dll.before_map_realize`.
- Weryfikacja domyślna z runtime DLL (bez override, 1500 kl.): start 9000 → 117,5 FPS job (loop 229,7), Flush 0,82 ms; start 7500 → 135,2 FPS job (loop 225,6), Flush 0,84 ms.
- Akceptowana różnica obrazu: krawędzie trasy (p. 4). Pozostałe NOT TESTED jak w p. 5.
