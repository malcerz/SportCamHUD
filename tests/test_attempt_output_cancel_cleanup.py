"""P10.43: a cancelled Generic attempt removes only its own work file."""
from pathlib import Path

from src.ffmpeg import attempt_output as ao


def _quiet(*_a, **_k):
    pass


def test_discard_removes_only_this_attempts_work_file(tmp_path: Path):
    final = tmp_path / "film.mp4"
    final.write_bytes(b"earlier finished film")
    earlier = tmp_path / "film.direct-101010-abcd.tmp.mp4"
    earlier.write_bytes(b"earlier partial")
    other = tmp_path / "other.mp4"
    other.write_bytes(b"user file")
    work = Path(ao.new_attempt_path(final, ".tmp.mp4"))
    work.write_bytes(b"cancelled partial")

    assert ao.discard_cancelled_attempt(work, final, log=_quiet) == "removed"
    assert not work.exists()
    assert final.read_bytes() == b"earlier finished film"
    assert earlier.read_bytes() == b"earlier partial"
    assert other.read_bytes() == b"user file"
    assert ao.discard_cancelled_attempt(work, final, log=_quiet) == "absent"


def test_discard_refuses_anything_but_a_work_file(tmp_path: Path):
    final = tmp_path / "film.mp4"
    final.write_bytes(b"x")
    other_dir = tmp_path / "sub"
    other_dir.mkdir()
    foreign = other_dir / "film.direct-1-a.tmp.mp4"
    foreign.write_bytes(b"x")
    for path in (final, tmp_path / "other.direct-1-a.tmp.mp4", foreign, tmp_path / "film.direct-1-a.part"):
        assert ao.discard_cancelled_attempt(path, final, log=_quiet) == "refused"
    assert final.exists() and foreign.exists()


def test_discard_retries_while_locked(tmp_path: Path, monkeypatch):
    final = tmp_path / "film.mp4"
    work = Path(ao.new_attempt_path(final, ".tmp.mp4"))
    work.write_bytes(b"x")
    calls = {"n": 0}
    real_unlink = Path.unlink

    def flaky(self, *a, **k):
        calls["n"] += 1
        if calls["n"] < 3:
            raise PermissionError("in use")
        return real_unlink(self, *a, **k)

    monkeypatch.setattr(Path, "unlink", flaky)
    assert ao.discard_cancelled_attempt(work, final, log=_quiet, delay_s=0.0) == "removed"
    assert calls["n"] == 3 and not work.exists()
