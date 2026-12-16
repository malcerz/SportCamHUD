# SportCamHUD P10.60B • RC 1.19.1 • 16.12.2026

| Kanał | Decyzja | Zakres |
|---|---|---|
| EXE i portable | GO | Lokalne testy RC. Publikacja wstrzymana. |
| MSIX LocalDev | GO | Instalacja, start i aktualizacja lokalna. Walidacja multimediów pod tożsamością pakietową częściowa. |
| Microsoft Store | NO-GO | Brak danych Partner Center, certyfikacji i pełnej próby w pakiecie. |

## Pochodzenie

Po fetch publiczny 1.19.0 cb3b6fc6d12c9e39950fedc35292e0c3e9de08bd. Lokalna baza 2df70fb68b956a1b37ac58663867b6ef693e720f zabezpieczona gałęzią, zapisano różnice i kopie danych. Zmiany prywatne pozostawione poza commitami. Odczytano P10.60A i L10f. RC e459fe5a3103fd08370d4985f1a1d78d6c2e55fa obejmuje 82fe993 oraz wykluczenie testów zależności. Zmieniono src/version.py, SOURCE_PROVENANCE_MANIFEST.json, src/msix_runtime.py, tools/build_msix_release.py i tools/build_portable_release.py. Bez push main i bez publikacji. Po próbach zgodne SHA-256 wszystkich 703 wcześniejszych plików Local, 2 Roaming oraz prywatnego def_layout.json. Żadnej zmiany zaufania, polityk ani Developer Mode.

Offline provision 0. L10f 25/25 SHA-256. DLL 120320 B 8cd36776631e14029041bba08d938fcb98b5cb5d97ce0aebab33e5d8c2809053. Bez przebudowy komponentów natywnych. Snapshot 8ddd9251. Kontrola drzewa 27 plików i 32 importy, dystrybucja 26 i 30 z ładowaniem Intel, brak problemów, kody 0. Źródła aplikacji 5881 plików, raport generatora ready_for_gpl_binary_release true. Dodano migawki, źródła zależności FFmpeg i libmpv z 1.19.0, licencje i instrukcję. Nie przeprowadzono kompilacji od zera ani niezależnego audytu prawnego.

Pierwsze próby pakowania przerwane przez brak PySide6 i tzdata. Menedżer Python przy wyborze interpretera zainstalował 3.15.3, końcowe paczki zbudowane 3.14.7. Wstępną wersję z testami zależności zastąpiono. Build portable, SFX, MSIX, źródła, podpis i weryfikacja zakończone 0. EXE zawiera dokładny ZIP. Z 6596 wpisów ZIP 6594 zgodne bajtowo z MSIX po dekodowaniu nazw URI. Różnice dotyczą CMD i portable_manifest.json. MSIX ma launcher GUI, PRI, grafiki i metadane. Wszystkie hashe nowego manifestu MSIX zgodne. Po podpisie zmienione typy zawartości i dodane metadane podpisu. Kontrola nazw nie wykazała testów, prywatnych kluczy, logów ani aktywności w payloadzie. Testy źródłowe są odrębne od dystrybucji.

## Migracja i instalacja

GetCurrentPackageFullName wybiera Store oraz wyłączenie AutoUpdate. EXE zachowuje kanał GitHub. Roaming/SportCamHUD zawiera preferencje i kolejkę, Local/SportCamHUD config, presets, session, cache. Migracja do Store obejmuje również Local/Programs/SportCamHUD, fonts i wzor. Kopia przez plik tymczasowy i dowiązanie bez zastępowania, znacznik v2 po zakończeniu. Wymaga systemu obsługującego hardlink. Zweryfikowano powtórzenie po usunięciu znacznika i brak nadpisania własnego układu, TTF, PNG, ścieżki względne i spójny snapshot SQLite z profilu domowego (33808384 B). Istniejącej bazy Store nie zastąpiono. Pliki zewnętrzne poza znanymi katalogami i niestandardowe lokalizacje portable wymagają zachowania. Istniejące dokumenty Store nie są przepisywane. Nie potwierdzono każdej historycznej odmiany ścieżek.

