from src.telemetry_extract import extract_gps_track
from src.gui.telemetry_manager import TelemetryDataManager


def test_alignment_excludes_explicit_no_fix_but_keeps_legacy():
    flat = {'Doc1:GPSDateTime': '2026:11:02 13:55:12.000', 'Doc1:GPSLatitude': 54.0, 'Doc1:GPSLongitude': 18.0, 'Doc1:GPSFix': 0,
            'Doc2:GPSDateTime': '2026:11:02 13:55:13.000', 'Doc2:GPSLatitude': 54.1, 'Doc2:GPSLongitude': 18.1, 'Doc2:GPSFix': 3,
            'Doc3:GPSDateTime': '2026:11:02 13:55:14.000', 'Doc3:GPSLatitude': 54.2, 'Doc3:GPSLongitude': 18.2}
    # P10.53C: unified GPS fix filtering excludes explicit GPSFix=0 by default while keeping legacy samples without GPSFix.
    assert len(extract_gps_track(flat)) == 2
    assert len(extract_gps_track(flat, require_valid_fix=True)) == 2
    assert len(extract_gps_track(flat, require_valid_fix=False)) == 3
    m = TelemetryDataManager(extract_gps_track_fn=extract_gps_track)
    m.records = flat
    m.gps_track = extract_gps_track(flat)
    assert len(m._gpmf_track_for_alignment()) == 2
    assert len(m.gps_track) == 2

