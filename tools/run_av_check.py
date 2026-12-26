"""Exports the check clips of tools/multiclip_av_check.py with one encoder and measures frames, sound and HUD.

  <package>\\python\\python.exe -s -B run_av_check.py --app <package> --encoder nv [--backend native_d3d11] [--cases three,eight]

encoder: nv | amd | intel | generic | cpu (as in the "Render" tab)
backend: NVIDIA only: native_d3d11 (default) or legacy_cuda
clips:   folder with cases.json; default: "klipy" next to this file, made once with
         multiclip_av_check.py make klipy --ffmpeg <package>\\runtime\\common\\ffmpeg\\ffmpeg.exe
Results: <work>/results.json and one line per case.  Exit code 0: no case failed.
  PASS   every frame, the sound and the HUD time are right
  LIMIT  AMD Native refused a film whose source has no sound for more than two AAC packets (a known limit): no file
         may be left behind, and the case does not count as passed
The user's profile, map cache and Windows credentials are not used: everything goes to --work (default: wynik_<encoder>).
"""
import argparse
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
AMD_REFUSAL = "The source audio does not cover this range; re-encoding is forbidden"


def hud_layout(app: Path) -> dict:
    """The layout of the package with nothing but a clock on the left and the ISO value on the right, both at the top.

    CUDA/Legacy gives the clock a fixed fifth of the picture and cuts off a wider one, so the clock stays narrower."""
    layout = json.loads((app / "def_layout.json").read_text(encoding="utf-8-sig"))
    for indicator in layout["indicators"].values():
        if isinstance(indicator, dict):
            indicator["enabled"] = False
    layout["indicators"]["time_display"].update(
        enabled=True, x=2.0, y=2.0, size=1.0, time_font_size=7.0, icon="none", show_time=True, show_time_label=False,
        show_date=False, show_elapsed=False, show_avg_speed=False, time_color="#FFFFFF")
    layout["indicators"]["iso_text"].update(
        enabled=True, x=58.0, y=2.0, form="text", size=12.0, font_size=12.0, decimals=0, icon="none", show_label=False, label="",
        unit="", source="gpmf", outline_width=0, text_color="#FFFFFF", rotation="0", text_offset_x=0.0, text_offset_y=0.0)
    layout["custom_texts"] = []
    return layout


