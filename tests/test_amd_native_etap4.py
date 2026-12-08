import ast
from textwrap import dedent
from pathlib import Path

from src.ffmpeg.amd_native_exporter import AMD_NATIVE_ABI_VERSION, _AMD_DECODE_MODES


ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / "src" / "native" / "amd" / "d3d11_amf_pipeline" / "src"


def test_etap4_abi_and_explicit_decode_modes():
    assert AMD_NATIVE_ABI_VERSION >= 4
    assert _AMD_DECODE_MODES["GPU_HUD_CPU_DECODE_REFERENCE"] == 0
    assert _AMD_DECODE_MODES["GPU_HUD_D3D11VA"] == 1


def test_d3d11va_path_exposes_source_reader_surface_api():
    source = (NATIVE / "sc_h_amd_native.cpp").read_text(encoding="utf-8")
    assert "sc_h_amd_read_video_sample" in source
    assert "IMFDXGIBuffer" in source
    assert "dxgiBuffer->GetResource" in source
    assert "MF_SOURCE_READERF_STREAMTICK" in source
    assert "MF_SOURCE_READERF_ENDOFSTREAM" in source


def test_d3d11va_process_path_never_uploads_cpu_nv12():
    source = (NATIVE / "sc_h_amd_native.cpp").read_text(encoding="utf-8")
    process = source[source.index("SC_H_EXPORT int sc_h_amd_process_frame"):]
    process = process[:process.index("SC_H_EXPORT int sc_h_amd_flush")]
    assert "ctx->pPendingDecodedTex" in process
    assert "CopySubresourceRegion" in process
    assert "sc_h_amd_update_video_frame" not in process


def test_vp_can_consume_decoder_subresource_directly():
    source = (NATIVE / "d3d11_vp_pipeline.cpp").read_text(encoding="utf-8")
    assert "D3D11VideoProcessorPipeline::CanUseInputSurface" in source
    assert "viewDesc.Texture2D.ArraySlice = arrayIndex" in source
    assert "VideoProcessorSetStreamRotation" in source


def test_d3d11va_range_conversion_is_explicit_and_isolated():
    source = (NATIVE / "d3d11_vp_pipeline.cpp").read_text(encoding="utf-8")
    assert "D3D11VideoProcessorPipeline::NormalizeD3D11VARangeNV12" in source
    assert "219u * yValue" in source
    assert "centered * 224" in source
    policy = source.split("static int GetNormalizePassCount() {", 1)[1].split("\n}", 1)[0]
    assert "if (fusedMode == 1)" in policy
    assert "return 0;" in policy
    assert 'getenv("AMD_NORMALIZE_PASSES")' in policy
    assert "env ? atoi(env) : 1" in policy
    normalize = source.split("bool D3D11VideoProcessorPipeline::NormalizeD3D11VARangeNV12", 1)[1]
    normalize = normalize.split("\n}", 1)[0]
    assert "passCount = GetNormalizePassCount()" in normalize
    assert "pass < (UINT)passCount" in normalize
    assert "CSSetUnorderedAccessViews(0, 2, outputs" in normalize
    assert "m_context->Dispatch" in normalize
    assert "normalizeD3D11VARange && !skipNormalize && !sdrExact" in source
    native = (NATIVE / "sc_h_amd_native.cpp").read_text(encoding="utf-8")
    process = native[native.index("SC_H_EXPORT int sc_h_amd_process_frame"):]
    process = process[:process.index("SC_H_EXPORT int sc_h_amd_flush")]
    assert "doHUD, d3d11Decode" in process


def test_python_d3d11va_branch_does_not_start_rawvideo_pipe():
    source = (ROOT / "src" / "ffmpeg" / "amd_native_exporter.py").read_text(
        encoding="utf-8"
    )
    pipe_setup = source[source.index("cmd_decode: list[str] | None = None"):]
    pipe_setup = pipe_setup[:pipe_setup.index("# Main Frame Processing Loop")]
    assert "if not use_d3d11va:" in pipe_setup
    pipe_setup = pipe_setup[:pipe_setup.index("# ── ETAP 5N")]
    guarded = ast.parse(dedent("    " + pipe_setup))
    branch, = (node for node in guarded.body if isinstance(node, ast.If))
    assert ast.unparse(branch.test) == "not use_d3d11va"
    always = ast.Module(body=[node for node in guarded.body if node is not branch], type_ignores=[])
    software = ast.Module(body=branch.body, type_ignores=[])
    hardware = ast.Module(body=branch.orelse, type_ignores=[])
    assert "subprocess.Popen(cmd_decode" in ast.unparse(software)
    assert '"rawvideo"' in pipe_setup
    assert "cpu_pipe_name" in ast.unparse(software)
    for path in (always, hardware):
        assert "subprocess.Popen" not in ast.unparse(path)
        assert "ConnectNamedPipe" not in ast.unparse(path)
    assert "FFmpeg rawvideo decoder pipe: OFF" in pipe_setup
