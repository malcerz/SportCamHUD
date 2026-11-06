"""P1 RTX HUD D2D reproducibility harness (NVIDIA Native D3D11).

Production controller/provider/exporter path, as tools/rtx_hud_matrix.py, but for the user's
GX010427 + FIT with the user's def_layout.json (read-only, deep-copied) and with system telemetry
sampled during every export: NVML (clocks, P-state, temperature, power/limit, GPU/ENC/DEC
utilisation, clock-event reasons, other GPU processes), PDH (CPU performance/frequency/utility,
per-process GPU engine use), psutil (process CPU, handles, private bytes, top CPU processes).

Variants (all with the SAME source, FIT, preset copy, bitrate, preview and frame count):
  A full HUD                         (provider prepared with compass -> hybrid computed)
  B full HUD without track_map       (same provider as A)
  C full HUD without compass         (same provider as A: hybrid model unchanged)
  D full HUD with compass, hybrid OFF (provider prepared with compass disabled -> no hybrid)
  E full HUD without the Garmin battery segment bar (same provider as A)
  F empty HUD                        (same provider as A)

Usage:
  python tools/rtx_hud_d2d_repro.py --prepare --work DIR
  python tools/rtx_hud_d2d_repro.py --work DIR --tag P --sequence ABACADAEAFA,AFAEADACABA
Env passthrough (diagnostic DLL): TELEM_NVENC_DLL_OVERRIDE, TELEM_NVIDIA_DIAG_SKIP, --timing.
"""
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
import argparse
import copy
import ctypes
import hashlib
import json
import os
import pickle
import shutil
import subprocess
import threading
import time
import traceback

VIDEO = r"K:\GoPro\2026-11-05\GX010427.MP4"
FIT = r"K:\GoPro\2026-11-05\2026-11-05_14-52-37.fit"
LAYOUT = ROOT / "def_layout.json"


# --------------------------------------------------------------------------- sampling
class Nvml:
    class Util(ctypes.Structure):
        _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]

    class ProcInfo(ctypes.Structure):
        _fields_ = [("pid", ctypes.c_uint), ("used", ctypes.c_ulonglong), ("gi", ctypes.c_uint), ("ci", ctypes.c_uint)]

    def __init__(self):
        self.lib = ctypes.WinDLL("nvml.dll")
        assert self.lib.nvmlInit_v2() == 0
        self.h = ctypes.c_void_p()
        assert self.lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(self.h)) == 0
        self.limit_mw = self._u("nvmlDeviceGetEnforcedPowerLimit")

    def _u(self, fn, *args):
        v = ctypes.c_uint()
        rc = getattr(self.lib, fn)(self.h, *args, ctypes.byref(v))
        return int(v.value) if rc == 0 else None

    def sample(self):
        L, h = self.lib, self.h
        r = {"t": time.perf_counter()}
        for name, typ in (("gr_mhz", 0), ("sm_mhz", 1), ("mem_mhz", 2), ("video_mhz", 3)):
            v = ctypes.c_uint()
            r[name] = int(v.value) if L.nvmlDeviceGetClockInfo(h, typ, ctypes.byref(v)) == 0 else None
        ps = ctypes.c_int()
        r["pstate"] = int(ps.value) if L.nvmlDeviceGetPerformanceState(h, ctypes.byref(ps)) == 0 else None
        t = ctypes.c_uint()
        r["temp_c"] = int(t.value) if L.nvmlDeviceGetTemperature(h, 0, ctypes.byref(t)) == 0 else None
        p = ctypes.c_uint()
        r["power_w"] = p.value / 1000.0 if L.nvmlDeviceGetPowerUsage(h, ctypes.byref(p)) == 0 else None
        u = self.Util()
        if L.nvmlDeviceGetUtilizationRates(h, ctypes.byref(u)) == 0:
            r["gpu_util"], r["mem_util"] = int(u.gpu), int(u.memory)
        for name, fn in (("enc_util", "nvmlDeviceGetEncoderUtilization"), ("dec_util", "nvmlDeviceGetDecoderUtilization")):
            v, per = ctypes.c_uint(), ctypes.c_uint()
            r[name] = int(v.value) if getattr(L, fn)(h, ctypes.byref(v), ctypes.byref(per)) == 0 else None
        reasons = ctypes.c_ulonglong()
        if L.nvmlDeviceGetCurrentClocksThrottleReasons(h, ctypes.byref(reasons)) == 0:
            r["clk_reasons"] = int(reasons.value)
        return r

    def gpu_processes(self):
        out = {}
        for fn in ("nvmlDeviceGetGraphicsRunningProcesses_v3", "nvmlDeviceGetComputeRunningProcesses_v3"):
            try:
                f = getattr(self.lib, fn)
            except AttributeError:
                continue
            n = ctypes.c_uint(64)
            arr = (self.ProcInfo * 64)()
            if f(self.h, ctypes.byref(n), arr) == 0:
                for i in range(n.value):
                    out[int(arr[i].pid)] = int(arr[i].used)
        return out


