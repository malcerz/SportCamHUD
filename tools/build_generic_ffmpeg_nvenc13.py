"""Reproducible builder and verifier for the Generic D3D11 Pascal FFmpeg 9.0.1 runtime.

Why this exists
---------------
``gyan.dev`` FFmpeg 9.0.1 builds embed ``nv-codec-headers`` 13.1, which requires
NVIDIA driver >= 610.00.  NVIDIA Pascal cards (Quadro P400, GTX 10xx) stop at the
R580 driver branch (max NVENC API 13.0).  Compiling upstream FFmpeg ``n9.0.1`` with
``nv-codec-headers`` ``n13.0.19.1`` enables NVENC API 13.0 (min driver 570.00)
without patching FFmpeg and while keeping AMD/Intel/RTX compatibility intact
in the separate ``runtime/generic/bin_pascal`` variant directory.

All upstream dependencies, commits, archives, and SHA-256 hashes are declared
in ``tools/generic_ffmpeg_nvenc13_pins.json``.  Nothing references private local
directories; toolchains cache under ``%LOCALAPPDATA%\\SportCamHUD\\toolchains``.

Typical workflows on a clean checkout
-------------------------------------
Option A (stage & verify prebuilt pinned DLLs from a release or zip):
    python tools/provision_runtime.py --from <release_dir_or_zip> --vendors common,amd,generic,generic_pascal,app

Option B (build FFmpeg 9.0.1 NVENC 13.0 cleanly from pinned upstream sources):
    python tools/build_generic_ffmpeg_nvenc13.py --fetch --build --verify --install
    (Requires Git, CMake, MSYS2 with the make package, and network/archives cache;
     set MSYS2_LOCATION if installed outside C:\\msys64. Downloads llvm-mingw, nasm,
     zlib, libvpl, x265, nv-codec-headers, AMF headers, and FFmpeg n9.0.1.)
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PINS_PATH = Path(__file__).resolve().parent / "generic_ffmpeg_nvenc13_pins.json"
CANDIDATE_PINS_PATH = PINS_PATH.with_name("ffmpeg_gpl_candidate_sources.lock.json")
MANIFEST_PATH = ROOT / "runtime" / "generic" / "ffmpeg_runtime_pascal_manifest.json"
INSTALL_DIR = ROOT / "runtime" / "generic" / "bin_pascal"
FORBIDDEN_EXTERNAL_DLLS = (
    "libc++.dll", "libunwind.dll", "libwinpthread-1.dll",
    "libgcc_s_seh-1.dll", "libstdc++-6.dll", "zlib1.dll",
    "libx265.dll", "libvpl.dll",
)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def default_cache() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "SportCamHUD" / "toolchains"


def load_pins() -> dict:
    return json.loads(PINS_PATH.read_text(encoding="utf-8"))


def pe_imports(path: Path) -> list[str]:
    """Read imported DLL names from a PE binary without external dependencies."""
    data = path.read_bytes()
    pe_off = struct.unpack_from("<I", data, 0x3C)[0]
    magic = struct.unpack_from("<H", data, pe_off + 24)[0]
    if magic != 0x20B:
        raise ValueError(f"{path}: expected PE32+ (x64), got magic 0x{magic:x}")
    imp_rva, imp_size = struct.unpack_from("<II", data, pe_off + 24 + 120)
    if not imp_rva or not imp_size:
        return []
    n_sec = struct.unpack_from("<H", data, pe_off + 6)[0]
    opt_size = struct.unpack_from("<H", data, pe_off + 20)[0]
    sec_off = pe_off + 24 + opt_size
    sections = []
    for i in range(n_sec):
        off = sec_off + i * 40
        vsize, va, rsize, roff = struct.unpack_from("<IIII", data, off + 8)
        sections.append((va, max(vsize, rsize), roff))

    def rva_to_off(rva: int) -> int | None:
        for va, span, roff in sections:
            if va <= rva < va + span:
                return roff + (rva - va)
        return None

    out = []
    cur = rva_to_off(imp_rva)
    if cur is None:
        return []
    while cur + 20 <= len(data):
        orig_first_thunk, _ts, _fwd, name_rva, first_thunk = struct.unpack_from("<IIIII", data, cur)
        if not name_rva and not first_thunk and not orig_first_thunk:
            break
        noff = rva_to_off(name_rva)
        if noff is not None:
            end = data.find(b"\x00", noff)
            out.append(data[noff:end].decode("ascii", "replace"))
        cur += 20
    return out


def obtain_archive(pin: dict, cache: Path, archives: Path | None, fetch: bool) -> Path:
    label = pin.get("name") or pin.get("archive", "archive")
    dst = cache / "archives" / pin["archive"]
    if dst.is_file() and sha256(dst) == pin["sha256"]:
        return dst
    dst.parent.mkdir(parents=True, exist_ok=True)
    if archives is not None:
        cands = [archives / pin["archive"]] + sorted(archives.glob("*"))
        src = next(
            (c for c in cands if c.is_file() and c.stat().st_size == pin.get("size", c.stat().st_size)
             and sha256(c) == pin["sha256"]),
            None,
        )
        if src is None:
            raise SystemExit(f"{label}: no archive with SHA-256 {pin['sha256']} in {archives}")
        shutil.copyfile(src, dst)
        print(f"[archive] {label}: {src} (sha256 ok)")
        return dst
    if not fetch:
        raise SystemExit(
            f"{label} archive missing in cache {cache}.\n"
            f"Run with --fetch (downloads {pin['url']}) or --archives DIR."
        )
    part = dst.with_suffix(dst.suffix + ".part")
    print(f"[fetch] {pin['url']}")
    req = urllib.request.Request(pin["url"], headers={"User-Agent": "SportCamHUD-build"})
    with urllib.request.urlopen(req, timeout=180) as r, open(part, "wb") as f:
        shutil.copyfileobj(r, f, 1 << 20)
    got = sha256(part)
    if got != pin["sha256"]:
        part.unlink(missing_ok=True)
        raise SystemExit(f"{label}: SHA-256 mismatch: got {got}, expected {pin['sha256']}")
    part.replace(dst)
    return dst


def extract_archive(archive: Path, out_parent: Path, marker_name: str, *, only: str | None = None,
                    flat: bool = False) -> Path:
    out = out_parent / marker_name
    marker = out / ".extracted_from"
    expected_sha = sha256(archive)
    if out.is_dir() and marker.is_file() and marker.read_text(encoding="utf-8").strip() == expected_sha:
        return out
    if out.exists():
        shutil.rmtree(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if archive.suffix == ".zip":
        dest = out if flat else out_parent
        if flat:
            out.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(archive) as zf:
            zf.extractall(dest)
    else:
        with tarfile.open(archive, "r:*") as tf:
            members = (m for m in tf if m.name.startswith(f"{marker_name}/{only}/")) if only else None
            tf.extractall(out_parent, members=members, filter="data")
    marker.write_text(expected_sha, encoding="utf-8")
    return out


def ensure_git_checkout(spec: dict, dst: Path, fetch: bool, *, sparse_path: str | None = None) -> Path:
    commit = spec["commit"]
    if (dst / ".git").exists():
        head = subprocess.run(["git", "-C", str(dst), "rev-parse", "HEAD"], capture_output=True, text=True)
        if head.returncode == 0 and head.stdout.strip().lower() == commit.lower():
            return dst
    if not fetch:
        raise SystemExit(f"{spec['name']} checkout missing/mismatch at {dst} (expected {commit}); run with --fetch")
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        shutil.rmtree(dst)
    urls = [spec["git_url"]] + ([spec["mirror_url"]] if spec.get("mirror_url") else [])
    last_err = ""
    clone_opts = ["--filter=blob:none"]
    if sparse_path:
        clone_opts.append("--no-checkout")
    for url in urls:
        try:
            res = subprocess.run(
                ["git", "clone", *clone_opts, url, str(dst)],
                capture_output=True, text=True, timeout=240,
            )
            if res.returncode == 0:
                break
            last_err = res.stderr
        except subprocess.TimeoutExpired:
            last_err = f"git clone timed out after 240s for {url}"
        shutil.rmtree(dst, ignore_errors=True)
    else:
        raise SystemExit(f"git clone failed for {spec['name']}: {last_err}")
    if sparse_path:
        _run(["git", "-C", str(dst), "sparse-checkout", "set", sparse_path])
    res = subprocess.run(["git", "-C", str(dst), "checkout", "--detach", commit], capture_output=True, text=True)
    if res.returncode != 0:
        raise SystemExit(f"git checkout {commit} failed for {spec['name']}: {res.stderr}")
    head = subprocess.check_output(["git", "-C", str(dst), "rev-parse", "HEAD"], text=True).strip()
    if head.lower() != commit.lower():
        raise SystemExit(f"{spec['name']}: HEAD={head} != pinned {commit}")
    return dst


def write_pkg_config_shim(tools_dir: Path, pkg_config_path: str) -> Path:
    """Create a self-contained pkg-config wrapper (does not require MSYS2 pkg-config)."""
    tools_dir.mkdir(parents=True, exist_ok=True)
    py_script = tools_dir / "pkg_config_shim.py"
    py_script.write_text(
        f'''import os, re, sys
from pathlib import Path

DEFAULT_PC_DIR = Path({repr(pkg_config_path)})


def parse_pc(path: Path):
    vars_map = {{"pcfiledir": path.parent.as_posix()}}
    fields = {{}}
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" in line and (":" not in line or line.index("=") < line.index(":")):
            k, v = line.split("=", 1)
            vars_map[k.strip()] = v.strip()
        elif ":" in line:
            k, v = line.split(":", 1)
            fields[k.strip()] = v.strip()

    def expand(s: str) -> str:
        for _ in range(8):
            prev = s
            s = re.sub(r"\\$\\{{([A-Za-z0-9_]+)\\}}", lambda m: vars_map.get(m.group(1), m.group(0)), s)
            if s == prev:
                break
        return s

    for k in list(vars_map):
        vars_map[k] = expand(vars_map[k])
    for k in list(fields):
        fields[k] = expand(fields[k])
    return fields


def _normalize_dir(d: str) -> Path:
    m = re.match(r"^/([a-zA-Z])/(.*)$", d)
    if m:
        d = f"{{m.group(1).upper()}}:/{{m.group(2)}}"
    return Path(d)


def find_pc(name: str):
    env_val = os.environ.get("PKG_CONFIG_PATH", "")
    raw_paths = [p for p in re.split(r";|:(?![\\\\/])", env_val) if p]
    dirs = [_normalize_dir(d) for d in raw_paths]
    if DEFAULT_PC_DIR not in dirs:
        dirs.append(DEFAULT_PC_DIR)
    for cand_dir in dirs:
        cand = cand_dir / f"{{name}}.pc"
        if cand.is_file():
            return cand
    return None


def ver_tuple(v: str):
    return tuple(int(x) for x in re.findall(r"\\d+", v))


args = sys.argv[1:]
if "--version" in args:
    print("0.29.2")
    sys.exit(0)
if "--variable=pc_path" in args:
    print(str(DEFAULT_PC_DIR))
    sys.exit(0)

want_cflags = "--cflags" in args
want_libs = "--libs" in args
want_static = "--static" in args
want_modver = "--modversion" in args
atleast_pkg_ver = None
pkgs = []
i = 0
while i < len(args):
    a = args[i]
    if a.startswith("--atleast-pkgconfig-version="):
        atleast_pkg_ver = a.split("=", 1)[1]
    elif a == "--atleast-pkgconfig-version" and i + 1 < len(args):
        atleast_pkg_ver = args[i + 1]
        i += 1
    elif not a.startswith("-"):
        pkgs.extend(a.split())
    i += 1

if atleast_pkg_ver is not None and not pkgs:
    sys.exit(0)

items = []
idx = 0
while idx < len(pkgs):
    name = pkgs[idx]
    if idx + 2 < len(pkgs) and pkgs[idx + 1] in (">=", "<=", "=", ">", "<"):
        items.append((name, pkgs[idx + 1], pkgs[idx + 2]))
        idx += 3
    else:
        items.append((name, None, None))
        idx += 1

out_tokens = []
for name, op, req_v in items:
    pc_path = find_pc(name)
    if pc_path is None:
        sys.exit(1)
    f = parse_pc(pc_path)
    modver = f.get("Version", "0")
    if op and req_v:
        a, b = ver_tuple(modver), ver_tuple(req_v)
        if op == ">=" and not (a >= b):
            sys.exit(1)
        if op == "<=" and not (a <= b):
            sys.exit(1)
        if op == "=" and not (a == b):
            sys.exit(1)
        if op == ">" and not (a > b):
            sys.exit(1)
        if op == "<" and not (a < b):
            sys.exit(1)
    if want_modver:
        out_tokens.append(modver)
    if want_cflags and f.get("Cflags"):
        out_tokens.append(f["Cflags"])
    if want_libs:
        if f.get("Libs"):
            out_tokens.append(f["Libs"])
        if want_static and f.get("Libs.private"):
            out_tokens.append(f["Libs.private"])
if out_tokens:
    print(" ".join(out_tokens))
sys.exit(0)
''',
        encoding="utf-8",
    )
    sh_wrapper = tools_dir / "pkg-config"
    sh_wrapper.write_text(
        f'#!/bin/sh\nexec "{Path(sys.executable).as_posix()}" "{py_script.as_posix()}" "$@"\n',
        encoding="utf-8",
        newline="\n",
    )
    bat_wrapper = tools_dir / "pkg-config.bat"
    bat_wrapper.write_text(f'@"{sys.executable}" "{py_script}" %*\r\n', encoding="ascii")
    os.environ["PKG_CONFIG_PATH"] = pkg_config_path
    return sh_wrapper


def _patch_pc_cxx_stdlib(pc_path: Path, extra_libs: str = "") -> None:
    """Link static C++ dependencies against llvm-mingw's static libc++ and libunwind (no runtime DLL deps)."""
    if not pc_path.is_file():
        return
    lines = []
    for raw in pc_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if raw.startswith(("Libs:", "Libs.private:")):
            line = raw.replace("-lstdc++", "")
            if "-l:libc++.a" not in line and raw.startswith("Libs:"):
                line = f"{line.rstrip()} -l:libc++.a -l:libunwind.a"
            if extra_libs and raw.startswith("Libs:"):
                for tok in extra_libs.split():
                    if tok not in line:
                        line = f"{line} {tok}"
            lines.append(" ".join(line.split()))
        else:
            lines.append(raw)
    pc_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _run(cmd: list[str], cwd: Path | None = None, env: dict[str, str] | None = None) -> None:
    print("[cmd]", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=str(cwd) if cwd else None, env=env, check=True)


