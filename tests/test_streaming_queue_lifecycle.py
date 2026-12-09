"""Deterministic FIFO/lifecycle tests; events gate backpressure, never sleeps."""
import queue
import threading
from types import SimpleNamespace

import pytest

from src.ffmpeg.streaming import _PipeQueueProducer, _pipe_writer_thread, stream_overlay_to_ffmpeg

WAIT = 4


class ObservedQueue(queue.Queue):
    def __init__(self):
        super().__init__(8)
        self.blocked = threading.Event()

    def put(self, item, block=True, timeout=None):
        if self.full():
            self.blocked.set()
        return super().put(item, block, timeout)


class Sink:
    def __init__(self, gate=None, error=None):
        self.items = []
        self.entered = threading.Event()
        self.gate = gate
        self.error = error

    def write(self, item):
        self.entered.set()
        if self.gate is not None:
            assert self.gate.wait(WAIT), 'test did not release writer'
        if self.error:
            raise self.error
        self.items.append(bytes(item))
        return len(item)


class Run:
    def __init__(self, sink=None, audit=None, pool=None):
        self.q = ObservedQueue()
        self.done, self.failed, self.discard, self.cancel = [threading.Event() for _ in range(4)]
        self.stats = dict(frames_written=0, first_frame_time=None, last_frame_time=None)
        self.sink = sink or Sink()
        self.writer = threading.Thread(target=_pipe_writer_thread, args=(
            self.q, self.sink, self.done, pool, self.stats, audit, self.failed, self.discard))
        self.producer = _PipeQueueProducer(self.q, self.writer, self.done, self.failed,
                                           self.discard, self.stats, self.cancel)
        self.writer.start()

    def join(self):
        self.writer.join(WAIT)
        assert not self.writer.is_alive()


def background(fn):
    result = {}
    ended = threading.Event()
    def call():
        try:
            result['value'] = fn()
        except BaseException as exc:
            result['error'] = exc
        finally:
            ended.set()
    t = threading.Thread(target=call)
    t.start()
    return t, ended, result


def completed(task):
    t, ended, result = task
    assert ended.wait(WAIT)
    t.join(WAIT)
    assert not t.is_alive()
    return result


@pytest.mark.parametrize('count', [0, 3, 8, 40])
@pytest.mark.parametrize('audit', [None, SimpleNamespace(increment=lambda *a: None)])
def test_fifo_drain_and_idempotent_eof(count, audit):
    r = Run(audit=audit)
    expected = [str(i).encode() for i in range(count)]
    for item in expected:
        assert r.producer.put(item)
    assert r.producer.finish(WAIT)
    assert r.producer.finish(WAIT)
    r.join()
    assert r.sink.items == expected
    assert r.q.empty()
    with pytest.raises(RuntimeError, match='shutdown'):
        r.producer.put(b'late')


def full_run(error=None):
    gate = threading.Event()
    r = Run(Sink(gate, error))
    assert r.producer.put(b'first')
    assert r.sink.entered.wait(WAIT)
    for i in range(8):
        assert r.producer.put(str(i).encode())
    assert r.q.full()
    return r, gate


def test_full_queue_eof_waits_and_preserves_all_frames():
    r, gate = full_run()
    task = background(lambda: r.producer.finish(WAIT))
    assert r.q.blocked.wait(WAIT)
    assert not task[1].is_set()
    gate.set()
    assert completed(task) == {'value': True}
    r.join()
    assert r.sink.items == [b'first'] + [str(i).encode() for i in range(8)]
    assert r.q.empty()


def test_faster_producer_waits_for_writer():
    r, gate = full_run()
    task = background(lambda: r.producer.put(b'last'))
    assert r.q.blocked.wait(WAIT)
    gate.set()
    assert completed(task) == {'value': True}
    assert r.producer.finish(WAIT)
    r.join()
    assert r.sink.items[-1] == b'last'
    assert len(r.sink.items) == 10


@pytest.mark.parametrize('error', [OSError('pipe broke'), RuntimeError('encoder failed')])
def test_full_queue_writer_failure_preserves_original_error(error):
    r, gate = full_run(error)
    task = background(lambda: r.producer.finish(WAIT))
    assert r.q.blocked.wait(WAIT)
    gate.set()
    assert completed(task)['error'] is error
    r.join()
    assert r.failed.is_set()
    with pytest.raises(type(error)) as caught:
        r.producer.put(b'next')
    assert caught.value is error


def test_cancel_full_queue_does_not_wait_for_capacity():
    r, gate = full_run()
    task = background(lambda: r.producer.finish(WAIT))
    assert r.q.blocked.wait(WAIT)
    r.cancel.set()
    assert completed(task) == {'value': False}
    gate.set()
    r.join()
    assert not r.producer.eof_sent
    assert r.sink.items == [b'first']


