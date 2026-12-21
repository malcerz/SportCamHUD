# SportCamHUD — Privacy Policy / Polityka Prywatności (`1.19.2`)

*Effective date / Data obowiązywania: 2026-12-21*  
*Status: Ready for owner review and HTTPS publication — **not published yet**.*  
*Publisher / Controller fields marked `[TO BE FILLED BY OWNER]` must be completed before publishing on the SportCamHUD website and submitting to Microsoft Partner Center.*

---

## Wersja Polska (`pl-PL`)

### 1. Informacje ogólne
**SportCamHUD** jest lokalną aplikacją desktopową dla systemu Windows do nakładania telemetrii HUD na nagrania wideo z kamer sportowych i ich eksportu. Nagrania wideo, dźwięk, pliki aktywności (`.fit`, `.gpx`, osadzone strumienie GoPro GPMF i DJI), układy HUD oraz wyeksportowane filmy są przetwarzane **lokalnie na komputerze użytkownika**.

SportCamHUD:
- **nie** prowadzi własnego serwera zbierającego dane lub telemetrię użytkowników,
- **nie** zawiera reklamowych ani analitycznych bibliotek SDK,
- **nie** przesyła nagrań wideo do chmury (wysyłanie na YouTube jest wyłączone w interfejsie: `ENABLE_YOUTUBE_UPLOAD_UI = False`),
- **nie** sprzedaje ani nie udostępnia danych osobowych podmiotom trzecim.

### 2. Przetwarzanie plików lokalnych i telemetrii
- Aplikacja odczytuje wyłącznie pliki wybrane przez użytkownika (dyski lokalne, karty SD/USB, udziały sieciowe): `.mp4`, `.mov`, `.m4v`, `.fit`, `.gpx` oraz strumienie GoPro GPMF / DJI (współrzędne GPS, znaczniki czasu, prędkość, wysokość, tętno, kadencja, moc, temperatura, dane IMU).
- Wybrane wskaźniki oraz mapa trasy mogą utrwalić te dane w obrazie eksportowanego pliku MP4. Sprawdź plik wynikowy przed jego udostępnieniem.
- Eksportowane pliki wideo są zapisywane wyłącznie w katalogu wskazanym przez użytkownika (lub obok pliku źródłowego). Dźwięk jest dołączany bezpośrednio z oryginalnego MP4 w trybie **LIVE MUX** (bez pośrednich plików audio).

### 3. Połączenia sieciowe i zewnętrzni dostawcy usług

| Usługa | Kiedy następuje pierwsze połączenie | Jakie dane są przesyłane | Jak uniknąć / tryb offline |
|---|---|---|---|
| **OpenStreetMap** (`tile.openstreetmap.org`) | Po włączeniu stylu `osm` na mapie trasy (`track_map`), wczytaniu pliku z GPS i przy włączonej opcji pobierania kafelków online | Adres IP, nagłówek `User-Agent`, współrzędne kafelków (`z/x/y`) wskazujące obszar trasy | Wyłącz **Ustawienia → Cache map → Zezwalaj na pobieranie kafelków map z internetu** lub użyj układu bez mapy |
| **CARTO Basemaps** (`basemaps.cartocdn.com`) | Tylko po zapisaniu własnego klucza API CARTO, wyborze stylu CARTO, wczytaniu GPS i włączonym pobieraniu online | Adres IP, `User-Agent`, `z/x/y`, własny klucz API użytkownika | Ten sam przełącznik lub usunięcie klucza API |
| **Esri World Imagery** (`ibasemaps-api.arcgis.com` / `basemapstyles-api.arcgis.com`) | Domyślny układ `satellite` **nie wysyła żadnych żądań** bez zapisanego własnego klucza API Esri (`premium:user:basemaps`). Po zapisaniu klucza — jak wyżej | Adres IP, `User-Agent`, `z/x/y`, własny klucz API użytkownika | Brak klucza = brak połączeń; można też wyłączyć pobieranie online lub usunąć klucz |
| **Własny serwer kafelków (Custom)** | Tylko po ręcznym skonfigurowaniu własnego URL przez użytkownika | Adres IP, `User-Agent`, `z/x/y` | Ten sam przełącznik lub wyczyszczenie URL |
| **Garmin Connect** (`sso.garmin.com`, `diauth.garmin.com`, `connectapi.garmin.com`) | Wyłącznie po jawnym kliknięciu *Ustawienia → Integracje → Połącz z Garmin Connect* i zalogowaniu | Jednorazowy ticket SSO / tokeny OAuth2 (hasło nie jest zapisywane), zapytania o aktywności dopasowane do nagrania | Nie łączyć konta / kliknąć *Rozłącz* |
| **Strava** (`www.strava.com/oauth/*`, `/api/v3`) | Wyłącznie po wpisaniu własnego Client ID/Secret i zakończeniu autoryzacji OAuth w przeglądarce | Kod autoryzacyjny / tokeny OAuth2, zapytania o aktywności i strumienie | Nie konfigurować / usunąć dane klienta |
| **GitHub Releases API** (`api.github.com`) | **Microsoft Store (MSIX): całkowicie wyłączone.** W edycji GitHub EXE/ZIP: maks. raz na 24 h lub ręcznie | Standardowe żądanie HTTPS GET o najnowszą wersję (bez danych osobowych i nagrań) | W Store zarządzane przez Microsoft Store; w EXE można wyłączyć w *Ustawieniach* |
| **Buy Me a Coffee** (`buycoffee.to/malcerz`) | Wyłącznie po jawnym kliknięciu linku *„Postaw mi kawę”* (otwiera domyślną przeglądarkę) | Standardowe żądanie przeglądarki | Nie klikać linku |