def find_msys2_bin() -> Path:
    bin_dir = Path(os.environ.get("MSYS2_LOCATION", r"C:\msys64")) / "usr" / "bin"
    if not all((bin_dir / name).is_file() for name in ("bash.exe", "make.exe")):
        raise SystemExit(
            f"MSYS2 bash.exe and make.exe are required in {bin_dir}; "
            "install the MSYS2 make package and set MSYS2_LOCATION if needed."
        )
    return bin_dir


def build_from_sources(work_dir: Path, cache: Path, archives: Path | None, fetch: bool, jobs: int,
                       *, variant: str = "pascal") -> Path:
    pins = load_pins()
    candidate = None if variant == "pascal" else json.loads(CANDIDATE_PINS_PATH.read_text(encoding="utf-8"))
    comp = pins["components"] | (candidate["components"] if candidate else {})
    if not shutil.which("cmake"):
        raise SystemExit("cmake is required to build zlib, libvpl, and x265 statically.")
    msys_bin = find_msys2_bin()

    tc_zip = obtain_archive(comp["toolchain"], cache, archives, fetch)
    tc_dir = extract_archive(tc_zip, cache, comp["toolchain"]["dir"])
    nasm_zip = obtain_archive(comp["nasm"], cache, archives, fetch)
    nasm_dir = extract_archive(nasm_zip, cache, comp["nasm"]["dir"])
    zlib_tgz = obtain_archive(comp["zlib"], cache, archives, fetch)
    zlib_src = extract_archive(zlib_tgz, work_dir / "src", comp["zlib"]["dir"])
    vpl_tgz = obtain_archive(comp["libvpl"], cache, archives, fetch)
    vpl_src = extract_archive(vpl_tgz, work_dir / "src", comp["libvpl"]["dir"])

    amf_headers = "amf/public/include"
    if candidate:
        def source(key: str, *, only: str | None = None) -> Path:
            spec = comp[key]
            archive = obtain_archive(spec, cache, archives, fetch)
            return extract_archive(archive, work_dir / "src", spec["dir"], only=only)

        ffmpeg_src = source("ffmpeg")
        nvc_src = source(candidate["variants"][variant]["nv_codec_headers"])
        x265_src = source("x265")
        amf_src = source("amf", only=amf_headers)
    else:
        ffmpeg_src = ensure_git_checkout(comp["ffmpeg"], work_dir / "src" / "ffmpeg-n9.0.1", fetch)
        nvc_src = ensure_git_checkout(comp["nv_codec_headers"], work_dir / "src" / "nv-codec-headers", fetch)
        x265_src = ensure_git_checkout(comp["x265"], work_dir / "src" / "x265", fetch)
        amf_src = ensure_git_checkout(comp["amf"], work_dir / "src" / "AMF", fetch, sparse_path=amf_headers)

    prefix = (work_dir / "prefix").resolve()
    dist = (work_dir / ("dist" if variant == "pascal" else f"dist-{variant}")).resolve()
    tools_dir = (work_dir / "tools").resolve()
    tmp_dir = (work_dir / "tmp").resolve()
    prefix.mkdir(parents=True, exist_ok=True)
    dist.mkdir(parents=True, exist_ok=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)

    env = os.environ.copy()
    llvm_bin = (tc_dir / "bin").resolve()
    env["PATH"] = os.pathsep.join(
        [str(llvm_bin), str(nasm_dir.resolve()), str(tools_dir), str(msys_bin), env.get("PATH", "")]
    )
    env["PKG_CONFIG_PATH"] = str((prefix / "lib" / "pkgconfig").resolve())
    env["TMPDIR"] = env["TEMP"] = env["TMP"] = str(tmp_dir)
    pkg_sh = write_pkg_config_shim(tools_dir, env["PKG_CONFIG_PATH"])

    # Keep sh.exe off PATH for CMake's native MinGW Makefiles generator.
    cmake_env = env.copy()
    cmake_env["PATH"] = os.pathsep.join(
        p for p in env["PATH"].split(os.pathsep)
        if p and not (Path(p) / "sh.exe").is_file()
    )
    cmake_make = (llvm_bin / "mingw32-make.exe").as_posix()

    cc = (llvm_bin / "x86_64-w64-mingw32-clang.exe").as_posix()
    cxx = (llvm_bin / "x86_64-w64-mingw32-clang++.exe").as_posix()

    # 1. nv-codec-headers (header-only NVENC API 13.0)
    inc_ffnv = prefix / "include" / "ffnvcodec"
    inc_ffnv.mkdir(parents=True, exist_ok=True)
    for h in (nvc_src / "include" / "ffnvcodec").glob("*.h"):
        shutil.copy2(h, inc_ffnv / h.name)
    pc_dir = prefix / "lib" / "pkgconfig"
    pc_dir.mkdir(parents=True, exist_ok=True)
    pc_in = (nvc_src / "ffnvcodec.pc.in").read_text(encoding="utf-8")
    pc_out = pc_in.replace("@@PREFIX@@", prefix.as_posix()).replace("@PREFIX@", prefix.as_posix())
    (pc_dir / "ffnvcodec.pc").write_text(pc_out, encoding="utf-8")

    # 2. Complete pinned AMF headers for FFmpeg codecs, hwcontext, and filters.
    amf_src_dir = amf_src / amf_headers
    amf_dst = prefix / "include" / "AMF"
    if amf_dst.exists():
        shutil.rmtree(amf_dst)
    shutil.copytree(amf_src_dir, amf_dst)

    # 3. zlib 1.3.1 static
    zlib_b = work_dir / "build" / "zlib"
    _run(["cmake", "-S", str(zlib_src), "-B", str(zlib_b), "-G", "MinGW Makefiles",
          f"-DCMAKE_MAKE_PROGRAM={cmake_make}",
          f"-DCMAKE_C_COMPILER={cc}", "-DCMAKE_SYSTEM_NAME=Windows",
          "-DBUILD_SHARED_LIBS=OFF",
          f"-DCMAKE_INSTALL_PREFIX={prefix.as_posix()}",
          f"-DINSTALL_PKGCONFIG_DIR={(prefix / 'lib' / 'pkgconfig').as_posix()}",
          "-DZLIB_BUILD_EXAMPLES=OFF"], env=cmake_env)
    _run(["cmake", "--build", str(zlib_b), f"-j{jobs}"], env=cmake_env)
    _run(["cmake", "--install", str(zlib_b)], env=cmake_env)
    # zlib's CMake on Windows installs libzlibstatic.a + shared import libzlib.dll.a; keep static libz.a only.
    for shared_z in (prefix / "lib" / "libzlib.dll.a", prefix / "lib" / "libzlib.a"):
        shared_z.unlink(missing_ok=True)
    for shared_dll in (prefix / "bin").glob("*zlib*.dll"):
        shared_dll.unlink(missing_ok=True)
    zlib_static = prefix / "lib" / "libzlibstatic.a"
    if zlib_static.is_file():
        shutil.copy2(zlib_static, prefix / "lib" / "libz.a")

    # 4. libvpl 2.17 static (MinGW does not define _MSC_VER; guard wcscpy_s/wcscat_s fallback)
    defs_h = vpl_src / "libvpl" / "src" / "windows" / "mfx_dispatcher_defs.h"
    if defs_h.is_file():
        defs_txt = defs_h.read_text(encoding="utf-8")
        if "#if _MSC_VER < 1400" in defs_txt:
            defs_h.write_text(
                defs_txt.replace("#if _MSC_VER < 1400", "#if defined(_MSC_VER) && _MSC_VER < 1400", 1),
                encoding="utf-8",
            )
    vpl_b = work_dir / "build" / "libvpl"
    _run(["cmake", "-S", str(vpl_src), "-B", str(vpl_b), "-G", "MinGW Makefiles",
          f"-DCMAKE_MAKE_PROGRAM={cmake_make}",
          f"-DCMAKE_C_COMPILER={cc}", f"-DCMAKE_CXX_COMPILER={cxx}", "-DCMAKE_SYSTEM_NAME=Windows",
          "-DCMAKE_BUILD_TYPE=Release", "-DBUILD_SHARED_LIBS=OFF", "-DBUILD_TESTS=OFF",
          "-DBUILD_TOOLS=OFF", "-DINSTALL_EXAMPLES=OFF",
          f"-DCMAKE_INSTALL_PREFIX={prefix.as_posix()}"], env=cmake_env)
    _run(["cmake", "--build", str(vpl_b), f"-j{jobs}"], env=cmake_env)
    _run(["cmake", "--install", str(vpl_b)], env=cmake_env)
    _patch_pc_cxx_stdlib(pc_dir / "vpl.pc", extra_libs="-lole32 -lgdi32 -luuid")

    # 5. x265 4.1 static multilib (10-bit + 8-bit)
    # CMake 4.x removed OLD behavior for CMP0025/CMP0054 used by x265 4.1 source/CMakeLists.txt.
    x_src = x265_src / "source"
    x_cmake = x_src / "CMakeLists.txt"
    if x_cmake.is_file():
        x_txt = x_cmake.read_text(encoding="utf-8")
        x_txt2 = (
            x_txt.replace("cmake_policy(SET CMP0025 OLD)", "cmake_policy(SET CMP0025 NEW)")
                 .replace("cmake_policy(SET CMP0054 OLD)", "cmake_policy(SET CMP0054 NEW)")
        )
        if x_txt2 != x_txt:
            x_cmake.write_text(x_txt2, encoding="utf-8")
    x10_b = work_dir / "build" / "x265_10bit"
    x8_b = work_dir / "build" / "x265_8bit"
    common_x = [
        "-G", "MinGW Makefiles", f"-DCMAKE_MAKE_PROGRAM={cmake_make}",
        f"-DCMAKE_C_COMPILER={cc}", f"-DCMAKE_CXX_COMPILER={cxx}",
        "-DCMAKE_SYSTEM_NAME=Windows", "-DCMAKE_SYSTEM_PROCESSOR=x86_64",
        "-DCMAKE_BUILD_TYPE=Release",
        "-DENABLE_SHARED=OFF", "-DENABLE_CLI=OFF", "-DCMAKE_POLICY_VERSION_MINIMUM=3.5",
    ]
    _run(["cmake", "-S", str(x_src), "-B", str(x10_b), *common_x,
          "-DHIGH_BIT_DEPTH=ON", "-DEXPORT_C_API=OFF", "-DENABLE_HDR10_PLUS=ON"], env=cmake_env)
    _run(["cmake", "--build", str(x10_b), f"-j{jobs}"], env=cmake_env)
    (x8_b).mkdir(parents=True, exist_ok=True)
    shutil.copy2(x10_b / "libx265.a", x8_b / "libx265_main10.a")
    _run(["cmake", "-S", str(x_src), "-B", str(x8_b), *common_x,
          f"-DEXTRA_LIB=x265_main10.a", f"-DEXTRA_LINK_FLAGS=-L{x8_b.as_posix()}",
          "-DLINKED_10BIT=ON", f"-DCMAKE_INSTALL_PREFIX={prefix.as_posix()}"], env=cmake_env)
    _run(["cmake", "--build", str(x8_b), f"-j{jobs}"], env=cmake_env)
    _run(["cmake", "--install", str(x8_b)], env=cmake_env)
    # Merge 8-bit and 10-bit static archives into prefix/lib/libx265.a (standard x265 multilib static recipe).
    lib_x8 = prefix / "lib" / "libx265_8bit.a"
    lib_x265 = prefix / "lib" / "libx265.a"
    shutil.move(lib_x265, lib_x8)
    mri = (
        f"CREATE {lib_x265.as_posix()}\n"
        f"ADDLIB {lib_x8.as_posix()}\n"
        f"ADDLIB {(x8_b / 'libx265_main10.a').as_posix()}\n"
        "SAVE\nEND\n"
    )
    subprocess.run([str(llvm_bin / "llvm-ar.exe"), "-M"], input=mri, text=True, check=True, env=cmake_env)
    _run([str(llvm_bin / "llvm-ranlib.exe"), str(lib_x265)], env=cmake_env)
    lib_x8.unlink(missing_ok=True)
    _patch_pc_cxx_stdlib(pc_dir / "x265.pc")

    make = str(msys_bin / "make.exe")
    if candidate:
        # Dependencies for the app's CPU, colour and OpenCL paths. Use the same
        # prefix/compiler as the Pascal recipe, isolated from system pkg-config.
        cc_env = env | {
            "CC": cc, "CXX": cxx, "AR": "llvm-ar", "RANLIB": "llvm-ranlib",
            "STRIP": "llvm-strip", "PKG_CONFIG": pkg_sh.as_posix(),
        }
        bash = str(msys_bin / "bash.exe")
        x264_src = source("x264")
        _run([bash, "./configure", "--host=x86_64-w64-mingw32", "--enable-static",
              "--disable-cli", "--disable-opencl", f"--prefix={prefix.as_posix()}"],
             cwd=x264_src, env=cc_env)
        _run([make, f"-j{jobs}"], cwd=x264_src, env=cc_env)
        _run([make, "install-lib-static"], cwd=x264_src, env=cc_env)

        zimg_src = source("zimg")
        # zimg 3.0.5 relied on an indirect declaration from libstdc++.
        zimg_api = zimg_src / "src/zimg/api/zimg.cpp"
        api_text = zimg_api.read_text(encoding="utf-8")
        if "#include <exception>" not in api_text:
            zimg_api.write_text(api_text.replace("#include <cmath>", "#include <cmath>\n#include <exception>", 1),
                                encoding="utf-8")
        if not (zimg_src / "configure").is_file():
            _run([bash, "./autogen.sh"], cwd=zimg_src, env=cc_env)
        _run([bash, "./configure", "--host=x86_64-w64-mingw32", "--disable-shared",
              "--enable-static", f"--prefix={prefix.as_posix()}"], cwd=zimg_src, env=cc_env)
        _run([make, f"-j{jobs}", "install"], cwd=zimg_src, env=cc_env)
        _patch_pc_cxx_stdlib(pc_dir / "zimg.pc")

        cl_headers = source("opencl_headers")
        cl_loader = source("opencl_loader")
        cl_b = work_dir / "build" / "opencl"
        _run(["cmake", "-S", str(cl_loader), "-B", str(cl_b), "-G", "MinGW Makefiles",
              f"-DCMAKE_MAKE_PROGRAM={cmake_make}", f"-DCMAKE_C_COMPILER={cc}",
              "-DCMAKE_SYSTEM_NAME=Windows", "-DCMAKE_BUILD_TYPE=Release",
              "-DOPENCL_ICD_LOADER_BUILD_SHARED_LIBS=OFF", "-DENABLE_OPENCL_LAYERS=OFF",
              f"-DOPENCL_ICD_LOADER_HEADERS_DIR={cl_headers.as_posix()}",
              f"-DCMAKE_INSTALL_PREFIX={prefix.as_posix()}"], env=cmake_env)
        _run(["cmake", "--build", str(cl_b), f"-j{jobs}"], env=cmake_env)
        _run(["cmake", "--install", str(cl_b)], env=cmake_env)
        shutil.copytree(cl_headers / "CL", prefix / "include" / "CL", dirs_exist_ok=True)
        # OpenCL-ICD-Loader sets PREFIX "" on MinGW, installing OpenCL.a rather than libOpenCL.a.
        opencl_raw = prefix / "lib" / "OpenCL.a"
        if opencl_raw.is_file():
            shutil.copy2(opencl_raw, prefix / "lib" / "libOpenCL.a")
        (pc_dir / "OpenCL.pc").write_text(
            f"prefix={prefix.as_posix()}\n"
            f"exec_prefix=${{prefix}}\n"
            f"libdir=${{exec_prefix}}/lib\n"
            f"includedir=${{prefix}}/include\n\n"
            f"Name: OpenCL\n"
            f"Description: Khronos OpenCL ICD Loader\n"
            f"Version: 3.0\n"
            f"Libs: -L${{libdir}} -lOpenCL -lcfgmgr32 -lole32 -ladvapi32\n"
            f"Cflags: -I${{includedir}}\n",
            encoding="utf-8",
        )

        # dav1d static library (software AV1 decoder, BSD-2-Clause)
        meson_spec = candidate["build_tools"]["meson"]
        ninja_spec = candidate["build_tools"]["ninja"]
        meson_dir = extract_archive(obtain_archive(meson_spec, cache, archives, fetch), cache, meson_spec["dir"])
        ninja_dir = extract_archive(obtain_archive(ninja_spec, cache, archives, fetch), cache, ninja_spec["dir"], flat=True)
        dav1d_src = source("dav1d")
        dav1d_b = work_dir / "build" / "dav1d"
        if dav1d_b.exists():
            shutil.rmtree(dav1d_b)
        meson_env = cmake_env | {
            "PATH": os.pathsep.join([str(ninja_dir.resolve()), cmake_env["PATH"]]),
            "CC": cc, "CXX": cxx, "AR": "llvm-ar", "RANLIB": "llvm-ranlib", "WINDRES": "llvm-windres",
        }
        _run([sys.executable, str(meson_dir / "meson.py"), "setup", str(dav1d_b), str(dav1d_src),
              "--buildtype=release", "--default-library=static",
              f"--prefix={prefix.as_posix()}", "--libdir=lib",
              "-Denable_tools=false", "-Denable_tests=false",
              "-Denable_examples=false", "-Denable_docs=false"], env=meson_env)
        _run([str(ninja_dir / "ninja.exe"), "-C", str(dav1d_b), f"-j{jobs}", "install"], env=meson_env)

    ff_b = work_dir / "build" / ("ffmpeg" if variant == "pascal" else f"ffmpeg-{variant}")
    ff_b.mkdir(parents=True, exist_ok=True)
    flags = list(pins["configure_flags"])
    if candidate:
        flags.extend(candidate["common_configure"])
        flags.extend(candidate["variants"][variant]["configure"])
        flags.append(f"--nvcc={(llvm_bin / 'clang.exe').as_posix()}")
    flags += [
        f"--prefix={dist.as_posix()}",
        f"--pkg-config={pkg_sh.as_posix()}",
        f"--extra-cflags=-I{prefix.as_posix()}/include",
        f"--extra-ldflags=-L{prefix.as_posix()}/lib",
    ]
    cfg_cmd = f'"{(ffmpeg_src / "configure").as_posix()}" ' + " ".join(f'"{f}"' for f in flags)
    try:
        _run([str(msys_bin / "bash.exe"), "-c", cfg_cmd], cwd=ff_b, env=env)
    except subprocess.CalledProcessError:
        cfg_log = ff_b / "ffbuild" / "config.log"
        if cfg_log.is_file():
            tail = cfg_log.read_text(encoding="utf-8", errors="replace").splitlines()[-60:]
            print("=== ffbuild/config.log (tail) ===", flush=True)
            print("\n".join(tail), flush=True)
        raise
    # FFmpeg configure writes MSYS paths into Makefile and config.mak.
    _run([make, f"-j{jobs}"], cwd=ff_b, env=env)
    _run([make, "install"], cwd=ff_b, env=env)
    if candidate:
        (dist / "BUILDINFO.json").write_text(json.dumps({
            "variant": variant,
            "configure": flags,
            "source_lock_sha256": sha256(CANDIDATE_PINS_PATH),
            "base_pins_sha256": sha256(PINS_PATH),
            "cmake": subprocess.check_output(["cmake", "--version"], env=cmake_env, text=True).splitlines()[0],
            "cmake_sha256": sha256(Path(shutil.which("cmake", path=cmake_env["PATH"]))),
            "msys_make": subprocess.check_output([make, "--version"], env=env, text=True).splitlines()[0],
            "clang": subprocess.check_output([cc, "--version"], env=env, text=True).splitlines()[0],
            "meson": candidate["build_tools"]["meson"]["version"],
            "ninja": candidate["build_tools"]["ninja"]["version"],
            "files": {name: {"size": (dist / "bin" / name).stat().st_size,
                             "sha256": sha256(dist / "bin" / name)}
                      for name in candidate["variants"][variant]["files"]},
        }, indent=2) + "\n", encoding="utf-8")
    return dist / "bin"


