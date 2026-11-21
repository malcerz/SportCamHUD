"""Read exported CPU package sensors; never load a driver or estimate watts.

Optional publishers: HWiNFO shared memory v2 or LibreHardwareMonitor WMI.
Sensor labels/domains are kept distinct from GPU, SoC and whole-machine power.
"""
import ctypes as C
from ctypes import wintypes as W
import json
import math
import struct
import subprocess
import threading
import time


PACKAGE_NAMES = {'cpu package', 'cpu package power', 'cpu package power (smu)'}

CORETEMP_MAPPING = 'CoreTempMappingObjectEx'  # session-local name, as created by Core Temp
CORETEMP_STALE_S = 10.0


class StaleCpuPowerError(RuntimeError):
    """Raised when a CPU power shared-memory source stops refreshing fPower[0]."""


class CoreTempSharedDataEx(C.Structure):
    """Official Core Temp SDK layout (alcpu.com/CoreTemp/developers.html), 4-byte alignment."""
    _pack_ = 4
    _fields_ = [
        ('uiLoad', C.c_uint32*256), ('uiTjMax', C.c_uint32*128),
        ('uiCoreCnt', C.c_uint32), ('uiCPUCnt', C.c_uint32),
        ('fTemp', C.c_float*256), ('fVID', C.c_float), ('fCPUSpeed', C.c_float),
        ('fFSBSpeed', C.c_float), ('fMultiplier', C.c_float), ('sCPUName', C.c_char*100),
        ('ucFahrenheit', C.c_ubyte), ('ucDeltaToTjMax', C.c_ubyte),
        # uiStructVersion >= 2
        ('ucTdpSupported', C.c_ubyte), ('ucPowerSupported', C.c_ubyte),
        ('uiStructVersion', C.c_uint32), ('uiTdp', C.c_uint32*128),
        ('fPower', C.c_float*128), ('fMultipliers', C.c_float*256),
    ]


assert C.sizeof(CoreTempSharedDataEx) == 4740
_coretemp_seen = [b'', 0.0]  # last raw snapshot, monotonic time it first appeared
_CORETEMP_POWER_OFFSET = CoreTempSharedDataEx.fPower.offset  # 3204
_CORETEMP_POWER_SLICE = slice(_CORETEMP_POWER_OFFSET, _CORETEMP_POWER_OFFSET + 4)


def parse_coretemp_telemetry(raw):
    """Extract validated fPower[0] and companion CPU telemetry used to verify freshness."""
    watts = parse_coretemp_package_power(raw)
    data = CoreTempSharedDataEx.from_buffer_copy(raw[:C.sizeof(CoreTempSharedDataEx)])
    n_cores = max(1, min(int(data.uiCoreCnt), 256))
    loads = tuple(int(data.uiLoad[i]) for i in range(n_cores))
    temps = tuple(round(float(data.fTemp[i]), 3) for i in range(n_cores))
    vid = round(float(data.fVID), 5)
    cpu_speed = round(float(data.fCPUSpeed), 2)
    return {
        'watts': watts,
        'power_raw': bytes(raw[_CORETEMP_POWER_SLICE]),
        'loads': loads,
        'avg_load': sum(loads) / len(loads),
        'temps': temps,
        'avg_temp': sum(temps) / len(temps),
        'vid': vid,
        'cpu_speed': cpu_speed,
        'telemetry_sig': (loads, temps, vid, cpu_speed),
    }


