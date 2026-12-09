"""P10.59E3: superseded pre-SC_H runtime libraries are reported and archived only when exactly recognised.

tools/provision_runtime.py never deletes anything; --archive-legacy moves a telem_* file out of runtime/
only when its path and content are a known historical build, Git does not track it, it is no link, no
process holds it and its current sc_h_* replacement matches the manifest. tools/runtime_dist_check.py
rejects pre-SC_H libraries anywhere in a package (by name and by content) and fails without pefile.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import provision_runtime as pr  # noqa: E402
import runtime_dist_check as rdc  # noqa: E402

LEGACY_BYTES = b"MZ legacy telem build"
OTHER_BYTES = b"MZ unknown local build"
NEW_BYTES = b"MZ current sc_h build"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture()
def legacy_root(tmp_path, monkeypatch):
    """A small Git repository with one current library and its pre-SC_H predecessor family."""
    root = tmp_path / "repo"
    (root / "runtime" / "generic" / "bin").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / "runtime" / "generic" / "bin" / "sc_h_trackup_rotate.dll").write_bytes(NEW_BYTES)
    monkeypatch.setattr(pr, "LEGACY_RUNTIME", {
        "runtime/generic/bin/telem_trackup_rotate.dll": (
            "runtime/generic/bin/sc_h_trackup_rotate.dll", {_sha(LEGACY_BYTES): len(LEGACY_BYTES)}),
    })
    pins = [{"path": "runtime/generic/bin/sc_h_trackup_rotate.dll", "vendor": "generic",
             "size": len(NEW_BYTES), "sha256": _sha(NEW_BYTES), "required": True}]
    return root, pins


def _write(root: Path, rel: str, data: bytes) -> Path:
    p = root / rel
    p.write_bytes(data)
    return p


def _by_path(found):
    return {i["path"]: i for i in found}


def test_scan_classifies_known_unknown_and_backup_copies(legacy_root):
    root, pins = legacy_root
    _write(root, "runtime/generic/bin/telem_trackup_rotate.dll", LEGACY_BYTES)
    _write(root, "runtime/generic/bin/telem_trackup_rotate.dll.prev", LEGACY_BYTES)
    _write(root, "runtime/generic/bin/telem_trackup_rotate.dll.bak_old", OTHER_BYTES)
    _write(root, "runtime/generic/bin/telem_trackup_rotate_extra.dll", LEGACY_BYTES)   # not a recognised name
    found = _by_path(pr.find_legacy_runtime(root, pins))
    assert set(found) == {"runtime/generic/bin/telem_trackup_rotate.dll",
                          "runtime/generic/bin/telem_trackup_rotate.dll.prev",
                          "runtime/generic/bin/telem_trackup_rotate.dll.bak_old"}
    assert found["runtime/generic/bin/telem_trackup_rotate.dll"]["archivable"] is True
    assert found["runtime/generic/bin/telem_trackup_rotate.dll.prev"]["archivable"] is True
    unknown = found["runtime/generic/bin/telem_trackup_rotate.dll.bak_old"]
    assert unknown["archivable"] is False and "unknown binary" in unknown["reason"]
    assert unknown["sha256"] == _sha(OTHER_BYTES)


def test_scan_keeps_files_when_replacement_is_missing_or_wrong(legacy_root):
    root, pins = legacy_root
    _write(root, "runtime/generic/bin/telem_trackup_rotate.dll", LEGACY_BYTES)
    (root / "runtime/generic/bin/sc_h_trackup_rotate.dll").write_bytes(b"MZ tampered")
    item = pr.find_legacy_runtime(root, pins)[0]
    assert item["archivable"] is False and "replacement" in item["reason"]
    (root / "runtime/generic/bin/sc_h_trackup_rotate.dll").unlink()
    item = pr.find_legacy_runtime(root, pins)[0]
    assert item["archivable"] is False and "missing or not the pinned build" in item["reason"]


def test_scan_keeps_git_tracked_files(legacy_root):
    root, pins = legacy_root
    _write(root, "runtime/generic/bin/telem_trackup_rotate.dll", LEGACY_BYTES)
    subprocess.run(["git", "-C", str(root), "add", "-f", "runtime/generic/bin/telem_trackup_rotate.dll"], check=True)
    item = pr.find_legacy_runtime(root, pins)[0]
    assert item["archivable"] is False and item["reason"] == "tracked by Git"


def test_scan_keeps_files_held_open_by_a_process(legacy_root):
    root, pins = legacy_root
    p = _write(root, "runtime/generic/bin/telem_trackup_rotate.dll", LEGACY_BYTES)
    with open(p, "rb"):
        item = pr.find_legacy_runtime(root, pins)[0]
    assert item["archivable"] is False and "in use" in item["reason"]


def test_scan_keeps_links(legacy_root, monkeypatch):
    root, pins = legacy_root
    p = _write(root, "runtime/generic/bin/telem_trackup_rotate.dll", LEGACY_BYTES)
    real = pr._is_link
    monkeypatch.setattr(pr, "_is_link", lambda path: Path(path) == p or real(path))
    item = pr.find_legacy_runtime(root, pins)[0]
    assert item["archivable"] is False and "link" in item["reason"]


def test_archive_moves_only_recognised_files_and_writes_manifest(legacy_root, tmp_path):
    root, pins = legacy_root
    _write(root, "runtime/generic/bin/telem_trackup_rotate.dll", LEGACY_BYTES)
    _write(root, "runtime/generic/bin/telem_trackup_rotate.dll.bak_old", OTHER_BYTES)
    found = pr.find_legacy_runtime(root, pins)
    record = pr.archive_legacy_runtime(found, tmp_path / "archive", root)

    archived = Path(record["archive"])
    assert archived.parent == (tmp_path / "archive").resolve() and archived.name.startswith("legacy_runtime_")
    assert not (root / "runtime/generic/bin/telem_trackup_rotate.dll").exists()
    moved = archived / "runtime/generic/bin/telem_trackup_rotate.dll"
    assert moved.read_bytes() == LEGACY_BYTES
    # unknown binary and the current library stay where they are
    assert (root / "runtime/generic/bin/telem_trackup_rotate.dll.bak_old").read_bytes() == OTHER_BYTES
    assert (root / "runtime/generic/bin/sc_h_trackup_rotate.dll").read_bytes() == NEW_BYTES

    manifest = json.loads((archived / "archive_manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema"] == pr.LEGACY_ARCHIVE_SCHEMA
    [entry] = manifest["files"]
    assert entry["status"] == "archived"
    assert entry["sha256"] == _sha(LEGACY_BYTES) and len(entry["sha256"]) == 64
    assert entry["size"] == len(LEGACY_BYTES)
    assert entry["original_path"] == str(root.resolve() / "runtime/generic/bin/telem_trackup_rotate.dll")
    assert entry["replacement_sha256"] == _sha(NEW_BYTES)
    assert [k["path"] for k in manifest["kept"]] == ["runtime/generic/bin/telem_trackup_rotate.dll.bak_old"]


def test_archive_refuses_a_directory_inside_the_repository(legacy_root):
    root, pins = legacy_root
    _write(root, "runtime/generic/bin/telem_trackup_rotate.dll", LEGACY_BYTES)
    found = pr.find_legacy_runtime(root, pins)
    for inside in (root / "backup", root / "runtime" / "old"):
        with pytest.raises(ValueError, match="outside"):
            pr.archive_legacy_runtime(found, inside, root)
    assert (root / "runtime/generic/bin/telem_trackup_rotate.dll").exists()


def test_archive_never_reuses_an_existing_archive(legacy_root, tmp_path, monkeypatch):
    root, pins = legacy_root
    _write(root, "runtime/generic/bin/telem_trackup_rotate.dll", LEGACY_BYTES)
    found = pr.find_legacy_runtime(root, pins)
    import datetime as real_datetime

    class FixedNow(real_datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 9, 12, 0, 0)

    monkeypatch.setattr(real_datetime, "datetime", FixedNow)
    (tmp_path / "archive" / "legacy_runtime_20261209_120000").mkdir(parents=True)
    with pytest.raises(FileExistsError):
        pr.archive_legacy_runtime(found, tmp_path / "archive", root)
    assert (root / "runtime/generic/bin/telem_trackup_rotate.dll").exists()


def test_archive_rechecks_content_before_moving(legacy_root, tmp_path):
    root, pins = legacy_root
    p = _write(root, "runtime/generic/bin/telem_trackup_rotate.dll", LEGACY_BYTES)
    found = pr.find_legacy_runtime(root, pins)
    p.write_bytes(OTHER_BYTES)                       # changed after the scan
    record = pr.archive_legacy_runtime(found, tmp_path / "archive", root)
    assert record["files"][0]["status"] == "skipped: changed since the scan"
    assert p.read_bytes() == OTHER_BYTES


def test_cli_rejects_archive_with_check(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["provision_runtime.py", "--check", "--archive-legacy"])
    with pytest.raises(SystemExit):
        pr.main()


def test_default_provisioning_reports_but_never_moves(legacy_root, monkeypatch, capsys):
    root, pins = legacy_root
    p = _write(root, "runtime/generic/bin/telem_trackup_rotate.dll", LEGACY_BYTES)
    monkeypatch.setattr(pr, "ROOT", root)
    monkeypatch.setattr(pr, "entries", lambda: pins)
    for argv in (["--check"], ["--no-download"]):
        monkeypatch.setattr(sys, "argv", ["provision_runtime.py", "--vendors", "generic", *argv])
        assert pr.main() == 0
        out = capsys.readouterr().out
        assert "ARCHIVABLE runtime/generic/bin/telem_trackup_rotate.dll" in out
        assert "--archive-legacy" in out and "nothing is deleted" in out
        assert p.read_bytes() == LEGACY_BYTES


def test_cli_archive_legacy_moves_into_given_directory(legacy_root, monkeypatch, tmp_path, capsys):
    root, pins = legacy_root
    p = _write(root, "runtime/generic/bin/telem_trackup_rotate.dll", LEGACY_BYTES)
    monkeypatch.setattr(pr, "ROOT", root)
    monkeypatch.setattr(pr, "entries", lambda: pins)
    monkeypatch.setattr(sys, "argv", ["provision_runtime.py", "--vendors", "generic", "--no-download",
                                      "--archive-legacy", "--archive-dir", str(tmp_path / "arch")])
    assert pr.main() == 0
    out = capsys.readouterr().out
    assert "legacy archive: 1 moved" in out
    assert not p.exists()
    [manifest] = (tmp_path / "arch").glob("legacy_runtime_*/archive_manifest.json")
    assert json.loads(manifest.read_text(encoding="utf-8"))["files"][0]["status"] == "archived"


def test_real_legacy_table_matches_historic_pins_and_current_replacements():
    current = {e["path"] for e in pr.entries()}
    for legacy, (replacement, known) in pr.LEGACY_RUNTIME.items():
        assert legacy.startswith("runtime/") and "/telem_" in legacy
        assert replacement in current, replacement
        for digest in known:
            assert len(digest) == 64 and all(c in "0123456789abcdef" for c in digest)
    # no current pin may ever be treated as legacy
    pinned = {e["sha256"] for e in pr.entries()}
    assert not pinned & {d for _, known in pr.LEGACY_RUNTIME.values() for d in known}


def _dist(tmp_path) -> Path:
    dist = tmp_path / "dist"
    (dist / "runtime").mkdir(parents=True)
    return dist


def test_dist_check_rejects_legacy_names_anywhere_and_legacy_content(tmp_path, monkeypatch):
    dist = _dist(tmp_path)
    (dist / "telem_gpmf_native.pyd").write_bytes(b"x")                       # outside runtime/
    (dist / "runtime" / "renamed.dll").write_bytes(LEGACY_BYTES)             # old build under a new name
    monkeypatch.setattr(rdc, "_legacy_sha256", lambda: {_sha(LEGACY_BYTES)})
    problems = rdc.verify_dist(dist)["problems"]
    assert "legacy renamed binary in distribution: telem_gpmf_native.pyd" in problems
    assert "pre-SC_H legacy build in distribution: runtime/renamed.dll" in problems


def test_dist_check_fails_without_pefile_unless_explicitly_allowed(tmp_path, monkeypatch):
    dist = _dist(tmp_path)
    monkeypatch.setitem(sys.modules, "pefile", None)                         # import pefile -> ImportError
    result = rdc.verify_dist(dist)
    assert result["ok"] is False
    assert any(p.startswith("pefile not installed") for p in result["problems"])
    relaxed = rdc.verify_dist(dist, require_pe=False)
    assert not any(p.startswith("pefile not installed") for p in relaxed["problems"])
    assert any(n.startswith("pefile not installed") for n in relaxed["notes"])


# --- shared test media resolver (tests/media_paths.py) -------------------------------------------------

from tests import media_paths as mp  # noqa: E402


@pytest.fixture()
def no_media_env(monkeypatch, tmp_path):
    for var in (mp.ENV_HLG, mp.ENV_HLG_FIT, mp.ENV_HLG_2, mp.ENV_SDR, mp.ENV_SDR_FIT):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(mp, "LEGACY_HLG", tmp_path / "absent.MP4")
    monkeypatch.setattr(mp, "LEGACY_HLG_FIT", tmp_path / "absent.fit")
    monkeypatch.setattr(mp, "LEGACY_HLG_2", tmp_path / "absent2.MP4")
    return tmp_path


def test_media_env_pair_is_used_and_fit_is_never_guessed(no_media_env, monkeypatch):
    video = no_media_env / "clip.MP4"; video.write_bytes(b"v")
    (no_media_env / "clip.fit").write_bytes(b"f")                 # same stem: must not be paired
    monkeypatch.setenv(mp.ENV_HLG, str(video))
    media = mp.hlg()
    assert media.video == video and media.fit is None and mp.ENV_HLG_FIT in media.reason
    with pytest.raises(pytest.fail.Exception):
        mp.require(media)                                          # configured but incomplete -> fail
    fit = no_media_env / "ride.fit"; fit.write_bytes(b"f")
    monkeypatch.setenv(mp.ENV_HLG_FIT, str(fit))
    assert mp.require(mp.hlg()) == (video, fit)
    assert mp.require(mp.hlg(need_fit=False))[0] == video


def test_media_unconfigured_skips_and_missing_configured_file_fails(no_media_env, monkeypatch):
    with pytest.raises(pytest.skip.Exception, match=mp.ENV_HLG):
        mp.require(mp.hlg())
    with pytest.raises(pytest.skip.Exception, match=mp.ENV_SDR):
        mp.require(mp.sdr())
    monkeypatch.setenv(mp.ENV_HLG, str(no_media_env / "missing.MP4"))
    monkeypatch.setenv(mp.ENV_HLG_FIT, str(no_media_env / "missing.fit"))
    with pytest.raises(pytest.fail.Exception, match="does not exist"):
        mp.require(mp.hlg())


def test_media_legacy_pair_is_only_a_fallback(no_media_env, monkeypatch):
    legacy_v = no_media_env / "GX.MP4"; legacy_v.write_bytes(b"v")
    legacy_f = no_media_env / "GX.fit"; legacy_f.write_bytes(b"f")
    monkeypatch.setattr(mp, "LEGACY_HLG", legacy_v)
    monkeypatch.setattr(mp, "LEGACY_HLG_FIT", legacy_f)
    assert mp.require(mp.hlg()) == (legacy_v, legacy_f)
    assert mp.hlg_second().video is None                           # legacy second clip absent
    other = no_media_env / "other.MP4"; other.write_bytes(b"v")
    monkeypatch.setenv(mp.ENV_HLG, str(other))                    # any variable disables the fallback
    assert mp.hlg().video == other and mp.hlg().fit is None
