# NVIDIA D3D11 — zgodność licznika

Status BLOCKED / NOT TESTED. Użytkownik dostarczył aktualizację: gotowy MP4 ma pełną skalę 0–50 km/h przy 42,5 km/h; wcześniejszy przypadek 36,8 km/h jest niepotwierdzony. Nie zmieniono geometrii, renderera ani DLL. Nie badano tych samych klatek podglądu i gotowych MP4 Generic/Native; nie ma podstaw twierdzić, że wystąpiła regresja ani że jej nie ma. Przyczyna: NOT PROVEN. Test porównawczy kilku prędkości, finalny MP4 oraz regresja RTX: NOT TESTED.

Git: Generic a108a75, feature/generic-d3d11-p2f-workers (odczyt jawnego git-dir na S:); Native S:/SportCamHUD, nvidia/p400-route-culling, 3fa4f15, liczne wcześniejsze niezacommitowane zmiany. Kod Native nie zmieniony, commit brak. Diagnostyczny Generic 300 klatek: K:/SportCamHUD_RTX_diag_300/; obraz licznika nie został oceniony jako dowód zgodności.