### 4. Praca bez dostępu do internetu (tryb offline)
Z aplikacji SportCamHUD można w pełni korzystać bez usług sieciowych:
- Import wideo, odczytywanie telemetrii (`.fit`, `.gpx`, GPMF, DJI), edycja układu HUD, podgląd i eksport wideo działają całkowicie lokalnie.
- Domyślny układ wydawniczy nie wysyła żądań do Esri bez zapisanego klucza API.
- Przełącznik **Ustawienia → Cache map → Zezwalaj na pobieranie kafelków map z internetu** pozwala trwale wyłączyć pobieranie kafelków online i korzystać wyłącznie z lokalnego cache SQLite.
- Integracje Garmin Connect i Strava wymagają jawnej konfiguracji użytkownika.

### 5. Informowanie użytkownika i zgody
- Przy pierwszym użyciu układu HUD z mapą wymagającą połączenia sieciowego (zanim zostanie wysłane pierwsze zapytanie o kafelek) aplikacja wyświetla jednorazowy komunikat informujący o przekazywaniu adresu IP i współrzędnych kafelków z dwoma wyborami: **„Zezwól na pobieranie map”** oraz **„Korzystaj tylko z lokalnego cache”**. Brak zapisanej preferencji nie jest traktowany jako zgoda; w razie braku mapy w układzie dialog nie jest wyświetlany.
- W sekcji **Ustawienia → Cache map** dostępny jest trwały przełącznik **„Zezwalaj na pobieranie kafelków map z internetu”** oraz informacja o danych przekazywanych dostawcom map (IP, `User-Agent`, współrzędne `z/x/y`, ewentualny klucz API). Wybór użytkownika nie jest nadpisywany przez zakończenie, zatrzymanie ani błąd eksportu.
- W sekcji **Ustawienia → Integracje / Dane aktywności** wyświetlana jest informacja, że połączenia z Garmin Connect i Strava są nawiązywane wyłącznie po jawnej konfiguracji i logowaniu oraz że poświadczenia przechowywane są w Menedżerze poświadczeń systemu Windows.

### 6. Przechowywanie kafelków map (cache) i zgodność z warunkami dostawców
Kafelki map zapisywane są w lokalnej bazie `tilecache.sqlite` (domyślny limit rozmiaru: 5 GB, konfigurowalny w Ustawieniach), bez masowego pobierania całych tras (`RouteTilePrefetcher` jest zablokowany dla OSM, CARTO i Esri — dozwolony wyłącznie dla własnego serwera `custom`):
- **OpenStreetMap (OSMF):** cache respektuje nagłówki HTTP (domyślny fallback 7 dni); wymagana atrybucja `© OpenStreetMap contributors`.
- **CARTO Basemaps:** cache respektuje nagłówki HTTP oraz twardy limit maksymalnie **30 dni**; wymagana atrybucja `© OpenStreetMap contributors, © CARTO`.
- **Esri World Imagery:** wymaga własnego klucza API użytkownika. Cache respektuje dyrektywy `no-store`, `no-cache` oraz czas świeżości HTTP (`Cache-Control` / `Expires`). Po wyłączeniu pobierania map online (tryb wyłącznie z cache) dla Esri (`allows_offline_cache = False`) wykorzystywane są wyłącznie kafelki mieszczące się jeszcze w czasie świeżości HTTP — wygasłe kafelki Esri nie są traktowane jako 30-dniowe archiwum offline. Komercyjne użycie i monetyzacja wideo wymagają odpowiedniej licencji Esri.
- Każdy użytkownik odpowiada za przestrzeganie warunków wybranego dostawcy map i umieszczanie wymaganej atrybucji w publikowanych materiałach wideo.