def run_case(args: argparse.Namespace, app: Path, work: Path, case: str, spec: dict) -> dict:
    encoder, home = args.encoder, work / "profile" / case
    env = dict(os.environ, PROBE_ROOT=str(app), PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8",
               SC_H_CREDENTIAL_STORE_MOCK="1", QT_QPA_PLATFORM="offscreen")
    for key, name in dict(USERPROFILE="home", HOME="home", APPDATA="appdata", LOCALAPPDATA="localappdata", TEMP="temp", TMP="temp",
                          SC_H_TILE_CACHE_DIR="tiles", SC_H_CACHE_ROOT="cache").items():
        (home / name).mkdir(parents=True, exist_ok=True)
        env[key] = str(home / name)
    movie, log, result = work / f"{case}.mp4", work / f"{case}.log", work / f"{case}_check.json"
    for old in (movie, result):             # a file of an earlier run must not pass for a new one
        old.unlink(missing_ok=True)
    python = app / "python" / "python.exe"
    fps = 30000 / 1001                      # the probe takes the cuts in seconds of the joined film
    command = [str(python), "-s", "-B", str(HERE / "cut_export_probe.py"), "direct", encoder, str(movie), str(work / f"{case}_probe.json"),
               json.dumps([[a / fps, b / fps] for a, b in spec["cuts"]]), *(str(args.clips / c) for c in spec["clips"]),
               "--userdata", str(home), "--timeout", str(args.timeout)]
    if encoder == "nv":
        command += ["--combo", f"cmb_nvidia_backend={args.backend}"]
    if spec.get("hud"):
        command += ["--layout-file", str(work / "hud_layout.json")]
    started = time.monotonic()
    with open(log, "wb") as out:
        try:
            code = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, env=env, timeout=args.timeout + 120).returncode
        except subprocess.TimeoutExpired:
            code = "timeout"
    data = dict(ok=False, error="no output file")
    if movie.is_file():
        check = subprocess.run([str(python), "-s", "-B", str(HERE / "multiclip_av_check.py"), "verify", str(args.clips), case, str(movie),
                                "--ffmpeg", str(app / "runtime/common/ffmpeg/ffmpeg.exe"), "--json", str(result),
                                # AMD Native copies whole AAC packets: up to half a packet (10.7 ms) per clip, not growing
                                "--max-offset-ms", "12" if encoder == "amd" else "10"],
                               capture_output=True, env=env, stdin=subprocess.DEVNULL)
        data = json.loads(result.read_text(encoding="utf-8")) if result.is_file() else dict(ok=False, error=check.stderr.decode(errors="replace")[-400:])
    data["film_ok"] = bool(data.get("ok"))  # the film itself, whatever the application says about it
    refused = encoder == "amd" and not movie.exists() and AMD_REFUSAL in log.read_text(encoding="utf-8", errors="replace")
    data.update(case=case, export_code=code, export_s=round(time.monotonic() - started, 1), movie=movie.name, ok=data["film_ok"] and code == 0)
    data["status"] = "PASS" if data["ok"] else "LIMIT" if refused else "FAIL"
    note = data.get("error", "") if not data["film_ok"] else "" if code == 0 else f"the film is right, but the export ended with {code}"
    hud = f"hud wrong {data['hud_wrong']}/{data['hud_frames']}, of another picture {data['hud_of_other_picture']}  " if "hud_wrong" in data else ""
    print(f"{data['status']:5} {case:18} frames {data.get('frames')}/{data.get('expected')} wrong {data.get('wrong')}  "
          f"sound per clip [ms] {data.get('offset_ms_by_clip')}  missing {data.get('bursts_missing')}  {hud}{data['export_s']} s  {note}", flush=True)
    return data


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--app", required=True, type=Path)
    ap.add_argument("--encoder", required=True, choices=("nv", "amd", "intel", "generic", "cpu"))
    ap.add_argument("--backend", default="native_d3d11", choices=("native_d3d11", "legacy_cuda"))
    ap.add_argument("--cases", default="", help="comma separated, default: all")
    ap.add_argument("--clips", type=Path, default=HERE / "klipy")
    ap.add_argument("--work", type=Path)
    ap.add_argument("--jobs", type=int, default=1, help="exports at the same time (default 1; keep 1 for nv, "
                    "whose exports from one program folder share a diagnostic file)")
    ap.add_argument("--timeout", type=int, default=300)
    args = ap.parse_args()
    args.clips = args.clips.resolve()
    cases = json.loads((args.clips / "cases.json").read_text(encoding="utf-8"))["cases"]
    wanted = [c for c in args.cases.split(",") if c] or list(cases)
    if unknown := set(wanted) - set(cases):
        ap.error(f"unknown case {sorted(unknown)}; known: {', '.join(cases)}")
    work = args.work or Path(f"wynik_{args.encoder}")
    work.mkdir(parents=True, exist_ok=True)     # first: a parent that another run makes meanwhile turns resolve() into \\?\K:\...
    work = work.resolve()
    app = args.app.resolve()
    (work / "hud_layout.json").write_text(json.dumps(hud_layout(app)), encoding="utf-8")
    with ThreadPoolExecutor(max(1, args.jobs)) as pool:
        results = list(pool.map(lambda c: run_case(args, app, work, c, cases[c]), wanted))
    (work / "results.json").write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")
    count = {s: sum(r["status"] == s for r in results) for s in ("PASS", "LIMIT", "FAIL")}
    print(f"TOTAL: {count['PASS']}/{len(results)} PASS, {count['LIMIT']} LIMIT, {count['FAIL']} FAIL   {work / 'results.json'}")
    return 1 if count["FAIL"] else 0


if __name__ == "__main__":
    sys.exit(main())
