"""Real FFmpeg checks of frame-accurate seeks, including B frames and HUD EOF."""
from pathlib import Path
import subprocess
import numpy as np
import pytest

from src.multifile import VideoClip, VideoTimeline
from src.ffmpeg.kept_segments import plan_kept_segments, segment_inputs
from src.ffmpeg.command_builder import _build_stream_ffmpeg_cmd
from src.export_ranges import ExportRanges

FF = Path(__file__).resolve().parents[1] / 'runtime/common/ffmpeg/ffmpeg.exe'
pytestmark = pytest.mark.skipif(not FF.exists(), reason='bundled FFmpeg required')


def run(args, **kwargs):
    return subprocess.run([str(FF), '-v', 'error', '-y', *args],
                          capture_output=True, check=True, timeout=60, **kwargs).stdout


@pytest.fixture(scope='module')
def source(tmp_path_factory):
    root = tmp_path_factory.mktemp('seek-cuts')
    path = root / 'source.mp4'
    run(['-f', 'lavfi', '-i', 'testsrc2=s=128x72:r=30000/1001:d=8.008',
         '-f', 'lavfi', '-i', 'aevalsrc=0.3*sin(2*PI*(211*t+23*t*t)):s=48000:d=8.008',
         '-c:v', 'libx265', '-x265-params', 'lossless=1:keyint=60:bframes=4:pools=2',
         '-c:a', 'aac', '-shortest', str(path)])
    return path


