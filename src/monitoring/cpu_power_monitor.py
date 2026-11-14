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
CORETEMP_STALE_S = 30.0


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
    watts = parse_coretemp_package_power(raw)
    # The structure carries no timestamp; loads/temperatures change on every
    # Core Temp poll, so a byte-identical snapshot for a long time is a hung publisher.
    now = time.monotonic()
    if raw != _coretemp_seen[0]:
        _coretemp_seen[:] = [raw, now]
    elif now-_coretemp_seen[1] > CORETEMP_STALE_S:
        raise RuntimeError('Core Temp: dane nie są odświeżane')
    return watts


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
    def __init__(self, interval=2.0, enabled=None):
        # CPU power is measured and shown only when the user started the
        # application as administrator; the application never elevates itself.
        self.enabled = is_elevated() if enabled is None else bool(enabled)
        self.interval = interval
        self.active = False
        self.reason = ('Oczekiwanie na sensor CPU Package Power' if self.enabled else
                       'Pomiar mocy CPU pominięty: aplikacja nie działa jako administrator')
        self.source = 'CPU Package Power'
        self.samples = 0
        self.current_w = self.max_w = None
        self.energy_wh = self.duration_s = 0.0
        self._last = None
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
            self._last = (now, watts)
            self.current_w = watts
            self.max_w = max(self.max_w or 0, watts)
            self.samples += 1
            self.active, self.reason = True, ''

    def _run(self):
        reader = None
        candidates = [
            ('Core Temp CPU Package Power', coretemp_package_power),
            ('HWiNFO CPU Package Power', hwinfo_package_power),
            ('LibreHardwareMonitor CPU Package Power', lhm_package_power),
            ('OpenHardwareMonitor CPU Package Power', ohm_package_power),
        ]
        printed_diag = False
        while not self._stop.is_set():
            if reader is None:
                errors = []
                for source, candidate in candidates:
                    if self._stop.is_set():
                        return
                    try:
                        watts = candidate()
                        self.source = source
                        self._accept(watts, time.monotonic())
                        reader = candidate
                        print(f'[CPU POWER] podłączono sensor: {source} ({watts:.1f} W)', flush=True)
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
                self._accept(reader(), time.monotonic())
            except Exception as exc:
                with self._lock:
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
