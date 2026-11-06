from unittest.mock import patch
import ctypes

from src.monitoring.nvml_monitor import NvmlPowerMonitor


def test_pci_identity_is_strict_and_ambiguity_does_not_select_first():
    class FakeNvml:
        def nvmlInit_v2(self):
            return 0

        def nvmlDeviceGetCount_v2(self, count):
            count._obj.value = 2
            return 0

        def nvmlDeviceGetHandleByIndex_v2(self, index, handle):
            handle._obj.value = index + 1
            return 0

        def nvmlDeviceGetName(self, handle, name, size):
            name.value = b"Same GPU"
            return 0

        def nvmlDeviceGetPciInfo_v3(self, handle, pci):
            pci._obj.busId = (b"00000000:01:00.0" if handle.value == 1
                              else b"00000000:02:00.0")
            return 0

    with patch.object(ctypes, "WinDLL", return_value=FakeNvml()):
        ambiguous = NvmlPowerMonitor(target_gpu_name="Same GPU")
        exact = NvmlPowerMonitor(target_gpu_name="Same GPU", target_pci_bus="00000000:02:00.0")
        missing = NvmlPowerMonitor(target_pci_bus="00000000:03:00.0")
    assert not ambiguous.active and not missing.active
    assert exact.active and exact.pci_bus_id == "00000000:02:00.0"


def test_irregular_samples_use_time_weighting_and_hardware_energy():
    monitor = NvmlPowerMonitor(enabled=False)

    class FakeNvml:
        powers = iter((10000, 20000, 40000))
        energies = iter((100000, 130000, 250000))

        def nvmlDeviceGetPowerUsage(self, handle, value):
            value._obj.value = next(self.powers)
            return 0

        def nvmlDeviceGetTotalEnergyConsumption(self, handle, value):
            value._obj.value = next(self.energies)
            return 0

    class StopAfterThree:
        count = 0

        def is_set(self):
            return self.count == 3

        def wait(self, interval):
            self.count += 1

    monitor._nvml = FakeNvml()
    monitor._device_handle = object()
    monitor._stop_event = StopAfterThree()
    with patch("src.monitoring.nvml_monitor.time.monotonic", side_effect=(0.0, 1.0, 4.0)):
        monitor._sample_loop()
    assert monitor.avg_w == 26.25  # (15 W * 1 s + 30 W * 3 s) / 4 s
    assert monitor.energy_source == "nvml_total_energy"
    assert abs(monitor.energy_wh - 150000 / 3600000) < 1e-9


def test_energy_falls_back_to_integrated_power():
    monitor = NvmlPowerMonitor(enabled=False)

    class FakeNvml:
        powers = iter((10000, 30000))

        def nvmlDeviceGetPowerUsage(self, handle, value):
            value._obj.value = next(self.powers)
            return 0

        def nvmlDeviceGetTotalEnergyConsumption(self, handle, value):
            return 3

    class StopAfterTwo:
        count = 0

        def is_set(self):
            return self.count == 2

        def wait(self, interval):
            self.count += 1

    monitor._nvml = FakeNvml()
    monitor._device_handle = object()
    monitor._stop_event = StopAfterTwo()
    with patch("src.monitoring.nvml_monitor.time.monotonic", side_effect=(1.0, 4.0)):
        monitor._sample_loop()
    assert monitor.avg_w == 20.0
    assert monitor.energy_source == "integrated_power"
    assert abs(monitor.energy_wh - 60 / 3600) < 1e-9
