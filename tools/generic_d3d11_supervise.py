"""Actively supervise one test process until it exits (never in parallel).

Usage:
    python tools/generic_d3d11_supervise.py OUT_DIR -- <command ...>

Every 5 s records: PID, elapsed, last progress line, process-tree CPU% and
RSS, system GPU engine utilisation (3D / VideoDecode / VideoEncode), GPU
adapter memory (dedicated / shared) and output size.  At the end: exit code,
ffprobe of OUT_DIR/export.mp4.  Writes OUT_DIR/supervise.json and streams
the child's output to OUT_DIR/run.log.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil

INTERVAL_S = 5.0
FFPROBE = str(Path(__file__).resolve().parent.parent / "runtime" / "common" / "ffmpeg" / "ffprobe.exe")
# Engine names differ per vendor: AMD VCN reports "video codec 0" (decode and
# encode share it) plus "video decode 1"; Intel/NVIDIA report VideoDecode /
# VideoEncode.  Utilisation is summed over processes per engine type.
GPU_PS = r"""
$c = Get-Counter -ErrorAction SilentlyContinue -Counter @(
 '\GPU Engine(*)\Utilization Percentage',
 '\GPU Adapter Memory(*)\Dedicated Usage',
 '\GPU Adapter Memory(*)\Shared Usage')
