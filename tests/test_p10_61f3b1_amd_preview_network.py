"""P10.61F3B1: no map requests of the GUI process while the AMD child process renders.

Every other backend held the export lock in the GUI process.  The AMD branch did not: the preview kept asking the
tile server during the export (seen on hardware: nine requests while rendering).
"""
from unittest.mock import MagicMock, patch

import pytest

from src import moving_map
from src.gui.qt._mixins.render_mixin import RenderMixin
from src.project_preparation import contract


class _Controller(RenderMixin):
    def __init__(self, source):
        self.amd_decode_mode = "gpu"
        self.video_path, self.video_paths, self.video_duration_s = source, [str(source)], 10.0
        self.render_threads, self.font_path = 4, ""
        self.layout, self._cut_regions = {"global": {}, "indicators": {}}, []
        self.telemetry = MagicMock(start_dt_utc=None, fit_data={})
        for name in ("iso", "exposure", "temperature", "gpx_speed", "gpx_track", "gpx_alt", "gpx_power", "gpx_atemp", "gpx_hr", "gpx_cad"):
            setattr(self.telemetry, f"{name}_samples", [])
        self.telemetry.get_gps_track_for_source.return_value = []
        self.render_cancel_event, self.render_process_holder, self.signals = MagicMock(), {}, MagicMock()
        self.ffmpeg_exe, self.ffprobe_exe = "ffmpeg", "ffprobe"


@pytest.mark.parametrize("fails", [False, True])
def test_map_network_is_locked_while_the_child_renders_and_free_afterwards(tmp_path, fails):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"mp4")
    seen = []

    def child(**_kwargs):
        seen.append((moving_map.is_map_network_allowed(), contract.export_active))
        if fails:
            raise RuntimeError("child failed")
        return {"success": True}

    controller = None
    was_allowed = moving_map.is_user_map_network_allowed()
    moving_map.set_map_network_allowed(True)
    try:
        with patch("src.ffmpeg.amd_child_process.run_amd_render_child", side_effect=child), \
             patch("src.gui.qt._mixins.render_mixin.ffprobe_stream_info",
                   return_value={"streams": [{"width": 1920, "height": 1080, "avg_frame_rate": "30/1"}]}), \
             patch("src.gui.qt._mixins.render_mixin.load_json_with_fallback", return_value=[]), \
             patch("src.gui.qt._mixins.render_mixin._test_encoder", return_value=True), \
             patch("src.ffmpeg.detection.is_resolution_supported_by_encoder", return_value=(True, "", None)), \
             patch("src.ffmpeg.backend_capabilities.validate_backend_available", return_value=(True, "")), \
             patch("src.ffmpeg.render_errors.preflight_export_storage", return_value={"finalization_reserve_bytes": 0, "probes": {}}), \
             patch("src.monitoring.cpu_power_monitor.CpuPowerMonitor"), \
             patch("pathlib.Path.exists", return_value=True):
            controller = _Controller(source)
            run = lambda: controller._render_pipeline({"encoder": "amd", "output": str(tmp_path / "out.mp4")})
            if fails:
                with pytest.raises(Exception, match="child failed"):
                    run()
            else:
                run()
        assert seen == [(False, True)]
        assert moving_map.is_map_network_allowed() and not contract.export_active
    finally:
        moving_map.set_map_network_allowed(was_allowed)
        if getattr(controller, "_active_storage_monitor", None) is not None:
            controller._active_storage_monitor.stop()   # the caller of _render_pipeline does it in the program
