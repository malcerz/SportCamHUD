"""P10.61F3B1: CUDA/Legacy drew the HUD of a picture two or three later on single pictures.

``hwupload_cuda`` opens a CUDA context of its own, so its copies were not ordered against ``overlay_cuda``, which
runs in the context of the decoder.  One named device for the decoder, the uploads and the overlay orders them."""
import socket
import subprocess
import threading
from pathlib import Path

import numpy as np
import pytest

from src.ffmpeg.command_builder import _build_stream_ffmpeg_cmd, share_cuda_device

FFMPEG = Path(__file__).resolve().parents[1] / "runtime/common/ffmpeg/ffmpeg.exe"
W, H, CELL, FRAMES, CODES = 1920, 1080, 40, 600, 64
MARKS = [(40, 60), (1500, 960), (800, 500)]


def _command(input_args, output="out.mp4", **kwargs):
    options = dict(canvas_w=W, canvas_h=H, stream_w=W, stream_h=H, generation_fps=30000 / 1001, encoder="nv", gpu=0,
                   video_bitrate="40M", render_w=3840, render_h=2160, resolution_name="source", hwaccel="cuda", is_10bit=True,
                   nvidia_codec="hevc_main10", nvidia_quality="P3") | kwargs
    return _build_stream_ffmpeg_cmd(str(FFMPEG), input_args, output, **options)


def test_decoder_uploads_and_overlay_share_one_device():
    cmd, graph = _command(["-hwaccel", "cuda", "-hwaccel_output_format", "cuda", "-i", "in.mp4"])
    first_input = cmd.index("-i")
    for option, value in (("-init_hw_device", "cuda=sc_cuda"), ("-filter_hw_device", "sc_cuda"), ("-hwaccel_device", "sc_cuda")):
        assert cmd[cmd.index(option) + 1] == value
        assert cmd.index(option) < first_input
    assert "hwupload_cuda" not in graph and "hwupload[ov]" in graph


def test_every_hud_region_and_a_software_decoded_picture_use_the_same_device():
    regions = [(0, 0, 0, 0, 200, 100), (800, 0, 200, 0, 200, 100)]
    cmd, graph = _command(["-i", "in.mp4"], hwaccel=None, hud_regions=regions)
    assert "hwupload_cuda" not in graph
    assert graph.count("hwupload") == 3                 # the picture and both regions
    assert "-hwaccel_device" not in cmd and cmd[cmd.index("-filter_hw_device") + 1] == "sc_cuda"


def test_other_encoders_and_the_cpu_graph_get_no_cuda_device():
    for kwargs in (dict(encoder="cpu", hwaccel=None), dict(rotation_degrees=90, hwaccel=None)):
        cmd, _ = _command(["-i", "in.mp4"], **kwargs)
        assert "sc_cuda" not in cmd and "cuda=sc_cuda" not in cmd
    assert share_cuda_device(["-i", "x"]) == ["-init_hw_device", "cuda=sc_cuda", "-filter_hw_device", "sc_cuda", "-i", "x"]


def _hud(code: int) -> bytes:
    image = np.zeros((H, W, 4), np.uint8)
    for x, y in MARKS:
        image[y:y + CELL, x:x + 6 * CELL, 3] = 255
        for bit in range(6):
            if code >> bit & 1:
                image[y:y + CELL, x + bit * CELL:x + (bit + 1) * CELL, :3] = 235
    return image.tobytes()


def _drain(server: socket.socket) -> None:
    with server:
        connection, _ = server.accept()
        with connection:
            while connection.recv(1 << 20):
                pass


def test_every_picture_gets_its_own_hud_at_full_speed(tmp_path):
    """The real command on the real card; every HUD frame carries its number.

    Chance decides how two unordered GPU queues run: with this short synthetic film the old graph failed only in
    some runs, with 4K camera material on 5 to 20 percent of the pictures.  The tests above are exact."""
    if not FFMPEG.is_file():
        pytest.skip("no FFmpeg runtime")
    source, film, group = tmp_path / "in.mp4", tmp_path / "out.mp4", tmp_path / "group.mp4"
    ffmpeg = [str(FFMPEG), "-v", "error"]
    if subprocess.run([*ffmpeg, "-f", "lavfi", "-i", "color=s=640x360", "-frames:v", "3", "-c:v", "hevc_nvenc", "-f", "null", "-"],
                      capture_output=True).returncode:
        pytest.skip("no NVIDIA encoder")
    # The decoder has to be the slow part: then many HUD frames are uploaded before their pictures come.
    subprocess.run([*ffmpeg, "-f", "lavfi", "-i", "testsrc2=s=3840x2160:r=30000/1001,noise=alls=12:allf=t,format=yuv420p10le",
                    "-frames:v", "40", "-vf", "setparams=color_primaries=bt2020:color_trc=arib-std-b67:colorspace=bt2020nc",
                    "-c:v", "libx265", "-preset", "ultrafast", "-b:v", "60M", "-x265-params", "log-level=error:keyint=20", str(group)], check=True)
    subprocess.run([*ffmpeg, "-stream_loop", str(FRAMES // 40 - 1), "-i", str(group), "-c", "copy", str(source)], check=True)
    server = socket.create_server(("127.0.0.1", 0))
    server.settimeout(60)
    threading.Thread(target=_drain, args=(server,), daemon=True).start()
    cmd, _ = _command(["-hwaccel", "cuda", "-hwaccel_output_format", "cuda", "-i", str(source)], str(film),
                      nvidia_preview_port=server.getsockname()[1])
    huds = [_hud(code) for code in range(CODES)]
    process = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    errors = []
    reader = threading.Thread(target=lambda: errors.append(process.stderr.read()))
    reader.start()
    try:
        for i in range(FRAMES):
            process.stdin.write(huds[i % CODES])
        process.stdin.close()
    except OSError:
        pass
    code = process.wait(120)
    reader.join()
    assert code == 0, errors[0].decode(errors="replace")[-800:]
    raw = subprocess.run([str(FFMPEG), "-v", "error", "-i", str(film), "-vf", "scale=192:108:flags=area,format=gray", "-f", "rawvideo", "-"],
                         capture_output=True, check=True).stdout
    pictures = np.frombuffer(raw, np.uint8).reshape(-1, 108, 192)
    assert len(pictures) == FRAMES
    wrong = {}
    for i, picture in enumerate(pictures):
        for x, y in MARKS:
            cells = [picture[y // 10 + 1:y // 10 + 3, (x + b * CELL) // 10 + 1:(x + b * CELL) // 10 + 3].mean() > 120 for b in range(6)]
            drawn = sum(int(on) << b for b, on in enumerate(cells))
            if drawn != i % CODES:
                wrong[i] = drawn - i % CODES
    assert not wrong, f"{len(wrong)} pictures with the HUD of another one: {dict(list(wrong.items())[:8])}"
