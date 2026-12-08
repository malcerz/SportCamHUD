# Raport P10.59D1b — Zgodność wskazówki i kropki prędkościomierza AMD z podglądem

**Status:** PASS  
**Gałąź główna (`main`):** `5561412fd4915dea8147f65930011e26f15a7fa6` (poprzedni bazowy commit P10.59D1a: `3cea235`)  
**Zmodyfikowane / dodane pliki:**
- `src/indicators/gauge.py` — skalowanie markera (`marker_size`, obrys markera, margines) i kompensacja pogrubienia rasteryzacji `cv2.fillPoly(..., cv2.LINE_AA)` powyżej bazowej rozdzielczości podglądu `540p`;
- `tests/test_p10_59d1b_amd_gauge_marker_parity.py` — testy regresyjne zgodności geometrii wskazówki i kropki względem podglądu `540p` dla `720p` / `1080p` / `4K`, wariantów `marker_size`, `needle_tip_width`, `show_marker=False` oraz partial tile region upload (`AUTO_SAFE`).

**Biblioteki natywne:** brak przebudowy DLL/PYD (`sc_h_amd_native.dll` zachowuje `ABI 9` i `build_id=sc_h_amd_native/1.0.0+acd1ece8e94a.srcaff86146b762`). NVIDIA i Intel Native nie były zmieniane; timeouty LIVE MUX / zapytań GPU z P10.59D1a pozostały nienaruszone; `def_layout.json` nie był modyfikowany.

---

## 1. Przyczyna źródłowa

W konfiguracji prędkościomierza (`def_layout.json` -> `indicators.speed_text`: `size=15.0`, `needle_width=2`, `needle_tip_width=1`, `needle_length=0.8`, `show_marker=True`, `marker_size=7`, `marker_color="#FF0000"`, `needle_color="#ff0004"`, `shadow_enabled=True`) zarówno **AMD Native GPU gauge** (`m_chartBlendShader` mode 3 w `sc_h_amd_native.dll`), **AMD Native CPU_REFERENCE**, jak i **Generic D3D11** (`CPU_PILLOW_RGBA`) korzystają z tej samej tekstury RGBA generowanej w Pythonie przez `src/indicators/gauge.py::_render_gauge_indicator` (weryfikacja dla `AUTO_SAFE` potwierdziła spójność częściowej aktualizacji kafelka względem pełnego renderingu: `max_diff_vs_full_tile = 0`).

Źródło rozbieżności pomiędzy podglądem `960x540` (`min_dim = 540`, kafelek `194x194 px`) a eksportem w wyższej rozdzielczości (`720p`, `1080p`, `4K`) leżało w dwóch miejscach `src/indicators/gauge.py`:

1. **Nieskalowana kropka na osi (`marker_size` + obrys `m_scale`):** promień kropki liczono bezpośrednio z nieprzeskalowanej wartości pikselowej (`r = max(1, marker_size) = 7 px`) z obrysem `1 px` (`m_scale = 1`). W podglądzie `540p` (`194x194`) dawało to średnicę `12 px` (`6.19%` szerokości licznika), lecz w eksporcie `4K` (`777x777`, `4x` większy licznik) kropka pozostawała tej samej wielkości `12 px` (`1.54%` szerokości — `4x` mniejsza średnica i `16x` mniejsza powierzchnia).
2. **Stała inflacja antyaliasingu `cv2.fillPoly(..., cv2.LINE_AA)` i zaokrąglanie końcówki:** rasteryzacja wielokąta `cv2.fillPoly(LINE_AA)` poszerza optyczną szerokość wskazówki o stałe `~1.2 px` w pikselach docelowego płótna (niezależnie od `min_dim`), co w podglądzie `540p` dla `needle_width=2, needle_tip_width=1` dawało efektywnie `~3.4–4.3 px` (u podstawy) i `~2.6–3.9 px` (przy końcówce), natomiast przy `4K` stały przyrost `~1.2 px` tracił proporcjonalny udział oraz dochodziła utrata z zaokrąglenia `resolve_gauge_needle_tip_width_px(1, 540) = 2 px` vs `1 * 1.5 * 4 = 6 px` zamiast `8 px`.

---

## 2. Rozwiązanie (`src/indicators/gauge.py`)

- Dodano `resolve_gauge_marker_radius_px(logical_size, min_dim, reference_min_dim=540.0)` skalującą promień kropki proporcjonalnie do `min_dim / 540.0` (z zachowaniem bazowego `7 px` dla `540p`, `9 px` dla `720p`, `14 px` dla `1080p`, `28 px` dla `4K`), wraz z proporcjonalnym skalowaniem obrysu markera i marginesu.
- Dodano `resolve_gauge_needle_render_widths_px(...)`, która dla `render_scale <= 1.0` pozostawia podgląd `540p` bitowo identyczny, a dla `render_scale > 1.0` kompensuje stały narzut `cv2.fillPoly(LINE_AA)` (`draw_w = (ref_w + 1.2) * render_scale - 1.2`) względem geometrycznej szerokości z podglądu `540p` oraz proporcjonalnie skaluje grubość obrysu wskazówki.
- Zaktualizowano klucze cache i obsługę `dirty_boxes` / `_needle_support` dla częściowych aktualizacji GPU (`AUTO_SAFE`), zachowując nienaruszoną strukturę zwracaną przez `get_gauge_dynamic_info()`.

