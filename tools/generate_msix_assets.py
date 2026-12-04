"""Generate Microsoft Store MSIX visual assets from assets/SportCam.ico (P10.58A)."""

from __future__ import annotations

import argparse
from pathlib import Path
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ICO = REPO_ROOT / "assets" / "SportCam.ico"
DEFAULT_OUT = REPO_ROOT / "packaging" / "microsoft_store" / "Assets"


def _load_master_rgba(ico_path: Path) -> Image.Image:
    im = Image.open(ico_path)
    best = None
    best_area = -1
    for sz in im.info.get("sizes") or [im.size]:
        im.size = sz
        cand = im.copy().convert("RGBA")
        area = cand.width * cand.height
        if area > best_area:
            best = cand
            best_area = area
    if best is None:
        best = im.convert("RGBA")
    return best


def _render_padded(master: Image.Image, width: int, height: int, fill_ratio: float = 0.72) -> Image.Image:
    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    icon_dim = max(1, int(round(min(width, height) * fill_ratio)))
    resized = master.resize((icon_dim, icon_dim), Image.Resampling.LANCZOS)
    ox = (width - icon_dim) // 2
    oy = (height - icon_dim) // 2
    canvas.paste(resized, (ox, oy), resized)
    return canvas


def generate_assets(ico_path: Path = DEFAULT_ICO, out_dir: Path = DEFAULT_OUT) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    master = _load_master_rgba(ico_path)
    written: list[Path] = []

    def save(name: str, w: int, h: int, fill_ratio: float) -> None:
        p = out_dir / name
        _render_padded(master, w, h, fill_ratio=fill_ratio).save(p, "PNG")
        written.append(p)

    # StoreLogo (50x50 base + scales)
    save("StoreLogo.png", 50, 50, 0.88)
    for scale, px in ((100, 50), (125, 63), (150, 75), (200, 100), (400, 200)):
        save(f"StoreLogo.scale-{scale}.png", px, px, 0.88)

    # Square44x44Logo (44x44 base + scales + targetsize + altform-unplated)
    save("Square44x44Logo.png", 44, 44, 0.86)
    for scale, px in ((100, 44), (125, 55), (150, 66), (200, 88), (400, 176)):
        save(f"Square44x44Logo.scale-{scale}.png", px, px, 0.86)
    for ts in (16, 24, 32, 48, 256):
        save(f"Square44x44Logo.targetsize-{ts}.png", ts, ts, 0.88)
        save(f"Square44x44Logo.targetsize-{ts}_altform-unplated.png", ts, ts, 0.94)

    # Square150x150Logo (Medium tile)
    save("Square150x150Logo.png", 150, 150, 0.66)
    for scale, px in ((100, 150), (125, 188), (150, 225), (200, 300), (400, 600)):
        save(f"Square150x150Logo.scale-{scale}.png", px, px, 0.66)

    # Wide310x150Logo (Wide tile)
    save("Wide310x150Logo.png", 310, 150, 0.66)
    for scale, w, h in ((100, 310, 150), (125, 388, 188), (150, 465, 225), (200, 620, 300), (400, 1240, 600)):
        save(f"Wide310x150Logo.scale-{scale}.png", w, h, 0.66)

    # LargeTile (310x310)
    save("LargeTile.png", 310, 310, 0.64)
    for scale, px in ((100, 310), (200, 620)):
        save(f"LargeTile.scale-{scale}.png", px, px, 0.64)

    # Partner Center listing high-res icon
    save("StoreListing_300x300.png", 300, 300, 0.88)

    return written


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ico", type=Path, default=DEFAULT_ICO)
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()
    files = generate_assets(args.ico, args.out_dir)
    print(f"Generated {len(files)} Store asset PNGs in {args.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
