"""Generic D3D11 export path (diagnostic selection, P0).

The HUD producer is the CPU reference path of ``stream_overlay_to_ffmpeg``
unchanged: same Pillow workers, canvas, rotation contract and SHM transport.
Only the FFmpeg child (decode + overlay + x265) is replaced by
``GenericD3D11Process``, a process-like adapter:

    RGBA HUD frame (stdin.buffer.write)
      -> telem_d3d11_generic.dll: D3D11VA decode, shader composite, HW encode
      -> Annex-B HEVC written straight into the stdin pipe of the live-mux
         FFmpeg (-c:v copy + audio copied from the original MP4, one pass).

``plan_generic_export`` decides before anything starts whether the source,
adapter and encoder qualify; otherwise the caller continues on the existing
CPU x265 path (the fallback) and logs why.
"""
from __future__ import annotations

import ctypes
import json
import math
import msvcrt
import os
import subprocess
import threading
import time
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any, Optional

from src.ffmpeg import generic_d3d11 as tg


@dataclass
class GenericPlan:
    input_path: str
    adapter_index: int
    adapter_name: str
    encoder: str
    main10: bool
    full_range: bool
    out_w: int
    out_h: int
    fps_num: int
    fps_den: int
    target_kbps: int
    max_kbps: int
    buffer_kbits: int
    rotation: int
    selection: dict = field(default_factory=dict)
    # True when the passing probe needed TELEM_GENERIC_AMF_MAIN10_GATE=override:
    # such exports are diagnostics, never production results.
    diagnostic_only: bool = False
    encoder_profile: str = "balanced"
    segments: list = field(default_factory=list)


class GenericFallback(Exception):
    """The Generic D3D11 path cannot honour this export; use the CPU path."""


def generic_vbr(video_bitrate: Any) -> tuple[int, int, int]:
    """(target kbps, peak kbps, VBV kbit): 125% peak, two seconds of VBV."""
    from src.ffmpeg.cpu_x265 import parse_bitrate_kbps
    target = parse_bitrate_kbps(video_bitrate)
    if not target:
        raise GenericFallback(f"bitrate {video_bitrate!r} is not parseable")
    return target, max(target + 1, math.ceil(target * 1.25)), target * 2


def fps_fraction(target_fps: float) -> Fraction:
    if abs(target_fps - 29.97) < 0.01 or abs(target_fps - 29.97003) < 0.01:
        return Fraction(30000, 1001)
    return Fraction(target_fps).limit_denominator(1001)