Brak poprzedniej rejestracji LocalDev. Certyfikat testowy P10.60A bez dostępnego klucza. Użyto obecnego zaufanego certyfikatu podpisu kodu ważnego do 09.12.2027, bez timestampu. Lokalna kopia pakietu 1.19.0.0 z P10.60A przepakowana z dopasowanym Publisher. Add-AppxPackage, GUI 1.19.0, zamknięcie, aktualizacja w miejscu do 1.19.1.0, 7/7 niezmienionych JSON przed ponownym startem. Status Ok, WindowsApps, tytuł e459fe5, GetPackageFullName procesu Python zwróciło 0 i prawidłowy pakiet, znacznik migracji v2 zawiera tożsamość. Instalacja pozostaje. Zapisano nowy zrzut PL, zachowano 4 wcześniejsze zrzuty i 37 grafik. WACK nie wystartował, Windows wymaga podniesienia uprawnień. Brak XML. Polecenie w README_REBUILD.md.

## Funkcje

- 20 testów MSIX, AutoUpdate i pinów oraz 42 testy kolejki, walidacji FIT/GPX i aktualizacji, oba uruchomienia 0. Lokalny test AutoUpdate z dostosowanymi numerami 1.19.0 → 1.19.1 używa dwóch minimalnych SFX i symulowanego feedu. Pełny EXE osobno rozpakowany do izolowanego profilu i uruchomiony, GUI zakończone 0.
- Harness Generic MP4 + FIT, GPU D3D11, AMF. HLG 4K → 854×480 wybrał box_lanczos z prefilter 1920×1080. Próba tonemap_sdr zachowała HLG, nie potwierdza konwersji HDR. Osobny test SDR na krótkiej próbce 8-bit z metadanymi BT.709 przygotowanej z tego samego MP4, bez oceny kolorymetrii. Oba właściwe eksporty kod 0, LIVE MUX audio copy z wejścia bez pliku audio. ffprobe HEVC HLG Main10 BT.2020 i SDR BT.709 po 60 klatek 2,002 s, AAC po 93 pakiety 1,984 s, PTS i DTS ściśle rosną dla obu strumieni.
- Dodatkowy harness w izolowanej kopii EXE, zapis i odczyt układu projektu, zachowane ścieżki TTF i PNG po migracji, podgląd GPU, mapa i HUD widoczne na klatce, HLG 60 + AAC 93, kod 0. Nie dowiedziono pikselowo wyboru każdego zasobu. Brak pozostawionych procesów testowych. Bez benchmarków i macierzy L10.
- NOT TESTED pod tożsamością MSIX pełny przebieg MP4/FIT/GPX, eksport do wybranego folderu, kolejka, wizualna kontrola prywatnych zasobów, śledzenie wszystkich zapisów oraz ruchu aktualizatora. Wyłączenie potwierdzone kodem i testem kanału. Brak WACK i certyfikacji. Nie sprawdzono pobrania nieopublikowanego runtime.

## Publikacja

