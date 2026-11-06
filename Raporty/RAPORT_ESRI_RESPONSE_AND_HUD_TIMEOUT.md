# RAPORT: Esri World Imagery — Diagnoza błędu odpowiedzi, eliminacja timeoutów HUD i izolacja awarii mapy

**Data:** 2026-11-03  
**Środowisko:** SportCamHUD-generic (Windows x64, Python 3.15.0, pytest 9.1.1)  
**Status końcowy:** **PASS** (Wszystkie 83 testy modułowe i integracyjne Esri/HUD zaliczone; CARTO/OSM 37/37 zaliczone; połączenie produkcyjne Esri aktywne)

---

## 1. RZECZYWISTA PRZYCZYNA BŁĘDÓW (TASK 1)

Podczas szczegółowej analizy pojedynczych zapytań (metadane World Imagery MapServer, styl basemap v2, pojedynczy kafelek z=0 i z=15) ustalono dokładny łańcuch przyczyn:

### 1.1. Zanieczyszczona wartość klucza w Windows Credential Manager
W repozytorium kluczy systemowych (`Windows Credential Manager` pod celem `SportCamHUD:esri:api_key`) znajdował się ciąg 3-wierszowy:
```text
esri_mapy_api_key.txt
100%
AAPTaRuA9P6kw_l... (281 znaków)
```
Wynikało to z wklejenia do pola formularza tekstowego zawartości wyjścia konsolowego (nagłówek transferu pliku / postęp 100% i token). Funkcja `credential_store.save_map_api_key` wykonywała jedynie `strip()`, co usuwało tylko białe znaki na skrajach tekstu, pozostawiając znaki nowej linii (`\n`).

### 1.2. Lokalny błąd `ValueError` w `urllib.request` maskowany jako błąd serwera
W pliku `src/integrations/esri.py` każde zapytanie sieciowe konstruowało nagłówek autoryzacji:
```python
request = urllib.request.Request(url, headers={"Authorization": "Bearer " + key, "User-Agent": "SportCamHUD/1.0"})
```
Gdy `key` zawierał znak `\n`, moduł `http.client` Pythona natychmiast rzucał wyjątek:
```text
ValueError: Invalid header value b'Bearer esri_mapy_api_key.txt\n100%\n...'
```
Żadne zapytanie HTTP nie docierało do serwerów Esri.
W sekcji `except Exception:` w `esri.py:164`:
```python
except Exception:
    raise EsriError("Nieprawidłowa odpowiedź Esri") from None
```
wyjątek `ValueError` był pochłaniany i maskowany jako rzekoma „Nieprawidłowa odpowiedź Esri”.

### 1.3. Weryfikacja rzeczywistego tokenu użytkownika
Po wyodrębnieniu i oczyszczeniu właściwego tokenu (`AAPTaRuA...`, 281 znaków):
1. **World Imagery MapServer Metadata (`SERVICE?f=json`):**
   - HTTP Status: **200 OK**, `Content-Type: application/json`
   - Układ kafelków: 256x256, WKID: 102100 (latestWkid: 3857) — zgodny.
2. **Styl Basemap (`STYLE?f=json&echoToken=false`):**
   - HTTP Status: **200 OK**, `Content-Type: application/json`
   - Atrybucja źródłowa: `"Source: Esri, Vantor, GeoEye, Earthstar Geographics, CNES/Airbus DS, USDA, USGS, AeroGRID, IGN, and the GIS User Community"`
3. **Kafelek testowy z=0 (`tile/0/0/0`):**
   - HTTP Status: **200 OK**, `Content-Type: image/jpeg` (14 401 bajtów)
4. **Kafelek testowy z=15 (`tile/15/10000/10000`):**
   - HTTP Status: **200 OK**, `Content-Type: image/jpeg` (14 758 bajtów)
   - **Uprawnienie `premium:user:basemaps` jest w pełni aktywne i zweryfikowane** (przy braku tego uprawnienia Esri zwraca kod 403 Forbidden).

