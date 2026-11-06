"""Short controlled NVIDIA matrix, using the production controller/provider and exporter."""
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import argparse
import ctypes
import hashlib
import json
import pickle
import threading
import time
import copy
import subprocess
import traceback

VIDEO = r"K:\GoPro\2026-11-01\GX010414.mp4"
FIT = r"K:\GoPro\2026-11-01\2026-11-01_12-56-20.fit"


class GpuSampler:
    def __init__(self):
        from src.monitoring.nvml_monitor import NvmlPowerMonitor
        self.monitor = NvmlPowerMonitor()
        self.rows = []
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def run(self):
        class Util(ctypes.Structure):
            _fields_ = [("gpu",ctypes.c_uint), ("memory",ctypes.c_uint)]
        class Memory(ctypes.Structure):
            _fields_ = [("total",ctypes.c_ulonglong),("free",ctypes.c_ulonglong),("used",ctypes.c_ulonglong)]
        try:
            lib = self.monitor._nvml
            handle = self.monitor._device_handle
            util = lib.nvmlDeviceGetUtilizationRates
            util.argtypes = [ctypes.c_void_p,ctypes.POINTER(Util)]
            memory = lib.nvmlDeviceGetMemoryInfo
            memory.argtypes = [ctypes.c_void_p,ctypes.POINTER(Memory)]
            while not self.stop_event.is_set():
                u,m = Util(),Memory()
                if util(handle,ctypes.byref(u)) == 0 and memory(handle,ctypes.byref(m)) == 0:
                    self.rows.append([time.perf_counter(),int(u.gpu),int(m.used)])
                self.stop_event.wait(.05)
        except Exception:
            pass

    def start(self):
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        self.thread.join()
        return dict(samples=len(self.rows), gpu_percent_mean=sum(r[1] for r in self.rows)/len(self.rows) if self.rows else None,
                    gpu_percent_max=max((r[1] for r in self.rows),default=None),
                    vram_bytes_max=max((r[2] for r in self.rows),default=None), raw=self.rows)


def pump(app, predicate, seconds=120):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return
        time.sleep(.02)
    raise TimeoutError("Preparation timeout")


