"""Prepare the HUD model outside Qt's interpreter; arrays use mapped/shared storage."""
from __future__ import annotations
import copy
import io
import pickle
import time
import traceback
from multiprocessing import shared_memory
import numpy as np


class InputSnapshot:
    def __init__(self, ctx):
        self.blocks = []
        descriptors, references = {}, {}
        owner = self
        class Writer(pickle.Pickler):
            def persistent_id(self, obj):
                if not isinstance(obj, np.ndarray) or obj.dtype.hasobject:
                    return None
                identity = id(obj)
                if identity in descriptors:
                    return descriptors[identity]
                references[identity] = obj
                base = obj
                mapped = None
                while base is not None:
                    if isinstance(base, np.memmap) and getattr(base, "filename", None):
                        mapped = base
                    base = getattr(base, "base", None)
                order = "F" if obj.flags.f_contiguous and not obj.flags.c_contiguous else "C"
                if mapped is not None and obj.nbytes and (obj.flags.c_contiguous or obj.flags.f_contiguous):
                    offset = int(mapped.offset) + obj.ctypes.data - mapped.ctypes.data
                    desc = ("file", str(mapped.filename), obj.dtype, obj.shape, offset, order)
                else:
                    block = shared_memory.SharedMemory(create=True, size=max(1, obj.nbytes))
                    owner.blocks.append(block)
                    np.copyto(np.ndarray(obj.shape, dtype=obj.dtype, buffer=block.buf, order=order), obj)
                    desc = ("shared", block.name, obj.dtype, obj.shape, 0, order)
                descriptors[identity] = desc
                return desc
        stream = io.BytesIO()
        try:
            Writer(stream, protocol=5).dump(ctx)
            data = stream.getvalue()
            block = shared_memory.SharedMemory(create=True, size=max(1, len(data)))
            self.blocks.append(block)
            block.buf[:len(data)] = data
            self.name, self.size = block.name, len(data)
        except Exception:
            self.close()
            raise

    def close(self):
        for block in self.blocks:
            block.close()
            block.unlink()
        self.blocks.clear()


def _worker(name, size, output):
    from src import hud_profile
    hud_profile.mark("child.started")
    attached, arrays = [], {}
    _hp = hud_profile.start("child.attach_unpickle_ctx", bytes=size)
    try:
        class Reader(pickle.Unpickler):
            def persistent_load(self, desc):
                if desc in arrays:
                    return arrays[desc]
                kind, location, dtype, shape, offset, order = desc
                if kind == "file":
                    arr = np.memmap(location, dtype=dtype, shape=shape, offset=offset, order=order, mode="r")
                else:
                    block = shared_memory.SharedMemory(name=location)
                    attached.append(block)
                    arr = np.ndarray(shape, dtype=dtype, buffer=block.buf, order=order)
                    arr.flags.writeable = False
                arrays[desc] = arr
                return arr
        block = shared_memory.SharedMemory(name=name)
        try:
            raw = bytes(block.buf[:size])
        finally:
            block.close()
        ctx = Reader(io.BytesIO(raw)).load()
        hud_profile.stop(_hp)
        _hp = hud_profile.start("child.import_model")
        from src.ffmpeg.intel_native_exporter import prepare_intel_hud_data
        hud_profile.stop(_hp)
        _hp = None
        last = [0.0]
        def progress(done, total, label):
            now = time.perf_counter()
            if done == 0 or done >= total or now - last[0] >= .1:
                output.send(("progress", done, total, label))
                last[0] = now
        data = prepare_intel_hud_data(ctx, progress_cb=progress)
        export = data["export_provider"]
        _hp = hud_profile.start("child.pickle_send_result")
        provider_bytes = pickle.dumps(data["provider"], protocol=5)
        output.send(("ready", provider_bytes, data["range_cache"],
                     pickle.dumps(export, protocol=5) if export is not data["provider"] else None))
        hud_profile.stop(_hp, bytes=len(provider_bytes))
    except BaseException:
        output.send(("error", traceback.format_exc()))
    finally:
        hud_profile.flush()  # spawned children exit without running atexit
        output.close()
        # The parent owns shared blocks and releases them after this process exits.
        # NumPy views may still be held by the child's preparation cache here.


def prepare_in_process(ctx, progress_cb=None, cancelled=None):
    import multiprocessing as mp
    from src.prepared_hud_frames import HUDNotReady
    from src.ffmpeg import intel_native_exporter as model
    fingerprint = model.intel_hud_data_fingerprint(ctx)
    with model._HUD_BUILD_LOCK:
        if cancelled is not None and cancelled():
            raise HUDNotReady("NOT READY: nieaktualna generacja przygotowania HUD")
        with model._HUD_DATA_LOCK:
            entry = model._HUD_DATA_STORE.get(fingerprint)
        if entry is not None:
            return entry["data"]
        from src import hud_profile
        _hp = hud_profile.start("proc.input_snapshot")
        snapshot = InputSnapshot(ctx)
        hud_profile.stop(_hp, bytes=snapshot.size, shared_blocks=len(snapshot.blocks))
        receiver, sender = mp.get_context("spawn").Pipe(duplex=False)
        process = mp.get_context("spawn").Process(target=_worker,
                    args=(snapshot.name, snapshot.size, sender), name="PreparedHUDModel", daemon=True)
        t0 = time.perf_counter()
        result = None
        _hp_child = hud_profile.start("proc.child_wall")
        try:
            process.start()
            sender.close()
            while True:
                if cancelled is not None and cancelled():
                    raise HUDNotReady("NOT READY: zmieniono źródło lub ustawienia HUD")
                if receiver.poll(.1):
                    message = receiver.recv()
                    if message[0] == "progress":
                        if progress_cb:
                            progress_cb(*message[1:])
                    elif message[0] == "ready":
                        hud_profile.stop(_hp_child)
                        _hp = hud_profile.start("proc.unpickle_result", bytes=len(message[1]))
                        provider = pickle.loads(message[1])
                        provider.data_layout = model.intel_hud_data_layout(ctx["layout"])
                        provider.prepared_data_layout = copy.deepcopy(provider.data_layout)
                        result = {"provider": provider, "telemetry_cache": provider.cache,
                                  "chart_data": provider.cache.static.chart_data,
                                  "range_cache": message[2], "telemetry_build_kwargs": {}}
                        result["export_provider"] = pickle.loads(message[3]) if message[3] else provider
                        hud_profile.stop(_hp)
                        break
                    else:
                        raise HUDNotReady("NOT READY: proces przygotowania HUD: " + message[1])
                elif not process.is_alive():
                    raise HUDNotReady(f"NOT READY: proces przygotowania HUD zakończył się kodem {process.exitcode}")
            _hp = hud_profile.start("proc.join")
            process.join()
            hud_profile.stop(_hp)
            if process.exitcode != 0:
                raise HUDNotReady(f"NOT READY: błąd finalizacji przygotowania HUD {process.exitcode}")
            with model._HUD_DATA_LOCK:
                model._HUD_DATA_STORE.clear()
                model._HUD_DATA_STORE[fingerprint] = {"data": result, "ctx": dict(ctx),
                                                     "build_s": time.perf_counter() - t0}
            return result
        finally:
            if process.is_alive():
                process.terminate()
                process.join()
            receiver.close()
            sender.close()
            snapshot.close()
