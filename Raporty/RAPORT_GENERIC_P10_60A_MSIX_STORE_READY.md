# P10.60A · SportCamHUD 1.19.0 · MSIX x64

14.12.2026 · PARTIAL · NO-GO dla zgłoszenia do Microsoft Store

## Pochodzenie i ochrona danych

Po git fetch origin lokalny HEAD, main, origin/main oraz publiczny tag portable-1.19.0-cb3b6fc6d12c9e39950fedc35292e0c3e9de08bd wskazują cb3b6fc6d12c9e39950fedc35292e0c3e9de08bd. Przeczytano L9. API GitHub zwróciło 39 załączników. Sumy lokalnego EXE i ZIP odpowiadają L9 oraz digestom publicznym. Prywatne zmiany w katalogu roboczym wykluczono z budowy. Niezależny backup układu, statusu Git i profili. Porównanie SHA-256 po testach wykazało zgodność 665 plików Local, 2 Roaming oraz repozytoryjnego def_layout.json.

Nie zmieniono main, publicznego EXE, pinów, DLL/PYD, FFmpeg ani libmpv. Wykorzystano istniejące tools/build_msix_release.py, C# launcher, MakePri i MakeAppx. Bez drugiej architektury. Wygenerowano pakiety i materiały poza repozytorium. Jedyna zmiana w reports to ten raport.

## Artefakty w SportCamHUD-1.19.0-MSIX

| Plik | Bajty | SHA-256 |
|---|---:|---|
| SportCamHUD-1.19.0.0-x64.msix | 449766832 | a82e0adaa4bddbd9882080b64c6fb248c4e3e656f8e2dd55ddb144fa57508e74 |
| LocalDev/dev.msix | 449602846 | 5d8af8ed29826b15c209b9374f9fc04e40f24054c14d3b142756109903a7b37d |

Oba mają testową tożsamość SportCamHUD.LocalDev. Pierwszy niepodpisany, drugi podpisany SHA-256 certyfikatem testowym do 21.12.2026, bez znacznika czasu. Dołączono tylko certyfikat publiczny. CRC i rozmiary wspólnej zawartości identyczne poza metadanymi typów po podpisaniu. Żaden nie jest do wysłania na konto produkcyjne.

Build, SignTool i końcowy MakeAppx unpack zakończone kodem 0. Pierwsze rozpakowanie zatrzymał brak miejsca 0x80070070. Przeniesiono pliki robocze na drugi dysk. Spośród 7102 plików ZIP L9 identycznych bajtowo jest 7100. Zmienia się portable_manifest.json, a Start_SportCamHUD.cmd zastępuje launcher MSIX. Historyczny manifest portable nadal wymienia CMD, więc do kontroli pakietu używać AppxBlockMap i runtime_manifest. Zachowane wszystkie siedem SC_H, własne CLI i biblioteki FFmpeg GPL Modern/Pascal, libmpv GPL, Python i dokumentacja licencji. runtime_dist_check --load-intel zakończony kodem 0, 26 pozycji i 30 importów, brak problemów. Nie powtarzano testów sprzętowych innych GPU.

## Walidacja

