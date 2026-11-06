import subprocess, json, sys, re
from pathlib import Path
FF = r"C:\_DEV\SportCamHUD-generic-p2c\runtime\common\ffmpeg\ffmpeg.exe"
def h(mp4, sel):
    r = subprocess.run([FF, "-v", "error", "-i", str(mp4), "-map", sel, "-c", "copy", "-f", "hash", "-hash", "md5", "-"],
                       capture_output=True, text=True)
    return r.stdout.strip().replace("MD5=", "")[:12]
out = {}
for d in sorted(Path(r"D:\SCH_GENERIC_P2C").glob("*/*/export.mp4")):
    key = f"{d.parent.parent.name}/{d.parent.name}"
    out[key] = {"video_md5": h(d, "0:v:0"), "audio_md5": h(d, "0:a:0")}
    print(key, out[key], flush=True)
Path(r"D:\SCH_GENERIC_P2C\md5_all.json").write_text(json.dumps(out, indent=1))
