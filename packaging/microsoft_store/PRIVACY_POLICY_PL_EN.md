# SportCamHUD — Privacy Policy / Polityka Prywatności (Draft for Microsoft Store)

*Effective date / Data obowiązywania: 2026-12-04*

---

## English Version

### 1. Overview
**SportCamHUD** is a local desktop video telemetry overlay and export application. Your video recordings, telemetry files, layouts, and rendered outputs are processed locally on your Windows PC. SportCamHUD does **not** operate its own telemetry collection server, does **not** include third-party advertising SDKs, and does **not** sell or share your personal data.

### 2. Local File & Telemetry Processing
- **Video & Activity Files:** `.mp4`, `.mov`, `.m4v`, `.fit`, `.gpx`, and embedded GoPro GPMF / DJI telemetry streams (including GPS coordinates, timestamps, speed, elevation, heart rate, cadence, power, temperature, and IMU sensor data) are read from locations you explicitly select (local drives, USB/SD card readers, Garmin devices, or network shares) and processed locally.
- **Exported Videos:** Rendered video files are saved exclusively to the destination folder you select or next to the source video.
- **No Cloud Upload by Default:** SportCamHUD never uploads your videos or activity files unless you explicitly trigger an optional integration.

### 3. Network Connections & Third-Party Map Providers
Network requests occur only when you enable or use online features:
- **Map Tile Providers:** When a track map indicator is enabled or previewed, SportCamHUD downloads map tiles over HTTPS for the visible route region from:
  - **OpenStreetMap (`tile.openstreetmap.org`)** — subject to the [OSMF Tile Usage Policy](https://operations.osmfoundation.org/policies/tiles/) and Privacy Policy. No bulk route pre-scraping is performed.
  - **CARTO (`basemaps.cartocdn.com`)** — requires your own CARTO API key; subject to [CARTO Basemap Terms](https://carto.com/legal/basemap-terms/).
  - **Esri World Imagery (`arcgis.com`)** — requires your own Esri API key; subject to Esri Terms of Use.
  Each tile request transmits only the tile coordinates (`z/x/y`) derived from your GPS track region, your `User-Agent`, and (for CARTO/Esri) your API key.
- **Optional Activity Integrations:**
  - **Garmin Connect:** Active only if you choose **Garmin Connect** in Settings and sign in explicitly via the authentication dialog. Used solely to search and download matching `.fit`/`.gpx` activities for your loaded video.
  - **Strava:** Active only if you enter your own Strava Client ID/Secret and authorize via OAuth in Settings. Used solely to download matching `.gpx`/streams for your video.
  - **YouTube Upload:** Disabled in the UI (`ENABLE_YOUTUBE_UPLOAD_UI = False`).
- **Update Checks:**
  - **Microsoft Store Edition (MSIX):** All application updates are handled exclusively by the Microsoft Store; GitHub update checks are disabled.
  - **GitHub Edition (EXE/Portable ZIP):** Checks `https://api.github.com/repos/malcerz/SportCamHUD/releases/latest` at most once per 24 hours (or manually) when enabled in Settings.
- **Optional Support Link:** Clicking the optional *"Buy me a coffee"* link opens `https://buycoffee.to/malcerz` in your default web browser only on explicit click.

### 4. API Keys & Credentials Storage
- Your Esri API key, Strava Client Secret/tokens, and Garmin Connect session tokens are stored locally in **Windows Credential Manager** (protected by Windows per-user DPAPI/credential vault), never in plain-text layout files or export logs. Secrets are automatically redacted in diagnostic logs.

### 5. Local Caches, Settings & Logs
- **User Settings & State:** Preferences (`app_preferences.json`), active layout (`def_layout.json`), user presets, export queue (`export_queue.json`), and per-material time sync offsets (`telemetry_sync.json`) are stored locally in your user profile (isolated inside the Store package container for the MSIX edition).
- **Caches:** Processed telemetry cache (`cache/`), optional remote activity cache (`remote_telemetry/`), and bounded SQLite map tile cache (`tilecache.sqlite`, respecting provider HTTP cache headers and CARTO's 30-day maximum) are stored locally.
- **Diagnostic Logs:** Export logs next to output MP4s are **off by default** and enabled only if you turn on *"Save export logs"* in Settings.

### 6. Data Retention & Deletion
You are in full control of all locally stored data:
- **Telemetry Cache:** Click **Settings → Clear cache** to remove generated media telemetry caches.
- **Map Tile Cache:** Click **Settings → Map cache → Clear cache** to delete cached map tiles (including Esri tiles).
- **Credentials & Integrations:** Click **Delete key** (Esri) or **Disconnect** (Garmin/Strava) in Settings, or remove entries directly in **Windows Credential Manager**.
- **Complete Removal:** Uninstalling the Microsoft Store MSIX package removes the entire isolated application container (`Packages\<PackageFamilyName>`), including all Store-scoped preferences, layouts, caches, and logs.

### 7. Contact
For privacy questions or support, contact the publisher via the repository/support contact listed on the Microsoft Store product page.

---

## Wersja Polska (`pl-PL`)

### 1. Informacje ogólne
**SportCamHUD** jest lokalną aplikacją desktopową do nakładania telemetrii HUD i eksportu wideo. Wszystkie nagrania wideo, pliki telemetryczne, układy wskaźników oraz eksportowane filmy są przetwarzane lokalnie na komputerze użytkownika z systemem Windows. Aplikacja **nie** prowadzi własnego serwera zbierającego telemetrię użytkowników, **nie** zawiera zewnętrznych modułów reklamowych i **nie** sprzedaje ani nie udostępnia danych osobowych.

### 2. Przetwarzanie plików lokalnych i telemetrii
- **Pliki wideo i aktywności:** Pliki `.mp4`, `.mov`, `.m4v`, `.fit`, `.gpx` oraz osadzone strumienie GoPro GPMF / DJI (w tym współrzędne GPS, znaczniki czasu, prędkość, wysokość, tętno, kadencja, moc, temperatura oraz dane IMU) są odczytywane wyłącznie z lokalizacji wybranych przez użytkownika (dyski lokalne, nośniki USB/SD, urządzenia Garmin, zasoby sieciowe) i przetwarzane lokalnie.
- **Eksportowane filmy:** Gotowe pliki MP4 są zapisywane wyłącznie w wybranym przez użytkownika folderze docelowym lub obok pliku źródłowego.

### 3. Połączenia sieciowe i dostawcy map
Połączenia sieciowe są nawiązywane wyłącznie wtedy, gdy użytkownik korzysta z odpowiednich funkcji:
- **Dostawcy kafelków map:** Gdy wskaźnik mapy jest włączony, aplikacja pobiera przez HTTPS kafelki map dla widocznego obszaru trasy z:
  - **OpenStreetMap (`tile.openstreetmap.org`)** — zgodnie z polityką korzystania z kafelków OSMF (bez masowego pobierania tras).
  - **CARTO (`basemaps.cartocdn.com`)** — wymaga własnego klucza API użytkownika (maksymalny czas cache: 30 dni).
  - **Esri World Imagery (`arcgis.com`)** — wymaga własnego klucza API użytkownika; cache respektuje nagłówki HTTP.
  Żądanie kafelka przekazuje wyłącznie współrzędne kafelka (`z/x/y`), nagłówek `User-Agent` oraz (dla CARTO/Esri) klucz API użytkownika.
- **Opcjonalne integracje (Garmin Connect, Strava):** Aktywne wyłącznie po wyraźnym włączeniu i zalogowaniu przez użytkownika w zakładce Ustawienia; służą wyłącznie do pobrania pasujących plików aktywności dla wczytanego filmu. Wysyłanie na YouTube jest wyłączone w interfejsie.
- **Aktualizacje:** Wersja z **Microsoft Store (MSIX)** jest aktualizowana wyłącznie przez Microsoft Store (sprawdzanie wydań na GitHubie jest wyłączone). Wersja GitHub sprawdza `api.github.com` maksymalnie raz na 24 godziny lub na żądanie użytkownika.
- **Opcjonalny link wsparcia:** Kliknięcie linku *„Postaw mi kawę”* otwiera stronę `https://buycoffee.to/malcerz` w domyślnej przeglądarce wyłącznie po kliknięciu przez użytkownika.

### 4. Przechowywanie kluczy API i danych logowania
- Klucz API Esri, dane klienta Strava oraz tokeny sesji Garmin Connect są przechowywane lokalnie w **Menedżerze poświadczeń systemu Windows (Windows Credential Manager)**. Wrażliwe tokeny są automatycznie maskowane w logach.

### 5. Cache lokalny, ustawienia i logi
- Ustawienia (`app_preferences.json`), aktywny układ (`def_layout.json`), własne presety, kolejka eksportu, synchronizacja telemetrii, cache telemetrii, cache map (`tilecache.sqlite`) oraz opcjonalne logi są przechowywane lokalnie w profilu użytkownika (w wersji MSIX w izolowanym kontenerze pakietu Store). Zapis logów eksportu obok plików wideo jest domyślnie wyłączony.

### 6. Usuwanie danych
- **Cache telemetrii:** *Ustawienia → Czyść cache*.
- **Cache map:** *Ustawienia → Cache map → Wyczyść cache*.
- **Klucze API i sesje:** *Usuń klucz* / *Rozłącz* w Ustawieniach lub w Menedżerze poświadczeń Windows.
- **Pełne usunięcie:** Odinstalowanie pakietu MSIX Microsoft Store automatycznie usuwa cały izolowany kontener danych aplikacji z urządzenia.