class Sampler:
    def __init__(self, nvml, pdh):
        import psutil
        self.psutil = psutil
        self.nvml, self.pdh = nvml, pdh
        self.proc = psutil.Process()
        self.nv_rows, self.sys_rows, self.top_rows = [], [], []
        self.stop_event = threading.Event()
        self.threads = [threading.Thread(target=self._nv, daemon=True), threading.Thread(target=self._sys, daemon=True)]
        self.core_counter = getattr(pdh, "_core_counter", None)
        if pdh is not None and self.core_counter is None:
            import pdh_sampler
            from ctypes import wintypes
            h = wintypes.HANDLE()
            if pdh_sampler.pdh.PdhAddEnglishCounterW(pdh.query, r"\Processor Information(*)\% Processor Performance", 0, ctypes.byref(h)) == 0:
                self.core_counter = h
                pdh._core_counter = h
                pdh_sampler.pdh.PdhCollectQueryData(pdh.query)

    def _nv(self):
        while not self.stop_event.is_set():
            try:
                self.nv_rows.append(self.nvml.sample())
            except Exception:
                pass
            self.stop_event.wait(0.1)

    def _sys(self):
        psutil, me = self.psutil, os.getpid()
        self.proc.cpu_percent(None)
        procs = {}
        last_top = 0.0
        while not self.stop_event.is_set():
            self.stop_event.wait(0.5)
            row = {"t": time.perf_counter()}
            try:
                row["proc_cpu_pct"] = self.proc.cpu_percent(None)
                mi = self.proc.memory_info()
                row["private_mb"] = getattr(mi, "private", mi.rss) / 2**20
                row["handles"] = self.proc.num_handles()
                row["threads"] = self.proc.num_threads()
            except Exception:
                pass
            if self.pdh is not None:
                try:
                    s = self.pdh.sample()
                    for k in ("cpu_perf", "cpu_freq", "cpu_util", "d3", "enc", "dec", "codec", "copy", "comp"):
                        row[k] = s.get(k)
                    # per-process 3D engine utilisation (other GPU users)
                    other = {}
                    for name, v in self.pdh._array(self.pdh.counters["engine"]):
                        if v <= 0.5 or "pid_" not in name:
                            continue
                        pid = int(name.split("pid_")[1].split("_")[0])
                        if pid != me:
                            other[pid] = other.get(pid, 0.0) + v
                    row["gpu_other_pct"] = sum(other.values())
                    if getattr(self, "core_counter", None) is not None:
                        row["core_perf"] = {n: round(v, 1) for n, v in self.pdh._array(self.core_counter)}
                    row["gpu_other"] = {str(k): round(v, 1) for k, v in sorted(other.items(), key=lambda x: -x[1])[:4]}
                except Exception as exc:
                    row["pdh_error"] = str(exc)
            self.sys_rows.append(row)
            if time.perf_counter() - last_top > 3.0:
                last_top = time.perf_counter()
                tops = []
                for p in psutil.process_iter(["name"]):
                    try:
                        if p.pid in (0, me):
                            continue
                        if p.pid not in procs:
                            procs[p.pid] = p
                            p.cpu_percent(None)
                            continue
                        c = procs[p.pid].cpu_percent(None)
                        if c >= 2.0:
                            tops.append((round(c, 1), p.info["name"], p.pid))
                    except Exception:
                        pass
                self.top_rows.append({"t": time.perf_counter(), "top": sorted(tops, reverse=True)[:6]})

    def start(self):
        for t in self.threads:
            t.start()

    def stop(self):
        self.stop_event.set()
        for t in self.threads:
            t.join()
        return summarize(self.nv_rows, self.sys_rows, self.top_rows)