### 7. Klucze API, ustawienia, pamięć podręczna i usuwanie danych
- **Klucze i tokeny:** Klucz API Esri, dane klienta Strava i tokeny sesji Garmin Connect przechowywane są lokalnie w **Menedżerze poświadczeń systemu Windows** (DPAPI) i automatycznie maskowane w logach.
- **Ustawienia i cache edycji Store (MSIX):** Przechowywane w izolowanym katalogu użytkownika edycji Store (`%APPDATA%\SportCamHUD\Store`, `%LOCALAPPDATA%\SportCamHUD\Store`), nigdy w `WindowsApps`. Zapis logów eksportu obok plików wideo jest domyślnie wyłączony.
- **Jednorazowa migracja (Store):** Przy pierwszym uruchomieniu edycji Store aplikacja może nieinwazyjnie skopiować ustawienia, presety, kolejkę, fonty, grafiki i spójną migawkę cache map z wcześniejszej instalacji EXE (bez usuwania danych źródłowych).
- **Usuwanie danych:**
  - *Cache telemetrii:* **Ustawienia → Wydajność → Czyść cache**.
  - *Cache map (OSM, CARTO, Esri):* **Ustawienia → Cache map → Wyczyść cache**.
  - *Poświadczenia:* przycisk *Usuń klucz* / *Rozłącz* w Ustawieniach lub bezpośrednio w Menedżerze poświadczeń Windows.
  - *Odinstalowanie MSIX:* usuwa pakiet i powiązany kontener aplikacji (przed odinstalowaniem wykonaj kopię własnych presetów i projektów).

### 8. Wydawca i kontakt w sprawach prywatności
- **Wydawca / Administrator danych:** `[TO BE FILLED BY OWNER — nazwa/imię i nazwisko wydawcy z Partner Center]`
- **E-mail wsparcia / prywatności:** `[TO BE FILLED BY OWNER — adres e-mail z Partner Center]`
- **Repozytorium i kod źródłowy (GPL-3.0-or-later):** https://github.com/malcerz/SportCamHUD (nie umieszczaj prywatnych danych ani tras w publicznych zgłoszeniach).

---

## English Version (`en-US`)

### 1. Overview
**SportCamHUD** is a local Windows desktop application for overlaying telemetry HUD graphics onto action-camera video and exporting rendered MP4 files. Videos, audio, activity files (`.fit`, `.gpx`, embedded GoPro GPMF and DJI streams), HUD layouts, and exported outputs are processed **locally on your computer**.

SportCamHUD:
- does **not** operate its own telemetry or analytics collection server,
- does **not** include advertising or tracking SDKs,
- does **not** upload videos to the cloud (YouTube upload is disabled in the UI: `ENABLE_YOUTUBE_UPLOAD_UI = False`),
- does **not** sell or share personal data with third parties.

### 2. Local File & Telemetry Processing
- The app reads only files explicitly selected by you (local drives, SD/USB cards, network shares): `.mp4`, `.mov`, `.m4v`, `.fit`, `.gpx`, and embedded GoPro GPMF / DJI streams (GPS coordinates, timestamps, speed, elevation, heart rate, cadence, power, temperature, IMU sensors).
- Selected HUD indicators and the track map can burn these values into exported MP4 frames. Review outputs before sharing.
- Exported MP4 files are written solely to the directory you select (or next to the source video). Audio is muxed directly from the original MP4 using **LIVE MUX** (no intermediate audio files).

### 3. Network Connections & Third-Party Services

| Service | When First Connected | Data Transmitted | Opt-out / Offline |
|---|---|---|---|
| **OpenStreetMap** (`tile.openstreetmap.org`) | When a layout enables `track_map` with style `osm`, GPS data is loaded, and online map tiles are allowed | IP address, `User-Agent`, tile coordinates (`z/x/y`) revealing the route area | Uncheck **Settings → Map cache → Allow downloading map tiles from the internet** or use a map-free layout |
| **CARTO Basemaps** (`basemaps.cartocdn.com`) | Only with your own CARTO API key, a CARTO style, GPS data, and online map tiles allowed | IP address, `User-Agent`, `z/x/y`, your API key | Same toggle or remove API key |
| **Esri World Imagery** (`ibasemaps-api.arcgis.com` / `basemapstyles-api.arcgis.com`) | The default `satellite` layout sends **no requests** without your saved Esri API key (`premium:user:basemaps`). With a saved key — same as above | IP address, `User-Agent`, `z/x/y`, your API key | No key = no requests; toggle off online tiles or delete key |
| **Custom tile server** | Only when you configure a custom URL | IP address, `User-Agent`, `z/x/y` | Same toggle or clear URL |
| **Garmin Connect** (`sso.garmin.com`, `diauth.garmin.com`, `connectapi.garmin.com`) | Only when you explicitly click *Settings → Integrations → Connect to Garmin Connect* and sign in | One-time SSO ticket / OAuth2 tokens (password is not saved), activity queries matching loaded footage | Do not connect / click *Disconnect* |
| **Strava** (`www.strava.com/oauth/*`, `/api/v3`) | Only when you enter your own Client ID/Secret and complete OAuth in your browser | OAuth2 authorization code / tokens, activity & stream queries | Do not configure / clear credentials |
| **GitHub Releases API** (`api.github.com`) | **Microsoft Store (MSIX): completely disabled.** GitHub EXE/ZIP edition: at most once per 24 h or manually | Standard HTTPS GET for latest release version (no personal data or media) | Store edition managed by Microsoft Store; disable in *Settings* for EXE |
| **Buy Me a Coffee** (`buycoffee.to/malcerz`) | Only on explicit click of the support link (opens default browser) | Standard browser request | Do not click |