def prepare(out):
    from PySide6.QtWidgets import QApplication
    from src.gui.qt.controller import AppController
    from src.gui.qt.main_window import MainWindow
    from src.gui.qt._mixins.indicator_mixin import IndicatorMixin
    from src.indicators.availability import compute_indicator_availability
    app = QApplication.instance() or QApplication([])
    ctrl = AppController()
    win = MainWindow()
    win.set_controller(ctrl)
    ctrl._on_files_selected([VIDEO], "", FIT)
    pump(app, lambda: ctrl.export_readiness_state()[0] == "ready")
    base = json.loads((ROOT / "def_layout.json").read_text(encoding="utf-8"))
    test = json.loads(Path("A:/test.json").read_text(encoding="utf-8-sig"))
    class Factory(IndicatorMixin):
        pass
    factory = Factory()
    factory.layout = {"indicators": {}}
    factory.base_dir = ROOT
    factory.telemetry = ctrl.telemetry
    for key in ("time_display", "speed_text", "fit_heart_rate_text", "fit_cadence_text",
                "fit_distance_text", "alt_text", "fit_temperature_text", "fit_solar_text",
                "fit_garmin_battery_percent_text", "track_map"):
        factory._create_indicator(key)
    all_cfg = factory.layout["indicators"]
    all_cfg.update(copy.deepcopy(base["indicators"]))
    all_cfg.update(copy.deepcopy(test["indicators"]))
    union = dict(base, indicators=all_cfg)
    # Prepare telemetry without launching a full-route tile job. Exact short-window
    # tiles are prepared separately, below, through the production map manager.
    union["indicators"]["track_map"]["enabled"] = False
    ctrl.layout = copy.deepcopy(union)
    ctrl.layout_mgr.layout = ctrl.layout
    ctrl._commit_indicator_set_change("matrix_union")
    pump(app, lambda: ctrl.export_readiness_state()[0] == "ready")
    provider = ctrl._prepared_hud_export_provider or ctrl._prepared_hud_provider
    variants = {"A": dict(base, indicators={})}
    for letter, key in zip("BCDEFGHIJK", ("time_display", "speed_text", "fit_heart_rate_text",
        "fit_cadence_text", "fit_distance_text", "alt_text", "fit_temperature_text", "fit_solar_text",
        "fit_garmin_battery_percent_text", "track_map")):
        variants[letter] = dict(base, indicators={key: dict(all_cfg[key], enabled=True)})
    variants["M"] = dict(base, indicators={k: dict(v, enabled=True) for k,v in all_cfg.items()})
    variants["L"] = copy.deepcopy(variants["M"])
    for cfg in variants["L"]["indicators"].values():
        cfg["shadow_enabled"] = False
    variants["N"] = base
    variants["O"] = test
    for layout in variants.values():
        availability = compute_indicator_availability(layout, telemetry=ctrl.telemetry)
        layout["_indicator_availability"] = {k:v[0] for k,v in availability.items()}
    (out / "variants.json").write_text(json.dumps(variants, indent=2), encoding="utf-8")
    with (out / "provider.pickle").open("wb") as dest:
        pickle.dump(provider, dest)
    indices = [0, provider.frames // 2, provider.frames - 1]
    checkpoints = [{"frame":i, "target_dt":str(provider.frame(i)["target_dt"]),
                    "values":provider.frame(i)["indicator_values"],
                    "gps_source":getattr(provider.cache.static.gps_track,"source","unknown")} for i in indices]
    (out / "checkpoints.json").write_text(json.dumps(checkpoints, indent=2), encoding="utf-8")
    ctrl._playing = False
    # Any coarse preloader spawned on project load has a bounded tile budget.
    return provider, variants


def prepare_maps(provider, variants, frames, out):
    from src.project_preparation import MapConsumer, map_requirements, ProjectMapPreparation
    from datetime import timedelta
    layout = variants["O"]
    start = provider.frame(0)["target_dt"]
    reqs = map_requirements(layout, provider.cache.static.gps_track,
                           [MapConsumer("nvidia", 3840, "nvidia")],
                           (start, start + timedelta(seconds=frames/provider.fps + 1)))
    count = sum(len(r.tiles) for r in reqs)
    if count > 64:
        raise RuntimeError(f"Refusing map prefetch above 64 exact tiles ({count})")
    mgr = ProjectMapPreparation.instance()
    mgr.schedule(("rtx_p0", frames), reqs)
    if not mgr.wait(45):
        mgr.cancel()
        mgr.wait(10)
        raise RuntimeError(f"Map preparation failed/timed out: {mgr.snapshot()}")
    (out / "map_preparation.json").write_text(json.dumps(mgr.snapshot(), indent=2), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--phase", default="before")
    ap.add_argument("--frames", type=int, default=240)
    ap.add_argument("--variants", default="ABCDEFGHIJKLMNO")
    ap.add_argument("--out", type=Path, default=ROOT / "scratch/rtx_hud_p0/matrix")
    args = ap.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    if (out / "provider.pickle").exists():
        with (out / "provider.pickle").open("rb") as source:
            provider = pickle.load(source)
        variants = json.loads((out / "variants.json").read_text(encoding="utf-8"))
    else:
        provider, variants = prepare(out)
    map_error = None
    if any(k in args.variants for k in "KLMO"):
        try:
            prepare_maps(provider, variants, args.frames, out)
        except Exception as exc:
            map_error = str(exc)
            print("MAP_PREPARATION_ERROR", map_error, flush=True)
    from src.ffmpeg.nvidia_config import get_native_dll_path
    from src.ffmpeg.nvidia_native_exporter import export_nvidia_native_d3d11, build_canonical_indicators, build_map_indicator_desc
    from src.ffmpeg.nvidia_native_preview import NvidiaNativePreviewRenderer
    from src.prepared_native_hud import native_states
    from src.process_lifecycle import RenderProcessRegistry
    dll = get_native_dll_path()
    results = []
    for letter in args.variants:
        layout = variants[letter]
        ds = build_canonical_indicators(layout, provider.cache.static.auto_ranges)
        md = build_map_indicator_desc(layout)
        if md:
            ds.append(md)
        row = dict(variant=letter, phase=args.phase, dll=str(dll), sha256=hashlib.sha256(dll.read_bytes()).hexdigest(),
                   indicators=[dict(key=bytes(d.key).split(b"\0",1)[0].decode(), type=int(d.type),
                                    source=layout["indicators"][bytes(d.key).split(b"\0",1)[0].decode()].get("source")) for d in ds])
        print("MATRIX_BEGIN", json.dumps(row), flush=True)
        if md and map_error:
            row.update(status="NOT TESTED", error=map_error)
            results.append(row)
            continue
        output = out / f"{args.phase}_{letter}.mp4"
        holder = {}
        cancel = threading.Event()
        watchdog = threading.Timer(60, cancel.set)
        watchdog.start()
        sampler = GpuSampler()
        sampler.start()
        started = time.perf_counter()
        try:
            ok = export_nvidia_native_d3d11(input_files=[VIDEO], output_file=output,
                layout=layout, telemetry=None, video_timeline=provider.timeline, codec="hevc_main10",
                quality_profile="P1", video_bitrate="5M", target_fps=provider.fps,
                max_frames=args.frames, start_frame=0, enable_preview=False,
                prepared_hud_provider=provider, active_process_holder=holder, cancel_event=cancel,
                export_log_path=out/f"{args.phase}_{letter}.log")
            elapsed = time.perf_counter()-started
            row["gpu"] = sampler.stop()
            stats = holder.get("pipeline_stats")
            row.update(status="PASS" if ok and stats and stats.completed_frames == args.frames else "FAIL",
                       wall_s=elapsed, total_fps=args.frames/elapsed,
                       pipeline={name:getattr(stats,name) for name, _ in stats._fields_} if stats else {})
            probe = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-show_streams", "-of", "json", str(output)],
                                   capture_output=True, text=True, check=True, timeout=30)
            row["streams"] = json.loads(probe.stdout)["streams"]
            renderer = NvidiaNativePreviewRenderer(layout, prepared_hud_provider=provider)
            try:
                renderer.set_telemetry_state(native_states(provider, 0, 1)[0])
                image = renderer.render_hud_qimage(0)
                assert image is not None and image.save(str(out/f"{args.phase}_{letter}_hud.png"))
            finally:
                renderer.close()
        except Exception as exc:
            row.update(status="FAIL", error=str(exc))
            traceback.print_exc()
        finally:
            if sampler.thread.is_alive():
                row["gpu"] = sampler.stop()
            watchdog.cancel()
            watchdog.join()
            registry = RenderProcessRegistry.get_instance()
            if registry.get_active_pids():
                registry.terminate_all_render_children()
        results.append(row)
        (out/f"results_{args.phase}.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
        print("MATRIX_END", letter, row["status"], flush=True)
    return 0 if all(r["status"] == "PASS" for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