def _stats(vals):
    vals = sorted(v for v in vals if v is not None)
    if not vals:
        return None
    n = len(vals)
    return {"mean": sum(vals) / n, "median": vals[n // 2], "min": vals[0], "max": vals[-1], "n": n}


def summarize(nv, sysr, tops):
    out = {}
    for k in ("gr_mhz", "sm_mhz", "mem_mhz", "video_mhz", "pstate", "temp_c", "power_w", "gpu_util", "mem_util", "enc_util", "dec_util"):
        out[k] = _stats([r.get(k) for r in nv])
    reasons = {}
    for r in nv:
        reasons[str(r.get("clk_reasons"))] = reasons.get(str(r.get("clk_reasons")), 0) + 1
    out["clk_reasons_hist"] = reasons
    for k in ("proc_cpu_pct", "private_mb", "handles", "threads", "cpu_perf", "cpu_freq", "cpu_util", "d3", "enc", "dec", "codec", "gpu_other_pct"):
        out[k] = _stats([r.get(k) for r in sysr])
    agg = {}
    for row in tops:
        for c, name, pid in row["top"]:
            agg.setdefault(name, []).append(c)
    out["top_cpu_other"] = sorted(((n, round(sum(v) / max(1, len(tops)), 1), round(max(v), 1)) for n, v in agg.items()),
                                  key=lambda x: -x[1])[:8]
    others = {}
    for r in sysr:
        for pid, v in (r.get("gpu_other") or {}).items():
            others[pid] = max(others.get(pid, 0.0), v)
    out["gpu_other_peak_by_pid"] = others
    cores = {}
    for r in sysr:
        for n, v in (r.get("core_perf") or {}).items():
            cores.setdefault(n, []).append(v)
    out["core_perf_median"] = {n: sorted(v)[len(v) // 2] for n, v in cores.items()}
    return out


# --------------------------------------------------------------------------- preparation
def pump(app, predicate, seconds=600):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return
        time.sleep(0.02)
    raise TimeoutError("Preparation timeout")


def prepare(work: Path):
    from PySide6.QtWidgets import QApplication
    from src.gui.qt.controller import AppController
    from src.gui.qt.main_window import MainWindow
    from src.indicators.availability import compute_indicator_availability
    base = json.loads(LAYOUT.read_text(encoding="utf-8-sig"))
    layout_sha = hashlib.sha256(LAYOUT.read_bytes()).hexdigest()
    app = QApplication.instance() or QApplication([])
    ctrl = AppController()
    win = MainWindow()
    win.set_controller(ctrl)
    t0 = time.perf_counter()
    ctrl._on_files_selected([VIDEO], "", FIT)
    pump(app, lambda: ctrl.export_readiness_state()[0] == "ready")
    providers = {}
    for name, mutate in (("hyb", lambda L: None),
                         ("nohyb", lambda L: L["indicators"]["compass"].__setitem__("enabled", False))):
        lay = copy.deepcopy(base)
        mutate(lay)
        ctrl.layout = lay
        ctrl.layout_mgr.layout = ctrl.layout
        ctrl._commit_indicator_set_change(f"d2d_repro_{name}")
        time.sleep(0.5)
        pump(app, lambda: ctrl.export_readiness_state()[0] == "ready")
        prov = ctrl._prepared_hud_export_provider or ctrl._prepared_hud_provider
        states = Path(prov.native_states_path)
        dst = work / f"nvidia_states_{name}.bin"
        shutil.copy2(states, dst)
        prov.native_states_path = str(dst)
        with (work / f"provider_{name}.pickle").open("wb") as f:
            pickle.dump(prov, f)
        providers[name] = prov
        hyb = getattr(ctrl.telemetry, "_compass_hybrid_result", None)
        print("PREPARED", name, "frames", prov.frames, "fps", prov.fps, "hybrid_samples",
              len(getattr(hyb, "samples", []) or []) if hyb is not None else None, flush=True)
    variants = {"A": copy.deepcopy(base)}
    variants["B"] = copy.deepcopy(base); variants["B"]["indicators"]["track_map"]["enabled"] = False
    variants["C"] = copy.deepcopy(base); variants["C"]["indicators"]["compass"]["enabled"] = False
    variants["D"] = copy.deepcopy(base)
    variants["E"] = copy.deepcopy(base); variants["E"]["indicators"]["fit_garmin_battery_percent_text"]["enabled"] = False
    variants["F"] = dict(copy.deepcopy(base), indicators={})
    for layout in variants.values():
        av = compute_indicator_availability(layout, telemetry=ctrl.telemetry)
        layout["_indicator_availability"] = {k: v[0] for k, v in av.items()}
    meta = {"video": VIDEO, "fit": FIT, "layout": str(LAYOUT), "layout_sha256": layout_sha,
            "prepare_s": time.perf_counter() - t0, "provider_for": {"A": "hyb", "B": "hyb", "C": "hyb", "D": "nohyb", "E": "hyb", "F": "hyb"}}
    (work / "variants.json").write_text(json.dumps(variants, indent=1), encoding="utf-8")
    (work / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    assert hashlib.sha256(LAYOUT.read_bytes()).hexdigest() == layout_sha, "def_layout.json changed!"
    return providers, variants, meta


def prepare_maps(provider, layout, frames):
    from src.project_preparation import MapConsumer, map_requirements, ProjectMapPreparation
    from datetime import timedelta
    start = provider.frame(0)["target_dt"]
    reqs = map_requirements(layout, provider.cache.static.gps_track, [MapConsumer("nvidia", 3840, "nvidia")],
                            (start, start + timedelta(seconds=frames / provider.fps + 1)))
    count = sum(len(r.tiles) for r in reqs)
    if count > 400:
        raise RuntimeError(f"Refusing map prefetch above 400 tiles ({count})")
    mgr = ProjectMapPreparation.instance()
    mgr.schedule(("d2d_repro", frames), reqs)
    if not mgr.wait(120):
        mgr.cancel(); mgr.wait(10)
        raise RuntimeError(f"Map preparation failed/timed out: {mgr.snapshot()}")
    return count


# --------------------------------------------------------------------------- runs
def ffprobe(path: Path):
    from src.runtime_paths import get_common_ffprobe_exe
    exe = str(get_common_ffprobe_exe())
    p = subprocess.run([exe, "-v", "error", "-count_packets", "-show_streams", "-of", "json", str(path)],
                       capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        return {"error": p.stderr[-400:]}
    st = json.loads(p.stdout)["streams"]
    out = []
    for s in st:
        d = {k: s.get(k) for k in ("codec_type", "codec_name", "profile", "pix_fmt", "color_transfer", "width", "height", "nb_read_packets")}
        d["rotation"] = [x.get("rotation") for x in s.get("side_data_list", []) if "rotation" in x]
        out.append(d)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=Path(r"K:\_telem_d2d_repro"))
    ap.add_argument("--prepare", action="store_true")
    ap.add_argument("--tag", default="P")
    ap.add_argument("--sequence", default="ABACADAEAFA")
    ap.add_argument("--frames", type=int, default=0, help="0 = whole clip (4558)")
    ap.add_argument("--timing", action="store_true", help="per-frame CSV (diagnostic DLL only)")
    ap.add_argument("--keep-mp4", default="", help="run indices whose MP4 is kept")
    ap.add_argument("--gap", type=float, default=3.0, help="idle seconds between exports")
    ap.add_argument("--no-pdh", action="store_true", help="disable PDH sampling (perturbation check)")
    ap.add_argument("--affinity", default="", help="per-run process CPU affinity, e.g. 'all' or '0-15' (comma list per run separated by ';')")
    ap.add_argument("--no-sampler", action="store_true", help="no sampling threads at all (perturbation check)")
    args = ap.parse_args()
    work = args.work.resolve(); work.mkdir(parents=True, exist_ok=True)
    out = args.out; out.mkdir(parents=True, exist_ok=True)
    if args.prepare:
        # The GUI controller persists its working layout/export settings into the user's session file:
        # keep the user's file untouched by restoring it after preparation.
        session = Path(os.path.expandvars(r"%LOCALAPPDATA%\SportCamHUD\sessionctive_layout.json"))
        saved = session.read_bytes() if session.exists() else None
        try:
            prepare(work)
        finally:
            if saved is not None:
                session.write_bytes(saved)
        return 0
    providers = {n: pickle.loads((work / f"provider_{n}.pickle").read_bytes()) for n in ("hyb", "nohyb")}
    variants = json.loads((work / "variants.json").read_text(encoding="utf-8"))
    meta = json.loads((work / "meta.json").read_text(encoding="utf-8"))
    frames = args.frames or providers["hyb"].frames
    tiles = prepare_maps(providers["hyb"], variants["A"], frames)
    from src.ffmpeg.nvidia_config import get_native_dll_path
    from src.ffmpeg.nvidia_native_exporter import export_nvidia_native_d3d11
    from src.process_lifecycle import RenderProcessRegistry
    import pdh_sampler
    try:
        pdh = None if args.no_pdh else pdh_sampler.PdhSampler()
    except Exception:
        pdh = None
    nvml = Nvml()
    dll = get_native_dll_path()
    dll_sha = hashlib.sha256(dll.read_bytes()).hexdigest()
    seq = "".join(args.sequence.split(","))
    keep = {int(x) for x in args.keep_mp4.split(",") if x.strip()}
    results_path = work / f"results_{args.tag}.json"
    results = []
    print("SERIES", args.tag, "dll", dll, dll_sha[:8], "skip", os.environ.get("TELEM_NVIDIA_DIAG_SKIP", ""),
          "seq", seq, "frames", frames, "map_tiles", tiles, flush=True)
    import psutil
    aff_list = [a for a in args.affinity.split(";")] if args.affinity else []
    all_cpus = list(range(psutil.cpu_count()))
    for idx, letter in enumerate(seq):
        aff = aff_list[idx % len(aff_list)] if aff_list else "all"
        cpus = all_cpus if aff == "all" else list(range(int(aff.split("-")[0]), int(aff.split("-")[1]) + 1))
        psutil.Process().cpu_affinity(cpus)
        layout = copy.deepcopy(variants[letter])
        provider = providers[meta["provider_for"][letter]]
        output = out / f"{args.tag}_{idx:02d}_{letter}.mp4"
        log = work / f"{args.tag}_{idx:02d}_{letter}.log"
        if args.timing:
            os.environ["TELEM_NVIDIA_HUD_TIMING"] = str(work / f"{args.tag}_{idx:02d}_{letter}_timing.csv")
        row = dict(tag=args.tag, idx=idx, variant=letter, affinity=aff, dll=str(dll), dll_sha=dll_sha,
                   skip=os.environ.get("TELEM_NVIDIA_DIAG_SKIP", ""), provider=meta["provider_for"][letter],
                   gpu_procs_before=nvml.gpu_processes())
        pre = nvml.sample()
        row["pre"] = {k: pre.get(k) for k in ("temp_c", "gr_mhz", "pstate", "power_w")}
        holder, cancel = {}, threading.Event()
        watchdog = threading.Timer(300, cancel.set); watchdog.start()
        previews = [0]
        sampler = Sampler(nvml, pdh)
        if args.no_sampler:
            sampler.threads = [threading.Thread(target=lambda: None)]
        sampler.start()
        started = time.perf_counter()
        try:
            ok = export_nvidia_native_d3d11(
                input_files=[VIDEO], output_file=output, layout=layout, telemetry=None,
                video_timeline=provider.timeline, codec="hevc_main10", quality_profile="P1", video_bitrate="5M",
                target_fps=provider.fps, max_frames=frames, start_frame=0,
                enable_preview=True, preview_width=960, preview_height=540, preview_fps=2.0,
                on_preview_frame=lambda *a: previews.__setitem__(0, previews[0] + 1),
                prepared_hud_provider=provider, active_process_holder=holder, cancel_event=cancel,
                export_log_path=log)
            row["wall_s"] = time.perf_counter() - started
            row["sys"] = sampler.stop()
            st = holder.get("pipeline_stats")
            row["pipeline"] = {n: getattr(st, n) for n, _ in st._fields_} if st else {}
            row["previews"] = previews[0]
            row["status"] = "PASS" if ok and st and st.completed_frames == frames else "FAIL"
            row["mp4"] = ffprobe(output)
            row["mp4_bytes"] = output.stat().st_size if output.exists() else 0
            v = [s for s in row["mp4"] if isinstance(s, dict) and s.get("codec_type") == "video"] if isinstance(row["mp4"], list) else []
            a = [s for s in row["mp4"] if isinstance(s, dict) and s.get("codec_type") == "audio"] if isinstance(row["mp4"], list) else []
            row["mp4_ok"] = bool(v and int(v[0]["nb_read_packets"] or 0) == frames and v[0]["profile"] == "Main 10"
                                 and v[0]["color_transfer"] == "arib-std-b67" and a and a[0]["codec_name"] == "aac")
            if not row["mp4_ok"]:
                row["status"] = "FAIL"
        except Exception as exc:
            row.update(status="FAIL", error=str(exc))
            traceback.print_exc()
        finally:
            if sampler.threads[0].is_alive():
                row["sys"] = sampler.stop()
            watchdog.cancel(); watchdog.join()
            reg = RenderProcessRegistry.get_instance()
            if reg.get_active_pids():
                reg.terminate_all_render_children()
            os.environ.pop("TELEM_NVIDIA_HUD_TIMING", None)
        row["gpu_procs_after"] = nvml.gpu_processes()
        if idx not in keep and output.exists() and row.get("mp4_ok"):
            output.unlink()
        results.append(row)
        results_path.write_text(json.dumps(results, indent=1), encoding="utf-8")
        p = row.get("pipeline", {})
        s = row.get("sys", {})
        print(f"RUN {args.tag} {idx:02d} {letter} aff={aff} {row['status']} fps={p.get('throughput_fps', 0):.1f} "
              f"hud={p.get('hud_d2d_ms', 0):.3f} wall={row.get('wall_s', 0):.1f}s "
              f"gpu={((s.get('gr_mhz') or {}).get('median'))}MHz temp={((s.get('temp_c') or {}).get('max'))} "
              f"pw={((s.get('power_w') or {}).get('mean') or 0):.1f}W cpu%={((s.get('proc_cpu_pct') or {}).get('median'))} "
              f"cpuperf={((s.get('cpu_perf') or {}).get('median'))} other={s.get('top_cpu_other', [])[:3]}", flush=True)
        time.sleep(args.gap)
    assert hashlib.sha256(LAYOUT.read_bytes()).hexdigest() == meta["layout_sha256"], "def_layout.json changed!"
    return 0 if all(r["status"] == "PASS" for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
