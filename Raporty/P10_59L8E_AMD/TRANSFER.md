# Transfer P10.59L8e -> AMD

- Patch: `Raporty/P10_59L8E_AMD/L8e.patch` (git format-patch -1 --stdout)
- SHA-256 patcha: `b153354ec41f562f56a53284602daaeec9e48b1eaf1a538d93fe201ab835e5cf`
- Commit bazowy: `f8bd4b40c5677b194d705d83116d35d6c0a7340b`
- Commit poprawki (DELLUCK): `21d38a88b65b13a9c62d737614b29c1b3b7feb5d`
- Hash drzewa commita poprawki: `8cd94ab23b8e0d6cbe59f9e39a1da174d86dfde8`
- Zakres: tylko `tests/test_nvidia_qp_stats.py` (+8/-2)

Zastosowanie na AMD (HEAD = f8bd4b40):
`git apply --check L8e.patch` -> `git am L8e.patch` (lub apply + commit), potem porownaj `git rev-parse HEAD^{tree}` z `8cd94ab23b8e0d6cbe59f9e39a1da174d86dfde8`.