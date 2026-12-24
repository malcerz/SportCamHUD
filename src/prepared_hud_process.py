"""Prepare the HUD model outside Qt's interpreter; arrays use mapped/shared storage."""
from __future__ import annotations
import copy
from datetime import datetime
import io
import os
import pickle
import shutil
import struct
import tempfile
import threading
import time
from pathlib import Path
import traceback
from multiprocessing import shared_memory
import numpy as np

_SNAPSHOT_MAGIC = b"SHP1"
_SAMPLE_LIST_MIN = 4096      # plain (datetime, value) lists from here on travel as native pickle chunks
_SAMPLE_LIST_CHUNK = 2048    # one chunk is what the GUI thread may have to wait for


def _is_sample_list(obj) -> bool:
    return (type(obj) is list and len(obj) >= _SAMPLE_LIST_MIN
            and type(obj[0]) is tuple and bool(obj[0]) and type(obj[0][0]) is datetime)


class InputSnapshot:
    def __init__(self, ctx):
        self.blocks = []
        descriptors, references = {}, {}
        staged = []
        cursor = [0]

        def stage(array, order="C"):
            off = (cursor[0] + 63) & ~63
            staged.append((array, off, order))
            cursor[0] = off + int(array.nbytes)
            return off

        class Writer(pickle.Pickler):
            def persistent_id(self, obj):
                if _is_sample_list(obj):
                    # DJI and Insta360 keep per-frame channels as plain lists.  This callback runs
                    # once per pickled object, so descending into them meant over a million Python
                    # calls that starved the GUI thread for most of a second (P10.61F2).
                    identity = id(obj)
                    if identity not in descriptors:
                        references[identity] = obj
                        parts = []
                        for i in range(0, len(obj), _SAMPLE_LIST_CHUNK):
                            raw = np.frombuffer(pickle.dumps(obj[i:i + _SAMPLE_LIST_CHUNK], protocol=5), dtype=np.uint8)
                            parts.append((stage(raw), int(raw.nbytes)))
                        descriptors[identity] = ("samples", None, None, None, tuple(parts), None)
                    return descriptors[identity]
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
                    desc = ("packed", None, obj.dtype, obj.shape, stage(obj, order), order)
                descriptors[identity] = desc
                return desc

        stream = io.BytesIO()
        try:
            Writer(stream, protocol=5).dump(ctx)
            data = stream.getvalue()
            packed_name_bytes = b""
            if staged:
                arr_block = shared_memory.SharedMemory(create=True, size=max(1, cursor[0]))
                self.blocks.append(arr_block)
                for obj, off, order in staged:
                    if obj.nbytes:
                        dst = np.ndarray(obj.shape, dtype=obj.dtype, buffer=arr_block.buf, offset=off, order=order)
                        np.copyto(dst, obj)
                packed_name_bytes = arr_block.name.encode("utf-8")
            header = _SNAPSHOT_MAGIC + struct.pack("<I", len(packed_name_bytes)) + packed_name_bytes
            total_len = len(header) + len(data)
            block = shared_memory.SharedMemory(create=True, size=max(1, total_len))
            self.blocks.append(block)
            block.buf[:len(header)] = header
            block.buf[len(header):total_len] = data
            self.name = block.name
            self.size = len(data)
            self._wire_size = total_len
        except Exception:
            self.close()
            raise

    def close(self):
        for block in self.blocks:
            block.close()
            block.unlink()
        self.blocks.clear()


GENERATION_PREFIX = "SportCamHUD_prepared_gen_"