def plan_generic_export(
    ffmpeg_exe: str,
    input_files: Any,
    video_timeline: Any,
    layout: dict,
    render_w: int,
    render_h: int,
    target_fps: float,
    video_bitrate: Any,
    container_rotation: int,
    rotation_degrees: int,
    encoder_profile: str = "balanced",
) -> GenericPlan:
    """Raises GenericFallback with the reason when the CPU path must be used."""
    if os.environ.get("TELEM_GENERIC_FORCE_CPU", "").strip() == "1":
        raise GenericFallback("TELEM_GENERIC_FORCE_CPU=1 (diagnostic)")
    clips = ([str(c.path) for c in video_timeline.clips]
             if video_timeline is not None and getattr(video_timeline, "clip_count", 0)
             else ([str(p) for p in input_files] if isinstance(input_files, (list, tuple)) else [str(input_files)]))
    segments = []
    if layout.get("cut_regions") or len(clips) > 1:
        if video_timeline is None:
            raise GenericFallback("native segments require the project VideoTimeline")
        from src.ffmpeg.kept_segments import plan_kept_segments
        segments = plan_kept_segments(video_timeline, layout.get("cut_regions") or [], target_fps, ffmpeg_exe)
        if any(abs(float(c.fps) - target_fps) > 0.001 for c in video_timeline.clips):
            raise GenericFallback("native segments require matching CFR source rates")
        try:
            loaded_abi = tg.loaded_generic_abi()
        except Exception as exc:
            raise GenericFallback(f"Generic D3D11 DLL niedostępny: {exc}")
        if loaded_abi < 2:
            raise GenericFallback(
                f"Generic D3D11 DLL w wersji ABI {loaded_abi} nie obsługuje natywnych wycięć (wymaga ABI v2) — "
                "eksport z wycięciami zostanie wykonany ścieżką CPU (x265)."
            )
    rotation = int(container_rotation or 0) % 360
    if rotation not in (0, 180) or int(rotation_degrees or 0) % 360 not in (0, rotation):
        raise GenericFallback(f"rotation container={container_rotation} user={rotation_degrees} not supported in P0")

    from src.ffmpeg.hdr_color import probe_video_color
    color = probe_video_color(clips[0], ffmpeg_exe)
    if color.reason.startswith("ffprobe"):
        raise GenericFallback(f"source colour unknown: {color.reason}")
    if color.is_hlg:
        if color.bit_depth < 10 or color.color_primaries != "bt2020" or color.color_space != "bt2020nc":
            raise GenericFallback(f"unsupported HLG signalling: {color.summary()}")
        main10 = True
    elif color.bit_depth > 8:
        raise GenericFallback(f"10-bit non-HLG source not supported in P0: {color.summary()}")
    else:
        main10 = False
    full_range = color.color_range == "pc"

    target, peak, vbv = generic_vbr(video_bitrate)
    sel = tg.resolve_generic_selection(render_w, render_h, main10, target)
    summary = sel.summary()
    print(f"[GENERIC D3D11 SELECTION] {json.dumps(summary, default=str)}", flush=True)
    if sel.fallback_cpu or not sel.encoder:
        need = "HEVC Main10 (HLG preserve)" if main10 else "HEVC Main"
        raise GenericFallback(f"{sel.reason}; required {need}")
    fps = fps_fraction(target_fps)
    diagnostic_only = any(p.get("ok") and p.get("amf_main10_gate_overridden") for p in sel.probes)
    if diagnostic_only:
        print("[GENERIC D3D11] DIAGNOSTIC ONLY: hevc_amf Main10 passed only with "
              "TELEM_GENERIC_AMF_MAIN10_GATE=override; not a production result", flush=True)
    return GenericPlan(
        input_path=str(Path(clips[0]).resolve()), adapter_index=sel.adapter.index, adapter_name=sel.adapter.name,
        encoder=sel.encoder, main10=main10, full_range=full_range, out_w=render_w, out_h=render_h,
        fps_num=fps.numerator, fps_den=fps.denominator, target_kbps=target, max_kbps=peak, buffer_kbits=vbv,
        rotation=rotation, selection=summary, diagnostic_only=diagnostic_only,
        encoder_profile=encoder_profile, segments=segments)