---

## 3. Pomiary geometrii przed kodowaniem (przed vs po poprawce)

Konfiguracja pomiarowa: `def_layout.json` (`indicators.speed_text`, `max_val=35`, `auto_scale=False`, `show_marker=True`, `marker_size=7`, `needle_width=2`, `needle_tip_width=1`).  
Pomiar: szerokość całkowita czerwonej dominacji RGBA z wagą alfa (baza / środek / końcówka) oraz średnica kropki osiowej (`dot_d`) w funkcji rozdzielczości i prędkości (`0`, `10`, `20`, `35 km/h`).

### 3.1. Średnica kropki (`dot_d`) i szerokość wskazówki (`baza / środek / końcówka` w px i % kafelka)

| Profil / kafelek | Prędkość | Kropka PRZED | Kropka PO | Wskazówka PRZED (b / m / t px) | Wskazówka PO (b / m / t px) | Udział PO (% kafelka) |
| --- | ---: | ---: | ---: | --- | --- | --- |
| Podgląd `960x540` (`194x194`) | `0 km/h` | `12 px` (`6.19%`) | `12 px` (`6.19%`) | `4.15 / 3.81 / 3.67` | `4.15 / 3.81 / 3.67` | `2.14% / 1.96% / 1.89%` |
| Podgląd `960x540` (`194x194`) | `10 km/h` | `12 px` (`6.19%`) | `12 px` (`6.19%`) | `3.97 / 3.29 / 3.44` | `3.97 / 3.29 / 3.44` | `2.05% / 1.70% / 1.77%` |
| Podgląd `960x540` (`194x194`) | `20 km/h` | `12 px` (`6.19%`) | `12 px` (`6.19%`) | `4.27 / 3.80 / 3.88` | `4.27 / 3.80 / 3.88` | `2.20% / 1.96% / 2.00%` |
| Podgląd `960x540` (`194x194`) | `35 km/h` | `12 px` (`6.19%`) | `12 px` (`6.19%`) | `3.38 / 2.98 / 2.62` | `3.38 / 2.98 / 2.62` | `1.74% / 1.54% / 1.35%` |
| Eksport `1280x720` (`259x259`) | `0 km/h` | `12 px` (`4.63%`) | `16 px` (`6.18%`) | `4.99 / 4.32 / 3.60` | `5.24 / 5.24 / 5.27` | `2.02% / 2.02% / 2.04%` |
| Eksport `1280x720` (`259x259`) | `10 km/h` | `12 px` (`4.63%`) | `16 px` (`6.18%`) | `4.39 / 3.80 / 3.54` | `6.03 / 4.89 / 4.89` | `2.33% / 1.89% / 1.89%` |
| Eksport `1280x720` (`259x259`) | `20 km/h` | `12 px` (`4.63%`) | `16 px` (`6.18%`) | `4.99 / 4.32 / 3.72` | `5.61 / 4.90 / 5.01` | `2.17% / 1.89% / 1.94%` |
| Eksport `1280x720` (`259x259`) | `35 km/h` | `12 px` (`4.63%`) | `16 px` (`6.18%`) | `5.37 / 4.40 / 3.47` | `5.58 / 5.05 / 4.54` | `2.15% / 1.95% / 1.75%` |
| Eksport `1920x1080` (`388x388`) | `0 km/h` | `12 px` (`3.09%`) | `24 px` (`6.19%`) | `6.93 / 5.79 / 4.55` | `8.99 / 8.35 / 7.49` | `2.32% / 2.15% / 1.93%` |
| Eksport `1920x1080` (`388x388`) | `10 km/h` | `12 px` (`3.09%`) | `24 px` (`6.19%`) | `6.65 / 5.51 / 4.83` | `8.19 / 7.51 / 7.03` | `2.11% / 1.93% / 1.81%` |
| Eksport `1920x1080` (`388x388`) | `20 km/h` | `12 px` (`3.09%`) | `24 px` (`6.19%`) | `6.90 / 5.84 / 4.70` | `8.48 / 7.59 / 7.17` | `2.18% / 1.96% / 1.85%` |
| Eksport `1920x1080` (`388x388`) | `35 km/h` | `12 px` (`3.09%`) | `24 px` (`6.19%`) | `7.41 / 6.05 / 4.58` | `7.72 / 7.29 / 6.71` | `1.99% / 1.88% / 1.73%` |
| Eksport `3840x2160` (`777x777`) | `0 km/h` | `12 px` (`1.54%`) | `48 px` (`6.18%`) | `12.74 / 10.35 / 7.74` | `16.87 / 15.22 / 13.61` | `2.17% / 1.96% / 1.75%` |
| Eksport `3840x2160` (`777x777`) | `10 km/h` | `12 px` (`1.54%`) | `48 px` (`6.18%`) | `12.95 / 10.20 / 7.92` | `16.31 / 14.80 / 13.25` | `2.10% / 1.90% / 1.71%` |
| Eksport `3840x2160` (`777x777`) | `20 km/h` | `12 px` (`1.54%`) | `48 px` (`6.18%`) | `12.74 / 10.35 / 7.74` | `16.62 / 14.86 / 13.06` | `2.14% / 1.91% / 1.68%` |
| Eksport `3840x2160` (`777x777`) | `35 km/h` | `12 px` (`1.54%`) | `48 px` (`6.18%`) | `12.71 / 10.46 / 8.01` | `16.14 / 14.45 / 12.42` | `2.08% / 1.86% / 1.60%` |