Katalog SportCamHUD-1.19.1-RC. Store zawiera wyłącznie niepodpisany wariant techniczny z tożsamością LocalDev. Wymagana przebudowa. Lista właściciela w Store/PARTNER_CENTER.md obejmuje dane Product identity, rezerwację nazwy, wsparcie, publiczną politykę i kontakt administratora, rynki, ceny, klasyfikację, materiały, zgody mapowe, licencje i publiczne źródła. Rejestr map i kod HTTP wskazują OSM, CARTO, Esri i własne serwery. Kafelki ujawniają obszar trasy i IP. Zweryfikować zgodę przed wysyłką. [Zasady 10.5](https://learn.microsoft.com/en-us/windows/apps/publish/store-policies), [uprawnienia](https://learn.microsoft.com/windows/apps/package-and-deploy/app-capability-declarations), [umowa FOSS](https://learn.microsoft.com/en-us/legal/windows/agreements/app-developer-agreement), [GPL](https://www.gnu.org/licenses/gpl-3.0.en.html). Uzasadnienie runFullTrust w materiałach. Nie deklarować automatycznej akceptacji GPL.

Generic staged_unpublished. Po osobnej zgodzie opublikować tag runtime z --latest=false, pobrać oba pliki ponownie, porównać SHA-256, wyodrębnić DLL, powtórzyć provisioning i sprawdzić Latest. Dopiero wtedy zaktualizować oba statusy i odbudować wydanie wraz ze źródłami. Nie zmieniać 1.19.0.

## SHA-256 katalogu RC

SHA256SUMS.txt fcfb499adf82bd21868b873ccc570cb93e0b985bb3eaa1158b24a6bd0aab7da4

~~~
6cd25b8f338461fd6b94fad7c88232c193292e5f8e3f93689bee9d5679ee2408  check.json
df9aae4a751f56338abc0278fe9dd60368d8983865bee1d1908b152cadad5f29  CorrespondingSource/bin_pascal-ffmpeg-n9.0.1-nvenc13-source-manifest.json
f2b0efe84e1066b34e280613c77e1149668a4b362c69f51babaf43c957453dbf  CorrespondingSource/corresponding_source_report.json
4e7e75bed984ab4ac9dd182c88c3c6f3c6dceea74744da2265467c8e20f8e990  CorrespondingSource/ffmpeg-n9.0.1-gpl-source-manifest.json
4255b6cbf2637c778da77ce77ccbb89e92870b3047af5fd56bb680b043ea60b5  CorrespondingSource/ffmpeg_sources/amf-57ee0cfb0e1a08d9041f77435653794c1b012be0.tar.gz
725d0ebe5bd19316aaaeee84a170b0f6f3930fc7cf53fa0c5bbe3c86ba1c2b15  CorrespondingSource/ffmpeg_sources/dav1d-6c7bee685677fd997a431302be4fea8ea4017606.tar.gz
fb1931fd4eb29297ee1c1017a24f800c4d8fbea35b4f2aaeb28308a48a9149b4  CorrespondingSource/ffmpeg_sources/ffmpeg-bf1b838f2ab88b4f8fd83443325c782ea0e0f7fa.tar.gz
9d5d3c221b9d41468e04add6855cf5eec6df06dae7be649f84e1f846c98e38fb  CorrespondingSource/ffmpeg_sources/libvpl-674d015b.tar.gz
1d2070546de622fd6074a99d4b283e727988b7c3624ef85f97b88962264314d2  CorrespondingSource/ffmpeg_sources/modern_headers-0a6fba9a2820628b8103464f4c8753ee05838baa.tar.gz
a5f838f82e6208505102c2ce257673288846b18092f1f66368340b1338cd93f4  CorrespondingSource/ffmpeg_sources/nv_codec_headers-88fee5c37318c991a8762d423530f91681e32e3a.tar.gz
fa754f59be79a59e2870712c21619803259b03008c1d82e5eaaa74a3e36b0b72  CorrespondingSource/ffmpeg_sources/opencl_headers-4ea6df132107e3b4b9407f903204b5522fdffcd6.tar.gz
1def7925feee07af69c0babe65a350a5ce0c59e70e781c4a4a1a562810212f13  CorrespondingSource/ffmpeg_sources/opencl_loader-5907ac1114079de4383cecddf1c8640e3f52f92b.tar.gz
d053c9d86988d6bc78237ca5205865c5ddf99c98ef4cd9927eec8f6d388f6dd9  CorrespondingSource/ffmpeg_sources/x264-31e19f92f00c7003fa115047ce50978bc98c3a0d.tar.gz
ddb45be97924ab3d5da78e9c436418a12f812ae856cf3547e29e2bd69edcdf82  CorrespondingSource/ffmpeg_sources/x265-1d117bed4747758b51bd2c124d738527e30392cb.tar.gz
3ab062eff30067799997bc3e911c0108a5b8cbcd6e0ef14053f17ff0ecd0add8  CorrespondingSource/ffmpeg_sources/zimg-e5b0de6bebbcbc66732ed5afaafef6b2c7dfef87.tar.gz
9a93b2b7dfdac77ceba5a558a580e74667dd6fede4585b91eefb60f03b72df23  CorrespondingSource/ffmpeg_sources/zlib-1.3.1.tar.gz
8cd2866c073ca955570520e26b5541866f8aa3b58a250321becd7a96fc9facaa  CorrespondingSource/libmpv_sources/libmpv-gpl-win64-corresponding-source.zip
5a9e7873715749a36d6415513e8e94355a906087e36d5576caec51f87e021165  CorrespondingSource/native_snapshots/sc_h_amd_native-3cea2353.zip
00fd18c734b0dc44aac931c32bdc3a903db8928200a8fb2b83cad19ca5204c20  CorrespondingSource/native_snapshots/sc_h_d3d11_generic-8ddd9251.zip
1fab601ea92bba62a606c198912bd13cb4ee8d74fd05c635328d4f471705cc52  CorrespondingSource/native_snapshots/sc_h_intel_native-e659e165.zip
418b34d5ff20848ce9ce111e0fc7e3bf649ea0b1da904a01655caeb4ce46c3d4  CorrespondingSource/native_snapshots/sc_h_nvenc_native-248e928f.zip
a71161a4315c4bcde2bf305842b591cff936bcb4e1eee1d5a787fd348cb4e6f1  CorrespondingSource/native_snapshots/sc_h_nvenc_p400-1fae1d9f.zip
56e291bba3044ce35c44f8c6f8501969fbc6e70f3990b6a6016aeb7de61015b7  CorrespondingSource/native_snapshots/sc_h_trackup_rotate-3cea2353.zip
0810541f66958c5a4ab3ee176e982dd296c7de9cdacca2402ed9eb94fbdc2c6d  CorrespondingSource/SportCamHUD-1.19.1-e459fe5-source.zip
0e94f813cb4798c31ec26492d68d934034e8a0b03f2391f7ac6cd4d2398988f1  CorrespondingSource/SportCamHUD-P10.59L3-ffmpeg-sources-repacked.zip
e0b04c4b43d7e6d67cb6710334fb513adf13ac860532f30e1d0ac4c231f232fb  CorrespondingSource/upstream/FFmpeg-n7.1.3.tar.gz
23affb17b8f7a46517a62b5e9fa637a8bc660acb5460bef9f130ee939df01ebb  CorrespondingSource/upstream/opencv-40738fb16ceddb5fb3fea747585f7ce6abb0605b.tar.gz
319712e131f336dd5d1e3d6131d20ec7c7e922b93038858ef015c58f634ab1ee  CorrespondingSource/upstream/opencv-python-93.tar.gz
51d9a7006ae61f623930cf1daf53e253d8db1e3626ce3da3bb43f378cebb42c8  CorrespondingSource/upstream/opencv_3rdparty-664c0098dcb47b361f20c1d6a518653c23f5f2b5.tar.gz
6ffd9835bb0dd2c56f061d62f1616bb1707cfc0202b80e3165d6be087f3965e2  CorrespondingSource/upstream/pyside-setup-everywhere-src-6.11.1.tar.xz
5a9a251b15dd1842f14ed413ec41834b46eabaf8055a10d7d7f8b2e76f4675f0  CorrespondingSource/upstream/pyside-upstream.sha256
252acef8c5ae68074d91cadba2ee4a83465051bbb970dd26e8f0daa0f3904e03  CorrespondingSource/upstream/qt-everywhere-src-6.11.1.tar.xz
66dfb95f70a605aca069c7c17e07bc4ad4eab547e2a72fa7fabb649e6ed76064  CorrespondingSource/upstream/qt-upstream.sha256
5684ee2f85fcdd916fb5723c835c5d8af98ec968fdb2e0fc3f86598d41e23381  CorrespondingSource/upstream/README.md
9b02c21057512b88835f3fc11ddcc06d3a5e77de0fdc82968624fce2b25c00f5  CorrespondingSource/upstream/SHA256SUMS.txt
d56cd7f18b2881afc30e2ca935ee898f55acdcd7541f380a6364674e26eca952  CorrespondingSource/upstream/telemetry-parser-d45ebf2afce85fa691838fd32b3da8ae2fcac773.tar.gz
3a830b45d03c0a6fece54e78a17a23e11de1be536c18bd025f89099f27583169  integrity.json
8ceb4b9ee5adedde47b31e975c1d90c73ad27b6b165a1dcd80c7c545eb65b903  LICENSE
eb856e5f25dda1a6f79012c6f4e77800ccce934e7d549416b930b4eed0a8c0ea  licenses/AMF/LICENSE.txt
dd92c3c2247c5651606fc23a5e2d6a1ebc5ace9a3e49cbde0e12f05ad1cb1ee5  licenses/dav1d/COPYING
28ecc96d495fa5ad48c76739a8f8d2c8980548d7a171585a6eb3f27a9ac8e4a2  licenses/FFmpeg/CREDITS
2e1d16c72fd74e12063776371da757322f8b77589386532f4fd8634bde7de1af  licenses/FFmpeg/LICENSE.md
8177f97513213526df2cf6184d8ff986c675afb514d4e68a404010521b880643  licenses/GPL-2.0.txt
8ceb4b9ee5adedde47b31e975c1d90c73ad27b6b165a1dcd80c7c545eb65b903  licenses/GPL-3.0.txt
246041b6ecf9bc32d718a62c57877c78b5eb397b6467e74ed7ae2626ab189c30  licenses/LGPL-2.1.txt
da7eabb7bafdf7d3ae5e9f223aa5bdc1eece45ac569dc21b3b037520b4464768  licenses/LGPL-3.0.txt
bf1cfac2e2792b6e1e995ce103d70796aecaf2ec7e4c5fe5474f7acec7b4a677  licenses/libvpl/LICENSE
85dde4fa5dd8c48f274873e998765760a306548387d598b320ceed15d80ed87f  licenses/MSVC_REDIST.txt
d53533af79624505d077c50413233f9eee27a6c64cf235ad2f8e876b04aec649  licenses/nv-codec-headers/LICENSE.txt
cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30  licenses/OpenCL/LICENSE
f32fb3b417a194167cfad068223fc975ba96c5960513a10f66a3c28720aec1df  licenses/Qt_FFmpeg_n7_1_3/LICENSE.BSD-2-Clause.txt
1f1b677d26ab73e159a55c3a914cf12d888e18a9d0d469fedab4aa6e5a48b1c0  licenses/Qt_FFmpeg_n7_1_3/LICENSE.BSD-Source-Code.txt
84c6ef3ea9e3254a54d0acf5d3e0c61ae011b8fef7dd6940591cf060e6380a8f  licenses/Qt_FFmpeg_n7_1_3/LICENSE.BSL-1.0.txt
7658542977bfdced9e1059a6c934ce4281de76d103b831007b825917dc62511a  licenses/Qt_FFmpeg_n7_1_3/LICENSE.IJG.txt
f2ec607f67bb0dd3053b49835b02110d5cd0f8eb6da3aac4dc0b142a6b299be9  licenses/Qt_FFmpeg_n7_1_3/LICENSE.ISC.txt
1ccf09bf2f598308df4bed9cd8e9657dc5cd0973d2800318f2e241486e2edf3f  licenses/Qt_FFmpeg_n7_1_3/LICENSE.LGPL-2.1-or-later.txt
b85dcd3e453d05982552c52b5fc9e0bdd6d23c6f8e844b984a88af32570b0cc0  licenses/Qt_FFmpeg_n7_1_3/LICENSE.MIT.txt
bfb1112d49db5b1daecdfef24bd7e2f3ea0bafb33aa67aa0ab51e2bf8407c03d  licenses/Qt_FFmpeg_n7_1_3/LICENSE.Zlib.txt
e51ed0fa86ff44b032a42ef9b8a8c3fc9ddc5fa1b2755bd0701a672860dd9c47  licenses/Qt_FFmpeg_n7_1_3/qt_attribution.json
989194ea8c08c0ff1f18d7721b2b0fdd643a45061b40cfb221b282ef18dba7fe  licenses/Qt_PySide6.txt
6da6c4945fd78b421967cfc4c2e21e67fee59caebe798633125cb45bc8814273  licenses/siphash24/LICENSE
fcb3c98d14f53d74bce80bf5eb99d03f02b6a2baa60b7224e1f02806c6a9074b  licenses/stb/LICENSE
32b1062f7da84967e7019d01ab805935caa7ab7321a7ced0e30ebe75e5df1670  licenses/x264/COPYING
d8afb1bcc7a2cfc603683b168d6987ef0a48e59e0da3693bf55c5d33b67e2b49  licenses/x265/COPYING
7637386b5f81e8a719ca336233149005e5fa28b5e6054ea7b67de49355b0ad40  licenses/zimg/COPYING
845efc77857d485d91fb3e0b884aaa929368c717ae8186b66fe1ed2495753243  licenses/zlib/LICENSE
eda4cb37998f48aaf97eb4ead33617de24f7a5cca4c13ec5bcb3b8ba16b4836a  LocalDev/SportCamHUD-1.19.1.0-x64.msix
bc5ca4be3425dc9e99adf35e638fc08de00d6e5b81235257db57ee283caff555  media.json
38b041ec8697c484a5364d277c0a01f804df5df39b90a66c6061692025cc7569  portable_manifest.json
13dd6b1a42cfbf4e33089bab285250497be7c6ce1e60888c9f6415531b004a34  provision.txt
5ccfab6bbd107e28374a4551bb1e325b3362a451aa824b40520c71d00e3935b9  PUBLISH_PLAN.md
5bb295521c529434b04f9adc30a9656d61fb7ecd269739cba672605761995149  README_REBUILD.md
8ec23f580ffc66cf4ba2f1def2a431d72f2503df4443e979913a041adc2e1d93  runtime-verified.txt
cd3d8e1cfc3078dcc859192017651dddc02c83e2b21a06e7abb31ea4f748775d  sc-h-d3d11-generic-p10-59l10b-8cd36776-corresponding-source.zip
8d2a223922f86752f8b0762d7abda42762185fa2056fb6c9029c6e579fcec67e  sc-h-d3d11-generic-win-x64.zip
54c8e9fc3b08ec77a142f28b194b2bc2db1cf6c4fe74d7fdea03e0efe12b6039  sfx_build_info.json
b2ff0d3a60d5b4b3fbfbc3554585ac13d75b5fe4be7224a8fb55aecb2cf58319  SOURCE_PROVENANCE_MANIFEST.json
5d07fa55914627d4e9326d88aee6441c8b1936280df7d8019f9d79a4bf370c32  SportCamHUD-1.19.1-win64.exe
4944db9dd56e8713812dd233c441a7165094fd43d17e5fdb1563a19fe236d556  SportCamHUD-1.19.1-win64.exe.sha256
872bca320d7da6a0d7e05823487776a868af5db3e815b153a15e36d20e0d48ef  SportCamHUD-1.19.1-win64.zip
49aa20cef35299efa6c867a87354774934b3179644c4a22924500808d5e8b5cb  SportCamHUD-1.19.1-win64.zip.sha256
e736c0de3f870c59cf41ba055420c5e1db0f01809ebb89f44a5b20cec20cc1e0  Store/AppxManifest.xml
ca9eeb1d8058391d19c2fe585405d74e3127c06457546ab2cd79ce893ae12cb5  Store/Assets/LargeTile.png
ca9eeb1d8058391d19c2fe585405d74e3127c06457546ab2cd79ce893ae12cb5  Store/Assets/LargeTile.scale-100.png
f784de20a8b7de9a7689d2171913a5ae4ab6a0459c6cf4a8ef3cecd169fb5cc8  Store/Assets/LargeTile.scale-200.png
9c5180413502a695e11a417137e35a2911115af1630ea3b752a02d1e5bafcf97  Store/Assets/Square150x150Logo.png
9c5180413502a695e11a417137e35a2911115af1630ea3b752a02d1e5bafcf97  Store/Assets/Square150x150Logo.scale-100.png
484acd2b79b96e2798a033c907b880e6af27911e8b2b7f5d015e0dfc37e0d0e2  Store/Assets/Square150x150Logo.scale-125.png
d610d48e0a1ff2b31dc5057a8d42be8671300538dd2d450224bd88a6f76bbfe9  Store/Assets/Square150x150Logo.scale-150.png
37eb4eb2808fa76f21abf17fe38b7553a648e4519dddf0d6894c3e0c80a25d23  Store/Assets/Square150x150Logo.scale-200.png
f099b3b82541fee24cd23cc200f9860d53cf9aeb4411280c1e434bcc8239e34a  Store/Assets/Square150x150Logo.scale-400.png
143b7c0208b4e430716ecdf3a5b9dcee8c8ead631e89a1a38b45631f6d910f6c  Store/Assets/Square44x44Logo.png
143b7c0208b4e430716ecdf3a5b9dcee8c8ead631e89a1a38b45631f6d910f6c  Store/Assets/Square44x44Logo.scale-100.png
970c472edcbe4ceae02d934258cf32b011f825e79459cc1511d8dc6268c1e8e6  Store/Assets/Square44x44Logo.scale-125.png
0db3f5d107e2632f4c5f441c6a3276a80512df63f194a7f319ef1d25d7e91d9b  Store/Assets/Square44x44Logo.scale-150.png
733bf9bf1a7d3ff1be0d2846070ddf1c0dbcaa5071dbd25f7e1a3853f65e9357  Store/Assets/Square44x44Logo.scale-200.png
416ea5dbec9f8b78d8ad37ef7a444fdcf9750019e4fd2f85d479069035a62557  Store/Assets/Square44x44Logo.scale-400.png
5445cdbab894d56aaa21a240e0770c20cb0c0dc7d5fbad581a090d3fb3bb04ef  Store/Assets/Square44x44Logo.targetsize-16.png
d4542fb949efeef23eaa1b462ed197616560e50f064450755fcb7299567e9663  Store/Assets/Square44x44Logo.targetsize-16_altform-unplated.png
a246bf7789f7a2a0c038fd715952541cd79f9fc1277d8147e45e572e00ff9dd4  Store/Assets/Square44x44Logo.targetsize-24.png
3c5259423cb19bf3eedc3fdc1a7793be2e8f934d86c80d5fd6c228f868b70fc0  Store/Assets/Square44x44Logo.targetsize-24_altform-unplated.png
c5cf08b6e25ae0d4876f9c24c4e25b9db6457c509f7414cf9a70fd0b690d7abb  Store/Assets/Square44x44Logo.targetsize-256.png
11efd656bd5e0fd75e6bfb0faa26e9af82c001e9f92da75db23d58981f63d914  Store/Assets/Square44x44Logo.targetsize-256_altform-unplated.png
33c4c39d0e9f40c499b881f9e603efee6237a1725c3586ee26b099750ec97542  Store/Assets/Square44x44Logo.targetsize-32.png
0840fbf3c69e039cd887c31f792938cfdbfb03fa338ff43d1ba0b5675af6bcf3  Store/Assets/Square44x44Logo.targetsize-32_altform-unplated.png
bae83b85eaaf23226d6f3941eb031fc006d0d56776e5ccc7f2cf294e6f537058  Store/Assets/Square44x44Logo.targetsize-48.png
da1d575228a225bc2bacfc46fd135ec170321a0b015c3c68a0b75e9a5ffbfa9c  Store/Assets/Square44x44Logo.targetsize-48_altform-unplated.png
4da61973ac394b1aa385b90f5ecbe6026d18609de4066c2fc6b688fce7f0a398  Store/Assets/StoreLogo.png
4da61973ac394b1aa385b90f5ecbe6026d18609de4066c2fc6b688fce7f0a398  Store/Assets/StoreLogo.scale-100.png
0c8319bb257a6fd29126c225253f705d5f54bf5ed80d6bec6cefd705663ba51a  Store/Assets/StoreLogo.scale-125.png
46d893a2ece6412930d2848700a79a93321051c50d245c0c8471d5eaa6cc3a0d  Store/Assets/StoreLogo.scale-150.png
faa453229c50eaed873218165d539b622c5fbb4859ccc8bdc59a28e083b4045a  Store/Assets/StoreLogo.scale-200.png
911970868fa2827c1bb8a5f5b4e6a155e2a658f2ee60e08b4a3f003cfd57c390  Store/Assets/StoreLogo.scale-400.png
b6f64d5fc46c8a3cc1661523877e2de5bdea12f7a8bbb3b876bf91a0191f2fe3  Store/Assets/Wide310x150Logo.png
b6f64d5fc46c8a3cc1661523877e2de5bdea12f7a8bbb3b876bf91a0191f2fe3  Store/Assets/Wide310x150Logo.scale-100.png
a8c094e041801154d03b1d6e1df203e9a1546398b9b04b444305fbdcf61382d1  Store/Assets/Wide310x150Logo.scale-125.png
616f5aa3cea7198d18db3d8723a029980b83812322956a51909346064e285c4b  Store/Assets/Wide310x150Logo.scale-150.png
2707022a697eb0742f1f4371e82a7dc17e305006af358b79923ed7e8d9f961ad  Store/Assets/Wide310x150Logo.scale-200.png
bb8449451e320e33d122559bfdfdaf873f59375aba54ae63231351a686d3d4c0  Store/Assets/Wide310x150Logo.scale-400.png
e6e19393d1ebf9e3586dfbb051a0fbfab3bf961dce9ba339a69079535f03da4d  Store/PARTNER_CENTER.md
6aa2ea9b953a943df72e7b98d98635c74aafe0dbc653956749767a86019eec2b  Store/portable_manifest.json
2d29e3a3416a6d04a598666e18d6fbea4ae3f80a313eb4a7d3fe58e146d8a04c  Store/PRIVACY_PL_EN.md
3b44e3c3b8cd7dd915c7a4e2a23866fd09d43bf7bc3cb443be67d65e3e68c7fb  Store/Screenshots/01_load_capabilities_dark_en.png
49ce5c26f7da08efd4b14c51aee9ba233cc8f58954175ee74b6305ed58b62cd3  Store/Screenshots/02_export_hud_preview_dark_en.png
cb746d928393817e037fa42163ec9c718cec0fae608654f773a6a912b093a896  Store/Screenshots/03_settings_store_dark_en.png
814cf7a057741a9fd7de2b132d65402427937f6e7f922d7ddacb2342bfd76246  Store/Screenshots/04_settings_store_light_pl.png
5acef320bbc27f6302adc770fc36e4aab52caaac197d013fc3d31ed3c03e1b71  Store/Screenshots/05_1191_LocalDev_PL.png
c3e060d4f22477a58e42dbfb72fe3bad92be3a9a29db5556577255d52b7b64ee  Store/SportCamHUD-1.19.1.0-x64.msix
7df2831f1ce2a5d3213ee30a40b43339293f5123665514b6f14390a8b5552af2  Store/STORE_LISTING_PL_EN.md
592744cd2c9538a3eb7b171e49227fdf40c2846f17dafd2fe4c7fc246bcc1c13  THIRD_PARTY_NOTICES.txt
~~~