def _audio_duration_s(ffprobe: str, path: str) -> Optional[float]:
    try:
        r = subprocess.run([ffprobe, "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=duration",
                            "-of", "csv=p=0", path], capture_output=True, text=True, timeout=30,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return float(r.stdout.strip().splitlines()[0])
    except Exception:
        return None


def _last_frame_ts_args(ts_args: list[str], plan: GenericPlan, total_frames: int, audio_dur: Optional[float]) -> list[str]:
    """P2.G: ``-shortest`` drops the last video frame when the source audio ends inside that frame (GoPro audio is
    typically ~1 frame shorter than the video: the whole film then lost its final frame).  ``-shortest`` is kept
    (it trims the audio of cancelled exports); only the last frame's duration is shortened so it ends with the audio."""
    if not total_frames or audio_dur is None or len(ts_args) != 2:
        return ts_args
    frame_s = plan.fps_den / plan.fps_num
    d_last = audio_dur - (total_frames - 1) * frame_s
    if d_last >= frame_s or d_last <= 0:
        return ts_args
    frame = f"{int(plan.fps_den)}/{int(plan.fps_num)}/TB"
    comma = "\\,"  # filter-graph escape for the commas inside the expression
    return [ts_args[0], f"setts=ts=N*{frame}:duration=if(eq(N{comma}{total_frames - 1}){comma}{d_last:.9f}/TB{comma}{frame})"]


def build_mux_cmd(ffmpeg_exe: str, plan: GenericPlan, output_file: str, duration_s: float,
                  inline_gpmf_plan: Any = None, total_frames: int = 0,
                  preview_port: Optional[int] = None, preview_fps: float = 2.0,
                  preview_w: int = 960, preview_h: int = 540) -> tuple[list[str], str]:
    from src.ffmpeg.gpmf_export import inline_gpmf_mux_args
    from src.ffmpeg.live_av_mux import AudioSegment, build_live_audio_inputs, raw_video_timestamp_args

    ffprobe = str(Path(ffmpeg_exe).with_name("ffprobe.exe"))
    audio_segments = ([AudioSegment(path=s.path, start_s=s.start, duration_s=s.duration) for s in plan.segments]
                      if plan.segments else [AudioSegment(path=plan.input_path)])
    audio = build_live_audio_inputs(audio_segments, first_input_index=1,
                                    ffprobe_exe=ffprobe if os.path.exists(ffprobe) else "ffprobe")
    if plan.segments:
        from src.ffmpeg.live_mux_common import LiveAudioInputs
        if any(s.has_audio for s in plan.segments):
            args, graphs = [], []
            rate = Fraction(plan.fps_num, plan.fps_den)
            for i, s in enumerate(plan.segments):
                samples = round((s.output_first+s.frames)*48000/rate) - round(s.output_first*48000/rate)
                if s.has_audio:
                    args += ['-ss', f'{s.start:.9f}', '-t', f'{s.duration:.9f}', '-i', s.path]
                else:
                    args += ['-f', 'lavfi', '-t', f'{s.duration:.9f}', '-i', 'anullsrc=r=48000:cl=stereo']
                graphs.append(f'[{i+1}:a]aresample=48000,aformat=channel_layouts=stereo,'
                              f'apad,atrim=end_sample={samples},asetpts=N/SR/TB[as{i}]')
            graphs.append(''.join(f'[as{i}]' for i in range(len(plan.segments))) +
                          f'concat=n={len(plan.segments)}:v=0:a=1,asettb=1/48000,asetpts=N[aout]')
            audio = LiveAudioInputs(input_args=args, map_args=['-filter_complex', ';'.join(graphs), '-map', '[aout]'],
                                    codec_args=['-c:a', 'aac', '-b:a', '192k'], input_count=len(plan.segments),
                                    mode='retained_segments_live')
        else:
            audio = LiveAudioInputs()
    gpmf_inputs, gpmf_maps = inline_gpmf_mux_args(inline_gpmf_plan, 1 + audio.input_count)
    ts_args = raw_video_timestamp_args(ffmpeg_exe, "hevc", plan.fps_num, plan.fps_den, required=True)
    if audio.has_audio and not gpmf_maps and total_frames:
        if plan.segments:
            rate = Fraction(plan.fps_num, plan.fps_den)
            last_seg = plan.segments[-1]
            total_samples = round((last_seg.output_first + last_seg.frames) * 48000 / rate)
            seg_audio_dur = total_samples / 48000.0
            ts_args = _last_frame_ts_args(ts_args, plan, total_frames, seg_audio_dur)
        else:
            ts_args = _last_frame_ts_args(ts_args, plan, total_frames, _audio_duration_s(ffprobe, plan.input_path))
    if plan.main10:
        color = ["-color_primaries", "bt2020", "-color_trc", "arib-std-b67", "-colorspace", "bt2020nc"]
    else:
        color = ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709"]
    color += ["-color_range", "pc" if plan.full_range else "tv"]
    cmd = [
        ffmpeg_exe, "-y", "-nostats", "-v", "warning", "-progress", "pipe:1",
        *(["-display_rotation:v:0", str(plan.rotation)] if plan.rotation else []),
        "-r", f"{plan.fps_num}/{plan.fps_den}", "-f", "hevc", *ts_args, "-i", "pipe:0",
        *audio.input_args, *gpmf_inputs,
        "-map", "0:v:0", *audio.map_args, *gpmf_maps,
        "-c:v", "copy", *(audio.codec_args if audio.has_audio else ["-an"]),
        *([] if gpmf_maps else ["-shortest"]),
        "-t", f"{duration_s:.6f}",
        *color, "-tag:v", "hvc1",
        str(output_file),
    ]
    if preview_port is not None:
        cmd.extend([
            "-map", "0:v:0",
            "-vf", f"fps={float(preview_fps):g},scale={int(preview_w)}:{int(preview_h)}",
            "-pix_fmt", "bgra",
            "-f", "rawvideo",
            f"tcp://127.0.0.1:{int(preview_port)}",
        ])
    return cmd, audio.mode if audio.has_audio else "none"


def layout_hud_rects(layout: dict, width: int, height: int, rot180: bool, font_path: Optional[str] = None,
                     grid: int = 16) -> list[tuple[int, int, int, int]]:
    """Non-overlapping (x, y, w, h) rectangles covering every widget box of the layout.

    The widget boxes are the layout-derived upload boxes of the Intel multirect
    path (static per export, zero per-frame cost).  They are unioned on a
    ``grid`` px grid and split into row-runs merged vertically, so no pixel is
    uploaded twice.  Everything outside stays transparent on the GPU (the first
    frame is uploaded whole; TELEM_GENERIC_HUD_RECT_AUDIT=1 verifies per frame).
    """
    import inspect
    import numpy as np
    from src.ffmpeg import intel_native_exporter as ix
    kwargs: dict = {"rot180": rot180}
    if "footprints" in inspect.signature(ix._compute_layout_widget_boxes).parameters \
            and hasattr(ix, "bar_widget_footprints") and font_path:
        kwargs["footprints"] = ix.bar_widget_footprints(layout, width, height, font_path)
    boxes = ix._compute_layout_widget_boxes(layout, width, height, **kwargs)
    gw, gh = (width + grid - 1) // grid, (height + grid - 1) // grid
    cells = np.zeros((gh, gw), dtype=bool)
    for x1, y1, x2, y2 in boxes.values():
        cells[max(0, y1 // grid):min(gh, (y2 + grid - 1) // grid), max(0, x1 // grid):min(gw, (x2 + grid - 1) // grid)] = True
    rects: list[tuple[int, int, int, int]] = []
    open_runs: dict[tuple[int, int], int] = {}  # (cx1, cx2) -> start row
    for cy in range(gh + 1):
        runs = set()
        if cy < gh:
            row = cells[cy]
            cx = 0
            while cx < gw:
                if row[cx]:
                    start = cx
                    while cx < gw and row[cx]:
                        cx += 1
                    runs.add((start, cx))
                else:
                    cx += 1
        for run in list(open_runs):
            if run not in runs:
                y0 = open_runs.pop(run) * grid
                x0 = run[0] * grid
                rects.append((x0, y0, min(width, run[1] * grid) - x0, min(height, cy * grid) - y0))
        for run in runs:
            open_runs.setdefault(run, cy)
    return rects


# P2.B diagnostic HUD modes (TELEM_GENERIC_HUD_MODE); never set by the application.
#   full          - every frame uploaded whole (default, production behaviour)
#   none          - no HUD at all: no upload, the DLL compiles the no-HUD shader
#   static        - the first HUD frame uploaded once, later frames reuse the texture
#   static_upload - the first HUD frame kept and re-uploaded whole every frame
HUD_MODES = ("full", "none", "static", "static_upload")


def generic_hud_mode() -> str:
    mode = os.environ.get("TELEM_GENERIC_HUD_MODE", "").strip().lower() or "full"
    if mode not in HUD_MODES:
        raise ValueError(f"TELEM_GENERIC_HUD_MODE={mode!r}; expected one of {HUD_MODES}")
    return mode


def _pct(values: list[float]) -> dict:
    s = sorted(values)
    if not s:
        return {"n": 0}
    return {"mean": sum(s) / len(s), "p50": s[len(s) // 2], "p95": s[int((len(s) - 1) * 0.95)], "max": s[-1],
            "n": len(s)}


class _Stdin:
    """``process.stdin`` / ``process.stdin.buffer`` of the adapter."""

    def __init__(self, owner: "GenericD3D11Process") -> None:
        self._owner = owner
        self.buffer = self

    def write(self, data: Any) -> int:
        return self._owner._write_frame(data)

    def flush(self) -> None:
        pass

    def close(self) -> None:
        self._owner._close_input()


class GenericD3D11Process:
    """Popen-compatible stand-in for the CPU path's FFmpeg child."""

    def __init__(self, plan: GenericPlan, ffmpeg_exe: str, output_file: str, duration_s: float,
                 total_frames: int, hud_w: int, hud_h: int, inline_gpmf_plan: Any = None,
                 hud_rects: Optional[list] = None,
                 preview_port: Optional[int] = None, preview_fps: float = 2.0,
                 preview_w: int = 960, preview_h: int = 540, preview_tap: Any = None) -> None:
        self.plan = plan
        # Post-composite GPU preview tap (GenericNativePreviewTap); preview_port is the legacy
        # FFmpeg re-decode branch, kept only for explicit A/B diagnostics (TELEM_GENERIC_PREVIEW_MODE=ffmpeg).
        self._preview_tap = preview_tap
        self.total_frames = total_frames
        self.hud_w, self.hud_h = hud_w, hud_h
        self.frame_bytes = hud_w * hud_h * 4
        # HUD upload rectangles (None/empty = whole canvas every frame).
        self._rects = None
        self._n_rects = 0
        self.rect_area_pct = 100.0
        if hud_rects:
            self._rects = (tg.TgRect * len(hud_rects))(*[tg.TgRect(*r) for r in hud_rects])
            self._n_rects = len(hud_rects)
            self.rect_area_pct = 100.0 * sum(r[2] * r[3] for r in hud_rects) / float(hud_w * hud_h)
        self._audit_mask = None
        self.audit = {"frames": 0, "violating_frames": 0, "violating_pixels": 0, "ms": 0.0}
        self.hud_mode = generic_hud_mode()
        self._static_hud: Optional[bytearray] = None
        # Time the adapter waited for the next HUD frame (end of one step to the
        # next write): the CPU producer side of the pipeline.
        self.producer_gap_ms: list[float] = []
        self._t_step_end: Optional[float] = None
        if self._rects is not None and os.environ.get("TELEM_GENERIC_HUD_RECT_AUDIT", "").strip() == "1":
            import numpy as np
            outside = np.ones((hud_h, hud_w), dtype=bool)
            for x, y, w, h in hud_rects:
                outside[y:y + h, x:x + w] = False
            self._audit_mask = outside
        if self.hud_mode != "full":
            print(f"[GENERIC D3D11 HUD MODE] {self.hud_mode.upper()} (DIAGNOSTIC ONLY, P2.B)", flush=True)
        print(f"[GENERIC D3D11 HUD UPLOAD] mode={'RECTS' if self._rects is not None else 'FULL_CANVAS'} "
              f"rects={self._n_rects} area={self.rect_area_pct:.1f}% "
              f"bytes/frame={int(self.frame_bytes * self.rect_area_pct / 100)} "
              f"audit={'ON' if self._audit_mask is not None else 'OFF'}", flush=True)
        self._lock = threading.Lock()
        self._closed = False
        self._failed: Optional[str] = None
        self._eof = False
        self.frames_in = 0
        self.stats: dict = {}
        self.t_create = time.perf_counter()
        self.step_ms: list[float] = []

        cmd, audio_mode = build_mux_cmd(ffmpeg_exe, plan, output_file, duration_s, inline_gpmf_plan, total_frames,
                                        preview_port=preview_port, preview_fps=preview_fps,
                                        preview_w=preview_w, preview_h=preview_h)
        print(f"[GENERIC D3D11 LIVE MUX] audio={audio_mode} cmd={' '.join(cmd)}", flush=True)
        self._mux = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     universal_newlines=True,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.pid = self._mux.pid
        self.stdout = self._mux.stdout
        self.stdin = _Stdin(self)
        out_handle = msvcrt.get_osfhandle(self._mux.stdin.fileno())

        self._lib = tg.load_generic_dll()
        dll_abi = self._lib.tg_get_abi_version()
        cfg = tg.TgPipelineConfig()
        if dll_abi == 1:
            cfg.struct_size = 184
            cfg.abi_version = 1
        else:
            cfg.struct_size = ctypes.sizeof(tg.TgPipelineConfig)
            cfg.abi_version = 2
        cfg.adapter_index = plan.adapter_index
        self._input_b = plan.input_path.encode("utf-8")
        self._encoder_b = plan.encoder.encode()
        from src.ffmpeg.encoder_profile import resolve_encoder_profile
        from src.ffmpeg.generic_d3d11 import resolve_generic_dll_quality, resolve_generic_encoder_preset
        req_profile = resolve_encoder_profile(getattr(plan, "encoder_profile", "balanced"))
        dll_quality = resolve_generic_dll_quality(req_profile)
        actual_preset = resolve_generic_encoder_preset(plan.encoder, req_profile)
        self._quality_b = dll_quality.encode()
        print(f"[GENERIC ENCODER PROFILE] requested_profile={req_profile.value} actual_encoder_preset={actual_preset}", flush=True)
        target_usage = {"veryfast": 7, "medium": 4, "veryslow": 1}.get(actual_preset, "n/a")
        print(f"[GENERIC D3D11 PROFILE] requested_backend=generic; actual_encoder={plan.encoder}; "
              f"actual_adapter={plan.adapter_name}; actual_profile={req_profile.value}; "
              f"target_usage={target_usage}; format=HEVC; bit_depth={10 if plan.main10 else 8}; "
              f"fallback_used=false", flush=True)
        cfg.input_path = self._input_b
        cfg.encoder_name = self._encoder_b
        cfg.output_handle = out_handle
        cfg.out_width, cfg.out_height = plan.out_w, plan.out_h
        cfg.hud_width, cfg.hud_height = hud_w, hud_h
        cfg.main10 = int(plan.main10)
        cfg.full_range = int(plan.full_range)
        cfg.target_kbps, cfg.max_kbps, cfg.buffer_kbits = plan.target_kbps, plan.max_kbps, plan.buffer_kbits
        cfg.gop = int(round(2 * plan.fps_num / plan.fps_den))
        cfg.fps_num, cfg.fps_den = plan.fps_num, plan.fps_den
        cfg.allow_hw_decode = 0 if os.environ.get("TELEM_GENERIC_HW_DECODE", "1") == "0" else 1
        cfg.max_frames = total_frames
        cfg.quality = self._quality_b
        if plan.segments and dll_abi >= 2:
            self._segment_paths = [s.path.encode("utf-8") for s in plan.segments]
            self._segments = (tg.TgSourceSegment * len(plan.segments))()
            for i, segment in enumerate(plan.segments):
                self._segments[i] = tg.TgSourceSegment(ctypes.sizeof(tg.TgSourceSegment), self._segment_paths[i],
                                                        segment.first, segment.frames)
            cfg.segment_count = len(plan.segments)
            cfg.segments = self._segments
        else:
            cfg.segment_count = 0
            cfg.segments = None
        t0 = time.perf_counter()
        rc = self._lib.tg_pipeline_open(ctypes.byref(cfg))
        self.open_ms = (time.perf_counter() - t0) * 1000.0
        if rc != 0:
            err = tg.last_error(self._lib)
            self._kill_mux()
            raise RuntimeError(f"Generic D3D11 pipeline open failed ({rc}): {err}")
        st = tg.TgPipelineStats()
        st.struct_size = ctypes.sizeof(tg.TgPipelineStats)
        self._lib.tg_pipeline_get_stats(ctypes.byref(st))
        info = tg.struct_to_dict(st)
        if self._preview_tap is not None:
            try:
                self._preview_tap.attach(self._lib, plan.fps_num, plan.fps_den, plan.rotation == 180)
            except Exception as exc:  # the preview must never abort the export
                print(f"[GENERIC PREVIEW] attach failed: {exc!r} (export continues without preview)", flush=True)
        print(f"[GENERIC D3D11] renderer=GENERIC_D3D11_SHADER hud=CPU_PILLOW_RGBA adapter='{info['adapter_name']}' "
              f"vendor=0x{info['vendor_id']:04x} luid={info['luid_high'] & 0xffffffff:08x}:{info['luid_low']:08x} "
              f"fl=0x{info['feature_level']:x} decoder={info['decoder_mode']} encoder={info['encoder_name']} "
              f"profile={'Main10/HLG' if plan.main10 else 'Main'} zero_copy_decode={info['zero_copy_decode']} "
              f"zero_copy_encode={info['zero_copy_encode']} amf_gate_override={info['amf_main10_gate_overridden']} "
              f"open_ms={self.open_ms:.1f} vbr={plan.target_kbps}/{plan.max_kbps}kbps vbv={plan.buffer_kbits}kbit",
              flush=True)

    # -- frames ---------------------------------------------------------------
    def _write_frame(self, data: Any) -> int:
        if self._failed:
            raise BrokenPipeError(self._failed)
        if self._eof:
            return len(data)
        t_in = time.perf_counter()
        if self._t_step_end is not None:
            self.producer_gap_ms.append((t_in - self._t_step_end) * 1000.0)
        mv = memoryview(data)
        mode = self.hud_mode
        if mode != "none" and mv.nbytes != self.frame_bytes:
            self._failed = f"HUD frame of {mv.nbytes} bytes, expected {self.frame_bytes}"
            raise BrokenPipeError(self._failed)
        buf = None
        if mode == "static_upload":
            if self._static_hud is None:
                self._static_hud = bytearray(mv)  # one copy; every step re-uploads this bitmap
            buf = (ctypes.c_char * len(self._static_hud)).from_buffer(self._static_hud)
        elif mode == "full" or (mode == "static" and self.frames_in == 0):
            if mv.readonly:
                buf = (ctypes.c_char * mv.nbytes).from_buffer_copy(mv)
            else:
                buf = (ctypes.c_char * mv.nbytes).from_buffer(mv)
        if self._audit_mask is not None and mode == "full":
            import numpy as np
            ta = time.perf_counter()
            alpha = np.frombuffer(mv, dtype=np.uint8).reshape(self.hud_h, self.hud_w, 4)[..., 3]
            bad = int(np.count_nonzero(alpha[self._audit_mask]))
            self.audit["frames"] += 1
            if bad:
                self.audit["violating_frames"] += 1
                self.audit["violating_pixels"] += bad
                print(f"[GENERIC D3D11 HUD AUDIT] frame={self.frames_in} pixels_outside_rects={bad}", flush=True)
            self.audit["ms"] += (time.perf_counter() - ta) * 1000.0
        t0 = time.perf_counter()
        # addressof, not ctypes.cast: the cast result forms a reference cycle that keeps the exported
        # SHM buffer alive until the cyclic GC runs (BufferError at SharedFramePool.close)
        rc = self._lib.tg_pipeline_step(ctypes.addressof(buf) if buf is not None else None,
                                        self.hud_w * 4, self._rects, self._n_rects)
        self._t_step_end = time.perf_counter()
        self.step_ms.append((self._t_step_end - t0) * 1000.0)
        del buf
        if rc == 1:
            self._eof = True
            print(f"[GENERIC D3D11] source EOF after {self.frames_in} frames", flush=True)
            return mv.nbytes
        if rc != 0:
            self._failed = f"tg_pipeline_step failed ({rc}): {tg.last_error(self._lib)}"
            print(f"[GENERIC D3D11] {self._failed}", flush=True)
            raise BrokenPipeError(self._failed)
        self.frames_in += 1
        self.t_last_frame_epoch = time.time()
        if self.frames_in == 1:
            self.t_first_frame_epoch = self.t_last_frame_epoch
            self.t_first_frame = time.perf_counter()
            print(f"[GENERIC D3D11] first frame encoded {1000 * (self.t_first_frame - self.t_create):.1f} ms "
                  f"after pipeline creation", flush=True)
        if self.frames_in % 30 == 0 or self.frames_in == self.total_frames:
            el = time.perf_counter() - self.t_first_frame
            fps = (self.frames_in - 1) / el if el > 0 else 0.0
            print(f"[GENERIC D3D11 PROGRESS] frames={self.frames_in}/{self.total_frames} steady_fps={fps:.2f} "
                  f"step_ms_last={self.step_ms[-1]:.1f}", flush=True)
        return mv.nbytes

    def _finish_pipeline(self) -> int:
        with self._lock:
            if self._closed:
                return 0
            self._closed = True
        preview_stats = None
        if self._preview_tap is not None:
            try:
                self._preview_tap.detach()
                preview_stats = self._preview_tap.stats()
            except Exception as exc:
                preview_stats = {"error": repr(exc)}
        st = tg.TgPipelineStats()
        st.struct_size = ctypes.sizeof(tg.TgPipelineStats)
        rc = self._lib.tg_pipeline_finish(ctypes.byref(st))
        self.stats = tg.struct_to_dict(st)
        self.stats["finish_rc"] = rc
        self.stats["python_open_ms"] = self.open_ms
        if preview_stats is not None:
            self.stats["preview"] = preview_stats
        self.stats["hud_upload_mode"] = "RECTS" if self._rects is not None else "FULL_CANVAS"
        self.stats["hud_rects"] = self._n_rects
        if self._rects is not None:
            self.stats["hud_rect_list"] = [(r.x, r.y, r.w, r.h) for r in self._rects]
        self.stats["hud_rect_area_pct"] = round(self.rect_area_pct, 3)
        if self._audit_mask is not None:
            self.stats["hud_rect_audit"] = dict(self.audit, ms_per_frame=self.audit["ms"] / max(1, self.audit["frames"]))
        self.stats["diagnostic_only"] = self.plan.diagnostic_only or self.hud_mode != "full"
        self.stats["hud_mode"] = self.hud_mode
        self.stats["producer_gap_ms"] = _pct(self.producer_gap_ms)
        self.stats["encode_window_epoch"] = [getattr(self, "t_first_frame_epoch", None),
                                             getattr(self, "t_last_frame_epoch", None)]
        if self.step_ms:
            s = sorted(self.step_ms)
            self.stats["python_step_ms"] = {"mean": sum(s) / len(s), "p50": s[len(s) // 2],
                                            "p95": s[int(len(s) * 0.95)], "max": s[-1], "n": len(s)}
        print(f"[GENERIC D3D11 STATS] {json.dumps(self.stats, default=str)}", flush=True)
        dump = os.environ.get("TELEM_GENERIC_STATS_JSON")
        if dump:
            Path(dump).write_text(json.dumps({"plan": self.plan.__dict__, "stats": self.stats}, indent=2,
                                             default=str), encoding="utf-8")
        if rc != 0 and not self._failed:
            self._failed = f"tg_pipeline_finish failed ({rc}): {tg.last_error(self._lib)}"
        return rc

    def _close_input(self) -> None:
        self._finish_pipeline()
        try:
            self._mux.stdin.close()
        except Exception:
            pass

    # -- Popen surface ----------------------------------------------------------
    @property
    def returncode(self) -> Optional[int]:
        rc = self._mux.returncode
        if rc is None:
            return None
        return rc if rc != 0 or not self._failed else 1

    def poll(self) -> Optional[int]:
        self._mux.poll()
        return self.returncode

    def wait(self, timeout: Optional[float] = None) -> int:
        self._mux.wait(timeout)
        return self.returncode

    def _kill_mux(self) -> None:
        try:
            self._mux.kill()
        except Exception:
            pass

    def terminate(self) -> None:
        self._lib.tg_pipeline_cancel()
        self._finish_pipeline()
        try:
            self._mux.terminate()
        except Exception:
            pass

    def kill(self) -> None:
        self._lib.tg_pipeline_cancel()
        self._finish_pipeline()
        self._kill_mux()
