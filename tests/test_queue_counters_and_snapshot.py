from src.gui.export_queue import ExportJob, queue_summary_counts, queue_summary_text, validate_job_snapshot


def _job(status, **kw):
    return ExportJob(video_paths=["x.mp4"], render_status=status, **kw)


def test_error_is_not_counted_as_success():
    jobs = [_job("done"), _job("error"), _job("cancelled"), _job("interrupted"), _job("queued"), _job("running")]
    c = queue_summary_counts(jobs)
    assert (c["done"], c["error"], c["cancelled"], c["interrupted"], c["queued"], c["running"]) == (1, 1, 1, 1, 1, 1)
    text = queue_summary_text(jobs)
    assert "1 ukończone" in text and "1 z błędem" in text and "1 anulowane" in text


def test_only_error_means_zero_completed():
    text = queue_summary_text([_job("error")])
    assert "ukończone" not in text and "1 z błędem" in text


def test_snapshot_reports_missing_sources(tmp_path):
    mp4 = tmp_path / "a.mp4"
    mp4.write_bytes(b"0")
    ok = ExportJob(video_paths=[str(mp4)], layout={"indicators": {}}, output_path=str(tmp_path / "o.mp4"))
    assert validate_job_snapshot(ok) == (True, "")
    ok.fit_path = str(tmp_path / "missing.fit")
    valid, reason = validate_job_snapshot(ok)
    assert not valid and "FIT" in reason and "missing.fit" in reason
    ok.fit_path = ""
    ok.gpx_path = str(tmp_path / "missing.gpx")
    assert "GPX" in validate_job_snapshot(ok)[1]
    ok.gpx_path = ""
    ok.video_paths = [str(tmp_path / "gone.mp4")]
    assert "gone.mp4" in validate_job_snapshot(ok)[1]
