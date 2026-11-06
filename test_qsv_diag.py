import ctypes
import os
import sys
import traceback

with open(r"C:\_DEV\SportCamHUD-generic\diag_out.txt", "w") as out:
    def log(msg):
        out.write(str(msg) + "\n")
        out.flush()

    try:
        bin_dir = r"C:\_DEV\SportCamHUD-generic\runtime\generic\bin"
        os.add_dll_directory(bin_dir)

        avutil = ctypes.CDLL(os.path.join(bin_dir, "avutil-61.dll"))
        avcodec = ctypes.CDLL(os.path.join(bin_dir, "avcodec-63.dll"))
        avutil.av_log_set_level(48)

        # Set restypes for 64-bit pointers
        avutil.av_hwframe_ctx_alloc.restype = ctypes.c_void_p
        avutil.av_hwframe_ctx_alloc.argtypes = [ctypes.c_void_p]
        avcodec.avcodec_find_encoder_by_name.restype = ctypes.c_void_p
        avcodec.avcodec_alloc_context3.restype = ctypes.c_void_p
        avcodec.avcodec_alloc_context3.argtypes = [ctypes.c_void_p]
        avutil.av_buffer_ref.restype = ctypes.c_void_p
        avutil.av_buffer_ref.argtypes = [ctypes.c_void_p]

        log("Starting test...")

        d3d11_dev = ctypes.c_void_p()
        ret = avutil.av_hwdevice_ctx_create(ctypes.byref(d3d11_dev), 7, None, None, 0)
        log(f"d3d11_dev: {ret}, ptr={hex(d3d11_dev.value or 0)}")

        qsv_dev = ctypes.c_void_p()
        ret = avutil.av_hwdevice_ctx_create_derived(ctypes.byref(qsv_dev), 5, d3d11_dev, 0)
        log(f"qsv_dev: {ret}, ptr={hex(qsv_dev.value or 0)}")

        enc_frames = ctypes.c_void_p(avutil.av_hwframe_ctx_alloc(d3d11_dev))
        log(f"enc_frames allocated: {hex(enc_frames.value or 0)}")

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

        buf_ref = AVBufferRef.from_address(enc_frames.value)
        fc = buf_ref.data.contents
        fc.format = 171 # AV_PIX_FMT_D3D11
        fc.sw_format = 23 # AV_PIX_FMT_NV12
        fc.width = 1920
        fc.height = 1080
        fc.initial_pool_size = 0

        d3d_fc = AVD3D11VAFramesContext.from_address(fc.hwctx)
        d3d_fc.BindFlags = 0x20 | 0x08 | 0x200 # RENDER_TARGET | SHADER_RESOURCE | DECODER
        log(f"BindFlags set to {hex(d3d_fc.BindFlags)}")

        r = avutil.av_hwframe_ctx_init(enc_frames)
        log(f"d3d11 frames init: {r}")

        enc_qsv_frames = ctypes.c_void_p()
        r = avutil.av_hwframe_ctx_create_derived(ctypes.byref(enc_qsv_frames), 114, qsv_dev, enc_frames, 1) # 114 = AV_PIX_FMT_QSV
        log(f"derived qsv frames: {r}, ptr: {hex(enc_qsv_frames.value or 0)}")

        if enc_qsv_frames.value:
            r_init = avutil.av_hwframe_ctx_init(enc_qsv_frames)
            log(f"derived qsv frames init: {r_init}")

        codec = avcodec.avcodec_find_encoder_by_name(b"hevc_qsv")
        log(f"codec: {hex(codec or 0)}")
        c = avcodec.avcodec_alloc_context3(codec)
        log(f"codec context: {hex(c or 0)}")

        log("Test finished successfully!")
    except Exception as e:
        log("Exception: " + traceback.format_exc())