def test_writer_exited_before_eof_is_error():
    r = Run()
    r.discard.set()
    r.done.set()
    r.join()
    r.discard.clear()
    r.done.clear()
    with pytest.raises(RuntimeError, match='before EOF'):
        r.producer.finish(WAIT)


def test_restart_has_fresh_queue_and_eof():
    for _ in range(3):
        r = Run()
        assert not r.producer.eof_sent
        assert r.producer.put(b'new attempt')
        assert r.producer.finish(WAIT)
        r.join()
        assert r.sink.items == [b'new attempt']
        assert r.q.empty()


def test_pillow_memoryview_is_written_and_released():
    r = Run()
    view = memoryview(b'RGBA pixels')
    assert r.producer.put((0, view))
    assert r.producer.finish(WAIT)
    r.join()
    assert r.sink.items == [b'RGBA pixels']
    with pytest.raises(ValueError):
        view.tobytes()


def test_shutdown_timeout_is_failure_and_thread_can_be_aborted():
    r, gate = full_run()
    with pytest.raises(TimeoutError):
        r.producer.finish(0)
    r.discard.set()
    r.done.set()
    gate.set()
    r.join()


@pytest.mark.parametrize('flag', ['0', ' 0 '])
def test_generic_forbidden_fallback_never_reaches_cpu(monkeypatch, flag):
    import src.ffmpeg.generic_d3d11_exporter as exporter
    import src.ffmpeg.cpu_x265 as cpu
    error = exporter.GenericFallback('forced unsupported GPU')
    def fail(*a, **k):
        raise error
    def cpu_forbidden(*a, **k):
        pytest.fail('CPU fallback was reached')
    monkeypatch.setenv('TELEM_GENERIC_ALLOW_CPU_FALLBACK', flag)
    monkeypatch.setattr(exporter, 'plan_generic_export', fail)
    monkeypatch.setattr(cpu, 'resolve_cpu_preset', cpu_forbidden)
    with pytest.raises(exporter.GenericFallback) as caught:
        stream_overlay_to_ffmpeg('ffmpeg', 'input.mp4', 'out.mp4', 1, None, 0,
                                 [], [], [], '', {}, {}, encoder='generic')
    assert caught.value is error


@pytest.mark.parametrize('flag', ['1', None])
def test_generic_allowed_or_default_reaches_existing_cpu_policy(monkeypatch, flag):
    import src.ffmpeg.generic_d3d11_exporter as exporter
    import src.ffmpeg.cpu_x265 as cpu
    class CpuPolicyReached(Exception):
        pass
    def fail(*a, **k):
        raise exporter.GenericFallback('forced unsupported GPU')
    def reached(*a, **k):
        raise CpuPolicyReached
    if flag is None:
        monkeypatch.delenv('TELEM_GENERIC_ALLOW_CPU_FALLBACK', raising=False)
    else:
        monkeypatch.setenv('TELEM_GENERIC_ALLOW_CPU_FALLBACK', flag)
    monkeypatch.setattr(exporter, 'plan_generic_export', fail)
    monkeypatch.setattr(cpu, 'resolve_cpu_preset', reached)
    with pytest.raises(CpuPolicyReached):
        stream_overlay_to_ffmpeg('ffmpeg', 'input.mp4', 'out.mp4', 1, None, 0,
                                 [], [], [], '', {}, {}, encoder='generic')


@pytest.mark.parametrize('flush_error', [None, RuntimeError('native flush failed')])
def test_generic_close_flushes_before_mux_eof_even_on_error(flush_error):
    from src.ffmpeg.generic_d3d11_exporter import GenericD3D11Process
    order = []
    proc = GenericD3D11Process.__new__(GenericD3D11Process)
    def finish():
        order.append('flush encoder')
        if flush_error:
            raise flush_error
    proc._finish_pipeline = finish
    proc._mux = SimpleNamespace(stdin=SimpleNamespace(close=lambda: order.append('video EOF')))
    if flush_error:
        with pytest.raises(RuntimeError) as caught:
            proc._close_input()
        assert caught.value is flush_error
    else:
        proc._close_input()
    assert order == ['flush encoder', 'video EOF']


def test_generic_failed_flush_cannot_report_successful_mux_exit():
    from src.ffmpeg.generic_d3d11_exporter import GenericD3D11Process
    proc = GenericD3D11Process.__new__(GenericD3D11Process)
    proc._mux = SimpleNamespace(returncode=0)
    proc._failed = 'native flush failed'
    assert proc.returncode == 1


def test_generic_flush_error_survives_secondary_close_error():
    from src.ffmpeg.generic_d3d11_exporter import GenericD3D11Process
    original = RuntimeError('original native error')
    proc = GenericD3D11Process.__new__(GenericD3D11Process)
    def finish():
        raise original
    def close():
        raise BrokenPipeError('secondary close error')
    proc._finish_pipeline = finish
    proc._mux = SimpleNamespace(stdin=SimpleNamespace(close=close))
    with pytest.raises(RuntimeError) as caught:
        proc._close_input()
    assert caught.value is original