### 3.2. Warianty parametrów użytkownika (PO poprawce, `20 km/h`, porównanie `540p` vs `4K`)

| Wariant | `540p` kropka | `4K` kropka | Stosunek kropki | `540p` b/m/t (px) | `4K` b/m/t (px) |
| --- | ---: | ---: | ---: | --- | --- |
| `marker_size=3` | `4 px` | `16 px` (`2.06%`) | `4.00x` | `4.27 / 3.80 / 3.88` | `16.62 / 14.86 / 13.06` |
| `marker_size=12` | `22 px` | `88 px` (`11.33%`) | `4.00x` | `4.27 / 3.80 / 3.88` | `16.62 / 14.86 / 13.06` |
| `needle_tip_width=0` | `12 px` | `48 px` (`6.18%`) | `4.00x` | `4.09 / 2.74 / 2.26` | `15.53 / 8.95 / 2.48` |
| `needle_tip_width=4` | `12 px` | `48 px` (`6.18%`) | `4.00x` | `4.62 / 5.87 / 7.70` | `18.03 / 22.86 / 28.15` |
| `show_marker=False` | `0 px` | `0 px` (`0.00%`) | `brak` | `4.27 / 3.80 / 3.88` | `16.62 / 14.86 / 13.06` |

---

## 4. Rzeczywiste eksporty sprzętowe (60 klatek, 4K, VBR 40 Mb/s, HUD + podgląd GPU)

Materiał testowy: 4K HEVC BT.709 pełny zakres (`3840x2160`, rotacja 180°, telemetria FIT) oraz aktywny układ z `def_layout.json`.

| Przypadek | Rzeczywisty backend / enkoder | Fallback | Struktura MUX / audio | Parametry wideo / QP | Podgląd GPU | Zdekodowana klatka 30 (4K) |
| --- | --- | --- | --- | --- | --- | --- |
| `amd_60f` | `actual_backend="amd"`, `actual_encoder="amd"` (`AMD_NATIVE_D3D11_GPU_HUD_GPU_HUD_D3D11VA`, `gauge_gpu_active=True`, `AUTO_SAFE`) | `none` | `single_pass_av_mux=True`, `60` wideo / `94` audio pkts, `v_start=0.000000`, `a_start=0.000000`, monotoniczne DTS, `PTS >= DTS`, `0` plików pośrednich audio | `v_bitrate=49168343` bps, `avg_qp=22.017`, `RC: VBR`, `ffmpeg -xerror` PASS | `[ExportPreview] source=final_d3d11_frame frame_size=960x540 preview_update_path=gpu_frame_tap` | `dot_wh=[48, 46]`, `dot_px=1865`, `needle_px=3249` |
| `generic_60f` | `actual_backend="generic_d3d11"`, `actual_encoder="hevc_amf"` (`GENERIC_D3D11_SHADER`, `CPU_PILLOW_RGBA`) | `none` | `[GENERIC D3D11 LIVE MUX] audio=copy -i pipe:0`, `60` wideo / `93` audio pkts, `v_start=0.000000`, `a_start=0.000000`, monotoniczne DTS, `PTS >= DTS`, `0` plików pośrednich audio | `v_bitrate=51398053` bps, `rc=vbr_peak`, `ffmpeg -xerror` PASS | `[ExportPreview] source=generic_d3d11_post_composite_surface frame_size=960x540 preview_update_path=generic_d3d11_gpu_tap` (`delivered=4`) | `dot_wh=[48, 48]`, `dot_px=1857`, `needle_px=3143` |

---

## 5. Testy regresyjne

Wykonano z katalogu głównego repozytorium na Pythonie `3.14.7`:
`tests/test_p10_59d1b_amd_gauge_marker_parity.py`, `tests/test_gauge_needle_width_parity.py`, `tests/test_gauge_rendering.py`, `tests/test_etap8m5_gauge_parity.py`, `tests/test_p10_57d_queue_hud_prep_and_gauge.py`, `tests/test_amd_etap5k_batched_abi.py`, `tests/test_amd_native_etap4.py`, `tests/test_amd_pipeline_watchdog.py`, `tests/test_runtime_release_provisioning.py`, `tests/test_vendor_runtime_isolation.py`, `tests/test_generic_d3d11_selection.py`, `tests/test_amd_direct_mp4_mux.py`, `tests/test_amd_live_mux_audio_finalization.py`.

**Wynik:** `154 passed, 2 skipped` (`14.98s`), `0` błędów (oba `skipped` są warunkowymi testami spoza P10.59D1b).