def _worker(name, size, output, work_dir=None, capture_profile=False):
    from src import hud_profile
    if capture_profile:
        hud_profile.enable_child_capture()
    if work_dir:
        # Every temp file/dir of this process lands inside the directory the PARENT created for this
        # generation, so a terminate() of this process cannot hide anything from the parent.
        tempfile.tempdir = str(work_dir)
    hud_profile.mark("child.started")
    attached, arrays = [], {}
    _hp = hud_profile.start("child.attach_unpickle_ctx", bytes=size)
    try:
        block = shared_memory.SharedMemory(name=name)
        try:
            raw = bytes(block.buf[:size])
        finally:
            block.close()
        packed_block = None
        if len(raw) >= 8 and raw[:4] == _SNAPSHOT_MAGIC:
            nlen = struct.unpack("<I", raw[4:8])[0]
            if nlen > 0:
                packed_name = raw[8:8 + nlen].decode("utf-8")
                packed_block = shared_memory.SharedMemory(name=packed_name)
                attached.append(packed_block)
            raw = raw[8 + nlen:]

        class Reader(pickle.Unpickler):
            def persistent_load(self, desc):
                if desc in arrays:
                    return arrays[desc]
                kind, location, dtype, shape, offset, order = desc
                if kind == "samples":
                    samples = arrays[desc] = []
                    for off, size in offset:
                        samples.extend(pickle.loads(packed_block.buf[off:off + size]))
                    return samples
                if kind == "file":
                    arr = np.memmap(location, dtype=dtype, shape=shape, offset=offset, order=order, mode="r")
                elif kind == "packed":
                    arr = np.ndarray(shape, dtype=dtype, buffer=packed_block.buf, offset=offset, order=order)
                    arr.flags.writeable = False
                else:
                    sh_block = shared_memory.SharedMemory(name=location)
                    attached.append(sh_block)
                    arr = np.ndarray(shape, dtype=dtype, buffer=sh_block.buf, offset=offset, order=order)
                    arr.flags.writeable = False
                arrays[desc] = arr
                return arr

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
        export_bytes = pickle.dumps(export, protocol=5) if export is not data["provider"] else None
        hud_profile.stop(_hp, bytes=len(provider_bytes))
        child_events = hud_profile.take_child_events() if capture_profile else None
        output.send(("ready", provider_bytes, data["range_cache"], export_bytes, child_events))
    except BaseException:
        output.send(("error", traceback.format_exc()))
        if "data" in locals() and isinstance(data, dict):
            p = data.get("provider")
            e = data.get("export_provider")
            if e is not None and e is not p and hasattr(e, "cleanup"):
                try:
                    e.cleanup()
                except Exception:
                    pass
            if p is not None and hasattr(p, "cleanup"):
                try:
                    p.cleanup()
                except Exception:
                    pass
    finally:
        hud_profile.flush()  # spawned children exit without running atexit
        output.close()
        # The parent owns shared blocks and releases them after this process exits.
        # NumPy views may still be held by the child's preparation cache here.


_WARM_LOCK = threading.Lock()
_WARM = None  # {"process", "tasks", "receiver"}: a started model process waiting for its input


def _warm_main(tasks, output):
    """Model process started ahead of its input: import first, then wait for the snapshot."""
    from src import hud_profile
    hud_profile.mark("child.warm_started")
    try:
        from src.ffmpeg.intel_native_exporter import prepare_intel_hud_data  # noqa: F401
    except BaseException:
        pass  # _worker repeats the import and reports the failure through ``output``
    hud_profile.mark("child.warm_ready")
    try:
        task = tasks.recv()
    except (EOFError, OSError):
        task = None
    finally:
        tasks.close()
    if task is None:
        hud_profile.flush()
        output.close()
        return
    _worker(
        task[0], task[1], output,
        task[2] if len(task) > 2 else None,
        bool(task[3]) if len(task) > 3 else False,
    )


def _release_warm(warm):
    for key in ("tasks", "receiver"):
        try:
            warm[key].close()
        except Exception:
            pass
    process = warm["process"]
    if process.is_alive():
        process.terminate()
    process.join(2)


def prewarm():
    """Start the model process while the project is still loading (idempotent).

    Process creation and the model imports then run beside the MP4/telemetry
    read instead of after it.  The process holds no project data until
    ``prepare_in_process`` hands it a snapshot; an unused one is reused by the
    next load or released by ``discard_warm``.
    """
    global _WARM
    import multiprocessing as mp
    with _WARM_LOCK:
        if _WARM is not None:
            if _WARM["process"].is_alive():
                return
            _release_warm(_WARM)
            _WARM = None
        context = mp.get_context("spawn")
        receiver, sender = context.Pipe(duplex=False)
        task_receiver, tasks = context.Pipe(duplex=False)
        process = context.Process(target=_warm_main, args=(task_receiver, sender),
                                  name="PreparedHUDModel", daemon=True)
        try:
            process.start()
        except Exception:
            for end in (receiver, sender, task_receiver, tasks):
                end.close()
            raise
        sender.close()
        task_receiver.close()
        _WARM = {"process": process, "tasks": tasks, "receiver": receiver, "environ": dict(os.environ)}


def discard_warm():
    """Release a prewarmed model process that no preparation consumed."""
    global _WARM
    with _WARM_LOCK:
        warm, _WARM = _WARM, None
    if warm is not None:
        _release_warm(warm)


