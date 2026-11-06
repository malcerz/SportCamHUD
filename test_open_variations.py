import ctypes
import os
import sys

bin_dir = r"C:\_DEV\SportCamHUD-generic\runtime\generic\bin"
os.add_dll_directory(bin_dir)

avutil = ctypes.CDLL(os.path.join(bin_dir, "avutil-61.dll"))
avcodec = ctypes.CDLL(os.path.join(bin_dir, "avcodec-63.dll"))
avutil.av_log_set_level(48)

avutil.av_hwframe_ctx_alloc.restype = ctypes.c_void_p
avutil.av_hwframe_ctx_alloc.argtypes = [ctypes.c_void_p]
avcodec.avcodec_find_encoder_by_name.restype = ctypes.c_void_p
avcodec.avcodec_find_encoder_by_name.argtypes = [ctypes.c_char_p]
avcodec.avcodec_alloc_context3.restype = ctypes.c_void_p
avcodec.avcodec_alloc_context3.argtypes = [ctypes.c_void_p]
avcodec.avcodec_open2.restype = ctypes.c_int
avcodec.avcodec_open2.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
avutil.av_buffer_ref.restype = ctypes.c_void_p
avutil.av_buffer_ref.argtypes = [ctypes.c_void_p]
avutil.av_buffer_unref.restype = None
avutil.av_buffer_unref.argtypes = [ctypes.POINTER(ctypes.c_void_p)]
avutil.av_opt_set.restype = ctypes.c_int
avutil.av_opt_set.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int]

class AVHWFramesContext(ctypes.Structure):
    _fields_ = [
        ("av_class", ctypes.c_void_p),
        ("device_ref", ctypes.c_void_p),
        ("device_ctx", ctypes.c_void_p),
        ("hwctx", ctypes.c_void_p),
        ("free", ctypes.c_void_p),
        ("user_opaque", ctypes.c_void_p),
        ("pool", ctypes.c_void_p),
        ("initial_pool_size", ctypes.c_int),
        ("format", ctypes.c_int),
        ("sw_format", ctypes.c_int),
        ("width", ctypes.c_int),
        ("height", ctypes.c_int),
    ]

class AVBufferRef(ctypes.Structure):
    _fields_ = [("buffer", ctypes.c_void_p), ("data", ctypes.POINTER(AVHWFramesContext)), ("size", ctypes.c_size_t)]

class AVD3D11VAFramesContext(ctypes.Structure):
    _fields_ = [
        ("texture", ctypes.c_void_p),
        ("BindFlags", ctypes.c_uint),
        ("MiscFlags", ctypes.c_uint),
    ]

d3d11_dev = ctypes.c_void_p()
avutil.av_hwdevice_ctx_create(ctypes.byref(d3d11_dev), 7, None, None, 0)

qsv_dev = ctypes.c_void_p()
avutil.av_hwdevice_ctx_create_derived(ctypes.byref(qsv_dev), 5, d3d11_dev, 0)

def test_config(desc, pool_size, bind_flags, set_hw_device):
    print(f"\n=== Testing: {desc} (pool={pool_size}, bind={hex(bind_flags)}, set_hw_dev={set_hw_device}) ===")
    enc_frames = ctypes.c_void_p(avutil.av_hwframe_ctx_alloc(d3d11_dev))
    buf_ref = AVBufferRef.from_address(enc_frames.value)
    fc = buf_ref.data.contents
    fc.format = 171 # D3D11
    fc.sw_format = 23 # NV12
    fc.width = 1920
    fc.height = 1080
    fc.initial_pool_size = pool_size

    d3d_fc = AVD3D11VAFramesContext.from_address(fc.hwctx)
    d3d_fc.BindFlags = bind_flags

    r = avutil.av_hwframe_ctx_init(enc_frames)
    if r < 0:
        print(f"d3d11 frames init failed: {r}")
        return

    enc_qsv_frames = ctypes.c_void_p()
    r = avutil.av_hwframe_ctx_create_derived(ctypes.byref(enc_qsv_frames), 114, qsv_dev, enc_frames, 1)
    if r < 0:
        print(f"qsv frames derivation failed: {r}")
        return

    codec = avcodec.avcodec_find_encoder_by_name(b"hevc_qsv")
    c = avcodec.avcodec_alloc_context3(codec)

    # Set width, height, pix_fmt
    ctypes.c_int.from_address(c + 0x70).value = 1920
    ctypes.c_int.from_address(c + 0x74).value = 1080
    ctypes.c_int.from_address(c + 0x88).value = 114 # AV_PIX_FMT_QSV
    
    # Set time_base (1/30) and framerate (30/1)
    ctypes.c_int.from_address(c + 0x54).value = 1
    ctypes.c_int.from_address(c + 0x58).value = 30
    ctypes.c_int.from_address(c + 0x64).value = 30
    ctypes.c_int.from_address(c + 0x68).value = 1

    # Set options
    avutil.av_opt_set(c, b"preset", b"veryfast", 0)
    avutil.av_opt_set(c, b"look_ahead", b"0", 0)

    # Set hw_frames_ctx
    ctypes.c_void_p.from_address(c + 0x228).value = avutil.av_buffer_ref(enc_qsv_frames)

    if set_hw_device:
        ctypes.c_void_p.from_address(c + 0x230).value = avutil.av_buffer_ref(qsv_dev)

    ret = avcodec.avcodec_open2(c, codec, None)
    print(f"--> RESULT avcodec_open2: {ret}")

# 1. Generic default: pool_size=0, bind_flags = 0x228 (RENDER_TARGET | SHADER_RESOURCE | DECODER)
test_config("Generic current", 0, 0x20 | 0x08 | 0x200, False)

# 2. Pool size 16, bind_flags 0x228
test_config("Pool 16, current flags", 16, 0x20 | 0x08 | 0x200, False)

# 3. Pool size 16, without RENDER_TARGET (0x208 = DECODER | SHADER_RESOURCE)
test_config("Pool 16, no render target", 16, 0x08 | 0x200, False)

# 4. Pool size 16, current flags + set hw_device_ctx
test_config("Pool 16, with hw_device_ctx", 16, 0x20 | 0x08 | 0x200, True)