def verify_bin_dir(bin_dir: Path, strict_hash: bool = False) -> dict:
    pins = load_pins()
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    report: dict = {"bin_dir": str(bin_dir), "files": {}, "abi": None, "ok": True, "errors": []}

    for name in pins["runtime_files"]:
        p = bin_dir / name
        if not p.is_file():
            report["ok"] = False
            report["errors"].append(f"missing {name}")
            continue
        imports = pe_imports(p)
        bad_imp = [d for d in imports if d.lower() in FORBIDDEN_EXTERNAL_DLLS]
        if bad_imp:
            report["ok"] = False
            report["errors"].append(f"{name}: forbidden external imports {bad_imp}")
        digest = sha256(p)
        size = p.stat().st_size
        pinned = manifest["files"][name]
        hash_match = (digest == pinned["sha256"] and size == pinned["size"])
        if strict_hash and not hash_match:
            report["ok"] = False
            report["errors"].append(f"{name}: SHA-256 mismatch (got {digest}, pinned {pinned['sha256']})")
        report["files"][name] = {"size": size, "sha256": digest, "matches_manifest": hash_match, "imports": imports}

    # Check sc_h_generic_verify_libav_abi against Generic D3D11 DLL if present
    tg_dll = ROOT / "runtime" / "generic" / "bin" / "sc_h_d3d11_generic.dll"
    if tg_dll.is_file() and report["ok"]:
        script = f"""
import ctypes, os, sys
ff = {str(bin_dir.resolve())!r}
tg = {str(tg_dll.resolve())!r}
os.add_dll_directory(ff)
for n in ("avutil-61.dll", "swresample-7.dll", "swscale-10.dll", "avcodec-63.dll", "avformat-63.dll"):
    p = os.path.join(ff, n)
    if os.path.isfile(p):
        ctypes.CDLL(p)
lib = ctypes.CDLL(tg)
lib.sc_h_generic_verify_libav_abi.argtypes = [ctypes.c_char_p, ctypes.c_int]
buf = ctypes.create_string_buffer(1024)
rc = lib.sc_h_generic_verify_libav_abi(buf, len(buf))
print(rc, buf.value.decode("utf-8", "replace"))
sys.exit(0 if rc == 0 else 1)
"""
        proc = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
        report["abi"] = (proc.stdout or proc.stderr).strip()
        if proc.returncode != 0:
            report["ok"] = False
            report["errors"].append(f"sc_h_generic_verify_libav_abi failed: {report['abi']}")
    return report