def _take_warm():
    global _WARM
    with _WARM_LOCK:
        warm, _WARM = _WARM, None
    # A process started under a different environment (e.g. an export changed
    # it since) is not equivalent to one started now: start a fresh one instead.
    if warm is not None and (not warm["process"].is_alive() or warm["environ"] != dict(os.environ)):
        _release_warm(warm)
        return None
    return warm


_ACTIVE_PREP = threading.Condition()
_ACTIVE_PREP_COUNT = [0]


def wait_for_preparations(timeout: float = 10.0) -> bool:
    """Wait until every prepare_in_process() has stopped its worker and settled its TEMP data."""
    end = time.monotonic() + timeout
    with _ACTIVE_PREP:
        while _ACTIVE_PREP_COUNT[0] > 0:
            left = end - time.monotonic()
            if left <= 0:
                return False
            _ACTIVE_PREP.wait(left)
    return True


def _make_generation_dir() -> Path:
    """Parent-owned directory of ONE preparation generation; the worker only writes inside it."""
    return Path(tempfile.mkdtemp(prefix=GENERATION_PREFIX))


def _stop_worker(process) -> bool:
    """Stop the worker and CONFIRM it is gone (its mmaps/handles die with it)."""
    try:
        if process.is_alive():
            process.terminate()
            process.join(5)
        if process.is_alive() and hasattr(process, "kill"):
            process.kill()
            process.join(5)
        return not process.is_alive()
    except Exception:
        return False


def _is_plain_dir(path: Path) -> bool:
    import stat
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:  # symlink / junction
        return False
    return stat.S_ISDIR(st.st_mode)


def _remove_generation_dir(root: Path) -> bool:
    """Remove the generation directory created by THIS parent. Only call after the worker exited.

    Refuses anything that is not a direct child of the temp dir named like a generation, or that is a
    link: nothing outside the own directory is ever followed or deleted.
    """
    try:
        tmp = Path(tempfile.gettempdir()).resolve()
        ok = (root.name.startswith(GENERATION_PREFIX) and root.parent.resolve() == tmp and _is_plain_dir(root))
    except OSError:
        ok = False
    if not ok:
        if not Path(root).exists():
            return True
        print(f"[HUD TEMP] refused to remove {root}: not a plain generation directory", flush=True)
        return False
    last = None
    for _ in range(8):
        try:
            shutil.rmtree(root)
            print(f"[HUD TEMP] cleaned up {root}", flush=True)
            return True
        except FileNotFoundError:
            return True
        except OSError as exc:
            last = exc
            time.sleep(0.1)
    print(f"[HUD TEMP] generation cleanup error for {root}: {last}", flush=True)
    return False


def _adopt_child_provider(provider, root: Path) -> None:
    """The child reports paths: trust none that is not directly inside our generation directory."""
    ok = False
    try:
        td = getattr(provider, "_temp_dir", None)
        ok = td is not None and Path(td).resolve().parent == root.resolve()
    except OSError:
        ok = False
    if not ok:
        provider._temp_dir = None   # never let cleanup() act on a path the child made up
        provider._snapshot = None
        provider.cleanup(force=True)
        from src.prepared_hud_frames import HUDNotReady
        raise HUDNotReady("NOT READY: proces przygotowania HUD zglosil katalog poza katalogiem generacji")
    provider._owner_root = root


def prepare_in_process(ctx, progress_cb=None, cancelled=None):
    with _ACTIVE_PREP:
        _ACTIVE_PREP_COUNT[0] += 1
    try:
        return _prepare_in_process(ctx, progress_cb, cancelled)
    finally:
        with _ACTIVE_PREP:
            _ACTIVE_PREP_COUNT[0] -= 1
            _ACTIVE_PREP.notify_all()