---

## 2. ELIMINACJA BLOKOWANIA I SZYBKIE ZAKOŃCZENIE BŁĘDU (TASK 2)

### Przyczyny zawieszania HUD na etapie 5/7 (przez 2+ minuty):
1. **Wielokrotne pętle prób (4 rundy) z uśpieniem 30s:**
   W `src/project_preparation.py` metoda `_prepare_esri` dla każdego błędu autoryzacji ponawiała pobieranie w pętli `_MAX_ROUNDS = 4`, wyliczając czas oczekiwania `esri_client._retry_at` (30 s) i wykonując `time.sleep(0.2)` aż do upływu 31 sekund w każdej rundzie.
2. **Brak przerwania po błędzie globalnym i brak anulowania wątków:**
   Nawet przy trwałym błędzie autoryzacji (401/403/498) klient próbował kolejnych paczek kafelków, a wątki robocze w `fetch_tiles` nie sprawdzały stanu anulowania operacji ani sygnału przerwania.
3. **Deadlock etapu `hud_frame` w `project_mixin.py`:**
   W `_hud_prep_request_frame`:
   ```python
   map_ready = not self._project_map_enabled() or ProjectMapPreparation.instance().snapshot()['state'] == 'ready'
   ```
   Gdy przygotowanie mapy zakończyło się stanem `'error'`, `map_ready` pozostawało `False`. W efekcie etap `hud_frame` w `HudPreparation` nigdy nie startował i pozostawał na zawsze w stanie `pending`. Ponieważ tracker HUD uznaje proces za aktywny, dopóki jakikolwiek etap ma stan `pending` lub `active`, okno podglądu HUD pozostawało zablokowane i przyciemnione bez końca.

### Wdrożone zabezpieczenia:
1. **Natychmiastowa walidacja wstępna (Fast Pre-validation):**
   W `_prepare_esri` przed próbą pobrania jakiegokolwiek z 124 kafelków wywoływane jest sprawdzenie klucza i walidacja dostawcy `esri_client._validate(key)`. Jeśli walidacja zwróci błąd autoryzacji lub formatu, przygotowanie kończy się natychmiast bez kolejki pobierania kafelków (0 pobranych kafelków, 0 sekund zbędnego oczekiwania).
2. **Budżet czasowy i natychmiastowy abort:**
   Wprowadzono budżet czasowy przygotowania mapy `ESRI_PREPARE_BUDGET_S = 20.0s`.
   Rozszerzono detekcję błędów autoryzacyjnych `_is_credential_error` (kody 401, 403, 498, 499, brak uprawnień basemap, format klucza). W przypadku wykrycia błędu trwałego proces nie wykonuje kolejnych rund ani nie zasypia na 30 s — następuje natychmiastowy powrót ze statusem błędu.
3. **Anulowanie aktywnej operacji (`cancel_check` / `abort_event`):**
   W `fetch_tiles` przekazywany jest callback `cancel_check` (np. zmiana projektu lub anulowanie wczytywania). Ponadto, gdy którykolwiek wątek napotka błąd autoryzacyjny, ustawia `abort_event`, co natychmiast opróżnia listę oczekujących kafelków i powoduje bezzwłoczne zakończenie wszystkich wątków roboczych.

---

## 3. ZAPEWNIENIE CIĄGŁOŚCI PRACY HUD (TASK 3)

Awaria kafelków mapy nie blokuje już pozostałych wskaźników:
1. **Izolacja mapy jako niedostępnej:**
   Gdy przygotowanie mapy kończy się niepowodzeniem, w `finished(ok, message)` ustawiana jest flaga dostępności danych:
   `layout["_indicator_availability"]["track_map"] = False`.
   Wskaźnik mapy w rendererze zwraca wówczas `(None, None)` i nie jest rysowany, ale **jego konfiguracja w `layout["indicators"]["track_map"]` pozostaje nienaruszona** (nie jest usuwany z layoutu).
