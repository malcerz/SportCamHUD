"""Build the Intel Native DLL reproducibly from pinned inputs and verify it.

The production DLL (runtime/intel/bin/telem_intel_native.dll) is not stored in
Git.  Its SHA-256 is pinned in runtime/runtime_manifest.json, and every build
input is pinned in tools/intel_native_build_pins.json:

  * LLVM-MinGW 20261006 (ucrt-x86_64, clang 23.1.3)  - archive URL + SHA-256
  * libvpl 674d015b API headers                       - archive URL + SHA-256 + api/ tree hash
  * FFmpeg headers e9b3c55f                           - in Git (third_party/ffmpeg-headers), tree hash
  * FFmpeg 9.0.1 runtime DLLs (import libraries)      - runtime manifest SHA-256
  * SOURCE_DATE_EPOCH = PE timestamp of the release   - deterministic link

With these the build is bit-identical to the released DLL.  Toolchains live in
a cache OUTSIDE the repository (default %LOCALAPPDATA%\\SportCamHUD\\toolchains);
nothing is taken from scratch/ unless passed explicitly.

Reproduce the release DLL (fresh checkout):
    python tools/provision_runtime.py --from <release or installation> --vendors intel   # FFmpeg DLLs
    python tools/build_intel_native.py --fetch --verify --install

    --fetch      download the pinned archives into the cache (SHA-256 verified)
    --archives D use already downloaded pinned archives from D instead
    --verify     exit 1 unless the built DLL equals the manifest SHA-256
    --install    copy into runtime/intel/bin (only a verified DLL; never overwrites a different file)

Explicit paths (--toolchain / --vpl-headers / --ffmpeg-headers) are still
accepted; the pinned versions are checked either way.  Requires pefile
(build-time only).  Output defaults to scratch/intel_native_build (a candidate,
never an implicit overwrite of the installed runtime).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PINS = Path(__file__).resolve().parent / "intel_native_build_pins.json"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def tree_sha256(path: Path) -> tuple[str, int]:
    """Hash of a directory: sorted 'relative/path\\0<sha256>\\n' lines."""
    h = hashlib.sha256()
    files = sorted(p for p in path.rglob("*") if p.is_file())
    for p in files:
        h.update(p.relative_to(path).as_posix().encode() + b"\0" + sha256(p).encode() + b"\n")
    return h.hexdigest(), len(files)


def default_cache() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "SportCamHUD" / "toolchains"


def manifest_entry(rel: str) -> dict:
    manifest = json.loads((ROOT / "runtime" / "runtime_manifest.json").read_text(encoding="utf-8"))
    for e in manifest.get("intel", []):
        if e["path"] == rel:
            return e
    raise SystemExit(f"runtime_manifest.json has no intel entry {rel}")


def obtain_archive(pin: dict, cache: Path, archives: Path | None, fetch: bool) -> Path:
    dst = cache / "archives" / pin["archive"]
    if dst.is_file() and sha256(dst) == pin["sha256"]:
        return dst
    dst.parent.mkdir(parents=True, exist_ok=True)
    if archives is not None:
        cands = [archives / pin["archive"]] + sorted(archives.glob("*"))
        src = next((c for c in cands if c.is_file() and c.stat().st_size == pin.get("size", c.stat().st_size)
                    and sha256(c) == pin["sha256"]), None)
        if src is None:
            raise SystemExit(f"{pin['name']}: no archive with SHA-256 {pin['sha256']} in {archives}")
        shutil.copyfile(src, dst)
        print(f"[archive] {pin['name']}: {src} (sha256 ok)")
        return dst
    if not fetch:
        raise SystemExit(f"{pin['name']} {pin.get('version') or pin.get('commit')} is not in the cache {cache}.\n"
                         f"Run with --fetch (downloads {pin['url']}) or --archives DIR.")
    part = dst.with_suffix(dst.suffix + ".part")
    print(f"[fetch] {pin['url']}")
    req = urllib.request.Request(pin["url"], headers={"User-Agent": "SportCamHUD-build"})
    with urllib.request.urlopen(req, timeout=120) as r, open(part, "wb") as f:
        shutil.copyfileobj(r, f, 1 << 20)
    got = sha256(part)
    if got != pin["sha256"]:
        part.unlink()
        raise SystemExit(f"{pin['name']}: downloaded archive SHA-256 {got} != pinned {pin['sha256']}")
    part.replace(dst)
    return dst


def extract(archive: Path, cache: Path, top: str) -> Path:
    out = cache / top
    if out.is_dir() and (out / ".extracted_from").is_file() and \
            (out / ".extracted_from").read_text().strip() == sha256(archive):
        return out
    if out.exists():
        shutil.rmtree(out)
    print(f"[extract] {archive.name} -> {cache}")
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as z:
            bad = [n for n in z.namelist() if not n.startswith(top + "/") or ".." in Path(n).parts]
            if bad:
                raise SystemExit(f"unexpected paths in {archive}: {bad[:3]}")
            z.extractall(cache)
    else:
        with tarfile.open(archive) as t:
            bad = [m.name for m in t.getmembers() if not m.name.startswith(top) or ".." in Path(m.name).parts]
            if bad:
                raise SystemExit(f"unexpected paths in {archive}: {bad[:3]}")
            t.extractall(cache, filter="data")
    (out / ".extracted_from").write_text(sha256(archive))
    return out


def main() -> int:
    import pefile
    pins = json.loads(PINS.read_text(encoding="utf-8"))
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--toolchain", type=Path, default=None, help="LLVM-MinGW root (default: pinned, from the cache)")
    parser.add_argument("--vpl-headers", type=Path, default=None, help="Directory containing vpl/mfxvideo.h (default: pinned)")
    parser.add_argument("--ffmpeg-headers", type=Path, default=ROOT / pins["ffmpeg_headers"]["path"])
    parser.add_argument("--toolchain-cache", type=Path, default=default_cache())
    parser.add_argument("--archives", type=Path, default=None, help="directory with the pinned archives already downloaded")
    parser.add_argument("--fetch", action="store_true", help="download missing pinned archives (SHA-256 verified)")
    parser.add_argument("--output", type=Path, default=Path("scratch/intel_native_build"))
    parser.add_argument("--ffmpeg-dll-dir", type=Path, default=None,
                        help="Directory with avformat/avcodec/avutil runtime DLLs (default: runtime/intel/bin, then runtime/generic/bin)")
    parser.add_argument("--no-pinned-timestamp", action="store_true", help="do not set SOURCE_DATE_EPOCH (non-reproducible)")
    parser.add_argument("--verify", action="store_true", help="fail unless the DLL equals runtime_manifest.json")
    parser.add_argument("--install", action="store_true", help="install the verified DLL into runtime/intel/bin")
    args = parser.parse_args()
    verify = args.verify or args.install
    problems: list[str] = []

    cache = args.toolchain_cache.resolve()
    if args.toolchain is None:
        tc = pins["toolchain"]
        args.toolchain = extract(obtain_archive(tc, cache, args.archives, args.fetch), cache, tc["dir"])
    if args.vpl_headers is None:
        vp = pins["onevpl"]
        args.vpl_headers = extract(obtain_archive(vp, cache, args.archives, args.fetch), cache, vp["dir"]) / vp["include_subdir"]

    tool = args.toolchain.resolve() / "bin"
    clang_version = subprocess.check_output([str(tool / "clang.exe"), "--version"], text=True)
    if pins["toolchain"]["clang_version"] not in clang_version:
        problems.append(f"compiler is not the pinned {pins['toolchain']['clang_version']!r}")
    vpl_tree = tree_sha256(args.vpl_headers.resolve())
    if vpl_tree[0] != pins["onevpl"]["api_tree_sha256"]:
        problems.append(f"libvpl headers {args.vpl_headers} differ from pinned commit {pins['onevpl']['commit'][:8]}")
    ff_tree = tree_sha256(args.ffmpeg_headers.resolve())
    if ff_tree[0] != pins["ffmpeg_headers"]["tree_sha256"]:
        problems.append(f"FFmpeg headers {args.ffmpeg_headers} differ from pinned commit {pins['ffmpeg_headers']['commit'][:8]}")

    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    import_dlls = {}
    for name in ("avformat", "avcodec", "avutil"):
        dirs = [args.ffmpeg_dll_dir] if args.ffmpeg_dll_dir else [ROOT / "runtime/intel/bin", ROOT / "runtime/generic/bin"]
        dll = next((d for dir_ in dirs for d in Path(dir_).glob(name + "-*.dll")), None)
        if dll is None:
            raise SystemExit(f"{name}-*.dll not found in {dirs}; provision the FFmpeg runtime first "
                             f"(python tools/provision_runtime.py --from <release> --vendors intel)")
        digest = sha256(dll)
        import_dlls[dll.name] = digest
        try:
            if digest != manifest_entry("intel/bin/" + dll.name)["sha256"]:
                problems.append(f"{dll} does not match runtime_manifest.json")
        except SystemExit:
            problems.append(f"{dll.name} is not in runtime_manifest.json")
        pe = pefile.PE(str(dll), fast_load=True)
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_EXPORT"]])
        exports = [s.name.decode() for s in pe.DIRECTORY_ENTRY_EXPORT.symbols if s.name]
        definition = out / (name + ".def")
        definition.write_text("LIBRARY " + dll.name + "\nEXPORTS\n" + "\n".join(exports) + "\n")
        subprocess.run([str(tool / "llvm-dlltool.exe"), "-m", "i386:x86-64", "-d", str(definition),
                        "-l", str(out / ("lib" + name + ".a"))], check=True)
    generated = out / "include/libavutil"
    generated.mkdir(parents=True, exist_ok=True)
    (generated / "avconfig.h").write_text("#define AV_HAVE_BIGENDIAN 0\n#define AV_HAVE_FAST_UNALIGNED 1\n")

    source = ROOT / pins["source"]["path"]
    source_sha = sha256(source)
    if source_sha != pins["source"]["sha256"]:
        problems.append(f"source {source_sha[:12]} is not the pinned release source {pins['source']['sha256'][:12]} "
                        f"(a changed source needs a new DLL pin in runtime_manifest.json and the pins file)")
    dll_out = out / "telem_intel_native.dll"
    cmd = [str(tool / "clang.exe"), *pins["clang_args"],
           "-I" + str(out / "include"), "-I" + str(args.ffmpeg_headers.resolve()), "-I" + str(args.vpl_headers.resolve()),
           str(source), "-L" + str(out), *pins["link_libs"], "-o", str(dll_out)]
    env = dict(os.environ)
    env.pop("SOURCE_DATE_EPOCH", None)
    if not args.no_pinned_timestamp:
        env["SOURCE_DATE_EPOCH"] = str(pins["output"]["source_date_epoch"])
    subprocess.run(cmd, check=True, env=env)

    dll_sha = sha256(dll_out)
    expected = manifest_entry(pins["output"]["runtime_path"])
    if expected["sha256"] != pins["output"]["sha256"]:
        problems.append("runtime_manifest.json and intel_native_build_pins.json pin different DLL hashes")
    matches = dll_sha == expected["sha256"] and dll_out.stat().st_size == expected["size"]
    manifest = {"command": cmd, "source_sha256": source_sha, "dll_sha256": dll_sha, "dll_size": dll_out.stat().st_size,
                "expected_sha256": expected["sha256"], "matches_runtime_manifest": matches,
                "source_date_epoch": env.get("SOURCE_DATE_EPOCH"), "toolchain": str(args.toolchain),
                "vpl_api_tree_sha256": vpl_tree[0], "ffmpeg_headers_tree_sha256": ff_tree[0],
                "ffmpeg_import_dlls": import_dlls, "compiler": clang_version, "problems": problems}
    (out / "build_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps(manifest, indent=2))
    print(f"[verify] built {dll_sha} | manifest {expected['sha256']} -> {'MATCH' if matches else 'MISMATCH'}")
    for p in problems:
        print(f"[verify] PROBLEM: {p}")

    if verify and (not matches or problems):
        return 1
    if args.install:
        dst = ROOT / "runtime" / pins["output"]["runtime_path"]
        if dst.exists():
            if sha256(dst) == dll_sha:
                print(f"[install] {dst} already identical")
                return 0
            print(f"[install] REFUSED: {dst} exists with a different SHA-256; move it away first")
            return 1
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(dll_out, dst)
        print(f"[install] {dst} ({dll_sha})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