def _prepare_in_process(ctx, progress_cb=None, cancelled=None):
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
                ensured = model._ensure_data_export_provider(
                    entry.get("data"),
                    (ctx.get("layout") or {}).get("cut_regions"),
                )
                if ensured is not None:
                    return ensured
                model._HUD_DATA_STORE.pop(fingerprint, None)
        from src import hud_profile
        _hp = hud_profile.start("proc.input_snapshot")
        snapshot = InputSnapshot(ctx)
        hud_profile.stop(_hp, bytes=snapshot.size, shared_blocks=len(snapshot.blocks))
        receiver = sender = process = None
        root = None
        stored = False
        provider = result = None
        try:
            root = _make_generation_dir()
        except BaseException:
            snapshot.close()
            raise
        from src.project_load_log import get_active_load_log, is_load_logging_active, record_subprocess
        capture_profile = is_load_logging_active()
        try:
            warm = _take_warm()
            wire_size = getattr(snapshot, "_wire_size", snapshot.size)
            if warm is not None:
                # The process was started during project loading; it only needs its input.
                try:
                    warm["tasks"].send((snapshot.name, wire_size, str(root), capture_profile))
                    warm["tasks"].close()
                    process, receiver = warm["process"], warm["receiver"]
                except Exception:
                    _release_warm(warm)
            warm_used = process is not None
            if process is None:
                receiver, sender = mp.get_context("spawn").Pipe(duplex=False)
                process = mp.get_context("spawn").Process(target=_worker,
                            args=(snapshot.name, wire_size, sender, str(root), capture_profile), name="PreparedHUDModel", daemon=True)
        except BaseException:
            snapshot.close()
            _remove_generation_dir(root)   # no worker was started: nothing can map it
            raise
        t0 = time.perf_counter()
        t0_ns = time.perf_counter_ns()
        _hp_child = hud_profile.start("proc.child_wall", prewarmed=warm_used)
        try:
            if not warm_used:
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
                        _adopt_child_provider(provider, root)
                        provider.data_layout = model.intel_hud_data_layout(ctx["layout"])
                        provider.prepared_data_layout = copy.deepcopy(provider.data_layout)
                        result = {"provider": provider, "telemetry_cache": provider.cache,
                                  "chart_data": provider.cache.static.chart_data,
                                  "range_cache": message[2], "telemetry_build_kwargs": {}}
                        result["export_provider"] = provider
                        if message[3]:
                            export = pickle.loads(message[3])
                            result["export_provider"] = export
                            _adopt_child_provider(export, root)
                        if len(message) > 4 and message[4]:
                            active_log = get_active_load_log()
                            if active_log is not None:
                                active_log.ingest_child_hud_events(message[4])
                        hud_profile.stop(_hp)
                        break
                    else:
                        raise HUDNotReady("NOT READY: proces przygotowania HUD: " + message[1])
                elif not process.is_alive():
                    raise HUDNotReady(f"NOT READY: proces przygotowania HUD zakończył się kodem {process.exitcode}")
            _hp = hud_profile.start("proc.join")
            process.join()
            hud_profile.stop(_hp)
            if capture_profile:
                record_subprocess(
                    "PreparedHUDModel",
                    f"prepare_hud_model(prewarmed={warm_used})",
                    (time.perf_counter_ns() - t0_ns) / 1_000_000.0,
                    rc=int(process.exitcode or 0),
                    detail=f"frames={ctx.get('total_frames')}",
                    t_start_ns=t0_ns,
                )
            if process.exitcode != 0:
                raise HUDNotReady(f"NOT READY: błąd finalizacji przygotowania HUD {process.exitcode}")
            with model._HUD_DATA_LOCK:
                model.clear_hud_data_store()
                model._HUD_DATA_STORE[fingerprint] = {"data": result, "ctx": dict(ctx),
                                                     "build_s": time.perf_counter() - t0}
                stored = True
            return result
        finally:
            # 1. The worker first: terminate() gives no chance to its own finally blocks. Only a
            #    CONFIRMED exit proves nobody maps the files any more.
            exited = _stop_worker(process)
            for end in (receiver, sender):
                try:
                    if end is not None:
                        end.close()
                except Exception:
                    pass
            snapshot.close()
            if not stored:
                # 2. Results that were received but never published belong to this generation.
                seen = set()
                for p in ((result or {}).get("export_provider"), (result or {}).get("provider"), provider):
                    if p is not None and id(p) not in seen and hasattr(p, "cleanup"):
                        seen.add(id(p))
                        try:
                            p.cleanup()
                        except Exception:
                            pass
                # 3. Then the generation directory, whatever the child managed to create in it.
                if exited:
                    _remove_generation_dir(root)
                else:
                    msg = (f"NOT READY: nie potwierdzono zakonczenia procesu przygotowania HUD; "
                           f"dane zachowane w {root}")
                    print("[HUD TEMP] " + msg, flush=True)
                    from src.prepared_hud_frames import HUDNotReady
                    raise HUDNotReady(msg)