@pytest.mark.parametrize('cuts,two_files', [
    ([], False),
    ([(0, 239*1001/30000)], False),
    ([(1.001, 6.006)], False),
    ([(0, 1.001), (2.002, 3.003), (5.005, 8.008)], False),
    ([(0.2, 0.9), (1.1, 3.5), (4.0, 6.0)], False),
    ([(7.007, 9.009), (10.01, 14.014)], True),
    ([(i*0.4004+0.2002, i*0.4004+0.4004) for i in range(20)], False),
])
def test_seek_frames_and_hud(source, tmp_path, monkeypatch, cuts, two_files):
    fps = 30000 / 1001
    paths = [source]
    if two_files:
        second = tmp_path / 'second.mp4'
        run(['-i', str(source), '-vf', 'hue=h=90', '-c:v', 'libx265',
             '-x265-params', 'lossless=1:keyint=60:bframes=4:pools=2', '-c:a', 'copy', str(second)])
        paths.append(second)
    timeline = VideoTimeline([VideoClip(p, duration_s=8.008, fps=fps, frame_count=240) for p in paths])
    plan = plan_kept_segments(timeline, cuts, fps, str(FF))
    output = tmp_path / 'out.mp4'
    monkeypatch.setenv('TELEM_CPU_X265_PARAMS', 'lossless=1:pools=2')
    cmd, graph = _build_stream_ffmpeg_cmd(str(FF), segment_inputs(plan) if cuts else ['-i', str(source)], str(output),
        canvas_w=128, canvas_h=72, stream_w=32, stream_h=8, generation_fps=fps,
        render_w=128, render_h=72, resolution_name='source', encoder='cpu',
        cut_regions=cuts, cpu_kept_segments=plan if cuts else None, intel_encoder_profile='fast')
    assert 'select=\'not' not in graph
    # HUD encodes the original source frame ID into grayscale blocks. The
    # marker is checked independently of background video frame parity.
    ids = [s.first + paths.index(Path(s.path))*240 + k for s in plan for k in range(s.frames)]
    hud = np.zeros((len(ids), 8, 32, 4), dtype=np.uint8)
    hud[:, :, :, 3] = 255
    for i, frame in enumerate(ids):
        for bit in range(16):
            hud[i, :, bit*2:bit*2+2, :3] = 210 if frame & (1 << bit) else 40
    result = subprocess.run(cmd, input=hud.tobytes(), capture_output=True, timeout=60)
    assert result.returncode == 0, result.stderr.decode(errors='replace')[-4000:]
    # Below the HUD, lossless output must be byte-identical to sequentially
    # decoded source frames, including the exact first/last frame of every run.
    background_args = ['-vf', 'crop=128:48:0:24', '-pix_fmt', 'yuv420p', '-f', 'rawvideo', '-']
    reference = {str(p): np.frombuffer(run(['-i', str(p), '-an', *background_args]), np.uint8).reshape(-1, 128*48*3//2) for p in paths}
    expected = np.concatenate([reference[s.path][s.first:s.first+s.frames] for s in plan])
    actual = np.frombuffer(run(['-i', str(output), '-an', *background_args]), np.uint8).reshape(-1, expected.shape[1])
    assert actual.shape == expected.shape
    assert np.array_equal(actual, expected)
    marker = np.frombuffer(run(['-i', str(output), '-an', '-vf', 'crop=32:4:0:2,format=gray',
                                '-pix_fmt', 'gray', '-f', 'rawvideo', '-']), np.uint8).reshape(-1, 4, 16, 2).mean(axis=(1, 3))
    decoded_ids = ((marker > 120) * (1 << np.arange(16))).sum(axis=1)
    assert np.array_equal(decoded_ids, ids)
    pcm_args = ['-vn', '-ac', '1', '-ar', '48000', '-f', 'f32le', '-']
    source_audio = {str(p): np.frombuffer(run(['-i', str(p), *pcm_args]), np.float32) for p in paths}
    got_audio = np.frombuffer(run(['-i', str(output), *pcm_args]), np.float32)
    expected_audio = np.concatenate([source_audio[s.path][round(s.start*48000):round((s.start+s.duration)*48000)] for s in plan])
    assert abs(len(got_audio) - len(expected_audio)) <= 1024
    for s in plan:
        start = round(s.output_first / fps * 48000) + 2048
        end = min(start + 4096, round((s.output_first+s.frames) / fps * 48000) - 1024)
        if end <= start:
            continue
        ref = expected_audio[start:end]
        lags = range(-48, 49)
        scores = [np.corrcoef(ref, got_audio[start+lag:end+lag])[0, 1] for lag in lags]
        lag = list(lags)[int(np.argmax(scores))]
        assert abs(lag) <= 2, (s, lag, max(scores))


def test_effective_recuts_use_same_frame_plan(source):
    fps = 30000 / 1001
    ranges = ExportRanges.from_removed([(1.001, 2.002)], 8.008).with_effective_cut(2.002, 3.003)
    timeline = VideoTimeline([VideoClip(source, duration_s=8.008, fps=fps, frame_count=240)])
    plan = plan_kept_segments(timeline, ranges.removed, fps, str(FF))
    assert [s.first + k for s in plan for k in range(s.frames)] == [
        ranges.original_frame(i, fps) for i in range(ranges.effective_frame_count(fps))]


def test_no_audio(source, tmp_path):
    path = tmp_path / 'silent.mp4'
    run(['-i', str(source), '-c:v', 'copy', '-an', str(path)])
    fps = 30000 / 1001
    timeline = VideoTimeline([VideoClip(path, duration_s=8.008, fps=fps, frame_count=240)])
    cuts = [(1.001, 7.007)]
    plan = plan_kept_segments(timeline, cuts, fps, str(FF))
    cmd, graph = _build_stream_ffmpeg_cmd(str(FF), segment_inputs(plan), str(tmp_path / 'silent_out.mp4'),
        canvas_w=128, canvas_h=72, stream_w=2, stream_h=2, render_w=128, render_h=72,
        resolution_name='source', generation_fps=fps, encoder='cpu', cut_regions=cuts, cpu_kept_segments=plan)
    assert '[aout]' not in graph
    result = subprocess.run(cmd, input=bytes(sum(s.frames for s in plan)*16), capture_output=True, timeout=60)
    assert result.returncode == 0, result.stderr.decode(errors='replace')[-3000:]


@pytest.mark.parametrize('rotation', [0, 90, 180, 270])
def test_cpu_cut_export_all_four_orientations(source, tmp_path, monkeypatch, rotation):
    """Regression test for CPU export with cuts across all four orientations (0°, 90°, 180°, 270°)."""
    from src.ffmpeg.displaymatrix import verify_rotation_180_displaymatrix
    from src.ffmpeg.streaming import _inject_rot180_displaymatrix
    from src.telemetry_extract import get_container_rotation

    fps = 30000 / 1001
    cuts = [(1.001, 7.007)]
    rot_src = tmp_path / f"rot_source_{rotation}.mp4"
    if rotation != 0:
        run(['-display_rotation:v:0', str(rotation), '-i', str(source), '-c', 'copy', str(rot_src)])
        container_rot = rotation
    else:
        rot_src = source
        container_rot = 0

    timeline = VideoTimeline([VideoClip(rot_src, duration_s=8.008, fps=fps, frame_count=240)])
    plan = plan_kept_segments(timeline, cuts, fps, str(FF))
    out_mp4 = tmp_path / f"cpu_cut_rot_{rotation}.mp4"

    monkeypatch.setenv('TELEM_CPU_X265_PARAMS', 'lossless=1:pools=2')
    in_args = segment_inputs(plan, noautorotate=bool(container_rot))
    cmd, graph = _build_stream_ffmpeg_cmd(
        ffmpeg_exe=str(FF),
        input_args=in_args,
        output_file=str(out_mp4),
        canvas_w=128,
        canvas_h=72,
        stream_w=128,
        stream_h=72,
        render_w=128,
        render_h=72,
        resolution_name='source',
        generation_fps=fps,
        encoder='cpu',
        cut_regions=cuts,
        cpu_kept_segments=plan,
        container_rotation=container_rot,
        rotation_degrees=container_rot,
    )
    total_frames = sum(s.frames for s in plan)
    hud_bytes = bytes(total_frames * 128 * 72 * 4)
    res = subprocess.run(cmd, input=hud_bytes, capture_output=True, timeout=60)
    assert res.returncode == 0, res.stderr.decode(errors='replace')[-4000:]

    if rotation == 180:
        # In-place tkhd display matrix injection
        _inject_rot180_displaymatrix(str(out_mp4), 128, 72)
        assert verify_rotation_180_displaymatrix(str(out_mp4), 128, 72) is True
        ffprobe = str(FF).replace('ffmpeg.exe', 'ffprobe.exe')
        probed_rot = get_container_rotation(ffprobe, str(out_mp4))
        assert probed_rot == 180
    elif rotation == 0:
        ffprobe = str(FF).replace('ffmpeg.exe', 'ffprobe.exe')
        probed_rot = get_container_rotation(ffprobe, str(out_mp4))
        assert probed_rot == 0