def test_cancel_after_eof_during_writer_drain():
    gate = threading.Event()
    r = Run(Sink(gate))
    r.producer.put(b'accepted')
    assert r.sink.entered.wait(WAIT)
    # Enqueue EOF explicitly so cancellation happens during the join phase.
    assert r.producer.put(None)
    task = background(lambda: r.producer.finish(WAIT))
    r.cancel.set()
    assert completed(task) == {'value': False}
    gate.set()
    r.join()
    assert r.producer.eof_sent


def test_slow_drain_with_continuous_progress_is_not_total_time_limited(monkeypatch):
    import src.ffmpeg.streaming as streaming
    clock = [0.0]
    stats = {'frames_written': 0}
    class SlowWriter:
        def is_alive(self):
            return stats['frames_written'] < 4
        def join(self, timeout):
            clock[0] += 40.0
            stats['frames_written'] += 1
    monkeypatch.setattr(streaming.time, 'monotonic', lambda: clock[0])
    producer = _PipeQueueProducer(queue.Queue(8), SlowWriter(), threading.Event(),
                                 threading.Event(), threading.Event(), stats)
    assert producer.finish(60.0)
    assert clock[0] == 160.0


def test_concurrent_close_waits_for_native_finish_before_mux_eof():
    from src.ffmpeg.generic_d3d11_exporter import GenericD3D11Process
    entered, release, second_attempt = [threading.Event() for _ in range(3)]
    order = []
    proc = GenericD3D11Process.__new__(GenericD3D11Process)
    class ObservedLock:
        def __init__(self):
            self.lock = threading.Lock()
            self.calls = 0
            self.second_was_blocked = None
        def __enter__(self):
            self.calls += 1
            if self.calls == 2:
                acquired = self.lock.acquire(blocking=False)
                self.second_was_blocked = not acquired
                second_attempt.set()
                if not acquired:
                    self.lock.acquire()
            else:
                self.lock.acquire()
        def __exit__(self, *args):
            self.lock.release()
    proc._lock = ObservedLock()
    proc._closed = False
    proc._preview_tap = None
    def native_finish(stats):
        order.append('native finish start')
        entered.set()
        assert release.wait(WAIT)
        order.append('native finish end')
        # Stop after the actual native call, before incidental stats formatting.
        raise RuntimeError('finish result')
    proc._lib = SimpleNamespace(sc_h_generic_pipeline_finish=native_finish)
    proc._mux = SimpleNamespace(stdin=SimpleNamespace(close=lambda: order.append('mux EOF')))
    first = background(proc._close_input)
    assert entered.wait(WAIT)
    def second_close():
        proc._close_input()
    second = background(second_close)
    assert second_attempt.wait(WAIT)
    # Acquisition probe is complete before the main test releases native finish.
    release.set()
    completed(first)
    completed(second)
    assert proc._lock.second_was_blocked is True, order
    assert order.index('native finish end') < order.index('mux EOF'), order


@pytest.mark.parametrize('field', ['frame', 'out_time_us', 'total_size', 'file_size'])
def test_mux_watchdog_resets_only_on_observable_progress(tmp_path, field):
    from src.ffmpeg.streaming import _ProgressWatchdog, _mux_progress_value
    now = [0.0]
    counters = {}
    path = tmp_path / 'incomplete.mp4'
    watchdog = _ProgressWatchdog(lambda: _mux_progress_value(counters, path), 120,
                                 'mux', clock=lambda: now[0])
    for i in range(1, 5):
        now[0] += 100
        if field == 'file_size':
            path.write_bytes(bytes(i))
        else:
            counters[field] = i
        watchdog.check()
    # Mere polling/repeated progress heartbeats must still time out.
    now[0] += 119
    watchdog.check()
    now[0] += 1
    with pytest.raises(TimeoutError, match='no progress'):
        watchdog.check()



def test_cancel_releases_each_shared_memory_view_and_slot_once():
    gate = threading.Event()
    released = []
    pool = SimpleNamespace(release=released.append)
    r = Run(Sink(gate), pool=pool)
    views = [memoryview(bytes([i])) for i in range(9)]
    r.producer.put((0, views[0]))
    assert r.sink.entered.wait(WAIT)
    for i in range(1, 9):
        r.producer.put((i, views[i]))
    assert r.q.full()
    r.cancel.set()
    assert not r.producer.finish(WAIT)
    gate.set()
    r.join()
    assert sorted(released) == list(range(9))
    assert r.q.empty()
    for view in views:
        with pytest.raises(ValueError):
            view.tobytes()