$r = @{ d3 = 0.0; dec = 0.0; enc = 0.0; codec = 0.0; comp = 0.0; copy = 0.0; ded = 0.0; sh = 0.0 }
foreach ($s in $c.CounterSamples) {
  $p = $s.Path
  if ($p -like '*dedicated usage') { $r.ded += $s.CookedValue; continue }
  if ($p -like '*shared usage') { $r.sh += $s.CookedValue; continue }
  if ($p -like '*engtype_3d)*') { $r.d3 += $s.CookedValue }
  elseif ($p -like '*engtype_video codec*') { $r.codec += $s.CookedValue }
  elseif ($p -like '*engtype_video decode*' -or $p -like '*engtype_videodecode*') { $r.dec += $s.CookedValue }
  elseif ($p -like '*engtype_video encode*' -or $p -like '*engtype_videoencode*') { $r.enc += $s.CookedValue }
  elseif ($p -like '*engtype_compute*') { $r.comp += $s.CookedValue }
  elseif ($p -like '*engtype_copy*') { $r.copy += $s.CookedValue }
}
# Effective CPU clock (% of nominal incl. boost); thermal zones / iGPU clock are
# not exposed on every machine and are then reported as missing.
$pi = Get-CimInstance Win32_PerfFormattedData_Counters_ProcessorInformation -Filter "Name='_Total'" -ErrorAction SilentlyContinue
if ($pi) { $r.cpu_perf = $pi.PercentProcessorPerformance; $r.cpu_nominal_mhz = $pi.ProcessorFrequency }
$tz = Get-CimInstance Win32_PerfFormattedData_Counters_ThermalZoneInformation -ErrorAction SilentlyContinue | Select-Object -First 1
if ($tz) { $r.thermal_k = $tz.Temperature; $r.thermal_passive_pct = $tz.PercentPassiveLimit }
$r | ConvertTo-Json -Compress
"""
PROGRESS_RE = re.compile(r"\[(GENERIC D3D11 PROGRESS|REAL EXPORT PROGRESS)\].*")


def gpu_sample() -> dict:
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", GPU_PS], capture_output=True, text=True,
                             timeout=20).stdout.strip()
        d = json.loads(out)
        return {"gpu_3d_pct": round(d["d3"], 1), "gpu_video_codec_pct": round(d["codec"], 1),
                "gpu_decode_pct": round(d["dec"], 1), "gpu_encode_pct": round(d["enc"], 1),
                "gpu_compute_pct": round(d["comp"], 1), "gpu_copy_pct": round(d["copy"], 1),
                "cpu_effective_mhz": round(d["cpu_nominal_mhz"] * d["cpu_perf"] / 100.0) if d.get("cpu_perf") else None,
                "thermal_k": d.get("thermal_k"),
                "gpu_dedicated_mb": round(d["ded"] / 1048576, 1),
                "gpu_shared_mb": round(d["sh"] / 1048576, 1)}
    except Exception as exc:
        return {"gpu_error": str(exc)}


def _gpu_fields(d: dict) -> dict:
    return {"epoch": d.get("epoch"), "gpu_3d_pct": round(d["d3"], 1), "gpu_video_codec_pct": round(d["codec"], 1),
            "gpu_decode_pct": round(d["dec"], 1), "gpu_encode_pct": round(d["enc"], 1),
            "gpu_compute_pct": round(d["comp"], 1), "gpu_copy_pct": round(d["copy"], 1),
            "cpu_effective_mhz": round(d["cpu_nominal_mhz"] * d["cpu_perf"] / 100.0) if d.get("cpu_perf") else None,
            "thermal_k": d.get("thermal_k"), "cpu_util_pct": d.get("cpu_util"), "gpu_dedicated_mb": round(d["ded"] / 1048576, 1),
            "gpu_shared_mb": round(d["sh"] / 1048576, 1),
            **{k: d.get(k) for k in ("mem_available_mb", "mem_committed_bytes", "mem_commit_limit_bytes", "pages_per_s",
                                     "pages_input_per_s", "pages_output_per_s", "page_faults_per_s",
                                     "pagefile_usage_pct")}}


class GpuSampler:
    """P2.B: PDH counters every 0.5 s in a thread (tools/pdh_sampler.py), so
    short runs get enough samples inside the encode window.
    TELEM_SUPERVISE_GPU_SAMPLER=0 disables it."""

    def __init__(self, interval_s: float = 0.5) -> None:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from pdh_sampler import PdhSampler
        self.samples: list[dict] = []
        self.interval_s = interval_s
        self.pdh = PdhSampler()
        try:  # AMD only: real GPU/SoC clocks and temperatures (tools/adl_pmlog.py)
            from adl_pmlog import AdlPmLog
            self.adl = AdlPmLog()
        except Exception:
            self.adl = None
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self) -> None:
        while not self.stop_event.wait(self.interval_s):
            try:
                d = _gpu_fields(self.pdh.sample())
                if self.adl is not None:
                    d.update({f"adl_{k}": v for k, v in self.adl.sample().items() if k != "epoch"})
                self.samples.append(d)
            except Exception as exc:  # keep supervising even if one sample fails
                self.samples.append({"gpu_error": str(exc)})

    def stop(self) -> list[dict]:
        self.stop_event.set()
        self.thread.join(5)
        self.pdh.close()
        if self.adl is not None:
            self.adl.close()
        return self.samples


_PROC_CACHE: dict[int, psutil.Process] = {}


def proc_table(proc: psutil.Process) -> list[dict]:
    """P2.C: per-process RSS / private bytes / page faults / CPU of the whole tree (not summed)."""
    rows = []
    try:
        procs = [proc] + proc.children(recursive=True)
    except psutil.Error:
        return rows
    for p in procs:
        # keep one Process object per pid: cpu_percent(None) is relative to the previous call on the same object
        p = _PROC_CACHE.setdefault(p.pid, p)
        try:
            mi = p.memory_info()
            rows.append({"pid": p.pid, "name": p.name(), "rss_mb": round(mi.rss / 1048576, 1),
                         "private_mb": round(getattr(mi, "private", 0) / 1048576, 1),
                         "page_faults": getattr(mi, "num_page_faults", None),
                         "cpu_pct": round(p.cpu_percent(None), 1), "threads": p.num_threads()})
        except psutil.Error:
            pass
    return rows


def tree_usage(proc: psutil.Process) -> dict:
    try:
        procs = [proc] + proc.children(recursive=True)
    except psutil.Error:
        return {}
    cpu = rss = 0.0
    for p in procs:
        try:
            cpu += p.cpu_percent(None)
            rss += p.memory_info().rss
        except psutil.Error:
            pass
    return {"tree_cpu_pct": round(cpu, 1), "tree_rss_mb": round(rss / 1048576, 1), "tree_procs": len(procs),
            "system_cpu_pct": psutil.cpu_percent(None), "system_ram_used_mb": round(psutil.virtual_memory().used / 1048576)}


def main() -> int:
    if "--" not in sys.argv:
        raise SystemExit(__doc__)
    sep = sys.argv.index("--")
    out_dir = Path(sys.argv[1])
    cmd = sys.argv[sep + 1:]
    out_dir.mkdir(parents=True, exist_ok=True)
    log_path = out_dir / "run.log"
    mp4 = out_dir / "export.mp4"
    sampler = GpuSampler() if os.environ.get("TELEM_SUPERVISE_GPU_SAMPLER", "1") != "0" else None
    t0 = time.time()
    log = open(log_path, "w", encoding="utf-8", errors="replace")
    child = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)
    proc = psutil.Process(child.pid)
    print(f"[SUPERVISE] pid={child.pid} start={time.strftime('%H:%M:%S')} cmd={' '.join(cmd)}", flush=True)
    samples = []
    psutil.cpu_percent(None)
    while child.poll() is None:
        time.sleep(INTERVAL_S)
        last = ""
        try:
            text = log_path.read_text(encoding="utf-8", errors="replace")
            hits = PROGRESS_RE.findall(text)
            m = list(PROGRESS_RE.finditer(text))
            last = m[-1].group(0)[:200] if m else ""
        except OSError:
            pass
        s = {"t": round(time.time() - t0, 1), "alive": child.poll() is None, "progress": last,
             "mp4_mb": round(mp4.stat().st_size / 1048576, 1) if mp4.exists() else 0.0}
        s["procs"] = proc_table(proc)
        s.update(tree_usage(proc))
        s.update(gpu_sample())
        samples.append(s)
        print(f"[SUPERVISE] {json.dumps(s)}", flush=True)
    rc = child.wait()
    log.close()
    gpu_samples = sampler.stop() if sampler else []
    probe = {}
    if mp4.exists():
        r = subprocess.run([FFPROBE, "-v", "error", "-show_entries",
                            "stream=index,codec_type,codec_name,profile,width,height,pix_fmt,color_range,color_space,"
                            "color_transfer,color_primaries,nb_frames,duration,r_frame_rate,sample_rate,channels:"
                            "stream_side_data=rotation:format=duration,size,bit_rate", "-of", "json", str(mp4)],
                           capture_output=True, text=True)
        probe = json.loads(r.stdout or "{}")
        probe["ffprobe_rc"] = r.returncode
        probe["ffprobe_stderr"] = r.stderr[-500:]
    summary = {"cmd": cmd, "pid": child.pid, "exit_code": rc, "wall_s": round(time.time() - t0, 1),
               "t0_epoch": t0, "samples": samples, "gpu_samples": gpu_samples, "ffprobe": probe}
    (out_dir / "supervise.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"[SUPERVISE] exit_code={rc} wall_s={summary['wall_s']} mp4={'yes' if mp4.exists() else 'no'}", flush=True)
    return rc


if __name__ == "__main__":
    sys.exit(main())