### 4. Offline Usage
You can use SportCamHUD completely without network services:
- Video import, telemetry parsing (`.fit`, `.gpx`, GPMF, DJI), HUD layout editing, preview, and video export work locally.
- The default shipping layout makes zero requests to Esri without a saved API key.
- Unchecking **Settings → Map cache → Allow downloading map tiles from the internet** disables online tile requests persistently and serves only locally cached tiles.
- Garmin Connect and Strava require explicit user setup.

### 5. User Disclosure & Controls
- Before the first outbound tile request for an active HUD map layout, the app presents a one-time consent prompt disclosing IP address and tile coordinate transmission with two choices: **"Allow map downloads"** and **"Use local cache only"**. Lack of a saved preference is never treated as consent, and no prompt is shown when the HUD layout has no active online map.
- **Settings → Map cache** provides the persistent **"Allow downloading map tiles from the internet"** switch and discloses the data sent to map providers (IP, `User-Agent`, `z/x/y`, optional API key). Export completion, cancellation (`STOP`), or export errors never overwrite the user's choice.
- **Settings → Integrations / Activity data** states that Garmin Connect and Strava connect only after explicit user setup and sign-in, with credentials stored in Windows Credential Manager.

### 6. Map Tile Caching & Provider Terms
Tiles are stored locally in `tilecache.sqlite` (default 5 GB cap, configurable in Settings). Bulk route prefetching is disabled for OSM, CARTO, and Esri (allowed only for user-operated `custom` servers):
- **OpenStreetMap (OSMF):** respects HTTP cache headers (7-day fallback); requires attribution `© OpenStreetMap contributors`.
- **CARTO Basemaps:** respects HTTP cache headers and a **30-day maximum** retention cap; requires attribution `© OpenStreetMap contributors, © CARTO`.
- **Esri World Imagery:** requires your own Esri API key. Honors `no-store`, `no-cache`, and HTTP freshness headers (`Cache-Control` / `Expires`). When online map downloads are disabled (cache-only mode), Esri (`allows_offline_cache = False`) reuses only tiles that are still within HTTP freshness rather than serving expired tiles as a 30-day offline archive. Commercial/monetized video export requires an appropriate Esri license.
- You are responsible for complying with the selected map provider's terms and including required attribution in published videos.

### 7. Credentials, Local Storage & Data Deletion
- **Credentials:** Esri API key, Strava client credentials, and Garmin Connect session tokens are stored locally in **Windows Credential Manager** (DPAPI) and redacted from logs.
- **Store Edition (MSIX) Data:** Stored in isolated user folders (`%APPDATA%\SportCamHUD\Store`, `%LOCALAPPDATA%\SportCamHUD\Store`), never inside `WindowsApps`. Export logs next to output MP4s are off by default.
- **One-Time Migration (Store):** On first launch of the Store edition, settings, presets, queue, custom fonts/graphics, and a consistent map-cache snapshot may be copied non-destructively from an earlier EXE install (source files are not removed).
- **Deletion:**
  - *Telemetry cache:* **Settings → Performance → Clear cache**.
  - *Map cache (OSM, CARTO, Esri):* **Settings → Map cache → Clear cache**.
  - *Credentials:* *Delete key* / *Disconnect* in Settings or in Windows Credential Manager.
  - *Uninstalling MSIX:* removes the package and its isolated container (back up custom presets and projects beforehand).

### 8. Publisher & Privacy Contact
- **Publisher / Controller:** `[TO BE FILLED BY OWNER — legal/publisher name from Partner Center]`
- **Privacy & Support Email:** `[TO BE FILLED BY OWNER — support email from Partner Center]`
- **Repository & Corresponding Source (GPL-3.0-or-later):** https://github.com/malcerz/SportCamHUD (do not post private data or routes in public issues).