def build_manifest_payload(bin_dir: Path) -> dict:
    """Build a manifest payload matching runtime/generic/ffmpeg_runtime_pascal_manifest.json."""
    pins = load_pins()
    base = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    files = {}
    for name in pins["runtime_files"]:
        p = bin_dir / name
        if not p.is_file():
            raise FileNotFoundError(f"Missing runtime file for manifest: {p}")
        files[name] = {"size": p.stat().st_size, "sha256": sha256(p)}
    base["files"] = files
    return base


def package_bin_dir(
    bin_dir: Path,
    package_dir: Path | None = None,
    package_zip: Path | None = None,
) -> dict:
    """Create a redistributable Pascal FFmpeg NVENC 13.0 package with SHA-256 manifest."""
    pins = load_pins()
    manifest = build_manifest_payload(bin_dir)
    stage_parent = None
    if package_dir is None:
        import tempfile
        stage_parent = Path(tempfile.mkdtemp(prefix="ffmpeg_nvenc13_pkg_"))
        pkg_root = stage_parent
    else:
        pkg_root = package_dir.resolve()
        if pkg_root.exists():
            shutil.rmtree(pkg_root)
        pkg_root.mkdir(parents=True, exist_ok=True)

    try:
        dist_bin = pkg_root / "dist" / "bin"
        dist_bin.mkdir(parents=True, exist_ok=True)
        sha_lines = []
        for name in pins["runtime_files"]:
            src = bin_dir / name
            dst = dist_bin / name
            shutil.copy2(src, dst)
            info = manifest["files"][name]
            sha_lines.append(f"{info['sha256']}  dist/bin/{name}")

        manifest_text = json.dumps(manifest, indent=2) + "\n"
        (pkg_root / "ffmpeg_runtime_pascal_manifest.json").write_text(manifest_text, encoding="utf-8")
        (pkg_root / "SHA256SUMS.txt").write_text("\n".join(sha_lines) + "\n", encoding="utf-8")

        comp = pins["components"]
        prov_lines = [
            "# SportCamHUD Generic FFmpeg 9.0.1 NVENC 13.0 (Pascal / R580) Provenance",
            "",
            "- Target runtime directory: `runtime/generic/bin_pascal/`",
            f"- FFmpeg: `{comp['ffmpeg']['tag']}` (`{comp['ffmpeg']['commit']}`)",
            f"- nv-codec-headers: `{comp['nv_codec_headers']['tag']}` (`{comp['nv_codec_headers']['commit']}`, NVENC API `{comp['nv_codec_headers']['nvenc_api']}`, min driver `{comp['nv_codec_headers']['min_driver']}`)",
            f"- libvpl: `{comp['libvpl']['version']}` (`{comp['libvpl']['commit']}`)",
            f"- x265: `{comp['x265']['version']}` (`{comp['x265']['commit']}`)",
            f"- zlib: `{comp['zlib']['version']}` (`sha256:{comp['zlib']['sha256']}`)",
            f"- AMF headers: `{comp['amf']['commit']}`",
            f"- Toolchain: `{comp['toolchain']['name']} {comp['toolchain']['version']}` (`{comp['toolchain']['sha256']}`)",
            f"- NASM: `{comp['nasm']['version']}` (`{comp['nasm']['sha256']}`)",
            "",
            "## Configure flags",
            "```",
            " ".join(pins["configure_flags"]),
            "```",
        ]
        (pkg_root / "PROVENANCE.md").write_text("\n".join(prov_lines) + "\n", encoding="utf-8")
        lic_lines = [
            "# Third-Party Licenses Notice",
            "",
            "This FFmpeg 9.0.1 shared runtime package is built with GPLv3-enabled components (`--enable-gpl --enable-version3`).",
            "",
            "| Component | License | Upstream source |",
            "|---|---|---|",
            f"| FFmpeg {comp['ffmpeg']['tag']} | GPL-3.0-or-later | {comp['ffmpeg']['mirror_url']} |",
            f"| x265 {comp['x265']['version']} | GPL-2.0-or-later | {comp['x265']['git_url']} |",
            f"| nv-codec-headers {comp['nv_codec_headers']['tag']} | MIT | {comp['nv_codec_headers']['git_url']} |",
            f"| libvpl {comp['libvpl']['version']} | MIT | {comp['libvpl']['url']} |",
            f"| zlib {comp['zlib']['version']} | Zlib | {comp['zlib']['url']} |",
            f"| AMF headers | MIT | {comp['amf']['git_url']} |",
        ]
        (pkg_root / "LICENSES_NOTICE.md").write_text("\n".join(lic_lines) + "\n", encoding="utf-8")

        if package_zip is not None:
            zip_out = package_zip.resolve()
            zip_out.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(zip_out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
                for p in sorted(pkg_root.rglob("*")):
                    if p.is_file():
                        zf.write(p, p.relative_to(pkg_root).as_posix())
        return {
            "package_dir": str(package_dir.resolve()) if package_dir else None,
            "package_zip": str(package_zip.resolve()) if package_zip else None,
            "files": manifest["files"],
        }
    finally:
        if stage_parent is not None:
            shutil.rmtree(stage_parent, ignore_errors=True)


def install_bin_dir(bin_dir: Path, overwrite: bool = False) -> None:
    pins = load_pins()
    INSTALL_DIR.mkdir(parents=True, exist_ok=True)
    for name in pins["runtime_files"]:
        src = bin_dir / name
        dst = INSTALL_DIR / name
        if dst.exists() and not overwrite:
            if sha256(dst) == sha256(src):
                print(f"[install] ok (already present): {dst}")
                continue
            raise SystemExit(f"refusing to overwrite {dst} without --overwrite")
        shutil.copy2(src, dst)
        print(f"[install] copied {src} -> {dst}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Build/verify NVENC 13.0 FFmpeg 9.0.1 Pascal runtime")
    ap.add_argument("--variant", choices=("pascal", "modern", "cli"), default="pascal")
    ap.add_argument("--work-dir", type=Path, default=None)
    ap.add_argument("--cache", type=Path, default=default_cache())
    ap.add_argument("--archives", type=Path, default=None, help="directory with pre-downloaded pinned archives")
    ap.add_argument("--from-dist", type=Path, default=None, help="existing dist/bin directory to verify/install")
    ap.add_argument("--fetch", action="store_true", help="download pinned archives and upstream git commits")
    ap.add_argument("--build", action="store_true", help="compile zlib/libvpl/x265/FFmpeg from pinned sources")
    ap.add_argument("--verify", action="store_true", help="verify PE imports, ABI compatibility, and optionally hashes")
    ap.add_argument("--strict-hash", action="store_true", help="require exact SHA-256 match against manifest")
    ap.add_argument("--install", action="store_true", help="copy verified 5 DLLs to runtime/generic/bin_pascal")
    ap.add_argument("--overwrite", action="store_true", help="allow replacing existing DLLs in bin_pascal")
    ap.add_argument("--package", type=Path, default=None, help="output .zip path for redistributable DLL package")
    ap.add_argument("--package-dir", type=Path, default=None, help="output directory for unpacked redistributable package")
    ap.add_argument("--write-manifest", action="store_true", help="update runtime/generic/ffmpeg_runtime_pascal_manifest.json from bin_dir")
    ap.add_argument("--check-pins", action="store_true", help="validate pins/manifest JSON consistency and exit")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 8)
    args = ap.parse_args()

    if args.variant != "pascal":
        if not args.build or args.work_dir is None:
            ap.error("candidate variants require --build and an external --work-dir")
        if ROOT in (args.work_dir.resolve(), *args.work_dir.resolve().parents):
            ap.error("candidate --work-dir must be outside the repository")
        if any((args.from_dist, args.verify, args.strict_hash, args.install, args.overwrite,
                args.package, args.package_dir, args.write_manifest, args.check_pins)):
            ap.error("these checks/install options apply to the historical Pascal runtime")
        bin_dir = build_from_sources(args.work_dir.resolve(), args.cache.resolve(), args.archives,
                                     args.fetch, args.jobs, variant=args.variant)
        print(f"[candidate] {bin_dir}", flush=True)
        return 0

    args.work_dir = args.work_dir or ROOT / "build" / "ffmpeg_nvenc13"
    pins = load_pins()
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    if args.check_pins:
        assert set(pins["runtime_files"]) == set(manifest["files"].keys())
        print(json.dumps({"pins_ok": True, "components": sorted(pins["components"].keys()),
                          "runtime_files": pins["runtime_files"]}, indent=2))
        return 0

    bin_dir = args.from_dist.resolve() if args.from_dist else (args.work_dir.resolve() / "dist" / "bin")
    if args.build:
        bin_dir = build_from_sources(args.work_dir.resolve(), args.cache.resolve(), args.archives, args.fetch, args.jobs)
    elif not (args.verify or args.install or args.package or args.package_dir or args.write_manifest):
        bin_dir = INSTALL_DIR

    if args.verify:
        rep = verify_bin_dir(bin_dir, strict_hash=args.strict_hash)
        print(json.dumps(rep, indent=2))
        if not rep["ok"]:
            return 1

    if args.write_manifest:
        payload = build_manifest_payload(bin_dir)
        MANIFEST_PATH.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        print(f"[manifest] updated {MANIFEST_PATH}")

    if args.package or args.package_dir:
        pkg_rep = package_bin_dir(bin_dir, package_dir=args.package_dir, package_zip=args.package)
        print(json.dumps(pkg_rep, indent=2))

    if args.install:
        install_bin_dir(bin_dir, overwrite=args.overwrite)

    return 0


if __name__ == "__main__":
    sys.exit(main())