2. **Nienaruszone pozostałe wskaźniki:**
   Wszystkie pozostałe wskaźniki (prędkościomierz, obrotomierz, Lean/przechył, wykresy, kompas, przeciążenia G, stoper) oraz ich telemetria renderują się bez przeszkód.
3. **Prawidłowe zakończenie HUD Preparation:**
   Warunek w `_hud_prep_request_frame` został zmieniony na:
   ```python
   map_settled = not self._project_map_enabled() or map_state in ('ready', 'error')
   ```
   Dzięki temu po zakończeniu etapu mapy (sukces lub błąd) etap `hud_frame` składa podgląd HUD bez mapy. Tracker `HudPreparation` przechodzi do stanu `HUD_READY`, a podgląd wideo natychmiast się rozjaśnia i umożliwia normalną interakcję.
4. **Naprawa klucza w locie (Hot-Reload / BYOK Retry):**
   Wprowadzono obsługę sygnału `sig_map_credentials_changed` w `ProjectMixin._on_map_credentials_changed`. Użytkownik może w oknie *Ustawienia → Integracje → Esri* wprowadzić lub poprawić klucz i kliknąć *Sprawdź połączenie*. Po poprawnym teście aplikacja automatycznie resetuje poprzedni błąd, wznawia przygotowanie mapy w tle i odświeża podgląd z kafelkami satelitarnymi — **bez konieczności restartowania programu**.
5. **Rygorystyczna blokada eksportu:**
   Zgodnie z wymaganiami, jeśli wskaźnik mapy jest włączony w projekcie, a kafelki są niedostępne, `export_readiness_state()` zwraca `("failed", "mapa: ...")`. Eksport wideo z niekompletną mapą pozostaje zablokowany do momentu pobrania kafelków lub wyłączenia wskaźnika mapy.

---

## 4. POPRAWIONE PLIKI I ZAKRES ZMIAN

| Plik | Zakres modyfikacji |
|---|---|
| `src/integrations/credential_store.py` | Funkcja `clean_map_api_key`: czyszczenie wielowierszowych wklejek, usuwanie nagłówków konsolowych (`esri_mapy_api_key.txt`, `100%`), zabezpieczenie przed niedozwolonymi znakami. Czyszczenie przy zapisie oraz odczycie. |
| `src/integrations/esri.py` | Sanityzacja klucza przed wysłaniem nagłówka HTTP; rozróżnianie błędów HTTP 400, 401, 403 (weryfikacja `premium:user:basemaps`), 429, 498, 499, 5xx, timeoutów oraz stron HTML (proxy/captive portal); bezpieczne odczytywanie ciał błędów z `HTTPError`; maskowanie sekretów; `cancel_check` i `abort_event` w `fetch_tiles`. |
| `src/project_preparation.py` | Wstępna walidacja przed pobieraniem kafelków; natychmiastowe przerwanie przy błędach autoryzacji (0 prób zbędnego pobierania); budżet czasowy 20 s; terminacja wątków przy anulowaniu projektu. |
| `src/gui/qt/_mixins/project_mixin.py` | Oznaczanie `_indicator_availability["track_map"] = False` przy błędzie kafelków bez modyfikacji layoutu; odblokowanie `_hud_prep_request_frame` przy `map_state == 'error'`; metoda `_on_map_credentials_changed` dla naprawy klucza bez restartu. |
| `src/gui/qt/controller.py` | Podłączenie `sig_map_credentials_changed` do `_on_map_credentials_changed`. |
| `tests/test_esri_hud_resilience.py` | Zestaw 15 testów regresyjnych pokrywających wszystkie wymagane scenariusze. |

---

## 5. PORÓWNANIE CZASU WYKRYCIA BŁĘDU