- BLOCKED. Add-AppxPackage odrzucił pakiet bez podpisu 0x800B0100, rejestrację luźnego manifestu 0x80073CFF i podpis lokalny 0x800B0109. Brak zaufania do wystawcy. Nie zmieniano polityk, trybu dewelopera ani zaufania. Get-AppxPackage zwrócił 0 rejestracji. Odinstalowanie, rzeczywiste AppData MSIX, aktualizacja Store i WACK NOT TESTED. Zestaw WACK jest zainstalowany.
- Test zastępczy na rozpakowanym MSIX bez tożsamości Windows, z osobnymi katalogami profilu i dwoma skryptami testowymi projektu dodanymi tylko do kopii. GUI z launchera zakończone kodem 0. Podgląd HLG widoczny po 14,38 s na zimno, pass=true, zapisano obraz mpv i HUD. Brak pomiaru poprawności kolorystycznej wyświetlacza.
- Eksport z kontrolera GUI, żądany Generic, actual_backend generic_d3d11, actual_encoder amf_native, AMD Radeon (TM) Graphics, fallback_reason none. 60 klatek, czas renderowania 2,48 s, finalizacja 0,24 s. ffprobe potwierdził HEVC yuv420p10le arib-std-b67 60 klatek 2,002 s oraz AAC 93 ramki 1,984 s. Log LIVE MUX potwierdza wideo z potoku i kopiowanie audio z oryginalnego MP4 bez pliku audio. Kontroler zakończył pracę, wątki zamknięte, brak pozostawionych procesów testowych. Bez benchmarku wielostanowiskowego.
- Testy test_p10_58a_msix_store_compatibility, test_auto_update i test_ffmpeg_gpl_pins. Pierwsza próba 19/20, kod 1 przez zbyt mało miejsca. Po odzyskaniu miejsca 20/20 w 22,74 s, kod 0. Bez pełnego pytest.
- Symulacja trybu Store, kod 0. Wbudowane GetCurrentPackageFullName wybiera kanał, AutoUpdate jest już wyłączony tylko dla MSIX. Sprawdzono migrację danych EXE do podkatalogów Store w Local i Roaming, usunięcie stanu aktualizatora z kopii, brak nadpisania własnego układu, zapis i odczyt kolejki, układu i presetu, zapis cache map oraz użycie zewnętrznego TTF i PNG. Font i grafika są referencjami do prywatnych plików. Migrator nie kopiuje automatycznie katalogów fonts i wzor. Należy zachować pliki poza instalacją i zweryfikować starsze ścieżki względne. Test katalogowy nie dowodzi zachowania w WindowsApps.

## Właściciel i bramki wydania

W katalogu wynikowym są STORE_LISTING_PL_EN.md, PRIVACY_PL_EN.md, PARTNER_CENTER.md, 37 grafik pakietu, cztery istniejące zrzuty 2400×1350, manifest, sumy i licencje. Zweryfikować konto, rezerwację nazwy, Product identity, dane kontaktowe i publiczny URL prywatności, IARC, rynki, ceny, prawa do kodeków, map i integracji, zrzuty oraz uzasadnienie runFullTrust. Przed pierwszym zapytaniem mapowym sprawdzić wymagane informacje i zgody. Już test podglądu pobrał 147 kafelków. Przebudować z prawdziwymi wartościami i powtórzyć instalację, GUI, eksport, migrację, aktualizację, usunięcie i WACK w uprawnionym środowisku testowym.

[Umowa FOSS](https://learn.microsoft.com/en-us/legal/windows/agreements/app-developer-agreement) pozostawia obowiązki po stronie wydawcy. Zapewnić GPL-3.0-or-later bez sprzecznych ograniczeń, bezpłatny [Corresponding Source L9](https://github.com/malcerz/SportCamHUD/releases/tag/portable-1.19.0-cb3b6fc6d12c9e39950fedc35292e0c3e9de08bd) przy ofercie oraz komplet różnic wydania Store. Archiwum L9 zawiera kod launchera, builder i szablon. Sprawdzić [GPL §§ 6, 10, 12](https://www.gnu.org/licenses/gpl-3.0.en.html), [polityki Store](https://learn.microsoft.com/en-us/windows/apps/publish/store-policies), [uprawnienia](https://learn.microsoft.com/windows/apps/package-and-deploy/app-capability-declarations), [podpis](https://learn.microsoft.com/en-us/windows/apps/publish/faq/get-started-with-the-microsoft-store) i [AppData](https://learn.microsoft.com/en-us/windows/msix/desktop/desktop-to-uwp-behind-the-scenes). Nie akceptowano umów i nie publikowano aplikacji.
