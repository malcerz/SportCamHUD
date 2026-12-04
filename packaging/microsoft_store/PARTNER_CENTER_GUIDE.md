# SportCamHUD — Partner Center MSIX Publishing & Maintenance Guide

---

## 1. Missing Partner Center Data (Do uzupełnienia przed wydaniem produkcyjnym)

Do lokalnych testów pakiet używa wyłącznie tymczasowej tożsamości deweloperskiej (`SportCamHUD.LocalDev` / `CN=SportCamHUD-LocalDev-Test`). Przed zbudowaniem produkcyjnego pakietu `.msix` do wysłania w Microsoft Partner Center należy uzyskać z portalu Partner Center (**Product Identity**):

1. **Package/Identity/Name** (np. `12345Publisher.SportCamHUD`)
2. **Package/Identity/Publisher** (dokładne DN wydawcy z Partner Center, np. `CN=XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX`)
3. **Package/Properties/PublisherDisplayName** (zweryfikowana nazwa wyświetlana wydawcy z Partner Center)
4. **Zarezerwowana nazwa aplikacji w Microsoft Store** (`SportCamHUD` lub inna dostępna nazwa)
5. **Publiczny adres URL polityki prywatności** (hostowany plik na bazie `PRIVACY_POLICY_PL_EN.md`)
6. **Kategoria wiekowa (Age rating)** oraz **kategoria w Store** (np. *Photo & video* / *Multimedia design*)
7. **Kontaktowy adres e-mail pomocy technicznej / strona WWW**

---

## 2. Uzasadnienie wymagania `runFullTrust` dla certyfikacji Microsoft Store

Podczas zgłaszania aplikacji w Partner Center (**Submission → Properties / Notes for certification**) wklej poniższe uzasadnienie (po angielsku, dla zespołu certyfikacji Microsoft):

> **Justification for `runFullTrust` restricted capability:**
> SportCamHUD is a desktop Win32 hardware-accelerated video telemetry overlay and transcoding application built with Python, PySide6 (Qt 6), Direct3D 11, and vendor GPU encoding pipelines (NVIDIA NVENC/CUDA, AMD AMF, Intel oneVPL/QSV).
>
> `runFullTrust` is required for the following core features:
> 1. Direct access to GPU hardware acceleration APIs (Direct3D 11, DXGI adapter enumeration, NVENC, AMF, Intel oneVPL, OpenCL) and vendor-isolated native C++ DLLs.
> 2. Spawning and managing local child processes (`ffmpeg.exe`, `ffprobe.exe`, and multiprocessing HUD worker processes) for 4K/10-bit HDR video decoding, HUD frame rendering, and live audio/video muxing.
> 3. Reading large multi-gigabyte video and telemetry files (`.mp4`, `.mov`, `.fit`, `.gpx`) and writing exported 4K MP4 videos to user-selected local drives, removable SD/USB action-camera media, Garmin devices, and network shares via native Windows file dialogs.
> 4. Storing optional user-supplied third-party API credentials (Esri, Strava, Garmin Connect) securely in Windows Credential Manager (`advapi32.dll` CredReadW/CredWriteW) and reading hardware GPU/CPU power sensors.
>
> The application never modifies its read-only MSIX installation folder, stores all writable configuration/cache/logs inside the user's AppData/LocalCache container, and never requests administrator elevation (`asInvoker`).

---

## 3. Budowa finalnego pakietu MSIX pod Partner Center

Gdy masz już dokładne dane z Partner Center, zbuduj czysty pakiet z wybranego commita (np. `HEAD`) poleceniem:

```powershell
py -3.14 -B tools\build_msix_release.py `
  --commit HEAD `
  --identity-name "<PartnerCenterIdentityName>" `
  --publisher "<PartnerCenterPublisherCN>" `
  --publisher-display-name "<PartnerCenterPublisherDisplayName>" `
  --version 1.17.5.0 `
  --out-dir dist\msix-store-1.17.5.0
```

Uwagi:
- Do wgrania do Microsoft Partner Center pakiet **nie musi być podpisany lokalnym certyfikatem** — Microsoft Store podpisuje pakiet automatycznie podczas certyfikacji i publikacji.
- Jeśli chcesz przetestować instalację finalnego pakietu lokalnie przed wysłaniem, możesz przekazać `--pfx <plik.pfx> --pfx-password <hasło>` lub `--cert-thumbprint <SHA1>`.
- Upewnij się przed budową, że runtime jest zgodny z manifestem:
  ```powershell
  py -3.14 -B tools\provision_runtime.py --check --vendors common,amd,intel,nvidia,generic,generic_pascal,app
  ```

---

## 4. Aktualizacja kolejnych wersji w Microsoft Store

1. Zwiększ wersję aplikacji w repozytorium (`src/version.py`, `pyproject.toml`, `tools/build_sfx_exe.py`, `README.md`, `README_PL.md`), np. `1.17.6`.
2. Zadbaj, aby czteroczłonowa wersja MSIX (`--version 1.17.6.0`, lub wyższa w polu Build/Revision) była **ściśle wyższa** od wersji opublikowanej w Store (`Major.Minor.Build.Revision`, przy czym Store zazwyczaj zastrzega ostatni człon `Revision` lub wymaga rosnących numerów).
3. Zaktualizuj listę zmian w `STORE_LISTING_PL_EN.md`.
4. Zbuduj nowy plik `.msix` tymi samymi wartościami `--identity-name`, `--publisher` i `--publisher-display-name` z Partner Center.
5. Wyślij nowy `.msix` w nowej submisji w Partner Center — Store przeprowadzi automatyczną aktualizację po stronie użytkowników, zachowując ich ustawienia, układ HUD, presety, kolejkę i cache w kontenerze `Packages\<PackageFamilyName>\LocalCache`.