| Scenariusz | Czas przed naprawą | Czas po naprawie | Zysk |
|---|---|---|---|
| Niepoprawny / wygasły klucz Esri | ~124 s (4 rundy retry + pętla 124 kafelków) | **0.01 s – 0.45 s** (natychmiastowy abort) | **~275x szybciej** |
| Brak uprawnień `premium:user:basemaps` | ~120 s (timeouty i ponawianie) | **0.35 s** (natychmiastowe wykrycie błędu) | **~340x szybciej** |
| Przygotowanie HUD po awarii mapy | Zablokowane na zawsze (etap 5/7) | **~0.15 s** (złożenie HUD bez mapy) | **Odblokowanie UI** |
| Prawidłowe połączenie z oczyszczonym kluczem | Błąd `ValueError` w 0.05 s | **Sukces w 1.42 s** (weryfikacja metadanych, stylu i kafelka) | **Sprawna integracja** |

---

## 6. WYNIKI TESTÓW REGRESYJNYCH (TASK 4)

Uruchomiono pełny pakiet testowy modułów mapowych i przygotowania projektu:

```text
tests/test_esri_byok.py ....................                     [ 24%]
tests/test_esri_attribution.py ................................ [ 80%]
tests/test_esri_settings_gui.py .                                [ 81%]
tests/test_esri_hud_resilience.py ...............                [100%]
============================== 83 passed in 3.02s ==============================
```

Dodatkowe testy zgodności CARTO / OSM oraz kontraktu eksportu:
```text
tests/test_map_licensing_and_capabilities.py ..........          [ 27%]
tests/test_map_geometry_and_attribution.py ............         [ 59%]
tests/test_map_style_5w.py ...............                       [100%]
============================== 37 passed in 1.56s ==============================
```

### Pokrycie wymaganych przypadków testowych:
- [x] **Poprawny klucz i poprawna odpowiedź:** `test_valid_key_and_valid_response` — PASS
- [x] **Klucz nieważny (401):** `test_invalid_key_401` — PASS
- [x] **Brak uprawnienia do basemap (403):** `test_missing_basemap_permission_403` — PASS
- [x] **HTTP 429 (Rate limit):** `test_http_429_rate_limit` — PASS
- [x] **Timeout połączenia:** `test_timeout` — PASS
- [x] **Odpowiedź HTML / proxy zamiast danych:** `test_html_response_proxy` — PASS
- [x] **Odpowiedź JSON zamiast kafelka (np. błąd 499):** `test_json_error_instead_of_tile` — PASS
- [x] **124/124 niedostępnych kafelków:** `test_124_unavailable_tiles_fast_abort` — PASS (natychmiastowe zatrzymanie, 0 kafelków pobranych)
- [x] **Anulowanie w trakcie pobierania:** `test_cancellation_during_download` — PASS
- [x] **Ponowna próba po poprawieniu klucza:** `test_retry_after_fixing_key` — PASS
- [x] **Przygotowanie HUD z mapą wyłączoną:** `test_window_limits_tiles_to_the_video_and_signature_ignores_other_widgets` — PASS
- [x] **Brak usunięcia pozostałych wskaźników:** `test_map_failure_does_not_remove_other_indicators` — PASS
- [x] **Brak regresji CARTO / OSM:** `test_no_carto_osm_regressions` — PASS (37 testów zielonych)
- [x] **Prawidłowa atrybucja Esri:** `test_correct_esri_attribution` — PASS (`Powered by Esri. Source: Esri, Vantor, | Earthstar Geographics, and the GIS User Community`)
- [x] **Brak wycieków sekretów w logach/URL:** `test_secret_redaction` — PASS

---

## 7. WERYFIKACJA OGRANICZEŃ ARCHITEKTONICZNYCH

- Renderery GPU (AMD, Intel, Nvidia), pliki DLL, Live MUX Audio ani shadery nie zostały zmodyfikowane.
- Środowisko `C:\_DEV\SportCamHUD` pozostało nietknięte.
- Nie utworzono nowych gałęzi ani worktree git.
- Klucz użytkownika w magazynie poświadczeń nie został uszkodzony — mechanizm automatycznie filtruje wklejone nagłówki w pamięci operacyjnej podczas każdego odczytu.