class _CoreTempFreshnessTracker:
    """Tracks Core Temp SHM and fPower[0] freshness without assuming constant watts = fault.

    Whole-struct silence beyond ``CORETEMP_STALE_S`` indicates a frozen publisher.
    If non-power telemetry (loads, temperatures, VID, frequency) actively changes across
    publisher refreshes while ``fPower[0]`` remains bit-identical, ``fPower[0]`` is stale.
    """

    def __init__(self):
        self.reset()

    def reset(self):
        self.last_raw = b''
        self.last_raw_ts = 0.0
        self.last_power_raw = b''
        self.last_power_ts = 0.0
        self.last_tel_sig = None
        self.power_changed = False
        self.clean_shm_updates = 0
        self.stale_telemetry_polls = 0
        self.stale_telemetry_since = None
        self.load_min = self.load_max = None
        self.temp_min = self.temp_max = None
        self.vid_min = self.vid_max = None
        self.speed_min = self.speed_max = None
        self.stale_detected = False

    def _reset_spans(self, info):
        self.load_min = self.load_max = info['avg_load']
        self.temp_min = self.temp_max = info['avg_temp']
        self.vid_min = self.vid_max = info['vid']
        self.speed_min = self.speed_max = info['cpu_speed']

    def _update_spans(self, info):
        self.load_min = min(self.load_min, info['avg_load'])
        self.load_max = max(self.load_max, info['avg_load'])
        self.temp_min = min(self.temp_min, info['avg_temp'])
        self.temp_max = max(self.temp_max, info['avg_temp'])
        self.vid_min = min(self.vid_min, info['vid'])
        self.vid_max = max(self.vid_max, info['vid'])
        self.speed_min = min(self.speed_min, info['cpu_speed'])
        self.speed_max = max(self.speed_max, info['cpu_speed'])

    def has_telemetry_divergence(self):
        if self.load_min is None:
            return False
        return (
            (self.load_max - self.load_min) >= 4.0
            or (self.temp_max - self.temp_min) >= 1.2
            or (self.vid_max - self.vid_min) >= 0.02
            or (self.speed_max - self.speed_min) >= 100.0
        )

    def is_confirmed(self):
        if self.stale_detected or not self.last_raw:
            return False
        if self.power_changed:
            return True
        if self.has_telemetry_divergence() or self.stale_telemetry_polls >= 4:
            return False
        return self.clean_shm_updates >= 2

    def check(self, raw, now, stale_s=None):
        if not _coretemp_seen[0] and self.last_raw:
            self.reset()
        info = parse_coretemp_telemetry(raw)
        limit_s = CORETEMP_STALE_S if stale_s is None else stale_s
        if not self.last_raw:
            self.last_raw = raw
            self.last_raw_ts = now
            self.last_power_raw = info['power_raw']
            self.last_power_ts = now
            self.last_tel_sig = info['telemetry_sig']
            self.stale_detected = False
            self._reset_spans(info)
            _coretemp_seen[:] = [raw, now]
            return info['watts']

        if raw == self.last_raw:
            if self.stale_detected:
                raise StaleCpuPowerError('Core Temp: fPower[0] nie jest aktualizowane')
            if now - self.last_raw_ts > limit_s:
                self.stale_detected = True
                raise StaleCpuPowerError('Core Temp: dane nie są odświeżane')
            return info['watts']

        self.last_raw = raw
        self.last_raw_ts = now
        _coretemp_seen[:] = [raw, now]

        if info['power_raw'] != self.last_power_raw:
            self.last_power_raw = info['power_raw']
            self.last_power_ts = now
            self.power_changed = True
            self.stale_detected = False
            self.stale_telemetry_polls = 0
            self.stale_telemetry_since = None
            self.clean_shm_updates += 1
            self._reset_spans(info)
            self.last_tel_sig = info['telemetry_sig']
            return info['watts']

        # fPower[0] bit-identical while shared-memory snapshot changed.
        self._update_spans(info)
        if info['telemetry_sig'] != self.last_tel_sig:
            self.stale_telemetry_polls += 1
            if self.stale_telemetry_since is None:
                self.stale_telemetry_since = now
            self.last_tel_sig = info['telemetry_sig']
            diverged = self.has_telemetry_divergence()
            elapsed_tel = now - self.stale_telemetry_since
            if (self.stale_telemetry_polls >= 2 and diverged) or (
                self.stale_telemetry_polls >= 4 and elapsed_tel >= 3.0
            ) or self.stale_detected:
                self.stale_detected = True
                raise StaleCpuPowerError(
                    'Core Temp: fPower[0] nie jest aktualizowane mimo zmian telemetrii CPU'
                )
            if not diverged:
                self.clean_shm_updates += 1
        else:
            if self.stale_detected:
                raise StaleCpuPowerError(
                    'Core Temp: fPower[0] nie jest aktualizowane mimo zmian telemetrii CPU'
                )
            # Non-power update with steady load/temp: counts as clean heartbeat only when
            # there has been no load/temperature divergence with frozen fPower[0].
            if not self.has_telemetry_divergence():
                self.clean_shm_updates += 1
        return info['watts']


