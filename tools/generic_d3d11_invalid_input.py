"""amf_native: sc_h_generic_pipeline_open with invalid inputs must fail cleanly, and a valid open must still work after."""
import ctypes, json, sys
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
from src.ffmpeg import generic_d3d11 as tg
lib = tg.load_generic_dll()
out_dir = r"D:\SCH_GENERIC_P2C\regress\invalid_input"
cases = [("missing_file", r"F:\GoPro\does_not_exist.MP4"),
         ("not_a_video", r"F:\GoPro\2026-10-28\2026-10-28_06-42-44.fit"),
         ("empty_path", ""),
         ("valid_after_failures", r"F:\GoPro\2026-10-28\GX010405.MP4")]
rows = []
for label, path in cases:
    cfg = tg.ScHGenericPipelineConfig()
    cfg.struct_size = ctypes.sizeof(cfg); cfg.abi_version = tg.ABI_VERSION; cfg.adapter_index = 0
    keep = [path.encode("utf-8"), b"amf_native", f"{out_dir}\\{label}.hevc".encode(), b"balanced"]
    cfg.input_path, cfg.encoder_name, cfg.output_path, cfg.quality = keep
    cfg.out_width, cfg.out_height, cfg.hud_width, cfg.hud_height = 3840, 2160, 3840, 2160
    cfg.main10, cfg.full_range = 1, 1
    cfg.target_kbps, cfg.max_kbps, cfg.buffer_kbits = 40000, 50000, 80000
    cfg.gop, cfg.fps_num, cfg.fps_den, cfg.allow_hw_decode, cfg.max_frames = 60, 30000, 1001, 1, 30
    rc = lib.sc_h_generic_pipeline_open(ctypes.byref(cfg))
    row = {"case": label, "input": path, "open_rc": rc, "error": tg.last_error(lib) if rc else ""}
    if rc == 0:
        steps = 0
        while steps < 30 and lib.sc_h_generic_pipeline_step(None, 0, None, 0) == 0:
            steps += 1
        st = tg.ScHGenericPipelineStats()
        row["finish_rc"] = lib.sc_h_generic_pipeline_finish(ctypes.byref(st))
        row["frames"] = st.frames_encoded if hasattr(st, "frames_encoded") else tg.struct_to_dict(st).get("frames")
        row["steps"] = steps
    else:
        st = tg.ScHGenericPipelineStats()
        row["finish_after_failed_open_rc"] = lib.sc_h_generic_pipeline_finish(ctypes.byref(st))
    rows.append(row); print(json.dumps(row), flush=True)
json.dump(rows, open(out_dir + r"\invalid_input.json", "w"), indent=2)
