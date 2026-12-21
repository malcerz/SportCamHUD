# SportCamHUD — Partner Center MSIX Publishing & Release Guide (`1.19.2`)

> **APP_VERSION:** `1.19.2`  
> **MSIX Store Version:** `1.19.2.0` (keep 4th segment `.0` for Microsoft Store)  
> **Verified Generic DLL SHA-256:** `8cd36776631e14029041bba08d938fcb98b5cb5d97ce0aebab33e5d8c2809053`  
> **MSIX Pruning Config:** P10.60E (`prune_msix_stage()` in `tools/build_msix_release.py`, ~321.48 MiB `.msix`, 3,051 files, 60 license files retained)  
> **Status:** **READY FOR OWNER INPUT** — do **not** upload `LocalDev` packages or submit to Partner Center yet.

---

## 1. One Complete Instruction for the Owner — Where to Find Partner Center Identity

Do **not** use `SportCamHUD.LocalDev` or `CN=SportCamHUD-LocalDev-Test` for the public Store package.

Sign in to **[Microsoft Partner Center](https://partner.microsoft.com/dashboard)** and navigate to:

> **Apps and games** → **SportCamHUD** (create/reserve the app name first if not created yet) → **Product management** → **Product identity**

Copy these exact values verbatim and provide them for the final Store build:

1. **`Package/Identity/Name`** → passed as `--identity-name` (format e.g. `PublisherPrefix.SportCamHUD`)
2. **`Package/Identity/Publisher`** → passed as `--publisher` (exact DN string: `CN=XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX`)
3. **`Package/Properties/PublisherDisplayName`** → passed as `--publisher-display-name` (verified publisher display name)
4. **`Package Family Name (PFN)`** & **`Store ID`** (for Store listing reference & post-publish deep links)

In addition, before submitting the package in Partner Center (**Submission → Properties / Store listings / Age ratings / Pricing and availability**), prepare:

- **Public HTTPS Privacy Policy URL** — upload `packaging/microsoft_store/privacy_policy.html` after replacing `[TO BE FILLED BY OWNER]` with your publisher name and support email (do **not** publish before approval).
- **Support Email / Website** and **IARC Age Rating questionnaire**.
- **License Terms Declaration:** custom **GPL-3.0-or-later** license terms (`LICENSE`) rather than conflicting Standard Application License Terms (SLT), plus **Corresponding Source** public URLs (`https://github.com/malcerz/SportCamHUD/releases`).
- **Markets & Codec Patent Review:** confirm distribution markets regarding H.264/HEVC/AAC codecs in bundled FFmpeg/`libmpv-2.dll`.
- **Donation Link Decision:** confirm whether the optional click-only *"Buy me a coffee"* link (`buycoffee.to/malcerz`) remains disclosed in certification notes or is hidden in the Store build (Store Policy 10.8).

---

## 2. Final Store MSIX Build Command (`1.19.2.0`)

After receiving the exact Partner Center identity values, run from the clean P10.60F commit (do **not** rebuild accepted DLL/PYD, FFmpeg, `libmpv`, Python, or OpenCV):

```powershell
# 1. Verify runtime manifests match pinned hashes (including Generic DLL 8cd36776...)
py -3.14 -B tools\provision_runtime.py --check --vendors common,amd,intel,nvidia,generic,generic_pascal,app

# 2. Build unsigned Store MSIX (Microsoft Store signs it during certification)
py -3.14 -B tools\build_msix_release.py `
  --commit <P10_60F_COMMIT_SHA> `
  --identity-name "<PartnerCenterIdentityName>" `
  --publisher "<PartnerCenterPublisherCN>" `
  --publisher-display-name "<PartnerCenterPublisherDisplayName>" `
  --version 1.19.2.0 `
  --out-dir C:\_DEV\SportCamHUD-1.19.2-RC\Store-Final-1.19.2.0
```

Notes:
- Do **not** pass `--self-signed-dev` for the Store upload package (Microsoft Store signs the package after certification).
- `build_msix_release.py` preserves the P10.60E `prune_msix_stage()` configuration, embeds the native Win32 x64 launcher with `PerMonitorV2` manifest (`mt.exe`-validated), retains all 60 license files + `SOURCE_PROVENANCE_MANIFEST.json`, and keeps Store AutoUpdate disabled (`is_store_managed_updates() == True`).
- For certification submission fields, paste sections from [`CERTIFICATION_NOTES_EN.md`](CERTIFICATION_NOTES_EN.md) (`TEST92` = `INCONCLUSIVE_ANALYZER_WARNING`, `TEST88` classification, child process justification, `runFullTrust` justification, network scope, and certifier test steps).

---

## 3. Corresponding Source Materials (GPL-3.0-or-later)

- **Generic D3D11 native DLL (`8cd36776...`):** already published at [`sc-h-d3d11-generic-p10-59l10b-8cd36776`](https://github.com/malcerz/SportCamHUD/releases/tag/sc-h-d3d11-generic-p10-59l10b-8cd36776) with its corresponding source archive (`sc-h-d3d11-generic-p10-59l10b-8cd36776-corresponding-source.zip`).
- **FFmpeg GPLv3+ & `libmpv-2.dll` GPLv3+:** pinned source locks (`tools/ffmpeg_gpl_candidate_sources.lock.json`, `tools/libmpv_gpl_sources.lock.json`) and archives under `C:\_DEV\SportCamHUD-1.19.2-RC\CorrespondingSource\`.
- **SportCamHUD app source archive for the final `1.19.2` commit:** regenerate from the **exact** final release commit (P10.60F, **not** `57f3de2`) before publishing `1.19.2` or submitting to the Store:
  ```powershell
  py -3.14 -B tools\create_corresponding_source_archives.py --out-dir dist\corresponding-source-1.19.2
  ```

---

## 4. Public EXE / Portable Release Status (`P10.60D3` / `1.19.2`)

- **Current GitHub status (verified via `git ls-remote origin`):**
  - `origin/main` is at `6d023d250d3f17cc6d5afc00f8c219300533d4c6` (`1.19.1`).
  - Public tags on `origin`: `portable-1.19.0-cb3b6fc...`, `portable-1.19.1-6d023d2...`.
  - **No `1.19.2` release or tag has been published yet (`P10.60D3` NOT published).**
- **Existing RC artifacts warning:**
  - `C:\_DEV\SportCamHUD-1.19.2-RC\SportCamHUD-1.19.2-win64.exe` and `.zip` were built from older commit **`57f3de2`** (P10.60D2) — do **not** label or publish them as builds of `616eda8` (P10.60E) or the newer P10.60F commit!
- **Updated Release Plan for `1.19.2` (do NOT execute without owner approval):**
  1. Owner reviews and approves pushing `main` (including P10.60D1 `4f7d396`, P10.60D2 `57f3de2`, P10.60E `9bbb730` + `616eda8`, and P10.60F commit).
  2. Rebuild clean Portable ZIP + SFX EXE `1.19.2` from the exact P10.60F release commit using `tools/build_portable_release.py` and `tools/build_sfx_exe.py` (with verified unchanged runtime DLL/PYD hashes).
  3. Regenerate `SportCamHUD-1.19.2-<commit>-source.zip` and `SHA256SUMS.txt` for that exact commit (keep `runtime-p10-59l3`, `runtime-p10-59l4`, and `sc-h-d3d11-generic-p10-59l10b-8cd36776` linked).
  4. Smoke-test the rebuilt EXE/ZIP (version `1.19.2`, live mux export, map online/offline toggle, clean shutdown).
  5. Create new public tag `portable-1.19.2-<commit>` (never modifying existing `1.19.0`/`1.19.1` tags) and publish GitHub Release `1.19.2` with matching EXE, ZIP, SHA256SUMS, and Corresponding Source archives.
  6. Publish reviewed `privacy_policy.html` to a permanent HTTPS URL.
  7. Build final Store MSIX `1.19.2.0` from the **same** P10.60F commit using real Partner Center identity, attach `CERTIFICATION_NOTES_EN.md` and privacy URL, and submit to Microsoft Partner Center.

---

## 5. Subsequent Store Updates

For future releases (`1.19.3`, etc.): bump `APP_VERSION`, use strictly increasing 4-part MSIX versions ending in `.0`, keep identical Partner Center `Identity/Name`, `Publisher`, and `PublisherDisplayName`, update `STORE_LISTING_PL_EN.md` and `privacy_policy.html` if needed, and regenerate Corresponding Source archives for the exact commit.