_coretemp_tracker = _CoreTempFreshnessTracker()


def is_elevated():
    """Diagnostic only: the application never requests elevation itself."""
    try:
        return bool(C.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def parse_coretemp_package_power(raw):
    """Return CPU package watts from a raw CoreTempSharedDataEx snapshot.

    fPower[] semantics are not documented by the SDK.  Core Temp fills one entry
    per physical processor with its *Package* power in watts (verified against
    the Core Temp window on Ryzen 7 7730U: only fPower[0] is populated).  A
    reading is accepted only when that interpretation is unambiguous; uiTdp[]
    (design power, not a measurement) is never used.
    """
    if len(raw) < C.sizeof(CoreTempSharedDataEx):
        raise RuntimeError('Core Temp: za mała struktura pamięci współdzielonej')
    data = CoreTempSharedDataEx.from_buffer_copy(raw)
    if data.uiStructVersion < 2:
        raise RuntimeError(f'Core Temp: wersja struktury {data.uiStructVersion} bez danych mocy')
    if not data.ucPowerSupported:
        raise RuntimeError('Core Temp: ucPowerSupported=0 (procesor bez pomiaru mocy)')
    if data.uiCPUCnt != 1 or not 1 <= data.uiCoreCnt <= 256:
        raise RuntimeError(f'Core Temp: niejednoznaczna topologia (CPU={data.uiCPUCnt}, rdzenie={data.uiCoreCnt})')
    if any(data.fPower[i] != 0.0 for i in range(1, 128)):
        raise RuntimeError('Core Temp: wiele wpisów fPower[] — brak jednoznacznego CPU Package Power')
    watts = float(data.fPower[0])
    if not math.isfinite(watts) or not 0.0 < watts < 1000.0:
        raise RuntimeError('Core Temp: brak dostępnego odczytu mocy (fPower[0] puste)')
    return watts


def coretemp_package_power():
    k = C.WinDLL('kernel32', use_last_error=True)
    k.OpenFileMappingW.argtypes = [W.DWORD, W.BOOL, W.LPCWSTR]
    k.OpenFileMappingW.restype = W.HANDLE
    k.MapViewOfFile.argtypes = [W.HANDLE, W.DWORD, W.DWORD, W.DWORD, C.c_size_t]
    k.MapViewOfFile.restype = C.c_void_p
    k.UnmapViewOfFile.argtypes = [C.c_void_p]
    k.CloseHandle.argtypes = [W.HANDLE]
    size = C.sizeof(CoreTempSharedDataEx)
    # Opened and closed on every read: once Core Temp exits the mapping
    # disappears, and a restarted Core Temp is picked up without stale handles.
    handle = k.OpenFileMappingW(4, False, CORETEMP_MAPPING)
    if not handle:
        _coretemp_seen[0] = b''
        _coretemp_tracker.reset()
        raise RuntimeError('Core Temp: brak pamięci CoreTempMappingObjectEx (program nie działa)')
    view = None
    try:
        view = k.MapViewOfFile(handle, 4, 0, 0, size)
        if not view:
            raise RuntimeError(f'Core Temp: brak dostępu do pamięci współdzielonej (błąd {C.get_last_error()})')
        raw = C.string_at(view, size)
    finally:
        if view:
            k.UnmapViewOfFile(view)
        k.CloseHandle(handle)
    return _coretemp_tracker.check(raw, time.monotonic())


coretemp_package_power._uses_coretemp_tracker = True


def hwinfo_package_power():
    k = C.WinDLL('kernel32', use_last_error=True)
    k.OpenFileMappingW.argtypes = [W.DWORD, W.BOOL, W.LPCWSTR]
    k.OpenFileMappingW.restype = W.HANDLE
    k.MapViewOfFile.argtypes = [W.HANDLE, W.DWORD, W.DWORD, W.DWORD, C.c_size_t]
    k.MapViewOfFile.restype = C.c_void_p
    k.UnmapViewOfFile.argtypes = [C.c_void_p]
    k.CloseHandle.argtypes = [W.HANDLE]
    handle = k.OpenFileMappingW(4, False, 'Global\\HWiNFO_SENS_SM2')
    if not handle:
        raise RuntimeError('HWiNFO: brak opublikowanej pamięci HWiNFO_SENS_SM2')
    view = None
    try:
        view = k.MapViewOfFile(handle, 4, 0, 0, 44)
        if not view:
            raise RuntimeError('HWiNFO: brak dostępu do nagłówka sensorów')
        header = C.string_at(view, 44)
        sig, version, revision, polled, so, ss, sn, ro, rs, rn = struct.unpack('<IIIqIIIIII', header)
        if sig != 0x53695748 or version != 2 or not 0 <= time.time()-polled <= 10:
            raise RuntimeError('HWiNFO: nieobsługiwany lub nieaktualny snapshot')
        size = max(so+ss*sn, ro+rs*rn)
        if not 44 <= size <= 64*1024*1024 or ss < 264 or rs < 316:
            raise RuntimeError('HWiNFO: nieprawidłowe rozmiary sekcji')
        k.UnmapViewOfFile(view)
        view = k.MapViewOfFile(handle, 4, 0, 0, size)
        if not view:
            raise RuntimeError('HWiNFO: sekcja sensorów niedostępna')
        data = C.string_at(view, size)
        if data[:44] != header:
            raise RuntimeError('HWiNFO: snapshot zmienił się podczas odczytu')
        readings = []
        for i in range(rn):
            off = ro+i*rs
            kind, parent, sensor_id = struct.unpack_from('<III', data, off)
            label = data[off+12:off+140].split(b'\0')[0].decode('utf-8', 'replace').lower()
            unit = data[off+268:off+284].split(b'\0')[0].decode('ascii', 'replace')
            if kind == 5 and parent < sn and label in PACKAGE_NAMES and unit == 'W':
                group = data[so+parent*ss+8:so+parent*ss+136].split(b'\0')[0].decode('utf-8', 'replace')
                if 'cpu' in group.lower() and 'gpu' not in group.lower():
                    readings.append(struct.unpack_from('<d', data, off+284)[0])
        if len(readings) != 1:
            raise RuntimeError('HWiNFO: brak jednoznacznego sensora CPU Package Power')
        return readings[0]
    finally:
        if view:
            k.UnmapViewOfFile(view)
        k.CloseHandle(handle)


def lhm_package_power():
    command = ("$ErrorActionPreference='Stop'; Get-CimInstance -Namespace root/LibreHardwareMonitor "
               "-ClassName Sensor -Filter \"SensorType='Power'\" | "
               "Select-Object Name,Identifier,Value | ConvertTo-Json -Compress")
    result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', command],
                            capture_output=True, text=True, timeout=3,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        raise RuntimeError('LibreHardwareMonitor: ' + (result.stderr.strip() or 'WMI niedostępne')[-400:])
    rows = json.loads(result.stdout or '[]')
    if isinstance(rows, dict):
        rows = [rows]
    selected = [r for r in rows if str(r.get('Name', '')).lower() in PACKAGE_NAMES and
                'cpu' in str(r.get('Identifier', '')).lower() and 'gpu' not in str(r.get('Identifier', '')).lower()]
    if len(selected) != 1:
        raise RuntimeError('LibreHardwareMonitor: brak jednoznacznego sensora CPU Package')
    return float(selected[0]['Value'])


def ohm_package_power():
    command = ("$ErrorActionPreference='Stop'; Get-CimInstance -Namespace root/OpenHardwareMonitor "
               "-ClassName Sensor -Filter \"SensorType='Power'\" | "
               "Select-Object Name,Identifier,Value | ConvertTo-Json -Compress")
    result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', command],
                            capture_output=True, text=True, timeout=3,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        raise RuntimeError('OpenHardwareMonitor: ' + (result.stderr.strip() or 'WMI niedostępne')[-400:])
    rows = json.loads(result.stdout or '[]')
    if isinstance(rows, dict):
        rows = [rows]
    selected = [r for r in rows if str(r.get('Name', '')).lower() in PACKAGE_NAMES and
                'cpu' in str(r.get('Identifier', '')).lower() and 'gpu' not in str(r.get('Identifier', '')).lower()]
    if len(selected) != 1:
        raise RuntimeError('OpenHardwareMonitor: brak jednoznacznego sensora CPU Package')
    return float(selected[0]['Value'])


class CpuPowerMonitor:
    def __init__(self, interval=0.5, enabled=None):
        # Safe user-mode probes (Core Temp / HWiNFO shared memory) work without
        # administrator rights; LHM/OHM WMI is queried read-only if already
        # active. The application never elevates itself or installs drivers.
        self.enabled = True if enabled is None else bool(enabled)
        self.interval = interval
        self.active = False
        self.reason = ('Oczekiwanie na sensor CPU Package Power' if self.enabled else
                       'Pomiar mocy CPU wyłączony')
        self.source = 'CPU Package Power'
        self.samples = 0
        self.current_w = self.max_w = None
        self.energy_wh = self.duration_s = 0.0
        self._last = None
        self._pending_samples = []
        self._saw_varying_power = False
        self._first_reader_w = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread = None

    def start(self):
        if not self.enabled:
            print(f'[CPU POWER] {self.reason}', flush=True)
            return
        self._thread = threading.Thread(target=self._run, daemon=True, name='CPU-package-power')
        self._thread.start()

    def _accept(self, watts, now):
        if not math.isfinite(watts) or not 0 <= watts < 1000:
            raise ValueError('Nieprawidłowy odczyt mocy CPU')
        with self._lock:
            if self._last and 0 < now-self._last[0] <= max(5, self.interval*2):
                elapsed = now-self._last[0]
                self.energy_wh += (watts+self._last[1])/2*elapsed/3600
                self.duration_s += elapsed
            if self._first_reader_w is None:
                self._first_reader_w = watts
            elif abs(watts - self._first_reader_w) > 1e-6:
                self._saw_varying_power = True
            self._last = (now, watts)
            self.current_w = watts
            self.max_w = max(self.max_w or 0, watts)
            self.samples += 1
            self.active, self.reason = True, ''

    def _discard_unconfirmed(self, reason):
        with self._lock:
            self._pending_samples.clear()
            if not self._saw_varying_power:
                self.samples = 0
                self.current_w = None
                self.max_w = None
                self.energy_wh = 0.0
                self.duration_s = 0.0
                self._last = None
                self._first_reader_w = None
                self.active = False
            else:
                self.current_w = None
                self._last = None
            self.reason = str(reason)

    def _submit_sample(self, reader, source, watts, now, announce=False):
        if not math.isfinite(watts) or not 0 <= watts < 1000:
            raise ValueError('Nieprawidłowy odczyt mocy CPU')
        uses_tracker = getattr(reader, '_uses_coretemp_tracker', False) is True
        if not uses_tracker:
            self.source = source
            self._accept(watts, now)
            if announce:
                print(f'[CPU POWER] podłączono sensor: {source} ({watts:.1f} W)', flush=True)
            return
        with self._lock:
            self._pending_samples.append((now, watts))
            w0 = self._pending_samples[0][1]
            varied = any(abs(w - w0) > 1e-6 for _, w in self._pending_samples[1:])
            confirmed = varied or _coretemp_tracker.is_confirmed()
            if not confirmed:
                self.source = source
                self.reason = 'Core Temp: oczekiwanie na potwierdzenie aktualności fPower[0]'
                return
            to_commit = list(self._pending_samples)
            self._pending_samples.clear()
        self.source = source
        for ts, w in to_commit:
            self._accept(w, ts)
        if varied or abs(watts - (self._first_reader_w if self._first_reader_w is not None else watts)) > 1e-6:
            with self._lock:
                self._saw_varying_power = True
        if announce:
            print(f'[CPU POWER] podłączono sensor: {source} ({watts:.1f} W)', flush=True)

    def _run(self):
        reader = None
        reader_source = 'CPU Package Power'
        candidates = [
            ('Core Temp CPU Package Power', coretemp_package_power),
            ('HWiNFO CPU Package Power', hwinfo_package_power),
            ('LibreHardwareMonitor CPU Package Power', lhm_package_power),
            ('OpenHardwareMonitor CPU Package Power', ohm_package_power),
        ]
        printed_diag = False
        printed_stale = ''
        while not self._stop.is_set():
            if reader is None:
                errors = []
                for source, candidate in candidates:
                    if self._stop.is_set():
                        return
                    try:
                        watts = candidate()
                        reader = candidate
                        reader_source = source
                        printed_stale = ''
                        self._submit_sample(reader, reader_source, watts, time.monotonic(), announce=True)
                        break
                    except Exception as exc:
                        errors.append(str(exc))
                if reader is None:
                    with self._lock:
                        self.reason = '; '.join(errors)
                    if not printed_diag:
                        print(f'[CPU POWER] niedostępne: {self.reason}; '
                              'uruchom Core Temp, HWiNFO (z Shared Memory), LibreHardwareMonitor lub '
                              'OpenHardwareMonitor; bez estymacji, pole mocy pozostaje ukryte', flush=True)
                        printed_diag = True
                    if self._stop.wait(max(2.0, self.interval)):
                        return
                    continue

            if self._stop.wait(self.interval):
                return
            try:
                watts = reader()
                announced = bool(self.samples == 0)
                self._submit_sample(reader, reader_source, watts, time.monotonic(), announce=announced)
            except StaleCpuPowerError as exc:
                self._discard_unconfirmed(str(exc))
                if str(exc) != printed_stale:
                    printed_stale = str(exc)
                    print(f'[CPU POWER] pominięto nieaktualny odczyt: {exc}', flush=True)
                reader = None
            except Exception as exc:
                with self._lock:
                    self._pending_samples.clear()
                    self.reason, self.current_w, self._last = str(exc), None, None
                reader = None

    def get_stats(self):
        with self._lock:
            return dict(measurement=self.source, current_w=self.current_w,
                        avg_w=self.energy_wh*3600/self.duration_s if self.duration_s else None,
                        max_w=self.max_w, energy_wh=self.energy_wh if self.duration_s else None,
                        samples=self.samples, reason=self.reason, active=self.active,
                        measured_duration_s=self.duration_s)

    def format_status(self):
        from src.monitoring.power_stats import PowerSnapshot, format_power
        s = self.get_stats()
        return format_power(PowerSnapshot(source=self.source, current_w=s['current_w'], avg_w=s['avg_w'],
                            max_w=s['max_w'], energy_wh=s['energy_wh'], samples=s['samples']))

    def stop(self):
        self._stop.set()
        if self._thread and self._thread.is_alive() and self._thread != threading.current_thread():
            self._thread.join(timeout=1.0)
        return self.get_stats()
