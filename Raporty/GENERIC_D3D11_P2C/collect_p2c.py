import json, re, shutil, hashlib, glob, os
from pathlib import Path
SRC = Path(r"D:\SCH_GENERIC_P2C"); DST = Path(r"C:\_DEV\SportCamHUD-generic-p2c\Raporty\GENERIC_D3D11_P2C")
KEEP_FRAMES = ("test2", "long", "audit")
PAT = re.compile(r"^\[(GENERIC D3D11|REAL EXPORT\]|RenderCancel|SUPERVISE\] (pid|exit)|AB\] (\d|skip)|KILL)|Traceback|ERROR|Error|BufferError|HUD workers|PROC\]")
n = 0
for f in SRC.rglob("*"):
    if not f.is_file() or f.suffix in (".mp4", ".hevc", ".rgba", ".png") or f.name == "events.jsonl":
        continue
    rel = f.relative_to(SRC); top = rel.parts[0]
    out = DST / rel
    if rel.parts[0] == "hud_dump":
        continue
    if f.name == "pipeline_audit.json":
        a = json.loads(f.read_text(encoding="utf-8")); a.pop("lifecycle_ms_from_run_start", None)
        out = out.with_name("pipeline_audit_summary.json")
        out.parent.mkdir(parents=True, exist_ok=True); out.write_text(json.dumps(a, indent=1), encoding="utf-8"); n += 1; continue
    if f.name == "pipeline_audit.csv" and top not in ("audit",):
        continue
    if f.name == "frames.csv" and top not in KEEP_FRAMES:
        continue
    if f.suffix in (".json", ".csv", ".py", ".sh"):
        out.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(f, out); n += 1
    elif f.suffix == ".log":
        text = f.read_text(encoding="utf-8", errors="replace").splitlines()
        if f.name.endswith("_runner.log") or f.name == "stages_done.log":
            lines = [l for l in text if "[SUPERVISE] {" not in l and "PROGRESS]" not in l]
        else:
            lines = [l for l in text if PAT.search(l) and "PROGRESS]" not in l and "[SUPERVISE] {" not in l]
        out = out.with_name(f.stem + "_extract.log")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("\n".join(l[:1500] for l in lines) + "\n", encoding="utf-8"); n += 1
# HUD dump hashes
hashes = {}
for fp in sorted(glob.glob(str(SRC / "hud_dump" / "w*" / "*.rgba"))):
    p = Path(fp); hashes.setdefault(p.name, {})[p.parent.name] = hashlib.sha256(p.read_bytes()).hexdigest()
(DST / "hud_dump_sha256.json").parent.mkdir(parents=True, exist_ok=True)
(DST / "hud_dump_sha256.json").write_text(json.dumps(hashes, indent=1), encoding="utf-8")
print(n, "files")
